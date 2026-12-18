#!/usr/bin/env bash
# After VARIANT=snes ./scripts/build-native-core.sh, with em++ on PATH.
set -euo pipefail
repo="$(cd "$(dirname "$0")/../.." && pwd)"
bs="${BSNES_SOURCE:-$repo/vendor/bsnes-jg}"
archive="${BSNES_ARCHIVE:-$repo/build/core/snes/libbsnes-jg.a}"
tmp="$(mktemp -d)"
trap 'rm -r -- "$tmp"' EXIT
mkdir -p "$tmp"/{original,optimized}/src/processor
for variant in original optimized; do
    cp "$bs"/src/{cpu.cpp,cpu.hpp,ppu.cpp,ppu.hpp} "$tmp/$variant/src/"
    cp "$bs"/src/processor/wdc65816.{cpp,hpp} "$tmp/$variant/src/processor/"
done
extension="$repo/patches/bsnes-jg/0004-visible-scanline.patch"
if git -C "$tmp/optimized" apply --reverse --check "$extension" 2>/dev/null; then
    for variant in original optimized; do
        git -C "$tmp/$variant" apply --reverse "$extension"
    done
fi
for patch_file in "$repo"/patches/bsnes-jg/000[23]-*.patch; do
    if git -C "$tmp/optimized" apply --reverse --check "$patch_file" 2>/dev/null; then
        git -C "$tmp/original" apply --reverse "$patch_file"
    else
        git -C "$tmp/optimized" apply "$patch_file"
    fi
done
git -C "$tmp/optimized" apply "$extension"
for variant in original optimized; do
    src="$tmp/$variant/src"
    # Match the pinned Makefile for the baseline. Whole-program optimization
    # of the upstream unrolled PPU consumes extreme memory even in a fixture.
    optimize=(-O2)
    link=()
    if test "$variant" = optimized; then
        optimize=(-O3 -flto -msimd128)
        link=(-flto -msimd128)
    fi
    compile=(-I"$src" -I"$bs/src" -I"$bs/src/processor" -I"$bs/deps" -I"$bs/deps/libsamplerate")
    for unit in ppu cpu processor/wdc65816; do
        em++ "${optimize[@]}" -fPIC -std=c++11 "${compile[@]}" \
            -c "$src/$unit.cpp" -o "$tmp/$variant/${unit##*/}.o"
    done
    em++ -O3 "${link[@]}" -sASYNCIFY=1 -sALLOW_MEMORY_GROWTH=1 -sENVIRONMENT=node -sSTACK_OVERFLOW_CHECK=1 \
        "${compile[@]}" "$repo/test/native/snes-scanlines.cpp" "$tmp/$variant"/*.o "$archive" -o "$tmp/$variant.cjs"
    node "$tmp/$variant.cjs" >"$tmp/$variant.txt"
    test "$(grep -c '^flags=' "$tmp/$variant.txt")" -eq 1280
    test "$(grep -c '^mode=' "$tmp/$variant.txt")" -eq 32
done
diff -u "$tmp"/{original,optimized}.txt
echo "Matched 256 CPU opcodes in five modes and 32 PPU fields."
grep '^mode=' "$tmp/optimized.txt"
