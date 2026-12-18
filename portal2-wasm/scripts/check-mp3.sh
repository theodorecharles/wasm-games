#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
dir=$(mktemp -d .work/mp3-check.XXXXXXXX)
trap 'rm -f "$dir/check"; rmdir "$dir"' EXIT
"${CXX:-c++}" -std=c++17 -O2 -I.work/source/public -I.work/compile/overlay -Inative test/mp3-stream.cpp -o "$dir/check"
for channels in 1 2; do
  for hz in 22050 44100; do
    ffmpeg -v error -f lavfi -i "sine=frequency=431:duration=2:sample_rate=$hz" -ac "$channels" \
      -c:a libmp3lame -b:a 96k -id3v2_version 0 -write_xing 0 -f mp3 pipe:1 | "$dir/check" "$channels" "$hz"
  done
done
