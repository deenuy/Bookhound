#!/usr/bin/env bash
# Installs the background services with launchd and publishes the app on your tailnet.
# Models and services run natively: containers on macOS cannot use the Apple GPU.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"; LOGS="$HOME/Library/Logs/bookhound"
mkdir -p "$AGENTS" "$LOGS"
UV="$(command -v uv)"; NODE="$(command -v node)"; OLLAMA="$(command -v ollama)"

service() { # name, working directory, command...
  local name="com.bookhound.$1" dir="$2"; shift 2
  local args=""; for a in "$@"; do args+="<string>$a</string>"; done
  cat > "$AGENTS/$name.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$name</string>
  <key>WorkingDirectory</key><string>$dir</string>
  <key>ProgramArguments</key><array>$args</array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$PATH</string>
    <key>OLLAMA_CONTEXT_LENGTH</key><string>16384</string>
    <key>OLLAMA_MAX_LOADED_MODELS</key><string>3</string>
  </dict>
  <key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$LOGS/${name##*.}.log</string>
  <key>StandardErrorPath</key><string>$LOGS/${name##*.}.log</string>
</dict></plist>
PLIST
  launchctl bootout "gui/$(id -u)/$name" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$AGENTS/$name.plist"
}

# The default context window is too short for fourteen passages, so Ollama is started with a longer one.
curl -sf http://127.0.0.1:11434/api/version >/dev/null && [ ! -f "$AGENTS/com.bookhound.ollama.plist" ] \
  && { echo "Quit the Ollama app first. Bookhound starts its own copy with a longer context window."; exit 1; }
service ollama "$ROOT" "$OLLAMA" serve
service ai "$ROOT/ai" "$UV" run uvicorn bookhound.server:app --host 127.0.0.1 --port 8000
service worker "$ROOT/ai" "$UV" run bookhound process-documents --watch
# The click stream, only when .env asks for it. The api works without it and joins when it appears. The token is read at start, so it is not in the plist.
setting() { sed -n "s/^$1=//p" "$ROOT/.env" | tail -1; }
if [ -n "$(setting NATS_URL)" ]; then
  if NATS="$(command -v nats-server)" && [ -n "$(setting NATS_TOKEN)" ] && [ -n "$(setting DATA_DIR)" ]; then
    service stream "$ROOT" /bin/sh -c 'NATS_TOKEN="$(sed -n s/^NATS_TOKEN=//p .env)" exec "$0" -c infra/nats.conf --store_dir "$1/stream"' "$NATS" "$(setting DATA_DIR)"
  else echo "NATS_URL is set, but nats-server, NATS_TOKEN or DATA_DIR is missing. Clicks go straight to Postgres."; fi
fi
service api "$ROOT/api" "$NODE" --env-file=../.env src/server.ts
service web "$ROOT/web" "$NODE" ../node_modules/next/dist/bin/next start -H 127.0.0.1 -p 3000

# Serve, not Funnel. Serve is reachable only from your own Tailscale devices and tells the app who is asking.
# Funnel would put a library of copyrighted books on the public internet with no identity at all.
if command -v tailscale >/dev/null; then tailscale serve --bg 3000; tailscale serve status
else echo "Install Tailscale, then run: tailscale serve --bg 3000"; fi
