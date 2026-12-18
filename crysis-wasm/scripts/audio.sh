#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
mkdir -p .work/runtime
python3 scripts/audio-index.py
emcc platform/audio-decode.c -O3 --no-entry -sMODULARIZE=1 -sEXPORT_ES6=1 \
  -sENVIRONMENT=worker,node -sSTACK_SIZE=1048576 -sALLOW_MEMORY_GROWTH=1 \
  -sMAXIMUM_MEMORY=134217728 -sEXPORTED_RUNTIME_METHODS=HEAPU8,HEAP16 \
  -sEXPORTED_FUNCTIONS=_decode_audio,_malloc,_free -o .work/runtime/codec.mjs
