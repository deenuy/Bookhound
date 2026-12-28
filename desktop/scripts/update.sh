#!/bin/bash
# Keeps the light Mac app up to date. launchd runs it from inside the app, at login, every 15 minutes, and when the app asks.
#   update.sh            look for a newer build, check it, and put it in place when the app is closed
#   update.sh rollback   go back to the build before this one, and do not install the newer one again
#   update.sh status     what is installed, waiting and skipped
#   update.sh published  the number of the newest build on GitHub
# A build is installed only if GitHub proves that this repository's own workflow made it from the main branch.
set -euo pipefail
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
REPO="deenuy/Bookhound"; WORKFLOW="$REPO/.github/workflows/mac-app.yml"; ID="com.deenugengiti.bookhound"
APP="${BOOKHOUND_APP:-/Applications/Bookhound.app}"
HOME_DIR="${BOOKHOUND_HOME:-$HOME/Library/Application Support/Bookhound}"; DIR="$HOME_DIR/update"

say() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }
fail() { say "FAILED: $*"; exit 1; }
plist() { /usr/libexec/PlistBuddy -c "Print :$2" "$1/Contents/Info.plist" 2>/dev/null; }
number() { local n; n="$(plist "$1" CFBundleVersion || true)"; [[ "$n" =~ ^[0-9]+$ ]] && echo "$n" || echo 0; }
running() { pgrep -f "^$APP/Contents/MacOS/" >/dev/null; }

# There is one Bookhound.app on this Mac, ever. macOS lists every folder that ends in .app as an application, so builds wait as zip files and are
# unpacked without that ending. An update changes what is inside Bookhound.app and not the folder itself, so the Dock and Launchpad keep one icon.
SIDE="$(dirname "$APP")/.Bookhound-update" # beside the app, because a move inside one disk cannot stop halfway

unpack() { # opens the zip $1 in SIDE, and checks that it holds Bookhound, build $2, whole
  rm -rf "$SIDE"; mkdir -p "$SIDE" || { say "no right to write beside $APP"; return 1; }
  ditto -x -k "$1" "$SIDE" && mv "$SIDE/Bookhound.app" "$SIDE/new" || { rm -rf "$SIDE"; say "the zip could not be opened"; return 1; }
  local why=""
  if [ "$(plist "$SIDE/new" CFBundleIdentifier)" != "$ID" ]; then why="it is not Bookhound"
  elif [ "$(number "$SIDE/new")" != "$2" ]; then why="it is build $(number "$SIDE/new")"
  elif ! codesign --verify --deep --strict "$SIDE/new"; then why="it is damaged"; fi
  [ -z "$why" ] || { rm -rf "$SIDE"; say "build $2 was refused: $why"; return 1; }
}

fetch() { # downloads build $1 and checks it. It then waits as ready.zip
  local n="$1" zip="Bookhound-mac-arm64-$1.zip" work="$DIR/work"
  rm -rf "$work"; mkdir -p "$work"
  gh release download "mac-$n" -R "$REPO" -p "$zip" -D "$work" || fail "build $n could not be downloaded"
  gh attestation verify "$work/$zip" -R "$REPO" --signer-workflow "$WORKFLOW" --source-ref refs/heads/main --deny-self-hosted-runners >/dev/null \
    || { rm -rf "$work"; fail "build $n was not proved to come from $WORKFLOW on main. It was not installed"; }
  unpack "$work/$zip" "$n" || { rm -rf "$work"; exit 1; }
  rm -rf "$SIDE"; mv "$work/$zip" "$DIR/ready.zip"; rm -rf "$work"
  keep || say "the build in use could not be kept yet"
  printf '{"build": %s}\n' "$n" > "$DIR/ready.json"
  say "build $n is ready"
}

keep() { # the build in use, for a rollback. Slow, so it is done while the new one waits and not while someone waits for the app
  [ ! -d "$APP/Contents" ] || { rm -f "$DIR/keep.part"; ditto -c -k --keepParent "$APP" "$DIR/keep.part" && mv "$DIR/keep.part" "$DIR/keep.zip"; }
}

swap() { # puts the build in SIDE/new inside Bookhound.app. keep.zip, the old one, becomes previous.zip
  if [ -d "$APP/Contents" ]; then
    if running; then rm -rf "$SIDE"; say "Bookhound was opened again, so the update waits"; exit 0; fi
    mv "$APP/Contents" "$SIDE/old" || { rm -rf "$SIDE"; fail "macOS did not allow a change to $APP"; }
  fi
  mkdir -p "$APP"
  if ! mv "$SIDE/new/Contents" "$APP/Contents"; then restore; fail "the new build could not be put in place. The old one is back"; fi
  [ ! -f "$DIR/keep.zip" ] || mv "$DIR/keep.zip" "$DIR/previous.zip"
  rm -rf "$SIDE"; touch "$APP" # macOS reads the version and the icon again
}

restore() { # after a power cut in the middle of a swap, the old build is still in SIDE
  if [ ! -d "$APP/Contents" ] && [ -d "$SIDE/old" ]; then mkdir -p "$APP"; mv "$SIDE/old" "$APP/Contents"; say "a swap was cut short. The old build is back"; fi
  rm -rf "$SIDE"
}

waiting() { [ -f "$DIR/ready.zip" ] && sed -nE 's/^\{"build": ([0-9]+)\}$/\1/p' "$DIR/ready.json" 2>/dev/null | grep . || echo 0; }

published() { # the number of the newest build on GitHub
  gh api "repos/$REPO/releases?per_page=50" --jq '[.[] | select(.draft | not) | .tag_name | select(test("^mac-[0-9]+$")) | ltrimstr("mac-") | tonumber] | max // 0'
}

update() {
  local now skip latest ready want=""
  if [ -s "$DIR/request" ]; then want="$(cat "$DIR/request")"; : > "$DIR/request"; fi
  running || restore
  now="$(number "$APP")"; skip="$(cat "$DIR/skip" 2>/dev/null || echo 0)"
  if [ -z "$want" ]; then # the app asked for a build that is already here, so there is nothing to look up
    latest="$(published)" \
      || { say "GitHub did not answer. Trying again later"; latest=0; }
    [[ "$latest" =~ ^[0-9]+$ ]] || fail "an odd answer from GitHub"
    if [ "$latest" -gt "$now" ] && [ "$latest" -gt "$skip" ] && [ "$latest" != "$(waiting)" ]; then fetch "$latest"; fi
  fi
  ready="$(waiting)"
  if [ "$ready" -gt "$now" ] && [ "$ready" -gt "$skip" ]; then
    if [ -n "$want" ]; then for _ in $(seq 40); do running || break; sleep 0.5; done; fi
    if running; then say "build $ready waits until Bookhound is closed"; return 0; fi
    [ -f "$DIR/keep.zip" ] || keep || fail "the old build could not be kept, so nothing was changed"
    unpack "$DIR/ready.zip" "$ready" || { rm -f "$DIR/ready.zip" "$DIR/ready.json"; fail "the waiting build changed on disk. It is fetched again"; }
    swap; rm -f "$DIR/ready.zip" "$DIR/ready.json"
    say "build $now was replaced by build $ready"
  fi
  if [ "$want" = reopen ]; then open "$APP"; fi
}

rollback() {
  [ -f "$DIR/previous.zip" ] || fail "there is no earlier build"
  ! running || fail "close Bookhound first"
  local bad; bad="$(number "$APP")"
  rm -f "$DIR/keep.zip"; mv "$DIR/previous.zip" "$DIR/back.zip"
  rm -rf "$SIDE"; mkdir -p "$SIDE/look"; ditto -x -k "$DIR/back.zip" "$SIDE/look"
  local good; good="$(number "$SIDE/look/$(basename "$APP")")"
  unpack "$DIR/back.zip" "$good" || fail "the earlier build is not usable"
  swap; rm -f "$DIR/back.zip" "$DIR/keep.zip" "$DIR/ready.zip" "$DIR/ready.json"
  echo "$bad" > "$DIR/skip"
  say "build $bad was replaced by the earlier build $good. A build newer than $bad will still be installed"
}

main() {
  mkdir -p "$DIR"; chmod 700 "$DIR"
  case "${1:-update}" in
    update) update ;;
    rollback) rollback ;;
    status) echo "installed $(number "$APP"), waiting $(waiting), skipped $(cat "$DIR/skip" 2>/dev/null || echo none), earlier build kept: $([ -f "$DIR/previous.zip" ] && echo yes || echo no)" ;;
    published) published ;;
    *) echo "Use: update.sh, update.sh rollback, update.sh status, update.sh published"; exit 2 ;;
  esac
}

# One at a time. The whole file is read before anything runs, because an update replaces this file too.
if [ "${BOOKHOUND_LOCKED:-}" != 1 ]; then
  mkdir -p "$DIR"
  BOOKHOUND_LOCKED=1 exec /usr/bin/lockf -k -t 60 "$DIR/lock" /bin/bash "$0" "$@"
fi
main "$@"; exit
