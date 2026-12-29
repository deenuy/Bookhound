#!/usr/bin/env bash
# Setup for macOS and Ubuntu, and for the Ubuntu inside Windows (WSL). On Windows, begin with setup.ps1.
# It shows every part with its version and known CVEs, asks once, installs one part after the other, and proves that it works.
# What is there already is kept as it is. Nothing is removed. It is safe to run again.
#
#   ./setup.sh --check     show the parts, versions and CVE counts, and change nothing
#   ./setup.sh --demo      set up, then open a sample library. No models are downloaded
#   ./setup.sh             set up for your own library, with Ollama
#   ./setup.sh --models    the same, and download the models (several GB)
#   add --yes              agree beforehand
set -euo pipefail
cd "$(dirname "$0")"
PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/Applications/Ollama.app/Contents/Resources"

CHECK="" DEMO="" MODELS="" YES="${YES:-}"
for a in "$@"; do case "$a" in
  --check) CHECK=1 ;; --demo) DEMO=1 ;; --models) MODELS=1 ;; --yes|-y) YES=1 ;;
  -h|--help) sed -n '2,11s/^# \{0,1\}//p' "$0"; exit 0 ;;
  *) echo "Unknown option: $a. See ./setup.sh --help" >&2; exit 64 ;;
esac; done
[ -z "$DEMO" ] || { MODELS=""; export OLLAMA=0; } # the sample library works without models

DEV="bash infra/dev.sh" LOG="$PWD/.dev/logs/setup.log"
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then B=$'\033[1m' G=$'\033[32m' R=$'\033[31m' N=$'\033[0m'; else B="" G="" R="" N=""; fi
die() { echo "$*" >&2; exit 1; }
has() { command -v "$1" >/dev/null 2>&1; }
answers() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }
mac() { [ "$(uname -s)" = Darwin ]; }

# ---- This computer

case "$(uname -s)" in
  Darwin) OS="macOS $(sw_vers -productVersion)" BYTES="$(sysctl -n hw.memsize)" ;;
  Linux) OS="$(. /etc/os-release && echo "${PRETTY_NAME:-Linux}")" BYTES="$(awk '/MemTotal/ {printf "%.0f", $2 * 1024}' /proc/meminfo)"
    if grep -qi microsoft /proc/version; then
      OS="$OS on Windows"
      case "$PWD" in /mnt/*) die "This copy is on the Windows disk, where it would be very slow. Clone it again inside Linux: cd ~ && git clone https://github.com/deenuy/Bookhound.git" ;; esac
    fi ;;
  *) die "Bookhound needs a Linux on Windows. In PowerShell, in this folder, run: powershell -ExecutionPolicy Bypass -File setup.ps1" ;;
esac
GB=$((BYTES / 1073741824)); FREE="$(df -Pk . | awk 'NR == 2 {print int($4 / 1048576)}')"
echo "${B}Bookhound setup${N} on $OS, $GB GB of memory, $FREE GB free"
[ "$GB" -ge 15 ] || echo "  With less than 16 GB of memory the smaller chat model is used."
[ "$FREE" -ge 20 ] || echo "  The models need about 10 GB of disk, and a library needs more. The demo needs about 3 GB."

# On a Mac without Apple's tools, python3 and git are only stand-ins that open a window.
if mac && ! xcode-select -p >/dev/null 2>&1; then die "First install Apple's command line tools: xcode-select --install   Then run this again."; fi
if mac && ! has brew; then die "First install Homebrew, which installs the rest: https://brew.sh   Then run this again."; fi

# ---- The plan: what is there, what is missing, and the known CVEs

echo; echo "${B}Parts${N}   Asking OSV.dev for known CVEs. It gets names and versions of public packages, and nothing else."
if has python3; then python3 infra/components.py ${DEMO:+--demo}
else echo "  Versions and CVE counts need Python, which comes with this setup. They are shown at the end."; fi

STEPS="" COUNT=0
step() { STEPS="$STEPS$1|$2"$'\n'; COUNT=$((COUNT + 1)); }
missing="$($DEV missing)"
for t in $missing; do step "tool $t" "$($DEV title "$t")"; done
if ! answers 5432 && ! grep -qs '^DATABASE_URL=' .env; then step postgres_start "Start PostgreSQL$(mac && echo ', now and at each login' || true)"; fi
step database "Database bookhound with pgvector, and .env"
step packages "Node and Python packages"
if [ -n "$MODELS" ]; then for m in $($DEV model_names); do step "model $m" "Model $m"; done; fi
step verify "Check: database, vectors, ingestion, search, answer"

echo; echo "${B}Steps${N}"
i=0; while IFS='|' read -r _ name; do [ -n "$name" ] || continue; i=$((i + 1)); printf '  %2d  %s\n' "$i" "$name"; done <<< "$STEPS"
[ -z "$CHECK" ] || { echo; echo "Nothing was changed. To go on: ./setup.sh${DEMO:+ --demo}"; exit 0; }
if [ "$YES" != 1 ]; then
  [ -t 0 ] || die "Nothing was installed. Run it in a terminal, or add --yes to agree beforehand."
  echo; read -r -p "Go on? [y/N] " answer
  case "$answer" in y|Y|yes) ;; *) die "Nothing was installed." ;; esac
fi
export YES=1

# ---- One step after the other

tool() { $DEV tool "$1"; }
model() { $DEV models "$1"; }
packages() { make install; }
database() { make db; }
postgres_start() {
  if mac; then
    local name; name="$(brew list --formula | grep -E '^postgresql@1[678]$' | tail -1)"
    [ -n "$name" ] || { echo "PostgreSQL does not run, and Homebrew did not install it. Start it the way you usually do, then run ./setup.sh again."; return 1; }
    brew services start "$name"
  else sudo service postgresql start; fi
  for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do ! answers 5432 || return 0; sleep 1; done
  echo "PostgreSQL was started and does not answer on port 5432."; return 1
}

mkdir -p "$(dirname "$LOG")"; : > "$LOG"
if ! mac && ! sudo -n true 2>/dev/null; then echo; echo "Linux asks for your password, to install packages and create the database."; sudo -v; fi

RUNNING=""
trap '[ -z "$RUNNING" ] || kill -TERM -- "-$RUNNING" 2>/dev/null || true; echo; echo "Stopped. Run ./setup.sh again to go on from here."; exit 130' INT TERM

clock() { [ "$1" -lt 60 ] && echo "$1 s" || echo "$(($1 / 60)) min $(($1 % 60)) s"; }
failed() {
  printf '%s FAIL %s after %s\n\n' "$R" "$N" "$(clock $((SECONDS - START)))"; tail -25 "$LOG" | sed 's/^/    /'
  die "
The whole log: $LOG
Fix the cause and run ./setup.sh again. What is finished is kept."
}

echo; i=0
while IFS='|' read -r -u 9 job name; do
  [ -n "$name" ] || continue
  i=$((i + 1)); START=$SECONDS; label="$(printf '[%d/%d] %s' "$i" "$COUNT" "$name")"
  echo "== $label" >> "$LOG"
  if [ "$job" = verify ]; then # its lines are the proof, so they are shown
    echo "$label"; make -s install >> "$LOG" 2>&1 || failed
    MODELS="$MODELS" make -s verify < /dev/null 2>> "$LOG" || failed
    continue
  fi
  # A subshell with set -e of its own, not part of a condition, so that the first error ends the step
  set -m; (set -e; $job) < /dev/null >> "$LOG" 2>&1 & RUNNING=$!; set +m # a process group, so that Ctrl-C ends all of it
  if [ -t 1 ]; then
    while kill -0 "$RUNNING" 2>/dev/null; do
      printf '\r%s  %s ' "$label" "$(clock $((SECONDS - START)))"; sleep 1
      [ $(((SECONDS - START) % 60)) != 59 ] || mac || sudo -n -v 2>/dev/null || true # a long download outlives the password
    done; printf '\r%s  ' "$label"
  else printf '%s  ' "$label"; fi
  if wait "$RUNNING"; then RUNNING=""; printf '%sok%s  %s   \n' "$G" "$N" "$(clock $((SECONDS - START)))"; else RUNNING=""; failed; fi
done 9<<< "$STEPS"
trap - INT TERM

# ---- What is there now, and how to go on

echo; echo "${B}Installed${N}"
PY="$(command -v python3 || echo ai/.venv/bin/python)"
"$PY" infra/components.py --installed ${DEMO:+--demo}
cat <<TEXT

${B}${G}Ready in $(clock "$SECONDS").${N}

  ${B}make demo${N}     a sample library, no models needed. Opens http://localhost:3000
TEXT
if [ -z "$DEMO" ]; then
  [ -n "$MODELS" ] || echo "  ${B}make models${N}   once: downloads the models that your own library needs"
  cat <<TEXT
  ${B}make start${N}    your own library, on the same address
  ${B}make add FOLDER="/path/to/books"${N}   read a folder in
TEXT
fi
cat <<TEXT
  Ctrl-C stops it. Guides: docs/QUICKSTART.md, docs/ARCHITECTURE-AT-A-GLANCE.md, docs/ADD-DOCUMENTS-RUNBOOK.md

${B}Or let a coding agent do it.${N} Paste this into it, in this folder:

$(sed 's/^/  /' infra/agent-prompt.txt)

TEXT
[ -z "$DEMO" ] || { echo "Opening the sample library. Ctrl-C stops it."; exec make demo; }
