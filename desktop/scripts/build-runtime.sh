#!/usr/bin/env bash
# Collects everything the app needs into desktop/runtime, for the computer it runs on.
# The result is relocatable: Python and Postgres find their files relative to themselves.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(cd .. && pwd)"; OUT="$PWD/runtime"; CACHE="$PWD/.cache"
PG_VERSION="${PG_VERSION:-17.5.0}"; PGVECTOR_VERSION="${PGVECTOR_VERSION:-0.8.6}"; PYTHON_VERSION="${PYTHON_VERSION:-3.13}"
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) TARGET=aarch64-apple-darwin ;; Darwin-x86_64) TARGET=x86_64-apple-darwin ;;
  Linux-x86_64) TARGET=x86_64-unknown-linux-gnu ;; Linux-aarch64) TARGET=aarch64-unknown-linux-gnu ;;
  *) echo "Unsupported computer: $(uname -sm)"; exit 1 ;;
esac
for t in uv npm make cc curl; do command -v $t >/dev/null || { echo "Missing $t. On a Mac run: xcode-select --install && brew install uv node"; exit 1; }; done
rm -rf "$OUT"; mkdir -p "$OUT" "$CACHE"

echo "Postgres $PG_VERSION"
PG_TGZ="$CACHE/postgresql-$PG_VERSION-$TARGET.tar.gz"
[ -s "$PG_TGZ" ] || { curl -fL --retry 3 -o "$PG_TGZ.part" "https://github.com/theseus-rs/postgresql-binaries/releases/download/$PG_VERSION/postgresql-$PG_VERSION-$TARGET.tar.gz"; mv "$PG_TGZ.part" "$PG_TGZ"; }
mkdir -p "$OUT/postgres"; tar xzf "$PG_TGZ" -C "$OUT/postgres" --strip-components 1

echo "pgvector $PGVECTOR_VERSION"
SRC="$CACHE/pgvector-$PGVECTOR_VERSION"
[ -d "$SRC" ] || git clone -q --depth 1 --branch "v$PGVECTOR_VERSION" https://github.com/pgvector/pgvector.git "$SRC"
SYSROOT=(); [ "$(uname -s)" != Darwin ] || SYSROOT=("PG_SYSROOT=$(xcrun --show-sdk-path)")
make -C "$SRC" clean PG_CONFIG="$OUT/postgres/bin/pg_config" >/dev/null
# An empty OPTFLAGS leaves out -march=native, which would crash on an older processor than this one.
make -C "$SRC" -j4 install OPTFLAGS="" with_llvm=no CC="${CC:-cc}" PG_CONFIG="$OUT/postgres/bin/pg_config" ${SYSROOT[@]+"${SYSROOT[@]}"}
cp "$SRC/LICENSE" "$OUT/postgres/LICENSE-pgvector"
rm -rf "$OUT/postgres/include" "$OUT/postgres/share/doc" "$OUT/postgres/share/man" "$OUT/postgres/lib/pgxs"

echo "Python $PYTHON_VERSION"
UV_PYTHON_INSTALL_DIR="$CACHE/python" uv python install --no-bin "$PYTHON_VERSION"
PY_HOME="$(UV_PYTHON_INSTALL_DIR="$CACHE/python" uv python find --managed-python --no-project "$PYTHON_VERSION")"
cp -R "$(cd "$(dirname "$PY_HOME")/.." && pwd -P)" "$OUT/python"
rm -f "$OUT"/python/lib/python3*/EXTERNALLY-MANAGED
(cd "$ROOT/ai" && uv export -q --frozen --no-dev --no-emit-project --no-hashes -o "$CACHE/requirements.txt")
uv pip install -q --python "$OUT/python/bin/python3" -r "$CACHE/requirements.txt"
uv pip install -q --python "$OUT/python/bin/python3" --no-deps --reinstall "$ROOT/ai"
rm -rf "$OUT"/python/lib/python3*/{test,idlelib,ensurepip,turtledemo} "$OUT"/python/include
"$OUT/python/bin/python3" -m compileall -q "$OUT/python/lib" || true # the app folder is read-only once it is signed

echo "API and web app"
(cd "$ROOT" && npm ci --no-audit --no-fund && STANDALONE=1 npm run build)
[ -d node_modules ] || npm ci --no-audit --no-fund
mkdir -p "$OUT/api"
npx esbuild "$ROOT/api/src/server.ts" --bundle --platform=node --format=esm --target=node24 --outfile="$OUT/api/server.mjs" --external:pg-native \
  --banner:js='import{createRequire as __cr}from"node:module";const require=__cr(import.meta.url);' --log-level=warning
cp -R "$ROOT/web/.next/standalone" "$OUT/web"
cp -R "$ROOT/web/.next/static" "$OUT/web/web/.next/static"
cp -R "$ROOT/web/public" "$OUT/web/web/public"
rm -f "$OUT"/web/.env* "$OUT"/web/web/.env*
du -sh "$OUT"/*
