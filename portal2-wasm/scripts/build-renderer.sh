#!/usr/bin/env bash
# Compile the game's ShaderAPI with the pinned ToGLES translation layer.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
pin=$(node -p "require('../source-wasm/side-module-reference.json').sourceCommit")
game=$(node -p "require('./games/portal2/sources.json').localInput.observedCommit")
[[ $(git -C .work/source rev-parse HEAD) == "$game" && -z $(git -C .work/source status --porcelain) ]]
[[ $(df -B1 --output=avail . | tail -1) -gt 268435456000 ]] || { echo 'Low space' >&2; exit 1; }
out=.work/compile
mkdir -p "$out/native/shaderapidx9"
exec 9>"$out/build.lock"
flock -n 9 || { echo 'Another compiler is using this output tree' >&2; exit 1; }
python3 -B scripts/wasm-headers.py
python3 -B scripts/prepare-renderer.py
docker=(docker)
if ! docker info >/dev/null 2>&1; then docker=(sudo -n docker); fi
image=$("${docker[@]}" image inspect emscripten/emsdk:4.0.23 --format '{{.Id}}')
"${docker[@]}" run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory=6g --cpus=5 -e HOME=/tmp -e EMCC_CORES=1 \
  -e REVISION="$game" -e SDK="$image" -e TOGLES="$pin" \
  --mount "type=bind,src=$PWD/.work/source,dst=/src,readonly" \
  --mount "type=bind,src=$PWD/native,dst=/bridge,readonly" \
  --mount "type=bind,src=$PWD/scripts,dst=/build,readonly" \
  --mount "type=bind,src=$PWD/$out,dst=/out" \
  -w /src "$image" python3 -B -u /build/renderer.py
