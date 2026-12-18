#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
ivp=${PORTAL2_IVP_ROOT:-$HOME/.local/share/source-wasm/portal-side-63f8364-20260912/source/ivp}
pin=$(node -p "require('../source-wasm/side-module-reference.json').submodules.ivp")
[[ $(git -C "$ivp" rev-parse HEAD) == "$pin" && -z $(git -C "$ivp" status --porcelain) ]] ||
  { echo 'Expected a clean private IVP checkout at the Source reference pin' >&2; exit 1; }
mkdir -p .work
[[ $(df -B1 --output=avail . | tail -1) -gt 268435456000 ]] || { echo 'Low space' >&2; exit 1; }
docker=(docker)
if ! docker info >/dev/null 2>&1; then docker=(sudo -n docker); fi
out=$(mktemp -d .work/ivp-XXXXXXXX)
trap 'rm -f -- "$out"/lib*.a "$out"/collision*.mjs "$out"/collision*.wasm; rmdir -- "$out"' EXIT
if [[ ${1:-} == --relink ]]; then
  cp .work/physics/lib*.a "$out/"
fi
"${docker[@]}" run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory=3g --cpus=4 -e HOME=/tmp -e EMCC_CORES=1 \
  --mount "type=bind,src=$ivp,dst=/ivp,readonly" \
  --mount "type=bind,src=$PWD/scripts/ivp-build.py,dst=/build.py,readonly" \
  --mount "type=bind,src=$PWD/native,dst=/bridge,readonly" \
  --mount "type=bind,src=$PWD/$out,dst=/out" -w /ivp \
  emscripten/emsdk:4.0.23 sh -ec '
    test -f /out/libivp_physics.a || python3 -B /build.py
    em++ -std=gnu++11 -O2 -msimd128 -msse -DPOSIX=1 -D_POSIX=1 -DPLATFORM_POSIX=1 -DGNUC \
      -DNDEBUG -DIVP_VERSION_SDK -DHAVOK_MOPP -DVPHYSICS_EXPORTS -DHAVANA_CONSTRAINTS \
      -Iivp_physics -Iivp_utility -Iivp_controller -Iivp_intern -Iivp_collision -Iivp_surface_manager \
      -Ihavana/havok /bridge/collision.cpp /out/lib*.a --no-entry -g2 \
      -sMODULARIZE=1 -sEXPORT_ES6=1 -sENVIRONMENT=node,web -sFILESYSTEM=0 -sINITIAL_MEMORY=33554432 \
      -sEXPORTED_FUNCTIONS=_malloc,_free,_floor_probe,_drop_probe -sEXPORTED_RUNTIME_METHODS=HEAPU8 \
      -o /out/collision.mjs
  '
mkdir -p .work/physics
mv "$out"/lib*.a "$out"/collision.{wasm,mjs} .work/physics/
