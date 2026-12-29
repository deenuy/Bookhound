#!/usr/bin/env bash
# One-time setup on the Mac mini. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v brew >/dev/null || { echo "Install Homebrew first: https://brew.sh"; exit 1; }
[ -f .env ] || { cp .env.example .env; echo "Created .env. Set DATA_DIR and ALLOWED_USERS in it, then run this again."; exit 0; }

# The server that is there stays. A new one is 18, because Homebrew makes pgvector for 18 and 19 only.
FORMULA="$(brew list --formula | grep -E '^postgresql@1[6-9]$' | head -1 || true)"; FORMULA="${FORMULA:-postgresql@18}"
brew install "$FORMULA" uv ollama
# A server that has pgvector already, for example built from its source, keeps its own
[ -f "$("$(brew --prefix "$FORMULA")/bin/pg_config" --sharedir)/extension/vector.control" ] || brew install pgvector
node -e 'const [a,b]=process.versions.node.split(".").map(Number);process.exit(a>22||(a===22&&b>=18)?0:1)' 2>/dev/null || brew install node
brew services start "$FORMULA"
PG="$(brew --prefix "$FORMULA")/bin"
until "$PG/pg_isready" -q; do sleep 1; done
# Superuser is only needed once, to create the vector extension.
"$PG/psql" -d postgres -tc "SELECT 1 FROM pg_roles WHERE rolname='bookhound'" | grep -q 1 || "$PG/psql" -d postgres -c "CREATE ROLE bookhound LOGIN PASSWORD 'bookhound'"
# The name in .env, so that a library that was renamed does not get an empty twin
DB="$(sed -nE 's#^DATABASE_URL=.*/([A-Za-z0-9_]+)(\?.*)?$#\1#p' .env | tail -1)"; DB="${DB:-bookhound}"
"$PG/psql" -d postgres -tc "SELECT 1 FROM pg_database WHERE datname='$DB'" | grep -q 1 || "$PG/createdb" -O bookhound "$DB"
"$PG/psql" -d "$DB" -c "CREATE EXTENSION IF NOT EXISTS vector"

(cd ai && uv sync --extra dev)
npm install
npm run build
infra/services.sh

until curl -sf http://127.0.0.1:11434/api/version >/dev/null; do sleep 1; done
set -a; . ./.env; set +a
for m in "$CHAT_MODEL" "$VISION_MODEL" "$EMBED_MODEL" "${DECISION_MODEL:-}" "${OCR_MODEL:-}" "${JUDGE_MODEL:-}"; do [ -z "$m" ] || ollama pull "$m"; done
echo "Ready. Open the app, choose Add, and point it at your folders."
