#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
out=${1:?Open1560 CMake build directory}
target=${2:?new or existing browser package directory}
fw=${WASM_FRAMEWORK_DIR:-$root/../../wasm-game-framework}
mkdir -p "$target"
for ext in mjs wasm; do
    cp "$out/mm1_engine_link.$ext" "$target/midtown.$ext"
done
# Emscripten passes the original output name to locateFile.
sed -i 's/mm1_engine_link\.wasm/midtown.wasm/g' "$target/midtown.mjs"
cp "$root/games/midtown-madness/web/"{game-adapter.js,wasm-game.json,wasm-game-data.json,chicago.svg} "$target/"
node "$fw/scripts/check-game-package.js" "$target"
