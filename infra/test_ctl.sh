#!/usr/bin/env bash
# Tests for infra/ctl.sh.
#   quick  parses, exit codes, the lock and the output shape. No launchd, so it runs anywhere (make check).
#   full   starts real throwaway launch agents on a Mac, with their own label prefix and ports, and removes
#          them afterwards. It never touches the Bookhound services or Postgres (make server-test).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
CTL="$HERE/ctl.sh"
MODE="${1:-quick}"
PASS=0; FAIL=0
ok() { PASS=$((PASS + 1)); printf '  ok    %s\n' "$1"; }
bad() { FAIL=$((FAIL + 1)); printf '  FAIL  %s\n' "$1"; }
expect() { # on a failure, the last output of the controller is shown, so the cause is visible
  if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (expected $2, got $3)"; printf '%s
' "$OUT" | sed 's/^/        | /' | tail -n 25; fi
}
contains() { case "$3" in *"$2"*) ok "$1" ;; *) bad "$1 (no '$2' in the output)" ;; esac; }

WORK="$(mktemp -d "${TMPDIR:-/tmp}/bookhound-ctl-test.XXXXXX")"
trap 'cleanup' EXIT
RC=0; OUT=""
ctl() { # runs the controller with the test settings, keeps its exit code in RC and its output in OUT
  RC=0; OUT="$(bash "$CTL" "$@" 2>&1)" || RC=$?
}

# ---- quick: no launchd

quick_tests() {
  echo "Quick tests (no launchd)"
  # Nothing of this machine is used: no settings file, no agents, no state.
  export BOOKHOUND_ENV_FILE="$WORK/none.env" BOOKHOUND_AGENTS_DIR="$WORK/no-agents" BOOKHOUND_STATE_DIR="$WORK/state" \
    BOOKHOUND_MACHINE_CHECKS=0 BOOKHOUND_TAILSCALE=none
  bash -n "$CTL" "$HERE/test_ctl.sh" && ok "scripts parse with bash -n"
  # Functions from the controller, without running its main part.
  export BOOKHOUND_CTL_SOURCE=1
  # shellcheck source=/dev/null
  . "$CTL"
  unset BOOKHOUND_CTL_SOURCE
  STATE_DIR="$WORK/state"; LOG_DIR="$WORK/logs"; ENV_FILE="$WORK/none.env"
  expect "json escapes quotes and backslashes" 'a\"b\\c' "$(jesc 'a"b\c')"
  expect "unknown service names are refused" "" "$(valid_service nope && echo yes || true)"
  expect "api waits for ai" "ai" "$(deps_of api)"
  expect "stream and mcp are the only optional services" "stream mcp" "$(for n in ollama ai api web worker stream mcp; do required_of "$n" || echo "$n"; done | xargs)"

  printf 'MCP_PORT=8655\n' > "$WORK/mcp.env"
  expect "the connector's port has a default" "8600" "$(port_of mcp)"
  expect "the connector's port comes from the settings" "8655" "$(ENV_FILE="$WORK/mcp.env"; port_of mcp)"
  bash -n "$HERE/services.sh" && ok "services.sh parses with bash -n"
  bash "$HERE/services.sh" nope >/dev/null 2>&1 && src=0 || src=$?
  expect "services.sh refuses an unknown name before it does anything" "64" "$src"

  # Tailscale Serve output: the port of each entry, from a fake CLI. Nothing from it is printed.
  cat > "$WORK/fake-tailscale" <<'SERVE'
#!/bin/sh
cat <<'OUT'
https://example-node.tailnet.ts.net (tailnet only)
|-- / proxy http://127.0.0.1:3000

https://example-node.tailnet.ts.net:8444 (tailnet only)
|-- / proxy http://127.0.0.1:3100

tcp://example-node.tailnet.ts.net:8529 (tailnet only)
|--> tcp://127.0.0.1:8529
OUT
SERVE
  chmod +x "$WORK/fake-tailscale"
  TAILSCALE="$WORK/fake-tailscale"
  got="$(serve_entries | tr '\n' ' ')"
  expect "serve entries are read by port" "443->3000 8444->3100 8529->tcp " "$got"
  TAILSCALE=none

  # Lock: a dead owner is stale, a live Bookhound command is not.
  mkdir -p "$STATE_DIR/lock"; printf '999999\n' > "$STATE_DIR/lock/pid"
  lock_acquire test > "$WORK/lock.out" 2>&1; contains "a lock with a dead owner is removed" "stale lock" "$(cat "$WORK/lock.out")"
  lock_release
  mkdir -p "$STATE_DIR/lock"; bash -c 'sleep 30; :' ctl.sh & live=$!
  printf '%s\n' "$live" > "$STATE_DIR/lock/pid"
  BOOKHOUND_CTL_SOURCE=1 bash -c ". '$CTL'; STATE_DIR='$STATE_DIR'; LOCK_WAIT=1; lock_acquire test" >/dev/null 2>&1 && lrc=0 || lrc=$?
  expect "a live command holds the lock" "2" "$lrc"
  kill "$live" 2>/dev/null || true; wait "$live" 2>/dev/null || true
  rm -f "$STATE_DIR/lock/pid"; rmdir "$STATE_DIR/lock"

  # Usage and refusals, before anything reaches launchd.
  ctl bogus; expect "unknown command exits 64" "64" "$RC"
  ctl start nope; expect "unknown service exits 64" "64" "$RC"
  contains "unknown service lists the names" "ollama ai api web worker stream mcp" "$OUT"
  ctl restart postgres; expect "postgres is never restarted" "2" "$RC"
  contains "the refusal says why" "other projects share it" "$OUT"
  ctl start --json; expect "json is for status only" "64" "$RC"

  # The wrapper used by ai and worker: runs the command once the probe answers.
  printf '#!/bin/sh\nexit 0\n' > "$WORK/pg-up"; chmod +x "$WORK/pg-up"
  got="$(BOOKHOUND_PG_PROBE="$WORK/pg-up" bash "$CTL" wait-exec ai echo through)"
  expect "wait-exec runs the command after Postgres answers" "through" "$got"

  # Output shape, with no launchd here: status must still be valid JSON and must exit 2.
  ctl status --json; expect "status exits 2 with no login session" "2" "$RC"
  printf '%s' "$OUT" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["overall"] and d["components"]' \
    && ok "status --json is valid JSON" || bad "status --json is valid JSON"
  case "$OUT" in *Overall*) bad "json output has no human summary" ;; *) ok "json output has no human summary" ;; esac
}

# ---- full: real launch agents

FULL_PREFIX="com.bookhound-test.$$"
AGENTS="$WORK/agents"; LOGS="$WORK/logs"; STATE="$WORK/state"
P_OLLAMA=47611; P_AI=47612; P_API=47613; P_WEB=47614; P_WORKER=47615
DOMAIN="gui/$(id -u)"

cleanup() {
  if [ -n "${FULL_STARTED:-}" ]; then
    local n i
    for n in web api worker ai ollama; do
      launchctl enable "$DOMAIN/$FULL_PREFIX.$n" >/dev/null 2>&1 || true
      launchctl bootout "$DOMAIN/$FULL_PREFIX.$n" >/dev/null 2>&1 || true
      for i in $(seq 1 30); do loaded "$n" || break; sleep 0.5; done
    done
    if [ -n "$(launchctl print-disabled "$DOMAIN" 2>/dev/null | grep "$FULL_PREFIX" | grep disabled || true)" ]; then
      echo "  note  launchd still lists a $FULL_PREFIX label as disabled. Check with launchctl print-disabled"
    fi
  fi
  [ -z "${SLEEPER:-}" ] || kill "$SLEEPER" 2>/dev/null || true
  if [ "${KEEP_WORK:-0}" = 1 ]; then echo "  kept $WORK for inspection"; else rm -rf "$WORK"; fi
}

is_disabled() { # label name: launchd's disabled list, read into a variable first
  local list
  list="$(launchctl print-disabled "$DOMAIN" 2>/dev/null || true)"
  case "$list" in *"\"$FULL_PREFIX.$1\" => disabled"*) return 0 ;; *) return 1 ;; esac
}

pid_of() { launchctl print "$DOMAIN/$FULL_PREFIX.$1" 2>/dev/null | awk -F' = ' '$1 ~ /^[[:space:]]*pid$/ {print $2; exit}' || true; }
loaded() { launchctl print "$DOMAIN/$FULL_PREFIX.$1" >/dev/null 2>&1; }

write_plist() { # name, port, extra arguments before the fake service, optional wrapper
  local name="$1" port="$2" wrap="${3:-}" args
  local ctl_args="" worker_arg=""
  if [ "$name" = worker ]; then worker_arg="<string>$WORK/worker-up</string>"; fi
  if [ -n "$wrap" ]; then ctl_args="<string>/bin/bash</string><string>$CTL</string><string>wait-exec</string><string>$name</string>"; fi
  cat > "$AGENTS/$FULL_PREFIX.$name.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$FULL_PREFIX.$name</string>
  <key>ProgramArguments</key><array>$ctl_args<string>python3</string><string>$WORK/fake.py</string><string>$port</string><string>$WORK/mode-$name</string>$worker_arg</array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>/usr/bin:/bin:/usr/sbin:/sbin</string>
    <key>BOOKHOUND_PG_PROBE</key><string>$WORK/pg-probe</string></dict>
  <key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>ThrottleInterval</key><integer>2</integer>
  <key>StandardOutPath</key><string>$LOGS/$name.log</string>
  <key>StandardErrorPath</key><string>$LOGS/$name.log</string>
</dict></plist>
PLIST
}

full_tests() {
  echo "Full tests (throwaway launch agents, prefix $FULL_PREFIX)"
  mkdir -p "$AGENTS" "$LOGS" "$STATE"
  FULL_STARTED=1
  printf 'DATABASE_URL=postgresql://nobody:none@127.0.0.1:1/none\n' > "$WORK/env"
  cat > "$WORK/fake.py" <<'FAKE'
import http.server, json, os, sys, time
port, mode_file = int(sys.argv[1]), sys.argv[2]
mode = open(mode_file).read().strip() if os.path.exists(mode_file) else "ok"
print("fake service starts, mode " + mode, flush=True)
if mode == "crash":
    sys.exit(1)
# The worker has no port. It reports by a file, as the real one reports by a heartbeat, and removes it when stopped.
if len(sys.argv) > 3:
    import signal
    open(sys.argv[3], "w").close()
    def leave(*args):
        os.remove(sys.argv[3])
        sys.exit(0)
    signal.signal(signal.SIGTERM, leave)
if mode == "silent":
    while True:
        time.sleep(3600)
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"ok": True, "version": "0.0.test"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass
http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
FAKE
  printf '#!/bin/sh\n[ -f "%s/pg-up" ]\n' "$WORK" > "$WORK/pg-probe"
  printf '#!/bin/sh\n[ -f "%s/worker-up" ]\n' "$WORK" > "$WORK/worker-probe"
  chmod +x "$WORK/pg-probe" "$WORK/worker-probe"
  for m in ollama ai api web worker; do printf 'ok\n' > "$WORK/mode-$m"; done
  write_plist ollama "$P_OLLAMA"
  write_plist ai "$P_AI" wrap
  write_plist api "$P_API"
  write_plist web "$P_WEB"
  write_plist worker "$P_WORKER" wrap

  export BOOKHOUND_LABEL_PREFIX="$FULL_PREFIX" BOOKHOUND_AGENTS_DIR="$AGENTS" BOOKHOUND_LOG_DIR="$LOGS" \
    BOOKHOUND_STATE_DIR="$STATE" BOOKHOUND_ENV_FILE="$WORK/env" BOOKHOUND_OLLAMA_PORT="$P_OLLAMA" \
    BOOKHOUND_AI_PORT="$P_AI" BOOKHOUND_API_PORT="$P_API" BOOKHOUND_WEB_PORT="$P_WEB" \
    BOOKHOUND_PG_PROBE="$WORK/pg-probe" BOOKHOUND_WORKER_PROBE="$WORK/worker-probe" \
    BOOKHOUND_START_TIMEOUT=25 BOOKHOUND_LOCK_WAIT=5 BOOKHOUND_TAILSCALE=none BOOKHOUND_MACHINE_CHECKS=0 \
    BOOKHOUND_LANGFUSE_PORT=47699

  # Postgres missing: nothing starts, and the message gives the command to run.
  ctl start; expect "start refuses while Postgres is down" "2" "$RC"
  contains "the refusal names the command" "brew services start postgresql@17" "$OUT"
  loaded api && bad "nothing was loaded while Postgres was down" || ok "nothing was loaded while Postgres was down"

  touch "$WORK/pg-up"
  ctl start; expect "start brings everything up" "0" "$RC"
  printf '%s
' "$OUT" | sed 's/^/        first start | /'
  for n in ollama ai api web worker; do loaded "$n" || echo "        after start, $n is not loaded"; done
  contains "start reports the health of each" "healthy after" "$OUT"
  ctl status --json; expect "status is fine after start" "0" "$RC"
  printf '%s' "$OUT" | python3 -c 'import json,sys; d=json.load(sys.stdin); bad=[c["name"] for c in d["components"] if c["required"] and c["state"]!="ok"]; assert not bad, bad' \
    && ok "every required service is ok in the json" || bad "every required service is ok in the json"

  p_ai="$(pid_of ai)"; p_api="$(pid_of api)"
  ctl start; expect "start twice is harmless" "0" "$RC"
  expect "start twice does not restart anything" "$p_ai $p_api" "$(pid_of ai) $(pid_of api)"
  contains "start twice says so" "already running and healthy" "$OUT"

  for i in 1 2 3; do ctl restart ai; expect "restart ai, round $i" "0" "$RC"; done
  [ "$(pid_of ai)" != "$p_ai" ] && ok "restart gives ai a new process" || bad "restart gives ai a new process"
  ctl restart api; expect "restart one service" "0" "$RC"

  ctl stop; expect "stop exits 0" "0" "$RC"
  stuck=""; for n in ollama ai api web worker; do loaded "$n" && stuck="$stuck $n" || true; done
  expect "stop unloads every service" "" "$stuck"
  is_disabled api && ok "stop disables the label, so a login does not start it" || bad "stop disables the label"
  ctl status; expect "status after stop exits 3 (stopped on purpose)" "3" "$RC"
  ctl stop; expect "stop twice is harmless" "0" "$RC"
  contains "stop twice says already stopped" "already stopped" "$OUT"

  # Loading a disabled agent by hand, as a login would, must not start it.
  launchctl bootstrap "$DOMAIN" "$AGENTS/$FULL_PREFIX.api.plist" >/dev/null 2>&1 || true
  sleep 3
  expect "a disabled agent stays down when it is loaded" "" "$(pid_of api)"
  launchctl bootout "$DOMAIN/$FULL_PREFIX.api" >/dev/null 2>&1 || true

  ctl start api; expect "start one service brings its dependency first" "0" "$RC"
  contains "the dependency is started first" "ai: " "$OUT"
  ctl stop; ctl start; expect "start again after stop" "0" "$RC"

  # A service that crashes at start is reported, not retried forever.
  printf 'crash\n' > "$WORK/mode-ollama"
  ctl restart ollama; expect "a crashing service fails the restart" "1" "$RC"
  contains "the failure says it keeps exiting" "keeps exiting" "$OUT"
  contains "the failure gives the next step" "make server-restart SERVICE=ollama" "$OUT"
  printf 'ok\n' > "$WORK/mode-ollama"
  ctl restart ollama; expect "the same command works once the cause is gone" "0" "$RC"

  # A service that starts but never answers times out with its reason.
  printf 'silent\n' > "$WORK/mode-web"
  ctl restart web; expect "a silent service fails the restart" "1" "$RC"
  contains "the timeout names the port" "nothing is listening on 127.0.0.1:$P_WEB" "$OUT"
  printf 'ok\n' > "$WORK/mode-web"
  ctl restart web; expect "restart after the fix" "0" "$RC"

  # The dependency comes late: the wrapper waits, and the service starts without a restart.
  ctl stop
  rm -f "$WORK/pg-up"
  launchctl enable "$DOMAIN/$FULL_PREFIX.ai" >/dev/null 2>&1 || true
  launchctl bootstrap "$DOMAIN" "$AGENTS/$FULL_PREFIX.ai.plist" >/dev/null 2>&1 || true
  sleep 6
  p_wait="$(pid_of ai)"
  if [ -n "$p_wait" ] && ! curl -s -m 2 "http://127.0.0.1:$P_AI/health" >/dev/null 2>&1; then ok "ai waits while Postgres is missing"
  else bad "ai waits while Postgres is missing"; fi
  touch "$WORK/pg-up"
  for i in $(seq 1 30); do curl -sf -m 2 "http://127.0.0.1:$P_AI/health" >/dev/null 2>&1 && break; sleep 1; done
  if curl -sf -m 2 "http://127.0.0.1:$P_AI/health" >/dev/null 2>&1; then ok "ai starts by itself when Postgres comes"; else bad "ai starts by itself when Postgres comes"; fi
  expect "that needed no restart" "$p_wait" "$(pid_of ai)"
  launchctl bootout "$DOMAIN/$FULL_PREFIX.ai" >/dev/null 2>&1 || true

  # Two commands at once: one waits for the other, and both end well.
  ctl stop
  export BOOKHOUND_LOCK_WAIT=60
  (bash "$CTL" start > "$WORK/first.out" 2>&1 && echo 0 > "$WORK/first.rc" || echo $? > "$WORK/first.rc") &
  (bash "$CTL" start > "$WORK/second.out" 2>&1 && echo 0 > "$WORK/second.rc" || echo $? > "$WORK/second.rc") &
  wait
  expect "first of two starts exits 0" "0" "$(cat "$WORK/first.rc")"
  expect "second of two starts exits 0" "0" "$(cat "$WORK/second.rc")"
  case "$(cat "$WORK/second.out")" in *"Waiting for another"*|*"already running"*) ok "the second start waits or finds all running" ;; *) bad "the second start waits or finds all running" ;; esac
  export BOOKHOUND_LOCK_WAIT=5

  # A lock left by a process that has gone is removed. A lock held by a live command is not.
  mkdir -p "$STATE/lock"; printf '999999\n' > "$STATE/lock/pid"
  ctl restart web; expect "a stale lock does not block a restart" "0" "$RC"
  contains "a stale lock is named" "Removing a stale lock" "$OUT"
  mkdir -p "$STATE/lock"; bash -c 'sleep 120; :' ctl.sh & SLEEPER=$!
  printf '%s\n' "$SLEEPER" > "$STATE/lock/pid"
  export BOOKHOUND_LOCK_WAIT=2
  ctl restart web; expect "a live lock makes the second command stop" "2" "$RC"
  contains "the busy message names the owner" "Another Bookhound command is running" "$OUT"
  kill "$SLEEPER" 2>/dev/null || true; wait "$SLEEPER" 2>/dev/null || true; SLEEPER=""
  rm -f "$STATE/lock/pid"; rmdir "$STATE/lock" 2>/dev/null || true
  export BOOKHOUND_LOCK_WAIT=5

  # Settings missing, unknown names, and a service that is not installed.
  export BOOKHOUND_ENV_FILE="$WORK/none.env"; ctl start; expect "a missing .env stops start" "2" "$RC"
  export BOOKHOUND_ENV_FILE="$WORK/env"
  contains "the message names .env" ".env" "$OUT"
  ctl start stream; expect "an optional service that is not installed says so" "2" "$RC"
  contains "stream says it is not installed" "not installed" "$OUT"
  ctl status stream; expect "status shows an optional service that is not installed" "0" "$RC"
  ctl status ai; expect "status for one service" "0" "$RC"

  # The whole cycle, then the stop that leaves it down.
  ctl start; expect "start all again" "0" "$RC"
  ctl restart; expect "restart all, in order" "0" "$RC"
  contains "restart all checks each one" "healthy after" "$OUT"
  ctl stop api; expect "stop one service" "0" "$RC"
  contains "stopping api says what needs it" "note: web needs api" "$OUT"
  ctl start web; expect "start one service brings its chain up" "0" "$RC"
  ctl stop; expect "stop all" "0" "$RC"
  ctl status; expect "all stopped on purpose" "3" "$RC"
}

case "$MODE" in
  quick) quick_tests ;;
  full) full_tests ;;
  *) echo "Use: test_ctl.sh quick|full" >&2; exit 64 ;;
esac

echo ""
echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
