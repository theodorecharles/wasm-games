#!/usr/bin/env bash
# Native ISO9660 and IOMAN checks only. No VM, media writer or network.
set -euo pipefail
umask 077
if (( $# < 2 )); then
  echo 'Usage: bash check-iso-directory.sh PATH_TO_PATCHED_PLAY PATH_TO_DIAGNOSTIC_ISO [...]' >&2
  exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
play=$(realpath "$1")
shift
source_root="${PS2_ISO_TEST_SOURCE:-$play/Source}"
fw="$play/deps/Framework"
temp=$(mktemp -d "${TMPDIR:-/tmp}/ps2-iso-check-XXXXXX")
trap 'rm -rf -- "$temp"' EXIT
flags=(-std=c++17 -Wall -Wextra -Wno-unused-parameter -Werror)
case "${PS2_ISO_TEST_MODE:-native}" in
  native) flags+=(-O2 -g0);;
  width32) flags+=(-O2 -g0 -m32 -D_FILE_OFFSET_BITS=64);;
  checked) flags+=(-O1 -g1 -fsanitize=address,undefined -fno-omit-frame-pointer -fno-sanitize-recover=all);;
  *) echo 'Unknown test mode.' >&2; exit 2;;
esac
# Select the identical short layer-probe path as the browser build.
nice -n 15 "${CXX:-g++}" "${flags[@]}" -D__EMSCRIPTEN__=1 -I"$source_root" -I"$play/Source" -I"$fw/include" \
  "$here/iso-directory-check.cpp" "$source_root/OpticalMedia.cpp" \
  "$source_root/ISO9660"/{ISO9660,DirectoryRecord,File,PathTable,PathTableRecord,VolumeDescriptor}.cpp \
  "$play/Source/iop/ioman/OpticalMediaDirectoryIterator.cpp" "$fw/src/Stream.cpp" -o "$temp/iso-test"
readelf -h "$temp/iso-test" | awk '/Class:/ {print $2}'
result=0
for image in "$@"; do
  printf 'Fixture %s\n' "${image##*/}"
  "$temp/iso-test" "$image" || result=$?
done
exit "$result"
