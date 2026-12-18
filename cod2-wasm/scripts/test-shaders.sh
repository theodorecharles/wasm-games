#!/usr/bin/env bash
# Offline shader check. Requires the patched tree, GL4ES sources and Mesa EGL/GLES2.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source_dir="${COD2_WASM_SOURCE_DIR:-$root/.work/source}"
archive="${COD2_GL4ES_LIBRARY:-$root/../idtech3-wasm/.sources/gl4es/build/rtcw-webgl/lib/libGL.a}"
gl="${COD2_GL4ES_SOURCE_DIR:-$(dirname "$archive")/..}"
[[ -f "$source_dir/src/Mac/DirectX_9/D3DXShader.c" && -f "$gl/src/gl/arbconverter.c" ]] || {
    echo 'Set COD2_WASM_SOURCE_DIR and COD2_GL4ES_SOURCE_DIR to the prepared source trees.' >&2
    exit 1
}
work="$(mktemp -d -t cod2-shaders.XXXXXXXX)"
trap 'rm -rf -- "$work"' EXIT
cc="${CC:-cc}"
test="$root/scripts/test-shaders.c"
# Use the host's 64-bit structure layouts to test the browser-only shader code.
"$cc" -std=gnu11 -ffunction-sections -fdata-sections -DCOD2_X64=1 -DCOD2_DOWNSTREAM_WASM=1 \
    -Wno-attributes -Wno-incompatible-pointer-types -I"$root" -I"$source_dir/src" -I"$source_dir/src/headers" \
    -DTEST_D3DX -c "$test" -o "$work/d3dx.o"
"$cc" -std=gnu11 -DNOEGL -DNOX11 -I"$gl/include" -I"$gl/src" -DTEST_GL4ES \
    -r "$test" "$gl"/src/gl/{arbconverter,arbgenerator,arbhelper,arbparser,preproc,shaderconv,shader_hacks,string_utils}.c \
    -o "$work/translate.o"
"$cc" -std=gnu11 -Wall -Wextra -Werror -Wl,--gc-sections "$test" "$work/d3dx.o" "$work/translate.o" \
    -o "$work/check" -lEGL -lGLESv2 -lm
EGL_PLATFORM=surfaceless LIBGL_ALWAYS_SOFTWARE=1 MESA_SHADER_CACHE_DISABLE=1 LP_NUM_THREADS=1 "$work/check"
