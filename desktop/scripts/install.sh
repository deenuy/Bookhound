#!/bin/bash
# Puts the light app that was just built in Applications, over the one that is there, and sets up the launch agent that keeps it up to date.
# An open app is closed first, and opened again.
#   install.sh [https://address-of-the-library]     without an address, the app keeps the one it has, or asks for it
#   install.sh remove-updates                       stops the automatic updates. The app stays
set -euo pipefail
cd "$(dirname "$0")/.."
LABEL="com.bookhound.mac-app-update"; AGENT="$HOME/Library/LaunchAgents/$LABEL.plist"; APP="/Applications/Bookhound.app"
DATA="$HOME/Library/Application Support/Bookhound"; LOG="$HOME/Library/Logs/Bookhound"

if [ "${1:-}" = remove-updates ]; then
  launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
  rm -f "$AGENT"; echo "Updates are off. Bookhound stays installed."; exit
fi
command -v gh >/dev/null && gh auth status >/dev/null 2>&1 || { echo "The updates need the GitHub command, signed in: brew install gh && gh auth login"; exit 1; }
case "${1:-}" in "" | https://*) ;; *) echo "The address must start with https://"; exit 1 ;; esac
NEW="dist/light/mac-arm64/Bookhound.app"
[ -d "$NEW" ] || { echo "Build it first: make mac-app-deploy"; exit 1; }
[ ! -d "$APP/Contents/Resources/runtime" ] || { echo "$APP is the full app, with a library of its own. Move it away first."; exit 1; }
running() { pgrep -f "^$APP/Contents/MacOS/" >/dev/null; }
again=""
if running; then
  again=yes; echo "Closing Bookhound"
  osascript -e 'tell application id "com.deenugengiti.bookhound" to quit' >/dev/null || true
  for _ in $(seq 40); do running || break; sleep 0.5; done
  if running; then echo "Bookhound did not close. Nothing was changed."; exit 1; fi
fi
launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true # so that no update runs at the same time

# Only the inside of Bookhound.app changes, so an app that is there already keeps its place in the Dock. The built copy is moved, not copied: macOS would list two.
codesign --verify --deep --strict "$NEW"
SIDE="/Applications/.Bookhound-update"; rm -rf "$SIDE"; mkdir "$SIDE"; ditto "$NEW/Contents" "$SIDE/Contents"
mkdir -p "$APP"; [ ! -d "$APP/Contents" ] || mv "$APP/Contents" "$SIDE/old"
mv "$SIDE/Contents" "$APP/Contents"; rm -rf "$SIDE" "$NEW"; touch "$APP"
LS=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
"$LS" -u "$PWD/$NEW" >/dev/null 2>&1 || true; "$LS" -f "$APP"
mkdir -p "$DATA" "$LOG" "$(dirname "$AGENT")"
rm -f "$DATA"/update/{keep,previous,ready}.zip "$DATA"/update/{ready.json,skip} # they belong to the app that was here before
[ -z "${1:-}" ] || { printf '{"url": "%s"}\n' "${1%/}" > "$DATA/server.json"; chmod 600 "$DATA/server.json"; }
cat > "$AGENT" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$APP/Contents/Resources/update.sh</string></array>
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>900</integer>
  <key>WatchPaths</key><array><string>$DATA/update/request</string></array>
  <key>StandardOutPath</key><string>$LOG/update.log</string>
  <key>StandardErrorPath</key><string>$LOG/update.log</string>
</dict></plist>
PLIST
launchctl bootstrap "gui/$UID" "$AGENT"
echo "Bookhound is in Applications, and looks for a new build every 15 minutes. Log: $LOG/update.log"
[ -z "$again" ] || open "$APP"
