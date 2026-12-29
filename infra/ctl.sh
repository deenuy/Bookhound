#!/usr/bin/env bash
# Starts, stops, restarts and checks the Bookhound services on a Mac that runs them as launchd agents.
# The Makefile wraps this as make server-start, server-stop, server-restart and server-status.
#
#   infra/ctl.sh start|stop|restart|status [service] [--json]
#
# Exit codes: 0 fine, 1 degraded or a service failed to start, 2 down or not possible now,
# 3 stopped on purpose (status only), 64 wrong name or usage.
# Postgres is shared with other projects. This script checks it and never starts, stops or configures it.
# Written for the bash 3.2 and launchctl that come with macOS. Running a command twice is harmless.
set -euo pipefail
export PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# Defaults are the values infra/services.sh writes. The variables exist so that tests can use other ones.
PREFIX="${BOOKHOUND_LABEL_PREFIX:-com.bookhound}"
AGENTS_DIR="${BOOKHOUND_AGENTS_DIR:-$HOME/Library/LaunchAgents}"
LOG_DIR="${BOOKHOUND_LOG_DIR:-$HOME/Library/Logs/bookhound}"
STATE_DIR="${BOOKHOUND_STATE_DIR:-$ROOT/.dev/server}"
ENV_FILE="${BOOKHOUND_ENV_FILE:-$ROOT/.env}"
PG_PORT="${BOOKHOUND_PG_PORT:-5432}"
OLLAMA_PORT="${BOOKHOUND_OLLAMA_PORT:-11434}"
AI_PORT="${BOOKHOUND_AI_PORT:-8000}"
API_PORT="${BOOKHOUND_API_PORT:-4000}"
WEB_PORT="${BOOKHOUND_WEB_PORT:-3000}"
LANGFUSE_PORT="${BOOKHOUND_LANGFUSE_PORT:-3100}"
NATS_PORT="${BOOKHOUND_NATS_PORT:-4222}"
MCP_PORT="${BOOKHOUND_MCP_PORT:-}"   # from .env when empty, see port_of
START_TIMEOUT="${BOOKHOUND_START_TIMEOUT:-60}"   # seconds a service has to answer after it is started
LOCK_WAIT="${BOOKHOUND_LOCK_WAIT:-60}"           # seconds to wait for another command to finish
WORKER_STALE="${BOOKHOUND_WORKER_STALE:-120}"    # seconds without a heartbeat before the worker is suspect
QUEUE_STALL="${BOOKHOUND_QUEUE_STALL:-1800}"     # seconds with work waiting and no document changed
TAILSCALE="${BOOKHOUND_TAILSCALE:-}"             # empty: find the CLI; "none": skip the Serve check
PG_PROBE="${BOOKHOUND_PG_PROBE:-}"               # tests only: a program that exits 0 when Postgres is up
WORKER_PROBE="${BOOKHOUND_WORKER_PROBE:-}"       # tests only: a program that exits 0 when the worker is up
MACHINE_CHECKS="${BOOKHOUND_MACHINE_CHECKS:-1}"  # tests only: 0 leaves out the disk, memory, Serve and queue rows
APP_VERSION="$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$ROOT/package.json" 2>/dev/null | head -n 1 || true)"
DOMAIN="gui/$(id -u)"
LOCK_DIR=""
PG_UP=0   # set by the Postgres probe; the probes of ai, api and worker read it

# Services with a launchd agent, in start order. Stop runs the reverse. Only stream and mcp may be missing.
START_ORDER="ollama stream ai api web worker mcp"
STOP_ORDER="mcp web api worker ai stream ollama"

# ---- Output

say() { printf '%s\n' "$*"; }
die() { local code="$1"; shift; printf '%s\n' "$*" >&2; exit "$code"; }
short() { case "$1" in "$HOME"/*) printf '~%s' "${1#"$HOME"}" ;; *) printf '%s' "$1" ;; esac; }
icon() { case "$1" in ok) printf '✓' ;; warn) printf '!' ;; down) printf '✗' ;; off) printf '○' ;; *) printf '?' ;; esac; }
now_ms() { perl -MTime::HiRes=time -e 'printf "%d\n", time() * 1000' 2>/dev/null || echo 0; }

usage() {
  cat <<'USAGE'
Bookhound services on this Mac (launchd).

  infra/ctl.sh start [service]          start in order, wait until each one answers
  infra/ctl.sh stop [service]           stop, and keep them stopped after a restart of the Mac
  infra/ctl.sh restart [service]        stop and start again, one at a time
  infra/ctl.sh status [service] [--json] health of each part, with exit codes 0, 1, 2 and 3

Services: ollama, ai, api, web, worker, and stream and mcp when installed. Postgres is shown in status
but is never started, stopped or restarted here, because other projects share it.
USAGE
}

# ---- launchd

gui_ready() { launchctl print "$DOMAIN" >/dev/null 2>&1; }

label_of() { printf '%s.%s' "$PREFIX" "$1"; }
plist_of() { printf '%s/%s.plist' "$AGENTS_DIR" "$(label_of "$1")"; }
valid_service() { case " ollama ai worker api web stream mcp " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }
deps_of() { case "$1" in api) echo ai ;; web) echo api ;; *) echo "" ;; esac; }
dependents_of() { case "$1" in ai) echo api ;; api) echo web ;; *) echo "" ;; esac; }
required_of() { case "$1" in stream|mcp) return 1 ;; *) return 0 ;; esac; }
switch_of() { case "$1" in stream) echo "NATS_URL is set" ;; mcp) echo "MCP_SERVER is on" ;; esac; }   # what installs an optional service
port_of() {
  case "$1" in
    ollama) echo "$OLLAMA_PORT" ;; ai) echo "$AI_PORT" ;; api) echo "$API_PORT" ;; web) echo "$WEB_PORT" ;;
    stream) echo "$NATS_PORT" ;; mcp) local p="${MCP_PORT:-$(env_value MCP_PORT || true)}"; echo "${p:-8600}" ;; *) echo "" ;;
  esac
}

# Reads launchctl print for one label. Sets J_LOADED, J_PID, J_RUNS, J_EXIT and J_DISABLED.
job_info() {
  local out disabled
  J_LOADED=0; J_PID=""; J_RUNS=0; J_EXIT=""; J_DISABLED=0
  out="$(launchctl print "$DOMAIN/$1" 2>/dev/null || true)"
  disabled="$(launchctl print-disabled "$DOMAIN" 2>/dev/null || true)"
  case "$disabled" in *"\"$1\" => disabled"*) J_DISABLED=1 ;; esac
  [ -n "$out" ] || return 0
  J_LOADED=1
  J_PID="$(printf '%s\n' "$out" | awk -F' = ' '$1 ~ /^[[:space:]]*pid$/ {print $2; exit}')"
  J_RUNS="$(printf '%s\n' "$out" | awk -F' = ' '$1 ~ /^[[:space:]]*runs$/ {print $2; exit}')"
  J_EXIT="$(printf '%s\n' "$out" | awk -F' = ' '$1 ~ /^[[:space:]]*last exit code$/ {print $2; exit}')"
  J_RUNS="${J_RUNS:-0}"
}

# launchctl bootout returns before launchd has finished, and a bootstrap made at once fails with
# "Input/output error" (5). So wait until the label is gone.
unload_wait() {
  local i
  launchctl bootout "$DOMAIN/$1" >/dev/null 2>&1 || true
  for i in $(seq 1 60); do
    launchctl print "$DOMAIN/$1" >/dev/null 2>&1 || return 0
    sleep 0.5
  done
  return 1
}

load_job() { # plist, label. Retries the race above. Sets LAST_ERR on failure
  local i err=""
  for i in 1 2 3 4 5 6 7 8 9 10; do
    if err="$(launchctl bootstrap "$DOMAIN" "$1" 2>&1)"; then return 0; fi
    launchctl print "$DOMAIN/$2" >/dev/null 2>&1 && return 0
    sleep 1
  done
  LAST_ERR="$(printf '%s' "$err" | tail -n 1)"
  return 1
}

# ---- Probes. Each one sets P_OK (1 fine, 2 answers but something it needs is missing, 0 down),
# P_DETAIL, P_REASON, P_VERSION and P_MS. The reason always says what to do next.

reset_probe() { P_OK=0; P_DETAIL=""; P_REASON=""; P_VERSION=""; P_MS=""; }

# Sets H_CODE, H_MS, H_BODY and H_RC. Every probe has a 3 second limit.
http_probe() {
  local out rc=0
  out="$(curl -s -m 3 -w '\n%{http_code} %{time_total}' "$1" 2>/dev/null)" || rc=$?
  H_CODE="$(printf '%s' "$out" | tail -n 1 | awk '{print $1}')"
  H_MS="$(printf '%s' "$out" | tail -n 1 | awk '{printf "%d", $2 * 1000}')"
  H_BODY="$(printf '%s' "$out" | sed '$d')"
  H_RC="$rc"
}

http_reason() { # curl exit code, HTTP code, port, name
  case "$1" in
    7) printf 'nothing is listening on 127.0.0.1:%s' "$3" ;;
    28) printf 'no answer within 3 s on port %s' "$3" ;;
    0) printf 'port %s answered with HTTP %s, not the expected answer' "$3" "$2" ;;
    *) printf 'the check on port %s failed (curl exit %s)' "$3" "$1" ;;
  esac
}

json_field() { printf '%s' "$1" | sed -n "s/.*\"$2\" *: *\"\([^\"]*\)\".*/\1/p" | head -n 1; }

probe_ollama() {
  reset_probe; http_probe "http://127.0.0.1:$OLLAMA_PORT/api/version"
  if [ "$H_CODE" = 200 ]; then
    P_OK=1; P_DETAIL="answers on port $OLLAMA_PORT"; P_VERSION="$(json_field "$H_BODY" version)"; P_MS="$H_MS"
  else P_REASON="$(http_reason "$H_RC" "$H_CODE" "$OLLAMA_PORT")"; fi
}

probe_ai() {
  reset_probe; http_probe "http://127.0.0.1:$AI_PORT/health"
  if [ "$H_CODE" = 200 ] && printf '%s' "$H_BODY" | grep -Eq '"ok" *: *true'; then
    P_OK=1; P_DETAIL="healthy, the database answers"; P_VERSION="$APP_VERSION"; P_MS="$H_MS"
  elif [ "$H_CODE" = 500 ]; then P_REASON="answers, but its database check failed. Postgres may be down"
  else P_REASON="$(http_reason "$H_RC" "$H_CODE" "$AI_PORT")"; fi
}

# The api and the web app both answer /api/ready. The api says 503 when the ai service is not reachable.
# Without a Tailscale login the api refuses with a JSON 403 by design, so that answer proves it is running,
# and the ai row checks the database. A probe must not forge a login to get past the refusal.
probe_ready() { # port, what it is
  reset_probe; http_probe "http://127.0.0.1:$1/api/ready"
  case "$H_CODE" in
    200) P_OK=1; P_DETAIL="answers, and the ai service is reachable"; P_VERSION="$APP_VERSION"; P_MS="$H_MS" ;;
    403)
      case "$H_BODY" in
        *'"error"'*) P_OK=1; P_DETAIL="answers. It asks for a Tailscale login, as designed, so this check does not see ai"; P_VERSION="$APP_VERSION"; P_MS="$H_MS" ;;
        *) P_REASON="answers with HTTP 403 and no reason from the app. See the log" ;;
      esac ;;
    503) P_OK=2; P_DETAIL="answers"; P_REASON="answers, but the ai service does not. See ai" ;;
    404) P_REASON="answers on port $1, but it is not the Bookhound $2 (HTTP 404)" ;;
    *) P_REASON="$(http_reason "$H_RC" "$H_CODE" "$1")" ;;
  esac
}
probe_api() { probe_ready "$API_PORT" api; }
probe_web() { probe_ready "$WEB_PORT" "web app"; }

probe_stream() {
  reset_probe
  if (exec 3<>"/dev/tcp/127.0.0.1/$NATS_PORT") 2>/dev/null; then P_OK=1; P_DETAIL="accepts connections on port $NATS_PORT"
  else P_REASON="nothing is listening on 127.0.0.1:$NATS_PORT"; fi
}

# Only the port is tried. A request without a credential would be refused, as designed, and would fill the log with refusals.
probe_mcp() {
  local p; p="$(port_of mcp)"
  reset_probe
  if (exec 3<>"/dev/tcp/127.0.0.1/$p") 2>/dev/null; then P_OK=1; P_DETAIL="accepts connections on port $p"; P_VERSION="$APP_VERSION"
  else P_REASON="nothing is listening on 127.0.0.1:$p"; fi
}

probe_langfuse() {
  reset_probe; http_probe "http://127.0.0.1:$LANGFUSE_PORT/api/public/health"
  if [ "$H_CODE" = 200 ]; then P_OK=1; P_DETAIL="answers on port $LANGFUSE_PORT"; P_MS="$H_MS"
  else P_REASON="$(http_reason "$H_RC" "$H_CODE" "$LANGFUSE_PORT")"; fi
}

# pg_isready needs no password. Tests replace it with a program through BOOKHOUND_PG_PROBE.
find_tool() {
  local d
  if command -v "$1" >/dev/null 2>&1; then command -v "$1"; return 0; fi
  for d in /opt/homebrew/opt/postgresql@17/bin /opt/homebrew/opt/postgresql@18/bin /usr/local/opt/postgresql@17/bin /opt/homebrew/bin /usr/local/bin; do
    if [ -x "$d/$1" ]; then printf '%s' "$d/$1"; return 0; fi
  done
  return 1
}

pg_ready() {
  if [ -n "$PG_PROBE" ]; then "$PG_PROBE" >/dev/null 2>&1; return; fi
  local bin
  bin="$(find_tool pg_isready)" || return 2
  "$bin" -q -h 127.0.0.1 -p "$PG_PORT" -t 3 >/dev/null 2>&1
}

probe_postgres() {
  reset_probe
  local t0; t0="$(now_ms)"
  if pg_ready; then
    P_OK=1; P_DETAIL="reachable on 127.0.0.1:$PG_PORT"; P_MS=$(( $(now_ms) - t0 ))
    local cfg; cfg="$(find_tool pg_config 2>/dev/null || true)"
    [ -z "$cfg" ] || P_VERSION="$("$cfg" --version 2>/dev/null | awk '{print $2}' || true)"
  else
    P_REASON="not answering on 127.0.0.1:$PG_PORT. Bookhound does not start it, because other projects share it. Start it yourself with: brew services start postgresql@17"
  fi
}

# ---- Database: the queue and the worker's heartbeat. The password goes to psql in the environment, never in a command line.

env_value() { # NAME: the last value in .env, without quotes. Never printed.
  [ -f "$ENV_FILE" ] || return 1
  sed -n "s/^$1=//p" "$ENV_FILE" | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/"
}

db_load() { # sets DB_HOST, DB_PORT, DB_USER, DB_PASS, DB_NAME
  local url rest login place
  url="$(env_value DATABASE_URL || true)"
  [ -n "$url" ] || return 1
  rest="${url#*://}"; rest="${rest%%\?*}"
  DB_NAME="${rest##*/}"; rest="${rest%/*}"
  login="${rest%@*}"; place="${rest##*@}"
  case "$login" in *:*) DB_USER="${login%%:*}"; DB_PASS="${login#*:}" ;; *) DB_USER="$login"; DB_PASS="" ;; esac
  case "$place" in *:*) DB_HOST="${place%%:*}"; DB_PORT="${place##*:}" ;; *) DB_HOST="$place"; DB_PORT=5432 ;; esac
}

# One query for the queue. Sets Q_OK, Q_ERR and the counts. The last change is the newest updated_at, or the lease of the book in hand,
# which is set 30 minutes ahead after every page. A long scan finishes nothing for hours and is still at work.
QUEUE_SQL="SELECT count(*) FILTER (WHERE stage IN ('added','identified','extracted')), count(*) FILTER (WHERE stage = 'ready'), count(*) FILTER (WHERE stage = 'failed'), COALESCE((SELECT value->>'doing' FROM app_state WHERE key = 'worker'), ''), COALESCE((SELECT (extract(epoch FROM now()) - (value->>'at')::float)::int FROM app_state WHERE key = 'worker'), -1), COALESCE((SELECT value::text FROM app_state WHERE key = 'paused'), 'false'), COALESCE((SELECT extract(epoch FROM now() - greatest(max(updated_at), max(lease_until) FILTER (WHERE lease_until > now()) - interval '30 minutes'))::int FROM documents), -1) FROM documents"
QUEUE_READ=0
queue_read() {
  [ "$QUEUE_READ" = 0 ] || return 0
  QUEUE_READ=1; Q_OK=0; Q_ERR=""
  local psql_bin out rc=0
  psql_bin="$(find_tool psql)" || { Q_ERR="psql is not installed"; return 0; }
  db_load || { Q_ERR="DATABASE_URL is not set in .env"; return 0; }
  out="$(PGHOST="$DB_HOST" PGPORT="$DB_PORT" PGUSER="$DB_USER" PGPASSWORD="$DB_PASS" PGDATABASE="$DB_NAME" \
    PGCONNECT_TIMEOUT=3 PGOPTIONS='-c statement_timeout=3000' \
    "$psql_bin" -X -A -t -F '|' -c "$QUEUE_SQL" 2>/dev/null)" || rc=$?
  if [ "$rc" != 0 ] || [ -z "$out" ]; then Q_ERR="the library tables cannot be read. Is make db done, and is Postgres up?"; return 0; fi
  IFS='|' read -r Q_PENDING Q_READY Q_FAILED Q_DOING Q_AGE Q_PAUSED Q_CHANGE <<EOF
$out
EOF
  Q_OK=1
}

probe_worker() {
  reset_probe
  if [ -n "$WORKER_PROBE" ]; then
    if "$WORKER_PROBE" >/dev/null 2>&1; then P_OK=1; P_DETAIL="reporting"; else P_REASON="not reporting yet"; fi
    return
  fi
  queue_read
  if [ "$Q_OK" = 0 ]; then P_REASON="$Q_ERR"; return; fi
  if [ "$Q_PAUSED" = true ]; then P_OK=1; P_DETAIL="paused, from the app"; return; fi
  if [ "$Q_AGE" -lt 0 ]; then P_OK=2; P_REASON="has not reported to the database yet"; return; fi
  if [ "$Q_AGE" -gt "$WORKER_STALE" ] && [ "$Q_DOING" != processing ]; then
    P_OK=2; P_REASON="no heartbeat for $Q_AGE s. It may be stuck. See the worker log"; return
  fi
  P_OK=1; P_DETAIL="reporting: ${Q_DOING:-starting}"
}

# ---- One component

# Sets R_STATE (ok, warn, down, off), R_DETAIL, R_REASON, R_VERSION, R_MS, R_REQUIRED and R_PROBE_OK.
evaluate() {
  local n="$1" label plist
  label="$(label_of "$n")"; plist="$(plist_of "$n")"
  R_STATE=down; R_DETAIL=""; R_REASON=""; R_VERSION=""; R_MS=""; R_PROBE_OK=0; R_REQUIRED=1
  required_of "$n" || R_REQUIRED=0
  if [ ! -f "$plist" ]; then
    if [ "$R_REQUIRED" = 0 ]; then R_STATE=off; R_DETAIL="not installed"; R_REASON="optional. It is installed only when $(switch_of "$n") in .env"
    else R_REASON="not installed. Run make server once on this Mac"; fi
    return
  fi
  job_info "$label"
  "probe_$n"
  R_PROBE_OK=$P_OK
  if [ "$J_DISABLED" = 1 ]; then
    R_STATE=off; R_DETAIL="stopped on purpose"
    R_REASON="it stays stopped after a restart of the Mac. Start it with make server-start SERVICE=$n"; return
  fi
  if [ "$J_LOADED" = 0 ]; then
    if [ "$P_OK" != 0 ] && [ -n "$(port_of "$n")" ]; then R_REASON="something else answers on port $(port_of "$n"), so Bookhound did not start it. Stop that program or change the port"
    else R_REASON="not loaded in launchd. Start it with make server-start SERVICE=$n"; fi
    return
  fi
  if [ -z "$J_PID" ]; then
    R_REASON="not running (last exit ${J_EXIT:-none}). launchd tries again on its own. See the log, or make server-restart SERVICE=$n"; return
  fi
  if [ "$P_OK" = 1 ]; then
    R_STATE=ok; R_DETAIL="$P_DETAIL"; R_VERSION="$P_VERSION"; R_MS="$P_MS"
    if [ "$J_RUNS" -ge 5 ]; then
      R_STATE=warn; R_REASON="started $J_RUNS times since it was loaded (last exit ${J_EXIT:-none}). Look at its log. make server-restart SERVICE=$n starts the count again"
    fi
  elif [ "$P_OK" = 2 ]; then
    R_STATE=warn; R_DETAIL="$P_DETAIL"; R_REASON="$P_REASON"
  else
    R_REASON="running, but $P_REASON"
    case "$n" in ai|api|worker) [ "$PG_UP" = 1 ] || R_REASON="$R_REASON. Postgres is not answering either" ;; esac
  fi
}

# ---- Rows of the status table: kind|name|state|required|detail|reason|version|latency

ROWS=""
add_row() { ROWS="$ROWS$1|$2|$3|$4|$5|$6|$7|$8
"; }

serve_entries() { # lines of "EXTERNAL->TARGET" from tailscale serve status. Nothing from it is printed.
  local bin out rc=0
  bin="$(tailscale_bin)" || return 1
  out="$(run_quiet 5 "$bin" serve status)" || rc=$?
  [ "$rc" = 0 ] || return 2
  printf '%s\n' "$out" | awk '
    /^(https|tcp):\/\// { u = $1; sub(/^[a-z]+:\/\//, "", u); n = split(u, a, ":"); ext = (n > 1) ? a[n] : (($1 ~ /^https/) ? 443 : 0); if ($1 ~ /^tcp/) print ext "->tcp"; next }
    /proxy/ { match($0, /127\.0\.0\.1:[0-9]+/); if (RSTART) print ext "->" substr($0, RSTART + 10, RLENGTH - 10) }' | sort -u
}

tailscale_bin() {
  [ "$TAILSCALE" != none ] || return 1
  if [ -n "$TAILSCALE" ]; then printf '%s' "$TAILSCALE"; return 0; fi
  if command -v tailscale >/dev/null 2>&1; then command -v tailscale; return 0; fi
  [ -x /Applications/Tailscale.app/Contents/MacOS/Tailscale ] && { printf '%s' /Applications/Tailscale.app/Contents/MacOS/Tailscale; return 0; }
  return 1
}

# Runs a command with a time limit and prints its output. Returns the exit code, or 124 on timeout.
# Perl's alarm ends the command, and the status would be 142 (SIGALRM), which is reported as 124.
run_quiet() { # seconds, command...
  local secs="$1" rc=0
  shift
  perl -e 'alarm shift @ARGV; exec @ARGV or exit 127' "$secs" "$@" 2>/dev/null || rc=$?
  [ "$rc" != 142 ] || rc=124
  return "$rc"
}

collect_rows() { # all, or one name
  local only="${1:-}" n out rc
  ROWS=""; PG_UP=0
  probe_postgres
  PG_UP=$P_OK
  local pg_state=ok; [ "$P_OK" = 1 ] || pg_state=down
  if [ -z "$only" ] || [ "$only" = postgres ]; then
    add_row service postgres "$pg_state" 1 "$P_DETAIL" "$P_REASON" "$P_VERSION" "$P_MS"
  fi
  for n in $START_ORDER; do
    [ -z "$only" ] || [ "$only" = "$n" ] || continue
    evaluate "$n"
    add_row service "$n" "$R_STATE" "$R_REQUIRED" "$R_DETAIL" "$R_REASON" "$R_VERSION" "$R_MS"
  done
  if [ -z "$only" ] || [ "$only" = langfuse ]; then
    probe_langfuse
    local serve; serve="$(serve_entries 2>/dev/null || true)"
    if [ "$P_OK" = 1 ]; then add_row optional langfuse ok 0 "$P_DETAIL" "" "" "$P_MS"
    elif printf '%s\n' "$serve" | grep -q '^8444->'; then
      add_row optional langfuse warn 0 "" "Tailscale publishes it on 8444, but nothing answers on $LANGFUSE_PORT. Bookhound does not start Colima or the Langfuse containers. Start them yourself" ""
    else add_row optional langfuse off 0 "not running" "optional. Colima and Langfuse are not running" "" ""; fi
  fi
  [ -n "$only" ] && return 0
  machine_rows
}

machine_rows() {
  local kb gib swap total used pct free serve rc bin
  if [ "$MACHINE_CHECKS" = 0 ]; then
    add_row machine disk off 0 "not checked" "" "" ""; add_row machine memory off 0 "not checked" "" "" ""
    add_row machine serve off 0 "not checked" "" "" ""; add_row machine queue off 0 "not checked" "" "" ""
    if [ -f "$ENV_FILE" ]; then add_row machine settings ok 1 ".env is present" "" "" ""
    else add_row machine settings down 1 ".env is missing" "the services read their settings from .env. See docs/OPERATIONS-GUIDE.md" "" ""; fi
    return 0
  fi
  # Disk: the checkout and the library share a disk on the Mac mini.
  kb="$(df -Pk "$ROOT" 2>/dev/null | awk 'NR == 2 {print $4}' || true)"; kb="${kb:-0}"
  gib=$((kb / 1048576))
  if [ "$kb" -lt 10485760 ]; then add_row machine disk warn 0 "$gib GiB free" "less than 10 GiB free. The library, the index and the models need room" "" ""
  else add_row machine disk ok 0 "$gib GiB free" "" "" ""; fi
  # Memory: swap in use is the sign that the Mac is short of memory.
  swap="$(sysctl -n vm.swapusage 2>/dev/null || true)"
  total="$(printf '%s' "$swap" | awk '{for (i = 1; i < NF; i++) if ($i == "total" && $(i + 1) == "=") t = $(i + 2)} END {printf "%d", t + 0}')"
  used="$(printf '%s' "$swap" | awk '{for (i = 1; i < NF; i++) if ($i == "used" && $(i + 1) == "=") u = $(i + 2)} END {printf "%d", u + 0}')"
  pct=0; [ "${total:-0}" -eq 0 ] || pct=$((used * 100 / total))
  free="$(memory_pressure -Q 2>/dev/null | awk -F': ' '/free percentage/ {gsub(/%/, "", $2); print $2}' || true)"
  if [ "$pct" -ge 80 ] || { [ -n "$free" ] && [ "$free" -lt 10 ]; }; then
    add_row machine memory warn 0 "swap $pct% used" "the Mac is short of memory. Quit other apps, or stop Langfuse or OpenSearch while Bookhound is busy" "" ""
  else add_row machine memory ok 0 "swap $pct% used" "" "" ""; fi
  # Tailscale Serve: web on 443 must be there. Other entries belong to other projects and are only counted.
  if [ "$TAILSCALE" = none ]; then add_row machine serve off 0 "not checked" "" "" ""
  else
    rc=0; serve="$(serve_entries)" || rc=$?
    if [ "$rc" = 1 ]; then add_row machine serve warn 0 "not checked" "the Tailscale command was not found. Install Tailscale or set BOOKHOUND_TAILSCALE" "" ""
    elif [ "$rc" != 0 ]; then add_row machine serve warn 0 "not readable" "Serve status could not be read. Is Tailscale running and logged in?" "" ""
    else
      local others; others="$(printf '%s\n' "$serve" | awk 'NF && !/^(443->3000|8444->3100)$/' | wc -l | tr -d ' ')"
      if printf '%s\n' "$serve" | grep -q '^443->3000$'; then
        add_row machine serve ok 0 "web on 443. Other entries: $others, left alone" "" "" ""
      else
        add_row machine serve warn 0 "web is not on 443" "Tailscale Serve does not publish the web app. Run bash infra/services.sh, which adds it back and keeps the other entries" "" ""
      fi
    fi
  fi
  # Queue: work waiting and nothing finished for a long time.
  if [ -n "$WORKER_PROBE" ]; then add_row machine queue off 0 "not checked" "" "" ""
  else queue_read; fi
  if [ -n "$WORKER_PROBE" ]; then :
  elif [ "$Q_OK" = 0 ]; then add_row machine queue warn 0 "not readable" "$Q_ERR" "" ""
  elif [ "$Q_PAUSED" = true ]; then add_row machine queue ok 0 "paused, from the app" "" "" ""
  elif [ "$Q_PENDING" -eq 0 ]; then add_row machine queue ok 0 "idle: $Q_READY ready, $Q_FAILED failed" "" "" ""
  elif [ "$Q_DOING" = "waiting for models" ]; then add_row machine queue warn 0 "$Q_PENDING waiting" "the models named in .env are not ready. Check Ollama and make models" "" ""
  elif [ "$Q_CHANGE" -ge 0 ] && [ "$Q_CHANGE" -ge "$QUEUE_STALL" ]; then add_row machine queue warn 0 "$Q_PENDING waiting" "nothing has changed for $((Q_CHANGE / 60)) min. Look at the worker log" "" ""
  else add_row machine queue ok 0 "moving: $Q_PENDING waiting, $Q_READY ready, $Q_FAILED failed" "" "" ""; fi
  # Settings and the launchd session.
  if [ -f "$ENV_FILE" ]; then add_row machine settings ok 1 ".env is present" "" "" ""
  else add_row machine settings down 1 ".env is missing" "the services read their settings from .env. See docs/OPERATIONS-GUIDE.md" "" ""; fi
}

# ---- Printing

# Sets OVERALL and OVERALL_EXIT from the rows. Postgres is judged on its own: when it is down, everything is down.
summarise() {
  local kind name state req detail reason version ms
  local bad=0 warn=0 req_total=0 req_off=0
  while IFS='|' read -r kind name state req detail reason version ms; do
    [ -n "$kind" ] || continue
    # The stopped-on-purpose rule counts the Bookhound services only, not Postgres or the machine checks.
    if [ "$req" = 1 ] && [ "$kind" = service ] && [ "$name" != postgres ]; then req_total=$((req_total + 1)); fi
    case "$state" in
      down) if [ "$req" = 1 ]; then bad=1; else warn=1; fi ;;
      warn) warn=1 ;;
      off) if [ "$req" = 1 ] && [ "$kind" = service ] && [ "$name" != postgres ]; then req_off=$((req_off + 1)); fi ;;
    esac
  done <<EOF
$ROWS
EOF
  if [ "$bad" = 1 ]; then OVERALL=down; OVERALL_EXIT=2
  elif [ "$req_total" -gt 0 ] && [ "$req_off" = "$req_total" ]; then OVERALL="stopped on purpose"; OVERALL_EXIT=3
  elif [ "$warn" = 1 ] || [ "$req_off" -gt 0 ]; then OVERALL=degraded; OVERALL_EXIT=1
  else OVERALL=ok; OVERALL_EXIT=0; fi
}

render() { # prints the table
  local kind name state req detail reason version ms
  say "Bookhound services on this Mac, checked $(date '+%Y-%m-%d %H:%M:%S')"
  say ""
  while IFS='|' read -r kind name state req detail reason version ms; do
    [ -n "$kind" ] || continue
    printf '  %s %-4s %-9s %s' "$(icon "$state")" "$state" "$name" "$detail"
    [ -z "$ms" ] || printf ' (%s ms)' "$ms"
    [ -z "$version" ] || printf ' version %s' "$version"
    printf '\n'
    [ -z "$reason" ] || printf '      %s\n' "$reason"
  done <<EOF
$ROWS
EOF
  say ""
  say "Overall: $OVERALL (exit $OVERALL_EXIT). 0 fine, 1 degraded, 2 down, 3 stopped on purpose."
}

jesc() { printf '%s' "$1" | tr -d '\000-\037' | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'; }

render_json() {
  local kind name state req detail reason version ms first=1 sep
  printf '{"overall":"%s","exit":%s,"checked_at":"%s","components":[' "$OVERALL" "$OVERALL_EXIT" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
  while IFS='|' read -r kind name state req detail reason version ms; do
    [ -n "$kind" ] || continue
    [ "$kind" != machine ] || continue
    [ "$first" = 1 ] || printf ','
    first=0
    printf '{"name":"%s","kind":"%s","required":%s,"state":"%s","detail":"%s","reason":"%s","version":"%s","latency_ms":%s}' \
      "$name" "$kind" "$([ "$req" = 1 ] && echo true || echo false)" "$state" "$(jesc "$detail")" "$(jesc "$reason")" "$(jesc "$version")" "${ms:-null}"
  done <<EOF
$ROWS
EOF
  printf '],"machine":['
  first=1
  while IFS='|' read -r kind name state req detail reason version ms; do
    [ -n "$kind" ] || continue
    [ "$kind" = machine ] || continue
    [ "$first" = 1 ] || printf ','
    first=0
    printf '{"name":"%s","state":"%s","detail":"%s","reason":"%s"}' "$name" "$state" "$(jesc "$detail")" "$(jesc "$reason")"
  done <<EOF
$ROWS
EOF
  printf ']}\n'
}

# ---- Start, stop, restart

tail_log() { # name: the last few lines, with credentials masked and lines that may hold secrets left out
  local f="$LOG_DIR/$1.log" lines
  if [ ! -f "$f" ]; then say "      (no log yet at $(short "$f"))"; return 0; fi
  lines="$(tail -n 40 "$f" 2>/dev/null | sed -E 's#://[^/@ ]*@#://***@#g' | grep -viE 'password|passwd|secret|token|api[_-]?key|authorization|bearer' | tail -n 5 | cut -c1-200 || true)"
  if [ -z "$lines" ]; then say "      (no readable lines in $(short "$f"))"; return 0; fi
  printf '%s\n' "$lines" | sed 's/^/      | /'
}

report_failure() { # name, reason
  say "  $1: FAILED. $2"
  say "    Last log lines ($(short "$LOG_DIR/$1.log")):"
  tail_log "$1"
  say "    Next: fix the cause shown above, then run: make server-restart SERVICE=$1"
}

wait_healthy() { # name. Returns 0 when the probe is fine, 1 with the reason when it is not
  local n="$1" label start now runs0 reason=""
  label="$(label_of "$n")"; start="$(date +%s)"
  job_info "$label"; runs0="$J_RUNS"
  while :; do
    evaluate "$n"
    if [ "$R_STATE" = ok ]; then
      say "  $n: healthy after $(( $(date +%s) - start )) s${R_VERSION:+, version $R_VERSION}"
      return 0
    fi
    job_info "$label"
    if [ $((J_RUNS - runs0)) -ge 2 ]; then
      reason="it keeps exiting. launchd started it again $((J_RUNS - runs0)) times, and each run ended (last exit ${J_EXIT:-unknown})"; break
    fi
    now="$(date +%s)"
    if [ $((now - start)) -ge "$START_TIMEOUT" ]; then reason="it did not become healthy within $START_TIMEOUT s: ${R_REASON:-no answer}"; break; fi
    sleep 1
  done
  report_failure "$n" "$reason"
  return 1
}

check_start_ready() { # before start or restart: the session, the settings, and Postgres
  gui_ready || die 2 "This user has no login session on this Mac, so launchd cannot be reached from here. Log in at the Mac, or use a session on it, then run this again."
  [ -f "$ENV_FILE" ] || die 2 "There is no .env file, and the services need the settings in it. See docs/OPERATIONS-GUIDE.md, then run this again."
  if ! pg_ready; then
    die 2 "Postgres is not answering on 127.0.0.1:$PG_PORT. Nothing was started. Bookhound does not start Postgres, because other projects share it. Start it yourself with: brew services start postgresql@17 . Then run make server-start again."
  fi
  PG_UP=1
}

# Starts one service and its dependencies, or does nothing when it is healthy already.
start_one() {
  local n="$1" label plist d
  label="$(label_of "$n")"; plist="$(plist_of "$n")"
  for d in $(deps_of "$n"); do start_one "$d" || return $?; done
  if [ ! -f "$plist" ]; then
    if required_of "$n"; then say "  $n: not installed. Run make server once on this Mac, then try again"; return 2; fi
    say "  $n: not installed (optional), skipped"; return 0
  fi
  evaluate "$n"
  if [ "$R_STATE" = ok ]; then say "  $n: already running and healthy${R_VERSION:+, version $R_VERSION}"; return 0; fi
  launchctl enable "$DOMAIN/$label" >/dev/null 2>&1 || true
  job_info "$label"
  if [ "$J_LOADED" = 1 ]; then
    if [ -z "$J_PID" ]; then launchctl kickstart "$DOMAIN/$label" >/dev/null 2>&1 || true; say "  $n: started again"; fi
  else
    # A worker has no port. Its heartbeat can be fresh for two minutes after a stop, and a second worker is harmless
    # because the queue claims each document once, so only a port that another program holds stops a start.
    if [ "$R_PROBE_OK" != 0 ] && [ -n "$(port_of "$n")" ]; then
      say "  $n: not started. $R_REASON"
      return 2
    fi
    if ! load_job "$plist" "$label"; then
      say "  $n: launchd would not start it: ${LAST_ERR:-unknown error}"
      say "    Next: make server-status, then try again. The plist is $(short "$plist")"
      return 1
    fi
    say "  $n: started, waiting for it to answer"
  fi
  wait_healthy "$n"
}

not_started_note() { say "Stopped at $1, and the services after it were not started again. Fix $1, then run the same command again. Repeating it is safe."; }

cmd_start() { # [service]
  local list="${1:-}" n rc=0 failed=""
  check_start_ready
  [ -z "$list" ] || [ -f "$(plist_of "$list")" ] || die 2 "$list is not installed on this Mac. Run make server once here. For stream, set NATS_URL in .env first. For mcp, see docs/MCP-GUIDE.md."
  lock_acquire "start ${list:-all}"
  say "Starting Bookhound services in order, each one checked before the next."
  for n in ${list:-$START_ORDER}; do
    start_one "$n" || { rc=$?; failed="$n"; break; }
  done
  if [ -n "$failed" ]; then not_started_note "$failed"; exit "$rc"; fi
  say ""
  say "Done. Check with make server-status."
}

cmd_restart() { # [service]
  local list="${1:-}" n failed="" rc=0
  check_start_ready
  [ -z "$list" ] || [ -f "$(plist_of "$list")" ] || die 2 "$list is not installed on this Mac. Run make server once here. For stream, set NATS_URL in .env first. For mcp, see docs/MCP-GUIDE.md."
  lock_acquire "restart ${list:-all}"
  say "Restarting Bookhound services, one at a time, each checked before the next."
  for n in ${list:-$START_ORDER}; do
    restart_one "$n" || { rc=$?; failed="$n"; break; }
  done
  if [ -n "$failed" ]; then not_started_note "$failed"; exit "$rc"; fi
  say ""
  say "Done. Check with make server-status."
}

restart_one() {
  local n="$1" label plist
  label="$(label_of "$n")"; plist="$(plist_of "$n")"
  if [ ! -f "$plist" ]; then
    if required_of "$n"; then say "  $n: not installed. Run make server once on this Mac, then try again"; return 2; fi
    say "  $n: not installed (optional), skipped"; return 0
  fi
  launchctl enable "$DOMAIN/$label" >/dev/null 2>&1 || true
  job_info "$label"
  if [ "$J_LOADED" = 1 ]; then
    if ! unload_wait "$label"; then say "  $n: launchd is still stopping it after 30 s. Check with make server-status, then try again"; return 1; fi
  fi
  if ! load_job "$plist" "$label"; then say "  $n: launchd would not start it: ${LAST_ERR:-unknown error}"; return 1; fi
  say "  $n: started again, waiting for it to answer"
  wait_healthy "$n"
}

stop_one() {
  local n="$1" label plist
  label="$(label_of "$n")"; plist="$(plist_of "$n")"
  if [ ! -f "$plist" ]; then say "  $n: not installed, nothing to stop"; return 0; fi
  # Disabled first, so that launchd does not start it again at the next login.
  launchctl disable "$DOMAIN/$label" >/dev/null 2>&1 || true
  job_info "$label"
  if [ "$J_LOADED" = 0 ]; then say "  $n: already stopped"; return 0; fi
  if unload_wait "$label"; then
    say "  $n: stopped. It stays stopped after a restart of the Mac until make server-start"
    return 0
  fi
  say "  $n: launchd is still stopping it after 30 s. Check with make server-status"
  return 1
}

cmd_stop() { # [service]
  local list="${1:-}" n rc=0 dep
  gui_ready || die 2 "This user has no login session on this Mac, so launchd cannot be reached from here. Log in at the Mac, then run this again."
  lock_acquire "stop ${list:-all}"
  say "Stopping Bookhound services. Postgres is left running: other projects use it."
  for n in ${list:-$STOP_ORDER}; do
    stop_one "$n" || rc=1
    for dep in $(dependents_of "$n"); do say "  note: $dep needs $n, so it will show as down until $n starts again"; done
  done
  say ""
  say "Done. Check with make server-status."
  exit "$rc"
}

# ---- Locking. One Bookhound command at a time. A lock whose owner has gone is removed.

is_our_process() { # pid: running, and a ctl.sh command
  [ -n "$1" ] && kill -0 "$1" 2>/dev/null || return 1
  local cmd
  cmd="$(ps -o command= -p "$1" 2>/dev/null || true)"
  case "$cmd" in *ctl.sh*) return 0 ;; *) return 1 ;; esac
}

lock_release() {
  if [ -n "$LOCK_DIR" ]; then rm -f "$LOCK_DIR/pid" "$LOCK_DIR/cmd"; rmdir "$LOCK_DIR" 2>/dev/null || true; LOCK_DIR=""; fi
}

lock_acquire() { # what
  mkdir -p "$STATE_DIR"
  local dir="$STATE_DIR/lock" waited=0 owner busy
  while ! mkdir "$dir" 2>/dev/null; do
    owner="$(cat "$dir/pid" 2>/dev/null || true)"
    busy=1
    if [ -z "$owner" ]; then
      # Written a moment after mkdir by another command: only a lock older than a minute is stale.
      [ -n "$(find "$dir" -maxdepth 0 -mmin +1 2>/dev/null || true)" ] && busy=0
    elif ! is_our_process "$owner"; then busy=0; fi
    if [ "$busy" = 0 ]; then
      say "Removing a stale lock. Its owner (${owner:-unknown}) is not running a Bookhound command."
      rm -f "$dir/pid" "$dir/cmd"; rmdir "$dir" 2>/dev/null || true
      continue
    fi
    if [ "$waited" -ge "$LOCK_WAIT" ]; then
      die 2 "Another Bookhound command is running (process ${owner:-unknown}: $(cat "$dir/cmd" 2>/dev/null || echo unknown)). Wait for it, then run this again. Check with ps -p ${owner:-unknown}."
    fi
    [ "$waited" -gt 0 ] || say "Waiting for another Bookhound command to finish..."
    sleep 1; waited=$((waited + 1))
  done
  printf '%s\n' "$$" > "$dir/pid"; printf '%s\n' "$1" > "$dir/cmd"
  LOCK_DIR="$dir"
}

# ---- Commands

cmd_status() { # [service] [--json]
  local only="${1:-}" json="$2"
  if ! gui_ready; then
    ROWS=""
    add_row machine launchd down 1 "no login session" "launchd cannot be reached from here. Log in at the Mac, then run this again" "" ""
    summarise
    if [ "$json" = 1 ]; then render_json; else render; fi
    exit "$OVERALL_EXIT"
  fi
  collect_rows "$only"
  summarise
  if [ "$json" = 1 ]; then render_json; else render; fi
  exit "$OVERALL_EXIT"
}

main() {
  local cmd="${1:-help}" json=0 svc="" arg
  [ $# -eq 0 ] || shift
  case "$cmd" in
    wait-exec) wait_exec "$@" ;;
    help|-h|--help) usage ;;
    start|stop|restart|status|health) ;;
    *) usage >&2; die 64 "Unknown command: $cmd. Use start, stop, restart or status." ;;
  esac
  for arg in "$@"; do
    case "$arg" in
      --json) json=1 ;;
      -*) die 64 "Unknown option: $arg" ;;
      *) [ -z "$svc" ] || die 64 "Give one service name at most."; svc="$arg" ;;
    esac
  done
  [ "$json" = 0 ] || [ "$cmd" = status ] || [ "$cmd" = health ] || die 64 "--json works with status only."
  if [ -n "$svc" ] && [ "$svc" != postgres ] && ! valid_service "$svc"; then
    die 64 "Unknown service: $svc. Use one of: ollama ai api web worker stream mcp (status also accepts postgres)."
  fi
  if [ "$svc" = postgres ] && [ "$cmd" != status ] && [ "$cmd" != health ]; then
    die 2 "Bookhound never starts, stops or restarts Postgres, because other projects share it. Use make server-status to see it."
  fi
  trap 'exit 130' INT TERM
  trap lock_release EXIT
  case "$cmd" in
    start) cmd_start "$svc" ;;
    stop) cmd_stop "$svc" ;;
    restart) cmd_restart "$svc" ;;
    status|health) cmd_status "$svc" "$json" ;;
  esac
}

# Used by the launchd agents of ai and worker: wait for Postgres, then become the service.
# Without this the service would crash at each start until the database answers.
wait_exec() { # name, command...
  local name="$1" last=0 now
  shift
  # Without the tool that checks Postgres there is nothing to wait for, so the service starts and reports for itself.
  while [ -n "$PG_PROBE" ] || find_tool pg_isready >/dev/null; do
    if pg_ready; then break; fi
    now="$(date +%s)"
    if [ $((now - last)) -ge 60 ]; then
      say "$(date '+%Y-%m-%d %H:%M:%S') $name is waiting for Postgres on 127.0.0.1:$PG_PORT before it starts"
      last="$now"
    fi
    sleep 5
  done
  exec "$@"
}

if [ "${BOOKHOUND_CTL_SOURCE:-0}" != 1 ]; then main "$@"; fi
