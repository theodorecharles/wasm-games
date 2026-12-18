#!/usr/bin/env bash
# Local engine checkpoint. No retail files or browser required.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")/.." && pwd)
src=$(realpath "${1:?pass the local openMERC checkout}")
pin=ef9d8bb671bef622301913b45dc6fe5bbf9fc5a5
out=${2:-$HOME/.local/state/wasm-game-recovery/openmerc-build}
mkdir -p "$out"
out=$(realpath "$out")
stage=$(mktemp -d "$out/build.XXXXXXXX")
printf 'Building in %s\n' "$stage"
mkdir "$stage/source"
git -C "$src" archive "$pin" | tar -x -C "$stage/source"
cd "$stage/source"
git apply "$here/patches/wasm-build.patch"

# Emscripten 5.0 writes port metadata here even on a fresh cache.
cache=$(em-config CACHE)
mkdir -p "$cache/sysroot/lib/pkgconfig" "$cache/sysroot/lib/cmake/SDL3"
printf 'int main(void){return 0;}\n' | emcc -sUSE_SDL=3 -x c - -o "$stage/sdl.js"
export CMAKE_BUILD_PARALLEL_LEVEL="${JOBS:-4}"
for module in player game; do
  emcmake cmake -S "$module" -B "$stage/$module" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_EXE_LINKER_FLAGS="-sENVIRONMENT=node -sEXIT_RUNTIME=1"
  cmake --build "$stage/$module"
done
emcmake cmake -S modules/sound -B "$stage/sound" -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build "$stage/sound"

player_lib=$(find "$stage/player" -maxdepth 2 -name '*player*.a' | head -n 1)
game_lib=$(find "$stage/game" -maxdepth 2 -name '*gamex86*.a' | head -n 1)
script_lib=$(find "$stage/game" -name '*om_script*.a' | head -n 1)
sound_lib=$(find "$stage/sound" -maxdepth 2 -name '*OMsnd*.a' | head -n 1)

emcmake cmake -S engine -B "$stage/engine" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_FLAGS=-fexceptions -DCURL_SUPPORT=OFF -DXDG_SUPPORT=OFF \
  -DSDL3_SUPPORT=ON -DGL3_RENDERER=OFF -DGLES3_RENDERER=ON \
  -DOM_STATIC_GAME_LIB="$game_lib" \
  -DOM_STATIC_SCRIPT_LIB="$script_lib" \
  -DOM_STATIC_PLAYER_LIB="$player_lib" \
  -DOM_STATIC_SOUND_LIB="$sound_lib" \
  -DCMAKE_EXE_LINKER_FLAGS="-sSTACK_SIZE=4194304 -Wl,--fatal-warnings -sALLOW_MEMORY_GROWTH=1 -sEXIT_RUNTIME=1 -sUSE_WEBGL2=1"
cmake --build "$stage/engine" --target openMerc ref_gles3 sofpm_test cvar_test omghoul_test
cd "$stage"
node engine/sofpm_test.js
node engine/cvar_test.js
node engine/src/ghoul/omghoul_test.js
node player/pm_unit.js
# Upstream checkForHelp exits 1 even when it succeeds.
rc=0
node engine/release/openMerc.js --help >help.log 2>&1 || rc=$?
test "$rc" -le 1
grep -F 'openMERC V' help.log
grep -F -- '-h or --help' help.log
printf 'Built openMerc.wasm with statically linked ref_gles3, gamex86, player and OMsnd. Retail SoF game data and Chrome packaging are still needed.\n'
