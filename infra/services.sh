#!/usr/bin/env bash
# Installs the background services with launchd and publishes the app on your tailnet.
# Models and services run natively: containers on macOS cannot use the Apple GPU.
# Run it again after an update, with Homebrew on the PATH. It rewrites the agents and restarts the Bookhound services, never Postgres.
# infra/ctl.sh starts, stops and checks them (make server-start, server-stop, server-status).
# With a name, such as `bash infra/services.sh mcp`, only that service is installed again and nothing else is touched.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ONLY="${1:-}"
case " ollama ai worker stream api web mcp ship-logs rotate-logs " in *" ${ONLY:-ai} "*) ;; *) echo "Unknown service: $ONLY"; exit 64 ;; esac
AGENTS="$HOME/Library/LaunchAgents"; LOGS="$HOME/Library/Logs/bookhound"
mkdir -p "$AGENTS" "$LOGS"
UV="$(command -v uv)"; NODE="$(command -v node)"; OLLAMA="$(command -v ollama)"
# The Node version in .nvmrc is used when nvm has it, so an upgrade for another project does not change Bookhound's.
PINNED="$(ls -d "${NVM_DIR:-$HOME/.nvm}/versions/node/v$(cat "$ROOT/.nvmrc")".*/bin/node 2>/dev/null | sort -V | tail -1 || true)"
NODE="${PINNED:-$NODE}"
# An agent starts with a short PATH, and over ssh the shell has an even shorter one. Homebrew goes first.
SERVICE_PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

WHEN="<key>KeepAlive</key><true/>"   # runs all the time. The log job below replaces this with an interval
service() { # name, working directory, command...
  [ "${ONLY:-$1}" = "$1" ] || return 0
  local name="com.bookhound.$1" dir="$2" domain="gui/$(id -u)" i; shift 2
  local args=""; for a in "$@"; do args+="<string>$a</string>"; done
  cat > "$AGENTS/$name.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$name</string>
  <key>WorkingDirectory</key><string>$dir</string>
  <key>ProgramArguments</key><array>$args</array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$SERVICE_PATH</string>
    <key>OLLAMA_CONTEXT_LENGTH</key><string>16384</string>
    <key>OLLAMA_MAX_LOADED_MODELS</key><string>3</string>
  </dict>
  <key>RunAtLoad</key><true/>$WHEN
  <key>StandardOutPath</key><string>$LOGS/${name##*.}.log</string>
  <key>StandardErrorPath</key><string>$LOGS/${name##*.}.log</string>
</dict></plist>
PLIST
  # Installing means the service should run, so it is enabled. A bootout returns before launchd has
  # finished, and a bootstrap made at once fails with "Input/output error", so wait for the old one to go.
  launchctl enable "$domain/$name" 2>/dev/null || true
  if launchctl print "$domain/$name" >/dev/null 2>&1; then
    launchctl bootout "$domain/$name" >/dev/null 2>&1 || true
    for i in $(seq 1 60); do launchctl print "$domain/$name" >/dev/null 2>&1 || break; sleep 0.5; done
  fi
  for i in 1 2 3 4 5; do
    if launchctl bootstrap "$domain" "$AGENTS/$name.plist" 2>/dev/null; then return 0; fi
    sleep 1
  done
  launchctl bootstrap "$domain" "$AGENTS/$name.plist" # the error is shown, and the install stops
}

# The default context window is too short for fourteen passages, so Ollama is started with a longer one.
curl -sf http://127.0.0.1:11434/api/version >/dev/null && [ ! -f "$AGENTS/com.bookhound.ollama.plist" ] \
  && { echo "Quit the Ollama app first. Bookhound starts its own copy with a longer context window."; exit 1; }
service ollama "$HOME" "$OLLAMA" serve   # it reads nothing in this folder, so it needs no access to it
# ai and worker wait for Postgres before they start, so a late database after a restart of the Mac is not a crash loop.
# uv starts the waiting script, not bash. macOS guards Documents, Desktop and Downloads: it asks the owner about uv and node, but
# refuses bash without asking. So Bookhound can live in one of those folders without giving every bash script the whole disk.
WAIT=("$UV" run --no-sync /bin/bash "$ROOT/infra/ctl.sh" wait-exec)
service ai "$ROOT/ai" "${WAIT[@]}" ai "$UV" run uvicorn bookhound.server:app --host 127.0.0.1 --port 8000
service worker "$ROOT/ai" "${WAIT[@]}" worker "$UV" run bookhound process-documents --watch
# The click stream, only when .env asks for it. The api works without it and joins when it appears. The token is read at start, so it is not in the plist.
setting() { sed -n "s/^$1=//p" "$ROOT/.env" | tail -1; }
if [ -n "$(setting NATS_URL)" ]; then
  if NATS="$(command -v nats-server)" && [ -n "$(setting NATS_TOKEN)" ] && [ -n "$(setting DATA_DIR)" ]; then
    service stream "$ROOT" /bin/sh -c 'NATS_TOKEN="$(sed -n s/^NATS_TOKEN=//p .env)" exec "$0" -c infra/nats.conf --store_dir "$1/stream"' "$NATS" "$(setting DATA_DIR)"
  else echo "NATS_URL is set, but nats-server, NATS_TOKEN or DATA_DIR is missing. Clicks go straight to Postgres."; fi
fi
service api "$ROOT/api" "$NODE" --env-file=../.env src/server.ts
service web "$ROOT/web" "$NODE" ../node_modules/next/dist/bin/next start -H 127.0.0.1 -p 3000

# The read-only MCP connector for other projects, only when .env turns it on. The program itself listens on 127.0.0.1 only.
case "$(setting MCP_SERVER | tr '[:upper:]' '[:lower:]')" in
  on|true|1|yes)
    if [ -n "$(setting MCP_USER)" ] && [ -n "$(setting MCP_CLIENTS)" ]; then
      service mcp "$ROOT/ai" "${WAIT[@]}" mcp "$UV" run bookhound mcp-serve --transport http
    else echo "MCP_SERVER is on, but MCP_USER or MCP_CLIENTS is empty, so the connector was not installed. See docs/MCP-GUIDE.md."; fi ;;
  *) if [ -f "$AGENTS/com.bookhound.mcp.plist" ]; then  # turned off again, so its agent goes. It would only exit and be started again
      launchctl bootout "gui/$(id -u)/com.bookhound.mcp" 2>/dev/null || true
      rm -f "$AGENTS/com.bookhound.mcp.plist"; echo "The MCP connector is off, so its agent was removed."
    fi ;;
esac

# The log search shipper, only when .env turns LOG_SEARCH on. It sends the service logs to OpenSearch, which may be shared
# with other projects. It writes only Bookhound's own index names, and waits for OpenSearch by itself. See docs/LOGGING-GUIDE.md.
case "$(setting LOG_SEARCH | tr '[:upper:]' '[:lower:]')" in
  on|true|1|yes)
    service ship-logs "$ROOT/ai" "$UV" run bookhound ship-logs ;;
  *) if [ -f "$AGENTS/com.bookhound.ship-logs.plist" ]; then  # turned off again, so its agent goes
      launchctl bootout "gui/$(id -u)/com.bookhound.ship-logs" 2>/dev/null || true
      rm -f "$AGENTS/com.bookhound.ship-logs.plist"; echo "The log search shipper is off, so its agent was removed."
    fi ;;
esac

# Cuts the logs back once an hour, because launchd never does.
WHEN="<key>StartInterval</key><integer>3600</integer>" service rotate-logs "$ROOT/ai" "$UV" run bookhound rotate-logs

[ -z "$ONLY" ] || exit 0   # one service was asked for, so publishing is left as it is

# Serve, not Funnel. Serve is reachable only from your own Tailscale devices and tells the app who is asking.
# Funnel would put a library of copyrighted books on the public internet with no identity at all.
# The Tailscale command is inside the app on a Mac that has no Homebrew copy. Other Serve entries are never touched here.
TAILSCALE="$(command -v tailscale || true)"
[ -n "$TAILSCALE" ] || { [ -x /Applications/Tailscale.app/Contents/MacOS/Tailscale ] && TAILSCALE=/Applications/Tailscale.app/Contents/MacOS/Tailscale; } || true
if [ -n "$TAILSCALE" ]; then
  SERVE="$("$TAILSCALE" serve status 2>/dev/null || true)"
  case "$SERVE" in
    *"proxy http://127.0.0.1:3000"*) echo "Tailscale Serve already publishes the web app. Left as it is." ;;
    *) "$TAILSCALE" serve --bg 3000 ;;
  esac
  "$TAILSCALE" serve status
else echo "Install Tailscale, then run: tailscale serve --bg 3000"; fi
