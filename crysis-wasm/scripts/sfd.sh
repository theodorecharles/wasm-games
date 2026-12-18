#!/usr/bin/env bash
# Private source media stays on the client. Build a narrow, local-file decoder.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
root=$PWD
if test -x .work/sdk/emscripten/emcc; then
  export EM_CONFIG="$root/.work/sdk/.emscripten" PATH="$root/.work/sdk/emscripten:$PATH"
fi
mkdir -p .work/{sfd,runtime}
cd .work/sfd
pkg=ffmpeg-9.1
sha=1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433
if ! test -f "$pkg.tar.xz"; then
  curl -fsSL --retry 2 "https://ffmpeg.org/releases/$pkg.tar.xz" -o "$pkg.tar.xz.tmp"
  mv "$pkg.tar.xz.tmp" "$pkg.tar.xz"
fi
echo "$sha  $pkg.tar.xz" | sha256sum -c -
if ! test -d "$pkg"; then tar -xJf "$pkg.tar.xz"; fi
cd "$pkg"
if [[ ! -f ffbuild/config.mak || "$root/scripts/sfd.sh" -nt ffbuild/config.mak ]]; then
  ./configure --enable-cross-compile --target-os=none --arch=wasm32 \
    --cc=emcc --cxx=em++ --ar=emar --nm=emnm --ranlib=emranlib --strip=emstrip \
    --enable-static --disable-shared --disable-asm --disable-autodetect \
    --disable-programs --disable-doc --disable-debug --disable-network \
    --disable-pthreads --disable-w32threads --disable-os2threads --disable-runtime-cpudetect \
    --disable-avdevice --disable-avfilter --disable-swresample --disable-swscale \
    --disable-everything --enable-demuxer=mpegps --enable-decoder=mpeg1video,adpcm_adx \
    --enable-parser=mpegvideo,adx --enable-small --extra-cflags=-O2
fi
make -j"${JOBS:-6}" libavformat/libavformat.a libavcodec/libavcodec.a libavutil/libavutil.a
if [[ "${1:-}" == "--libraries" ]]; then exit 0; fi
out="$root/.work/runtime"
emcc -O2 -I. "$root/platform/sfd.c" libavformat/libavformat.a libavcodec/libavcodec.a libavutil/libavutil.a \
  --no-entry -sMODULARIZE=1 -sEXPORT_ES6=1 -sEXPORT_NAME=createSfd -sENVIRONMENT=worker \
  -sSTACK_SIZE=1048576 -sALLOW_MEMORY_GROWTH=1 -sMAXIMUM_MEMORY=134217728 \
  -sEXPORTED_RUNTIME_METHODS=HEAPU8,HEAP32 -o "$out/sfd.mjs"
printf '\n// FFmpeg 9.1, LGPL 2.1 or later. https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz\n' >> "$out/sfd.mjs"
sed 's,^,// ,' COPYING.LGPLv2.1 >> "$out/sfd.mjs"
