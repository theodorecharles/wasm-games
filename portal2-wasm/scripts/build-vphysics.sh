#!/usr/bin/env bash
# Compile the earlier physics implementation against the current game's headers.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
ivp=${PORTAL2_IVP_ROOT:-$HOME/.local/share/source-wasm/portal-side-63f8364-20260912/source/ivp}
legacy=${PORTAL2_VPHYSICS_ROOT:-$(dirname "$ivp")/vphysics}
pin=$(node -p "require('../source-wasm/side-module-reference.json').submodules.ivp")
game=$(node -p "require('./games/portal2/sources.json').localInput.observedCommit")
[[ $(git -C .work/source rev-parse HEAD) == "$game" && -z $(git -C .work/source status --porcelain) ]]
[[ $(git -C "$ivp" rev-parse HEAD) == "$pin" && -z $(git -C "$ivp" status --porcelain) ]]
[[ $(git -C "$legacy" rev-parse HEAD) == 63f8364fe7b22b239e72dfb5f1024665b3a91567 ]]
[[ -z $(git -C "$legacy" status --porcelain --untracked-files=all -- .) ]]
[[ $(df -B1 --output=avail . | tail -1) -gt 268435456000 ]] || { echo 'Low space' >&2; exit 1; }
out=.work/compile
mkdir -p "$out/native/vphysics"
exec 9>"$out/build.lock"
flock -n 9 || { echo 'Another compiler is using this output tree' >&2; exit 1; }
python3 -B scripts/wasm-headers.py
docker=(docker)
if ! docker info >/dev/null 2>&1; then docker=(sudo -n docker); fi
image=$("${docker[@]}" image inspect emscripten/emsdk:4.0.23 --format '{{.Id}}')
"${docker[@]}" run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory=6g --cpus=5 -e HOME=/tmp -e EMCC_CORES=1 \
  -e REVISION="$game" -e SDK="$image" -e IVP="$pin" -e IVP_THREADED=1 \
  --mount "type=bind,src=$ivp,dst=/ivp,readonly" \
  --mount "type=bind,src=$legacy,dst=/legacy,readonly" \
  --mount "type=bind,src=$PWD/.work/source,dst=/src,readonly" \
  --mount "type=bind,src=$PWD/native,dst=/bridge,readonly" \
  --mount "type=bind,src=$PWD/scripts,dst=/build,readonly" \
  --mount "type=bind,src=$PWD/$out,dst=/out" \
  -w /src "$image" sh -ec '
    python3 -B -u /build/ivp-build.py
    python3 -B -u /build/vphysics.py
  '
