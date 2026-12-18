#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
[[ $# == 0 || ( $# == 1 && ( "$1" == mathlib || "$1" == tier1 || "$1" == tier0 ) ) ]] ||
  { echo 'Expected no arguments, mathlib, tier1 or tier0' >&2; exit 2; }
pin=$(node -p "require('./games/portal2/sources.json').localInput.observedCommit")
[[ $(git -C .work/source rev-parse HEAD) == "$pin" && -z $(git -C .work/source status --porcelain) ]] ||
  { echo 'Expected a clean local source at the observed revision' >&2; exit 1; }
[[ $(df -B1 --output=avail . | tail -1) -gt 268435456000 ]] || { echo 'Low space' >&2; exit 1; }
mkdir -p .work/compile
exec 9>.work/compile/build.lock
flock -n 9 || { echo 'Another compiler is using this output tree' >&2; exit 1; }
python3 -B scripts/wasm-headers.py
docker=(docker)
if ! docker info >/dev/null 2>&1; then docker=(sudo -n docker); fi
"${docker[@]}" run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory=5g --cpus=4 -e HOME=/tmp -e EMCC_CORES=1 \
  --mount "type=bind,src=$PWD/.work/source,dst=/src,readonly" \
  --mount "type=bind,src=$PWD/scripts,dst=/build,readonly" \
  --mount "type=bind,src=$PWD/native,dst=/bridge,readonly" \
  --mount "type=bind,src=$PWD/.work/compile,dst=/out" \
  -w /src emscripten/emsdk:4.0.23 python3 -B /build/movement.py "$@"
if [[ ${1:-} == mathlib || ${1:-} == tier0 ]]; then
  node --input-type=module -e 'await (await import("./.work/compile/"+process.argv[1]+"/check.mjs")).default()' "$1"
fi
