#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
[[ $(df -B1 --output=avail . | tail -1) -gt 268435456000 ]] || { echo 'Low space' >&2; exit 1; }
out=.work/compile
game="${PORTAL2_STEAMAPPS:-$HOME/.local/share/Steam/steamapps}/common/Portal 2"
script=scripts/vscripts/transitions/sp_transition_list.nut
check="$out/factories"
if [[ ${PORTAL2_CANDIDATE:-0} == 1 ]]; then check="$out/candidate"; fi
mkdir -p "$check"
exec 9>"$out/build.lock"
flock -n 9 || { echo 'Another compiler is using this output tree' >&2; exit 1; }
node scripts/runtime-list.mjs > "$check/modules.txt"
node scripts/runtime-list.mjs cpp > "$check/targets.inc"
node scripts/archive-fixture.mjs
mounts=()
for name in surfaceproperties{,_portal,_portal2}.txt; do
  mounts+=(--mount "type=bind,src=$game/portal2/scripts/$name,dst=/surfaces/$name,readonly")
done
paths=$(node -p 'require("./"+process.argv[1]+"/archives-sample.json").paths.join("\n")' "$check")
while read -r path; do
  [[ "$path" =~ ^(portal2(_dlc[12])?|update)/pak01_(dir|[0-9]{3})\.vpk$ ]] || exit 1
  mounts+=(--mount "type=bind,src=$game/$path,dst=/packs/$path,readonly")
done <<<"$paths"
docker=(docker)
if ! docker info >/dev/null 2>&1; then docker=(sudo -n docker); fi
image=$("${docker[@]}" image inspect emscripten/emsdk:4.0.23 --format '{{.Id}}')
sdk="$out/pic-${image#sha256:}"
mkdir -p "$sdk"
"${docker[@]}" run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory=6g --cpus=5 -e HOME=/tmp -e EMCC_CORES=4 -e BINARYEN_CORES=4 \
  -e PORTAL2_ALL_MAPS="${PORTAL2_ALL_MAPS:-0}" \
  -e PORTAL2_ALL_ARCHIVES="${PORTAL2_ALL_ARCHIVES:-0}" "${mounts[@]}" \
  --mount "type=bind,src=$PWD/$out,dst=/out,readonly" \
  --mount "type=bind,src=$PWD/$sdk,dst=/emsdk/upstream/emscripten/cache/sysroot/lib/wasm32-emscripten/pic" \
  --mount "type=bind,src=$PWD/native,dst=/bridge,readonly" \
  --mount "type=bind,src=$PWD/.work/source,dst=/src,readonly" \
  --mount "type=bind,src=$game/portal2/$script,dst=/base.nut,readonly" \
  --mount "type=bind,src=$game/update/$script,dst=/update.nut,readonly" \
  --mount "type=bind,src=$game/portal2/maps,dst=/maps,readonly" \
  --mount "type=bind,src=$game/platform/resource/linux_fonts/DejaVuSans.ttf,dst=/menu.ttf,readonly" \
  --mount "type=bind,src=$PWD/$check,dst=/check" -w /check "$image" sh -ec '
    rm -f room-index.json
    set --
    while read -r name; do
      cp "/out/native/$name/$name.wasm" .
      set -- "$@" "$name.wasm"
    done < modules.txt
    em++ -pthread -msimd128 -O1 --profiling-funcs -sMAIN_MODULE=2 -sERROR_ON_UNDEFINED_SYMBOLS=1 \
      -std=gnu++14 -msse -msse2 -DNDEBUG -DPOSIX -D_POSIX -DLINUX -D_LINUX -DGNUC -D__GCC__ \
      -DPLATFORM_POSIX -DNO_HOOK_MALLOC -DPORTAL2 -DVERSION_SAFE_STEAM_API_INTERFACES \
      -DNO_STEAM -DNO_STEAM_GAMECOORDINATOR -DUSE_SDL=1 --js-library /bridge/web-video.js \
      -include ctime -include emmintrin.h -include cmath -include cstdint -include emscripten/emscripten.h \
      -I/check -I/src/thirdparty/SDL2 -I/src/public -I/src/public/tier1 -I/src/public/tier0 -I/src/common -I/src/public/steam \
      -Xclang -ivfsoverlay -Xclang /out/vfs.json -sEXPORTED_RUNTIME_METHODS=FS,HEAPU8,UTF8ToString,GL \
      -sMIN_WEBGL_VERSION=2 -sMAX_WEBGL_VERSION=2 -sFULL_ES3=1 -sGL_ENABLE_GET_PROC_ADDRESS=1 \
      -sENVIRONMENT=web,worker,node -sMODULARIZE=1 -sEXPORT_ES6=1 --no-entry \
      -sINITIAL_MEMORY=268435456 -sALLOW_MEMORY_GROWTH=1 -sMAXIMUM_MEMORY=1610612736 -sSTACK_SIZE=4194304 /bridge/factory-check.cpp \
      -Wl,--whole-archive /out/tier0/tier0.a /out/native/vstdlib/vstdlib.a -Wl,--no-whole-archive \
      /out/native/interfaces/interfaces.a /out/native/tier2/tier2.a /out/tier1/tier1.a /out/mathlib/mathlib.a \
      /out/sdl/libSDL2.a "$@" -o factories.mjs
    cp /bridge/factory-run.mjs /bridge/runtime-modules.mjs /bridge/mount-files.mjs /bridge/factory-node.mjs /bridge/factory-worker.mjs /bridge/game-audio.mjs /bridge/game-controls.mjs /bridge/game-saves.mjs /bridge/room-worker.mjs .
    node /bridge/bind-modules.mjs
    timeout 90s node factory-node.mjs
  '
