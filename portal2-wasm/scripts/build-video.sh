#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
[[ $(df -B1 --output=avail . | tail -1) -gt 268435456000 ]] || { echo 'Low space' >&2; exit 1; }
mkdir -p .work
out=$(mktemp -d .work/movie-XXXXXXXX)
trap 'rm -f -- "$out"/movie-{check,worker}.{mjs,wasm}; rmdir -- "$out"' EXIT
docker=(docker)
if ! docker info >/dev/null 2>&1; then docker=(sudo -n docker); fi
"${docker[@]}" run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory=2g --cpus=2 -e HOME=/tmp -e EMCC_CORES=2 \
  --mount "type=bind,src=$PWD/native,dst=/bridge,readonly" \
  --mount "type=bind,src=$PWD/$out,dst=/out" -w /bridge \
  emscripten/emsdk:4.0.23 sh -ec '
  em++ -std=gnu++14 -O2 -Wall -Wextra -Werror movie-check.cpp \
    --js-library /bridge/web-video.js --no-entry -o /out/movie-check.mjs \
    -sMODULARIZE=1 -sEXPORT_ES6=1 -sENVIRONMENT=web,node -sFILESYSTEM=0 \
    -sALLOW_MEMORY_GROWTH=1 -sINITIAL_MEMORY=16777216 -sMAXIMUM_MEMORY=134217728 \
    -sEXPORTED_RUNTIME_METHODS=ccall,HEAPU8
  em++ -std=gnu++14 -O2 -Wall -Wextra -Werror -pthread movie-worker.cpp \
    --js-library /bridge/web-video.js --no-entry -o /out/movie-worker.mjs \
    -sMODULARIZE=1 -sEXPORT_ES6=1 -sENVIRONMENT=web,worker -sFILESYSTEM=0 \
    -sPTHREAD_POOL_SIZE=1 -sALLOW_BLOCKING_ON_MAIN_THREAD=0
  '
node --input-type=module -e 'const player=await (await import("./"+process.argv[1]+"/movie-check.mjs")).default(); if(player._tick_movie()!==-1) throw Error("Bad empty movie state")' "$out"
mv "$out"/movie-{check,worker}.{mjs,wasm} .work/
echo 'Built the private WASM movie player.'
