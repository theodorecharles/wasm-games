#!/usr/bin/env bash
# Offline-only Linux i386 server build. Never touch the browser working tree.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
state="$HOME/.local/state/wasm-game-recovery"
src="${COD2_NATIVE_SOURCE:-$state/cod2-build/source}"
out="${COD2_NATIVE_BUILD:-$state/cod2-preview-server}"
sdl="${COD2_NATIVE_SDL2:-$state/rtcw-dec11/clean/MP/code/libs/linux32/libSDL2-2.0.so.0.18.0}"
commit="$(node -p "require('$here/../source-lock.json').reconstruction.baselineCommit")"
export GIT_NO_LAZY_FETCH=1
git -C "$src" cat-file -e "$commit^{commit}"
printf '%s  %s\n' 0b9f14873de009127a469f388bea6bc9a29ad4e998c5eebe0d511a5af3d5120a "$sdl" | sha256sum -c -
mkdir -p "$out"
scratch="$(mktemp -d "$out/native-build.XXXXXXXX")"
trap 'rm -rf -- "$scratch"' EXIT
mkdir -p "$scratch/source" "$scratch/lib"
git -C "$src" archive "$commit" | tar -x -C "$scratch/source"
(
  cd "$scratch/source"
  git apply --check "$here/native-linux.patch"
  git apply "$here/native-linux.patch"
  git apply "$here/../games/cod2-mp/patches/shared-slide-limit.patch"
  git apply "$here/../games/cod2-mp/patches/shared-script-vm.patch"
  cp "$here/preview-roster.h" src/PC/server_mp/
)
cp "$sdl" "$scratch/lib/libSDL2-2.0.so.0"
ln -s libSDL2-2.0.so.0 "$scratch/lib/libSDL2.so"
cmake -S "$scratch/source" -B "$scratch/build" -G Ninja \
  -DCOD2_FEATURE_CFLAGS=-std=gnu11 \
  -DCMAKE_EXE_LINKER_FLAGS="-L$scratch/lib -Wl,-rpath-link,$scratch/lib"
cmake --build "$scratch/build" --target cod2_lnxded --parallel "${JOBS:-3}"
readelf -h "$scratch/build/cod2_lnxded" | grep 'ELF32'
readelf -d "$scratch/build/cod2_lnxded" | grep 'libSDL2-2.0.so.0'
mkdir -p "$out/package"
install -m755 "$scratch/build/cod2_lnxded" "$out/package/cod2_lnxded"
install -m644 "$scratch/lib/libSDL2-2.0.so.0" "$out/package/libSDL2-2.0.so.0"
(cd "$out/package" && sha256sum cod2_lnxded libSDL2-2.0.so.0 > SHA256SUMS && cat SHA256SUMS)
