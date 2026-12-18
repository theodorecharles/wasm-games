#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
[[ $(df -B1 --output=avail . | tail -1) -gt 268435456000 ]] || { echo 'Low space' >&2; exit 1; }
src=.work/source
pin=$(node -p "require('./games/portal2/sources.json').localInput.observedCommit")
[[ $(git -C "$src" rev-parse HEAD) == "$pin" ]] || { echo 'Unexpected local source revision' >&2; exit 1; }
lang=vscript/languages/squirrel
[[ -z $(git -C "$src" status --porcelain --untracked-files=all -- "$lang") ]] || { echo 'Modified Squirrel input' >&2; exit 1; }
out=$(mktemp -d .work/vm-XXXXXXXX)
trap 'rm -f -- "$out/script-check.mjs" "$out/script-check.wasm"; rmdir -- "$out"' EXIT
docker=(docker)
if ! docker info >/dev/null 2>&1; then docker=(sudo -n docker); fi
"${docker[@]}" run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory=2g --cpus=3 -e HOME=/tmp -e EMCC_CORES=2 \
  --mount "type=bind,src=$PWD/$src/$lang,dst=/lang,readonly" \
  --mount "type=bind,src=$PWD/native,dst=/bridge,readonly" \
  --mount "type=bind,src=$PWD/$out,dst=/out" -w /lang \
  emscripten/emsdk:4.0.23 sh -ec '
    em++ -Iinclude -include /bridge/squirrel-compat.h -std=gnu++11 -O2 -fno-rtti \
      -Wno-nontrivial-memcall -Wno-deprecated-register -sSUPPORT_LONGJMP=wasm \
      squirrel/*.cpp /bridge/script-check.cpp -o /out/script-check.mjs --no-entry \
      -sMODULARIZE=1 -sEXPORT_ES6=1 -sENVIRONMENT=node,web -sFILESYSTEM=0 \
      -sSTACK_SIZE=1048576 -sINITIAL_MEMORY=33554432 \
      -sEXPORTED_FUNCTIONS=_malloc,_free,_check_script,_vm_smoke,_trace_route -sEXPORTED_RUNTIME_METHODS=HEAPU8
  '
node --input-type=module -e 'const vm=await (await import("./"+process.argv[1]+"/script-check.mjs")).default(); if(vm._vm_smoke()!==16) throw Error("WASM VM check failed")' "$out"
mv "$out/script-check.wasm" "$out/script-check.mjs" .work/
echo 'Built and exercised the private Squirrel interpreter.'
