#!/usr/bin/env bash
# Build the Ogg/Vorbis reader used by the original CrySoundSystem music stream.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
if test -x .work/sdk/emscripten/emcc; then
  export EM_CONFIG="$PWD/.work/sdk/.emscripten" PATH="$PWD/.work/sdk/emscripten:$PATH"
fi
mkdir -p .work/deps .work/music
cd .work/deps
fetch_audio_lib(){
  local project=$1 version=$2 checksum=$3
  local archive="lib$project-$version.zip"
  if ! test -f "$archive"; then
    curl -fsSL "https://github.com/xiph/$project/releases/download/v$version/$archive" -o "$archive.tmp"
    mv "$archive.tmp" "$archive"
  fi
  echo "$checksum  $archive" |sha256sum -c -
  if ! test -d "lib$project-$version"; then bsdtar -xf "$archive"; fi
}
fetch_audio_lib ogg 1.3.5 fd4e5ba7e93b84b3ec41cdf01494cc586ef6e912b313dbab25512dd02665dfaf
fetch_audio_lib vorbis 1.3.7 57c8bc92d2741934b8dc939af49c2639edc44b8879cba2ec14ad3189e2814582
ogg=$PWD/libogg-1.3.5
vorbis=$PWD/libvorbis-1.3.7
sed -E 's/@INCLUDE_[A-Z_]+@/1/g;s/@USIZE([0-9]+)@/uint\1_t/g;s/@SIZE([0-9]+)@/int\1_t/g' \
  "$ogg/include/ogg/config_types.h.in" > "$ogg/include/ogg/config_types.h"
cd ../music
printf '%s\n' "$ogg"/src/{bitwise,framing}.c "$vorbis"/lib/{analysis,bitrate,block,codebook,envelope,floor0,floor1,info,lookup,lpc,lsp,mapping0,mdct,psy,registry,res0,sharedbook,smallft,synthesis,vorbisfile,window}.c | \
  xargs -n1 -P8 emcc -pthread -O2 -w -I"$ogg/include" -I"$vorbis/include" -I"$vorbis/lib" -c
emar rcs vorbis.a ./*.o
