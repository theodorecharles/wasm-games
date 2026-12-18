#!/usr/bin/env bash
# Build a single library from the pinned, local third-party tree.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
base=${PORTAL2_THIRDPARTY:-"$HOME/.local/share/source-wasm/portal-side-63f8364-20260912/source/thirdparty"}
[[ $(git -C "$base" rev-parse HEAD) == c5b901ecef515ea068fa8b8a19ca5cd5353905cb ]]
case "${1:-sdl}" in
  sdl) project=SDL-src; out=.work/compile/sdl ;;
  freetype) project=freetype; out=.work/compile/freetype ;;
  *) exit 2 ;;
esac
[[ -z $(git -C "$base" status --porcelain --untracked-files=all -- "$project") ]]
[[ $(df -B1 --output=avail . | tail -1) -gt 268435456000 ]] || { echo 'Low space' >&2; exit 1; }
mkdir -p "$out"
exec 9>.work/compile/build.lock
flock -n 9 || { echo 'Another compiler is using this output tree' >&2; exit 1; }
docker=(docker)
if ! docker info >/dev/null 2>&1; then docker=(sudo -n docker); fi
"${docker[@]}" run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory=4g --cpus=5 -e HOME=/tmp -e EMCC_CORES=1 \
  -e PROJECT="$project" --mount "type=bind,src=$base/$project,dst=/${1:-sdl},readonly" \
  --mount "type=bind,src=$PWD/$out,dst=/out" -w /out emscripten/emsdk:4.0.23 sh -ec '
    if [ "$PROJECT" = freetype ]; then
      emcmake cmake -S /freetype -B /out -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
        -DFT_DISABLE_ZLIB=ON -DFT_DISABLE_BZIP2=ON -DFT_DISABLE_PNG=ON -DFT_DISABLE_HARFBUZZ=ON \
        -DFT_DISABLE_BROTLI=ON -DCMAKE_C_FLAGS="-pthread -fPIC" -DCMAKE_INSTALL_PREFIX=/out/dist
      cmake --build /out --parallel 5
      cmake --install /out
      test -s /out/dist/lib/libfreetype.a && test -s /out/dist/include/freetype2/ft2build.h
      exit
    fi
    emcmake cmake -S /sdl -B /out -DCMAKE_BUILD_TYPE=Release -DSDL_STATIC=ON -DSDL_SHARED=OFF \
      -DSDL_TEST=OFF -DHAVE_GCC_WERROR_DECLARATION_AFTER_STATEMENT=OFF \
      -DCMAKE_C_FLAGS="-pthread -fPIC" -DCMAKE_CXX_FLAGS="-pthread -fPIC"
    cmake --build /out --target SDL2-static --parallel 5
    test -s /out/libSDL2.a
  '
