#!/usr/bin/env bash
# Starter setup for macOS and Linux, and for the Linux inside Windows (WSL). On Windows, begin with setup.ps1.
# It shows what is there, asks before it installs, and never removes anything. It is safe to run again.
#
#   ./setup.sh --check     show what is installed and what is missing, and change nothing
#   ./setup.sh --demo      set up, then open a sample library. No models are downloaded
#   ./setup.sh             set up for your own library, with Ollama
#   ./setup.sh --models    the same, and download the models (several GB)
#   add --yes              agree to every question beforehand
set -euo pipefail
cd "$(dirname "$0")"
PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/Applications/Ollama.app/Contents/Resources"

CHECK="" DEMO="" MODELS=""
for a in "$@"; do case "$a" in
  --check) CHECK=1 ;; --demo) DEMO=1 ;; --models) MODELS=1 ;; --yes|-y) export YES=1 ;;
  -h|--help) sed -n '2,10s/^# \{0,1\}//p' "$0"; exit 0 ;;
  *) echo "Unknown option: $a. See ./setup.sh --help" >&2; exit 64 ;;
esac; done

die() { echo "$*" >&2; exit 1; }
has() { command -v "$1" >/dev/null 2>&1; }
ask() {
  [ "${YES:-}" != 1 ] || return 0
  [ -t 0 ] || return 1
  local answer; read -r -p "$1 [y/N] " answer; case "$answer" in y|Y|yes) return 0 ;; *) return 1 ;; esac
}
answers() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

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

show() { printf '  %-12s %-28s %s\n' "$1" "${2:-missing}" "$3"; }
version() { has "$1" && "$@" 2>/dev/null | head -1 | sed -E 's/^[^0-9]*([0-9][0-9.]*).*/\1/' || true; }
echo "Bookhound setup on $OS, $GB GB of memory, $FREE GB free"
psql="$(ls /opt/homebrew/opt/postgresql@1[678]/bin/psql /usr/local/opt/postgresql@1[678]/bin/psql /Applications/Postgres.app/Contents/Versions/latest/bin/psql 2>/dev/null | tail -1 || true)"; psql="${psql:-psql}"
show Git "$(version git --version)" "needed"
show make "$(version make --version)" "needed"
[ "$(uname -s)" != Darwin ] || show Homebrew "$(version brew --version)" "needed, installs the rest"
show Node "$(version node --version)" "22.18 or later"
show uv "$(version uv --version)" "needed, brings its own Python 3.12"
show PostgreSQL "$(version "$psql" --version)" "17 is tested, with pgvector 0.7 or later"
answers 5432 && show "  server" "answers on port 5432" "" || show "  server" "no answer on port 5432" ""
show Ollama "$(version ollama --version)" "for your own library, not for the demo"
[ "$GB" -ge 16 ] || echo "  With less than 16 GB of memory the smaller chat model is used."
[ "$FREE" -ge 20 ] || echo "  The models need about 10 GB of disk, and a library needs more. The demo needs about 3 GB."
[ -z "$CHECK" ] || exit 0

if [ "$(uname -s)" = Darwin ]; then
  xcode-select -p >/dev/null 2>&1 || die "Apple's command line tools are missing. Run: xcode-select --install   and then this script again."
  has brew || die "Homebrew is missing. Install it from https://brew.sh and run this script again."
elif ! has make; then
  has apt-get || die "Only Debian and Ubuntu are set up automatically. The README lists what to install under Prerequisites."
  ask "make is missing. Install it with apt?" || die "Nothing was installed."
  sudo apt-get update -q && sudo apt-get install -y -q make
fi

[ -z "$DEMO" ] || export OLLAMA=0 # the sample library works without models
make tools
if ! answers 5432 && ! grep -qs '^DATABASE_URL=' .env; then
  # Another project may use this server too, so it is only started after a yes.
  if [ "$(uname -s)" = Darwin ] && brew list postgresql@17 >/dev/null 2>&1; then
    ask "PostgreSQL is installed but not running. Start it now, and each time you log in?" && brew services start postgresql@17
  elif has service; then
    ask "PostgreSQL is installed but not running. Start it now?" && sudo service postgresql start
  fi || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do answers 5432 && break; sleep 1; done
fi
make db install
[ -z "$MODELS" ] || make models

if [ -n "$DEMO" ]; then
  echo; echo "Ready. Opening the sample library. Ctrl-C stops it."; exec make demo
fi
cat <<'TEXT'

Ready.
  make demo     a sample library, no models needed
  make models   download the models once, several GB
  make start    your own library, on http://localhost:3000
TEXT
