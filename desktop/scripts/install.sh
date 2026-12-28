#!/bin/bash
# Puts the light app that was just built in Applications, over the one that is there. An open app is closed first, and opened again.
#   install.sh [https://address-of-the-library]     without an address, the app keeps the one it has, or asks for it
#   install.sh rollback                             go back to the app before this one
#   install.sh status                               which build is installed, and whether an earlier one is kept
set -euo pipefail
cd "$(dirname "$0")/.."
ID="com.deenugengiti.bookhound"; NEW="${BOOKHOUND_NEW:-dist/light/mac-arm64/Bookhound.app}"
APP="${BOOKHOUND_APP:-/Applications/Bookhound.app}"; DATA="${BOOKHOUND_HOME:-$HOME/Library/Application Support/Bookhound}"
# There is one Bookhound.app on this Mac, ever. macOS lists every folder that ends in .app as an application, so the earlier build is kept as a zip file.
# Only the inside of Bookhound.app changes and not the folder itself, so the Dock and Launchpad keep one icon.
EARLIER="$DATA/earlier.zip"; SIDE="$(dirname "$APP")/.Bookhound-update" # beside the app, because a move inside one disk can not stop halfway

number() { /usr/libexec/PlistBuddy -c "Print :CFBundleVersion" "$1/Contents/Info.plist" 2>/dev/null || echo none; }
running() { pgrep -f "^$APP/Contents/MacOS/" >/dev/null; }
again=""
close() {
  running || return 0
  again=yes; echo "Closing Bookhound"
  osascript -e "tell application id \"$ID\" to quit" >/dev/null || true
  for _ in $(seq 40); do running || return 0; sleep 0.5; done
  echo "Bookhound did not close. Nothing was changed."; exit 1
}
restore() { # after a power cut in the middle of a swap, the old build is still beside the app
  if [ ! -d "$APP/Contents" ] && [ -d "$SIDE/old" ]; then mkdir -p "$APP"; mv "$SIDE/old" "$APP/Contents"; fi
  rm -rf "$SIDE"
}
swap() { # puts SIDE/new in place, and keeps what was there. If that fails, the old one is put back
  [ "$(/usr/libexec/PlistBuddy -c "Print :CFBundleIdentifier" "$SIDE/new/Contents/Info.plist" 2>/dev/null)" = "$ID" ] && codesign --verify --deep --strict "$SIDE/new" \
    || { rm -rf "$SIDE"; echo "The new app is damaged. Nothing was changed."; exit 1; }
  mkdir -p "$APP" "$DATA"
  if [ -d "$APP/Contents" ]; then
    ditto -c -k --keepParent "$APP" "$EARLIER.part"
    mv "$APP/Contents" "$SIDE/old"
  fi
  mv "$SIDE/new/Contents" "$APP/Contents" || { restore; echo "The new app could not be put in place. The old one is back."; exit 1; }
  [ ! -f "$EARLIER.part" ] || mv "$EARLIER.part" "$EARLIER"
  rm -rf "$SIDE"; touch "$APP" # macOS reads the version and the icon again
}
finish() { echo "Bookhound build $(number "$APP") is in Applications."; [ -z "$again" ] || open "$APP"; }

case "${1:-}" in
  status) echo "installed: build $(number "$APP"), earlier build kept: $([ -f "$EARLIER" ] && echo yes || echo no)" ;;
  rollback)
    [ -f "$EARLIER" ] || { echo "There is no earlier build."; exit 1; }
    close; restore; mkdir "$SIDE"; ditto -x -k "$EARLIER" "$SIDE"; mv "$SIDE/Bookhound.app" "$SIDE/new"; swap; finish ;;
  "" | https://*)
    [ -d "$NEW" ] || { echo "Build it first: make mac-app-deploy"; exit 1; }
    [ ! -d "$APP/Contents/Resources/runtime" ] || { echo "$APP is the full app, with a library of its own. Move it away first."; exit 1; }
    close; restore; mkdir "$SIDE"; ditto "$NEW" "$SIDE/new"; swap
    rm -rf "$NEW" # macOS would list two
    LS=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
    if [ "$APP" = /Applications/Bookhound.app ]; then "$LS" -u "$PWD/$NEW" >/dev/null 2>&1 || true; "$LS" -f "$APP"; fi
    AGENT="$HOME/Library/LaunchAgents/com.bookhound.mac-app-update.plist" # from the time when the app looked for new builds on GitHub
    if [ "$APP" = /Applications/Bookhound.app ] && [ -f "$AGENT" ]; then launchctl bootout "gui/$UID/com.bookhound.mac-app-update" 2>/dev/null || true; rm -f "$AGENT"; fi
    [ -z "${1:-}" ] || { printf '{"url": "%s"}\n' "${1%/}" > "$DATA/server.json"; chmod 600 "$DATA/server.json"; }
    finish ;;
  *) echo "Use: install.sh [https://address], install.sh rollback, install.sh status"; exit 2 ;;
esac
