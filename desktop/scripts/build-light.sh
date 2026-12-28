#!/bin/bash
# Builds the light app into dist/light. GitHub gives each build its number in BUILD. Without one it is build 0, which any published build replaces.
set -euo pipefail
cd "$(dirname "$0")/.."
export BUILD="${BUILD:-0}"
rm -rf dist/light
npx electron-builder --mac --config electron-builder.light.yml --publish never \
  -c.buildVersion="$BUILD" -c.extraMetadata.number="$BUILD" -c.extraMetadata.commit="$(git rev-parse --short HEAD)"
codesign --verify --deep --strict dist/light/mac-arm64/Bookhound.app
