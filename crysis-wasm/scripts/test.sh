#!/usr/bin/env bash
# Keep all proprietary inputs, intermediate cache streams and binaries local.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
export PYTHONDONTWRITEBYTECODE=1
if test -x .work/sdk/emscripten/emcc; then
  export EM_CONFIG="$PWD/.work/sdk/.emscripten" PATH="$PWD/.work/sdk/emscripten:$PATH"
fi
export CRYSIS_GAME="${CRYSIS_GAME:-$HOME/wasm-game-data/crysis/Game}"
test -f "$CRYSIS_GAME/ShaderCache.pak"
node test/asset-cache.mjs
node test/installation.mjs
node test/framework.mjs
node test/isolated.mjs
node test/audio.mjs
node test/music.mjs
em++ -std=gnu++14 -Iplatform test/movie-events.cpp -sENVIRONMENT=node -o .work/movie-events.cjs
node .work/movie-events.cjs
em++ -std=gnu++14 -Iplatform test/recovery.cpp -sENVIRONMENT=node -o .work/recovery.cjs
node .work/recovery.cjs
python3 test/cache-index.py "$CRYSIS_GAME"
for file in browser/*.mjs scripts/foreground.mjs; do node --check "$file"; done
read -ra flags < <(PYTHONPATH=scripts python3 -c 'import compile as c;print(*c.CPP,*c.FLAGS)')
em++ "${flags[@]}" test/platform.cpp .work/{base,files,io}.o \
  "$(PYTHONPATH=scripts python3 -c 'import compile as c;print(c.OBJECTS)')/CrySystem/CryEngine/CrySystem/CryMemoryManager.cpp.o" \
  -lnodefs.js -sENVIRONMENT=node -o .work/ce-platform.cjs
node .work/ce-platform.cjs "$CRYSIS_GAME"
em++ "${flags[@]}" -Iplatform/dx9 -I.work/deps/mojo -I.work/Code/SDKs/DXSDK/Include \
  test/compiler.cpp .work/{dx-shaders,hlsl}.o .work/vkd/vkd.a .work/mojo/mojo.a \
  -sALLOW_MEMORY_GROWTH=1 -sENVIRONMENT=node -o .work/compiler.cjs
node .work/compiler.cjs
if [[ ${1:-} == --cache ]]; then
  em++ -pthread -O2 -I.work/Code/CryEngine/RenderDll/Common -I.work/deps/mojo \
    test/shader-cache.cpp .work/mojo/mojo.a -sALLOW_MEMORY_GROWTH=1 \
    -sNODERAWFS=1 -sENVIRONMENT=node -o .work/shader-cache.cjs
  input=$(mktemp .work/cache-stream.XXXXXXXX)
  trap 'rm -f -- "$input"' EXIT
  python3 test/cache-stream.py > "$input"
  node .work/shader-cache.cjs "$input"
fi
