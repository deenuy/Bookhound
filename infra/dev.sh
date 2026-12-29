#!/usr/bin/env bash
# The longer steps of the Makefile. Written for the bash 3.2 that comes with macOS.
# Postgres is the server that is already on this computer, shared with other projects. This script never starts, stops or configures it,
# and only touches databases whose name starts with bookhound.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"; cd "$ROOT"
STATE="$ROOT/.dev"; LOGS="$STATE/logs"
PATH="$PATH:$HOME/.local/bin:/Applications/Ollama.app/Contents/Resources" # uv installs itself in .local/bin
NAMES=(); PIDS=()

die() { echo "$*" >&2; exit 1; }
has() { command -v "$1" >/dev/null 2>&1; }

setting() { # name, default. The environment wins, then .env, as in the services themselves
  local v
  if [ -n "${!1+set}" ]; then v="${!1}"
  else v="$(sed -n "s/^$1=//p" .env 2>/dev/null | tail -1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'\$/\1/")"; fi
  printf '%s' "${v:-${2:-}}"
}

WEB_PORT="$(setting WEB_PORT 3000)"; API_PORT="$(setting API_PORT 4000)"; AI_PORT="$(setting AI_PORT 8000)"

# ---- Tools and .env

find_psql() {
  local d
  for d in "${PG_BIN:-}" "$(dirname "$(command -v psql || echo /none/psql)")" /opt/homebrew/opt/postgresql@17/bin /opt/homebrew/opt/postgresql@18/bin /opt/homebrew/opt/postgresql@16/bin \
    /usr/local/opt/postgresql@17/bin /Applications/Postgres.app/Contents/Versions/latest/bin; do
    [ -n "$d" ] && [ -x "$d/psql" ] && { echo "$d/psql"; return; }
  done
  return 1
}
node_ok() { node -e 'const [a,b]=process.versions.node.split(".").map(Number);process.exit(a>22||(a===22&&b>=18)?0:1)' 2>/dev/null; }

doctor() {
  local bad=""
  has uv || bad="$bad\n  uv"
  { has npm && node_ok; } || bad="$bad\n  Node 22.18 or later"
  find_psql >/dev/null || bad="$bad\n  Postgres (or set PG_BIN to its bin folder)"
  [ -z "$bad" ] || die "$(printf "Missing:$bad\nRun: make tools")"
}

agree() { # what is about to happen. YES=1 answers for scripts
  printf '%s\n' "$*"
  [ "${YES:-}" != 1 ] || return 0
  [ -t 0 ] || die "Nothing was installed. Run it in a terminal, or with YES=1 to agree beforehand."
  local answer; read -r -p "Go on? [y/N] " answer
  case "$answer" in y|Y|yes) ;; *) die "Nothing was installed." ;; esac
}

server_answers() { (exec 3<>"/dev/tcp/127.0.0.1/${1:-5432}") 2>/dev/null; }

missing() { # what tools would install, one name on each line. What is there already is used as it is
  local c found=""
  if [ "$(uname -s)" = Linux ]; then
    has apt-get || die "Only Debian and Ubuntu are set up automatically. On this system, install what README.md lists under Prerequisites, then run make db install."
    for c in curl git make lsof ps tesseract zstd; do has "$c" || { found=1; break; }; done
    find_psql >/dev/null || echo postgres
  else
    has brew || die "Install Homebrew first: https://brew.sh"
    # A Postgres from Homebrew without pgvector gets it. Any other one is for its owner to complete, and make db says how.
    if ! find_psql >/dev/null; then echo postgres
    elif case "$(find_psql)" in /opt/homebrew/*|/usr/local/*) true ;; *) false ;; esac && ! brew list pgvector >/dev/null 2>&1; then echo pgvector; fi
  fi
  node_ok || echo node
  has uv || echo uv
  [ "${OLLAMA:-1}" = 0 ] || has ollama || echo ollama
  [ -z "$found" ] || echo system
}

# The version that a new computer gets. Homebrew makes pgvector for 18 and 19 only, so 17 would have no search by meaning there.
new_postgres() { [ "$(uname -s)" = Darwin ] && echo 18 || echo 17; }

title() { # what a person calls it
  case "$1" in
    system) echo "System tools (curl, git, make, lsof, tesseract, zstd)" ;; postgres) echo "PostgreSQL $(new_postgres) with pgvector" ;; pgvector) echo "pgvector" ;;
    node) echo "Node.js" ;; uv) echo "uv, which brings Python" ;; ollama) echo "Ollama" ;; *) echo "$1" ;;
  esac
}

tool() { # installs one of the names above. Each source is the one its own project names
  if [ "$(uname -s)" = Darwin ]; then
    # Only what is asked for: no upgrade of anything that other projects use
    export HOMEBREW_NO_INSTALL_UPGRADE=1 HOMEBREW_NO_ENV_HINTS=1 HOMEBREW_NO_INSTALL_CLEANUP=1
    case "$1" in postgres) brew install "postgresql@$(new_postgres)" pgvector ;; *) brew install "$1" ;; esac
    return
  fi
  [ "$(id -u)" != 0 ] || die "Run this as your own user. It asks for sudo where that is needed."
  local apt=(sudo DEBIAN_FRONTEND=noninteractive apt-get)
  has curl || { "${apt[@]}" update -q; "${apt[@]}" install -y -q ca-certificates curl; }
  case "$1" in
    system) "${apt[@]}" update -q; "${apt[@]}" install -y -q ca-certificates gnupg curl git make lsof procps tesseract-ocr zstd ;;
    node) curl -fsSL https://deb.nodesource.com/setup_24.x | sudo -E bash -; "${apt[@]}" install -y -q nodejs ;;
    postgres)
      "${apt[@]}" update -q; "${apt[@]}" install -y -q postgresql-common ca-certificates
      sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y
      "${apt[@]}" install -y -q "postgresql-$(new_postgres)" "postgresql-$(new_postgres)-pgvector"
      server_answers || sudo service postgresql start ;; # the one that was installed a moment ago, so nobody else uses it
    uv) curl -LsSf https://astral.sh/uv/install.sh | sh ;;
    ollama) curl -fsSL https://ollama.com/install.sh | sh ;;
    *) die "Unknown tool: $1" ;;
  esac
}

tools() {
  local names name list=""
  names="$(missing)"
  [ -n "$names" ] || { echo "Everything is installed."; return; }
  for name in $names; do list="$list$(printf '\n  %s' "$(title "$name")")"; done
  agree "This installs, with $([ "$(uname -s)" = Darwin ] && echo Homebrew || echo sudo):$list"
  for name in $names; do tool "$name"; done
  hash -r; doctor
}

make_env() {
  [ ! -f .env ] || return 0
  local bytes model=qwen3.5:9b
  bytes="$(sysctl -n hw.memsize 2>/dev/null || awk '/MemTotal/ {printf "%.0f", $2 * 1024}' /proc/meminfo)"
  [ "$bytes" -ge 16106127360 ] || model=qwen3.5:4b # the same rule as the desktop app
  # On this computer there is no Tailscale header, so DEV_USER is the reader. With ALLOWED_USERS empty it is also the owner, who may add folders.
  HOME_DIR="$HOME" MODEL="$model" awk '
    /^DATA_DIR=/ { $0 = "DATA_DIR=" ENVIRON["HOME_DIR"] "/.bookhound" }
    /^(CHAT|VISION)_MODEL=/ { sub(/=.*/, "=" ENVIRON["MODEL"]) }
    /^ALLOWED_USERS=/ { $0 = "ALLOWED_USERS=" }
    /^DEV_USER=/ { $0 = "DEV_USER=local" }
    { print }' .env.example > .env
  echo "Created .env for this computer ($model)."
}

# ---- Database

parse_url() { # postgresql://user:password@host:port/name
  local rest="${DB_URL#*://}"; rest="${rest%%\?*}"
  DB_NAME="${rest##*/}"; rest="${rest%/*}"
  local login="${rest%@*}" place="${rest##*@}"
  DB_USER="${login%%:*}"; DB_PASSWORD="${login#*:}"; DB_HOST="${place%%:*}"; DB_PORT="${place##*:}"
  [ "$DB_PORT" != "$place" ] || DB_PORT=5432
  ADMIN_URL="${DB_URL%%://*}://$rest/postgres"
}

connect() {
  PSQL="$(find_psql)" || die "Postgres is missing. Run: make tools"
  DB_URL="$(setting DATABASE_URL postgresql://bookhound:bookhound@127.0.0.1:5432/bookhound)"; parse_url
  (exec 3<>"/dev/tcp/$DB_HOST/$DB_PORT") 2>/dev/null || die "No Postgres answers at $DB_HOST:$DB_PORT (DATABASE_URL in .env). Start it, then run this again. With Homebrew: brew services start postgresql@18 (brew services list shows the name). On Ubuntu: sudo service postgresql start"
}

db_up() {
  connect
  [ "$("$PSQL" -Xw "$DB_URL" -tAc "SELECT 1 FROM pg_extension WHERE extname = 'vector'" 2>/dev/null)" = 1 ] || die "The database $DB_NAME is not set up on this server yet. Run: make db"
}

db() { # the only step that needs a Postgres superuser. With Homebrew that is your Mac account, on Linux the postgres user, otherwise set PG_ADMIN
  connect
  local admin=("$PSQL" -X -q -v ON_ERROR_STOP=1 -h "$DB_HOST" -p "$DB_PORT" -U "${PG_ADMIN:-$(id -un)}")
  if [ "$(uname -s)" = Linux ] && [ -z "${PG_ADMIN:-}" ]; then
    case "$DB_HOST" in 127.0.0.1|localhost) admin=(sudo --preserve-env=NEW_ROLE,NEW_PASSWORD,PGOPTIONS -u postgres "$PSQL" -X -q -v ON_ERROR_STOP=1 -p "$DB_PORT") ;; esac
  fi
  local name version
  [ "$("${admin[@]}" -d postgres -tAc "SELECT rolsuper FROM pg_roles WHERE rolname = current_user")" = t ] || die "${PG_ADMIN:-$(id -un)} is not a superuser on this server. Name one: make db PG_ADMIN=postgres"
  version="$("${admin[@]}" -d postgres -tAc "SELECT default_version FROM pg_available_extensions WHERE name = 'vector'")"
  case "$version" in "") die "This server does not offer pgvector. With Homebrew: brew install pgvector, which is made for PostgreSQL 18 and 19. For an older server, build pgvector from its source with the pg_config of that server. On Ubuntu: sudo apt install postgresql-17-pgvector, with the version of your server" ;; 0.[0-6]|0.[0-6].*) die "This server offers pgvector $version. Bookhound needs 0.7 or later." ;; esac
  if [ "$("${admin[@]}" -d postgres -tAc "SELECT 1 FROM pg_roles WHERE rolname = '$DB_USER'")" != 1 ]; then
    NEW_ROLE="$DB_USER" NEW_PASSWORD="$DB_PASSWORD" "${admin[@]}" -d postgres <<'SQL'
\set r `printenv NEW_ROLE`
\set p `printenv NEW_PASSWORD`
CREATE ROLE :"r" LOGIN CREATEDB PASSWORD :'p';
SQL
    echo "Created the role $DB_USER."
  fi
  # The role may not create the extension itself, so the demo and the tests copy an empty database that has it.
  # Adding it to template1 would work too, but would change every new database of the other projects.
  for name in "$DB_NAME" bookhound_template; do
    if [ "$("${admin[@]}" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$name'")" != 1 ]; then
      "${admin[@]}" -d postgres -c "CREATE DATABASE \"$name\" OWNER \"$DB_USER\" ENCODING 'UTF8' TEMPLATE template0"
      echo "Created the database $name."
    fi
    PGOPTIONS="-c client_min_messages=warning" "${admin[@]}" -d "$name" -c "CREATE EXTENSION IF NOT EXISTS vector"
  done
  "$PSQL" -Xw "$DB_URL" -tAc "SELECT 'Connected as ' || current_user || ' to ' || current_database() || ', Postgres ' || current_setting('server_version') || ', pgvector ' || extversion || ', test distance ' || ('[1,2,3]'::vector <-> '[1,2,5]'::vector) FROM pg_extension WHERE extname = 'vector'" ||
    die "The database is there, but the login in DATABASE_URL does not work. If the role existed before, put its password in .env."
}

# ---- Services

born() { ps -o lstart= -p "$1" 2>/dev/null | awk '{$1 = $1; print}' || true; } # with the id, this names one process and never a later one

service() { # name, folder, command. Each service gets its own process group, so its children stop with it
  local name="$1" dir="$2" pid; shift 2
  : > "$LOGS/$name.log"
  (cd "$dir" && exec "$@") < /dev/null > >(trap '' INT TERM HUP; while IFS= read -r line; do printf '%-7s| %s\n' "$name" "$line"; printf '%s\n' "$line" >> "$LOGS/$name.log"; done) 2>&1 &
  pid=$!; NAMES+=("$name"); PIDS+=("$pid")
  echo "$pid $(born "$pid")" >> "$STATE/pids"
}

end_groups() { # process group ids
  local p n
  for p in "$@"; do kill -TERM -- "-$p" 2>/dev/null || true; done
  for n in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16; do
    local left=""; for p in "$@"; do ! kill -0 -- "-$p" 2>/dev/null || left=1; done
    [ -n "$left" ] || return 0
    sleep 0.5
  done
  for p in "$@"; do kill -KILL -- "-$p" 2>/dev/null || true; done
}

shut_down() {
  trap '' INT TERM HUP; trap - EXIT
  [ ${#PIDS[@]} -eq 0 ] || { echo "Stopping"; end_groups "${PIDS[@]}"; }
  rm -f "$STATE/pids" "$STATE/main" "$STATE/demo-on"
}

port_free() { # name, port, variable
  local who; who="$(lsof -nP -iTCP:"$2" -sTCP:LISTEN 2>/dev/null | awk 'NR==2 {print $1 " (" $2 ")"}' || true)"
  [ -z "$who" ] || die "Port $2 for the $1 is used by $who. If that is an old Bookhound, run make stop. Otherwise choose another port, for example $3=$(($2 + 100)) in .env"
}

ollama_up() {
  local base; base="$(setting MODEL_BASE_URL http://127.0.0.1:11434/v1)"; base="${base%/}"; base="${base%/v1}"
  case "$base" in http://127.0.0.1:*|http://localhost:*) ;; *) return 0 ;; esac
  if curl -sf -m 3 "$base/api/version" >/dev/null; then echo "Using the Ollama that is already running."
  elif has ollama; then
    # The default context window can be too short for fourteen passages.
    service ollama "$ROOT" env OLLAMA_HOST="${base#http://}" OLLAMA_CONTEXT_LENGTH=16384 OLLAMA_MAX_LOADED_MODELS=3 ollama serve
  else echo "Ollama is not installed, so questions and new documents have to wait. Run make tools, or try make demo."; fi
}

sample() { # the sample library, with a database and a folder of its own, because the app refuses to mix the baseline's vectors with a real model's
  [ "$("$PSQL" -Xw "$DB_URL" -tAc "SELECT 1 FROM pg_database WHERE datname = 'bookhound_demo'")" = 1 ] || "$PSQL" -Xqw "$DB_URL" -c "CREATE DATABASE bookhound_demo TEMPLATE bookhound_template"
  export DATABASE_URL="${ADMIN_URL%/postgres}/bookhound_demo" DATA_DIR="$STATE/demo" LIBRARY_DIR="$ROOT/library-sample" MODEL_PROVIDER=offline MIN_SIMILARITY=0.2 \
    ALLOWED_USERS="" DEV_USER=local DECISION_MODEL="" RERANK_MODEL="" LANGFUSE_PUBLIC_KEY="" LANGFUSE_SECRET_KEY=""
  [ -d library-sample ] || uv run --project ai python ai/evals/make_samples.py library-sample
}

verify() { # reads the sample library in and asks it something. Your own library is not touched
  mkdir -p "$LOGS"; db_up
  (sample; uv run --project ai bookhound check-setup library-sample 2>>"$LOGS/setup.log")
  [ "${MODELS:-}" = 1 ] || return 0
  ollama_now; uv run --project ai bookhound check-models 2>>"$LOGS/setup.log"
}

up() {
  mkdir -p "$LOGS"
  if [ -f "$STATE/main" ]; then
    read -r pid when < "$STATE/main"; [ "$(born "$pid")" != "$when" ] || die "Bookhound is already running. Run make stop first."
  fi
  has lsof && { port_free "web app" "$WEB_PORT" WEB_PORT; port_free API "$API_PORT" API_PORT; port_free "search service" "$AI_PORT" AI_PORT; }
  trap shut_down EXIT; trap 'exit 0' INT TERM HUP
  echo "$$ $(born $$)" > "$STATE/main"; : > "$STATE/pids"
  db_up
  if [ "${1:-}" = demo ]; then
    : > "$STATE/demo-on"
    sample
    uv run --project ai bookhound redraw-covers > /dev/null # an older demo may have covers of an older design
  fi
  export NEXT_TELEMETRY_DISABLED=1 AI_URL="http://127.0.0.1:$AI_PORT" API_URL="http://127.0.0.1:$API_PORT" API_PORT PYTHONUNBUFFERED=1
  export ACCOUNT_NAME="${ACCOUNT_NAME:-$(id -F 2>/dev/null || id -un)}"
  [ -n "$(setting ALLOWED_USERS)$(setting DEV_USER)" ] || die "Set DEV_USER=local in .env, so that the app knows who you are on this computer."
  set -m
  [ "$(setting MODEL_PROVIDER openai_compatible)" = offline ] || ollama_up
  service search "$ROOT/ai" uv run uvicorn bookhound.server:app --host 127.0.0.1 --port "$AI_PORT" --reload --reload-dir bookhound
  service worker "$ROOT/ai" uv run bookhound process-documents --watch
  service api "$ROOT" npm run -s dev -w api
  service web "$ROOT" npm run -s dev -w web -- -p "$WEB_PORT"
  set +m

  local url="http://localhost:$WEB_PORT" ready="" i tries=0
  while :; do
    for i in "${!PIDS[@]}"; do
      kill -0 "${PIDS[$i]}" 2>/dev/null || { sleep 0.5; echo "The ${NAMES[$i]} service stopped. Its log is $LOGS/${NAMES[$i]}.log" >&2; exit 1; }
    done
    if [ -z "$ready" ]; then
      if curl -sf -m 5 "http://127.0.0.1:$WEB_PORT/api/ready" >/dev/null 2>&1; then
        ready=1; printf '\nBookhound is ready at %s. Press Ctrl-C to stop.\n' "$url"
        ! curl -sf -m 5 "$AI_URL/models" | grep -q '"installed": *false' || echo "Some models are not downloaded yet. Use the Add page, or run make models."
        echo
        [ "$(uname -s)" != Darwin ] || [ "${OPEN:-1}" = 0 ] || open "$url"
      elif [ $((tries += 1)) -eq 90 ]; then echo "Still starting. Check the messages above: DEV_USER or ALLOWED_USERS in .env may be wrong." >&2; fi
    fi
    sleep 1
  done
}

stop() {
  local pid when old=()
  if [ -f "$STATE/main" ]; then
    read -r pid when < "$STATE/main"
    if [ "$(born "$pid")" = "$when" ]; then
      kill -TERM "$pid"; while [ "$(born "$pid")" = "$when" ]; do sleep 0.3; done
    fi
  fi
  if [ -f "$STATE/pids" ]; then # only after a crash
    while read -r pid when; do [ "$(born "$pid")" != "$when" ] || old+=("$pid"); done < "$STATE/pids"
    [ ${#old[@]} -eq 0 ] || end_groups "${old[@]}"
    rm -f "$STATE/pids" "$STATE/main" "$STATE/demo-on"
  fi
  echo "Stopped."
}

status() {
  local x name port
  for x in "web $WEB_PORT" "api $API_PORT" "search $AI_PORT"; do
    read -r name port <<< "$x"
    if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then echo "$name: port $port answers"; else echo "$name: not running"; fi
  done
  db_up
  if [ -f "$STATE/demo-on" ]; then echo "This is the demo library."; DB_URL="${ADMIN_URL%/postgres}/bookhound_demo"; export DATABASE_URL="$DB_URL"; fi
  if [ -z "$("$PSQL" -Xw "$DB_URL" -tAc "SELECT to_regclass('documents')")" ]; then echo "The library is empty."; return; fi
  uv run --project ai bookhound status
}

model_names() { # what make models downloads, one on each line
  local m; for m in "$(setting EMBED_MODEL)" "$(setting CHAT_MODEL)" "$(setting VISION_MODEL)" "$(setting DECISION_MODEL)"; do [ -z "$m" ] || echo "$m"; done | awk '!seen[$0]++'
}

ollama_now() { # for one command: uses the Ollama that runs, or starts one that ends with this script
  has ollama || die "Ollama is missing. Run: make tools"
  local base n; base="$(setting MODEL_BASE_URL http://127.0.0.1:11434/v1)"; base="${base%/}"; base="${base%/v1}"
  export OLLAMA_HOST="${base#http://}"
  curl -sf -m 3 "$base/api/version" >/dev/null && return
  mkdir -p "$LOGS"; ollama serve > "$LOGS/ollama.log" 2>&1 &
  OWN_OLLAMA=$!; trap 'kill "$OWN_OLLAMA" 2>/dev/null || true' EXIT
  for n in 1 2 3 4 5 6 7 8 9 10; do curl -sf -m 3 "$base/api/version" >/dev/null && return; sleep 1; done
  die "Ollama did not start. See $LOGS/ollama.log"
}

models() { # all of them, or the one that is named
  ollama_now
  local m; for m in ${1:-$(model_names)}; do ollama pull "$m"; done
}

runtime() { # what the desktop app contains. Built again only when something in it has changed
  local stamp=desktop/.cache/built
  if [ -d desktop/runtime ] && [ -f "$stamp" ] && [ -z "$(find ai/bookhound api/src db web desktop/scripts package-lock.json ai/uv.lock ai/pyproject.toml \
    \( -name node_modules -o -name .next -o -name __pycache__ -o -name pdfjs \) -prune -o \
    -type f ! -name .DS_Store ! -name next-env.d.ts ! -name '*.tsbuildinfo' ! -name AGENTS.md -newer "$stamp" -print | head -1)" ]; then return; fi
  (cd desktop && npm run runtime)
  mkdir -p desktop/.cache; touch "$stamp" node_modules/.package-lock.json
}

fresh() { # the packages only. make clean removes the build output, and nothing here touches .env, the database or a library
  local agent="$HOME/Library/LaunchAgents/com.bookhound.ai.plist"
  if [ -f "$agent" ] && grep -qF "$ROOT/" "$agent" && launchctl print "gui/$(id -u)/com.bookhound.ai" >/dev/null 2>&1; then
    die "The background services run from this folder. Run make server-stop first, and make server-start afterwards."
  fi
  stop
  rm -rf node_modules api/node_modules web/node_modules desktop/node_modules ai/.venv
}

# ---- Known vulnerabilities. infra/audit.py finds them

audit_fix() { # anything as the first argument means every package, not only those with a vulnerability
  local force="${1:-}" name; local -a up=()
  mkdir -p "$STATE"; cp ai/uv.lock "$STATE/uv.lock.before"
  # Never npm audit fix --force: it may install an older major version to get rid of a warning.
  if [ -n "$force" ]; then
    npm update --package-lock-only --no-fund --no-audit; (cd desktop && npm update --package-lock-only --no-fund --no-audit); up=(--upgrade)
  else
    npm audit fix --package-lock-only --no-fund >/dev/null || true; (cd desktop && npm audit fix --package-lock-only --no-fund >/dev/null) || true
    for name in $(python3 infra/audit.py --names); do up+=(--upgrade-package "$name"); done
  fi
  # A recent uv writes the lock file, because an old one would write it in an older format.
  [ ${#up[@]} -eq 0 ] || (cd ai && uvx --quiet --from 'uv>=0.9' uv lock "${up[@]}")
  # No version changed, so the file is put back and the change stays small.
  if [ "$(grep -E '^(name|version) = ' ai/uv.lock)" = "$(grep -E '^(name|version) = ' "$STATE/uv.lock.before")" ]; then cp "$STATE/uv.lock.before" ai/uv.lock; fi
  echo "Lock files that changed:"; git --no-pager diff --stat -- package-lock.json desktop/package-lock.json ai/uv.lock | sed '$d' | grep . || echo "  none. What is left below has no safe update yet"
  echo; python3 infra/audit.py || true
  printf '\nIf a lock file changed, run make check. It installs the new versions and tests them. Commit only when it passes.\n'
}

server() {
  # The local .env has no list of allowed people. Published as it is, everyone on the tailnet could open the library.
  if [ -f .env ]; then
    [ -n "$(setting ALLOWED_USERS)" ] && [ -z "$(setting DEV_USER)" ] || die "$(printf 'This .env is for one computer. Before publishing on your tailnet, set in .env:\n  ALLOWED_USERS to your Tailscale login\n  DEV_USER to nothing\n  DATABASE_URL to the login that infra/setup.sh creates')"
  fi
  bash infra/setup.sh
}

case "${1:-}" in
  doctor|tools|missing|model_names|db|verify|stop|status|runtime|server|fresh) "$1" ;;
  tool|title|models) "$1" "${2:-}" ;;
  audit_fix) audit_fix "${2:-}" ;;
  env) make_env ;;
  up) up ;;
  demo) up demo ;;
  with-db) shift; db_up; "$@" ;;
  test) db_up; (cd ai; TEST_ADMIN_URL="$DB_URL" TEST_TEMPLATE=bookhound_template uv run pytest)
    DATABASE_URL="${ADMIN_URL%/postgres}/bookhound_test" npm run -s test -w api ;; # the database that pytest has just made
  *) die "Use make. Run it without arguments to see the commands." ;;
esac
