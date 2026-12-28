#!/bin/bash
# Builds the light app into dist/light. Its number is the number of commits behind it, so a later one is always higher.
set -euo pipefail
cd "$(dirname "$0")/.."
BUILD="$(git rev-list --count HEAD)"
rm -rf dist/light
npx electron-builder --mac --config electron-builder.light.yml --publish never \
  -c.buildVersion="$BUILD" -c.extraMetadata.number="$BUILD" -c.extraMetadata.commit="$(git rev-parse --short HEAD)"
codesign --verify --deep --strict dist/light/mac-arm64/Bookhound.app
