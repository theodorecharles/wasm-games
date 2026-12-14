#!/usr/bin/env bash
# Requires Emscripten, Ninja, CMake and a scratch directory outside the checkout.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "${1:?Pass the build directory}"
cd "$1"
checkout() {
    local dir=$1 repo=$2 revision=$3
    if [[ ! -d "$dir/.git" ]]; then
        git init --quiet "$dir"
        git -C "$dir" fetch --quiet --depth=1 "https://github.com/KhronosGroup/$repo.git" "$revision"
        git -C "$dir" checkout --quiet --detach FETCH_HEAD
    fi
    test "$(git -C "$dir" rev-parse HEAD)" = "$revision"
    git -C "$dir" diff --exit-code HEAD
}
checkout opt SPIRV-Tools ef96ed763b43b59b33b31b362f09a02b729fa1c9
checkout opt/external/spirv-headers SPIRV-Headers 496543121ce6419f23d6fa5d7194ba66c36212d2
emcmake cmake -S opt -B wasm -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_CXX_FLAGS_RELEASE="-O2 -DNDEBUG" -DSPIRV_SKIP_TESTS=ON \
    -DSPIRV_SKIP_EXECUTABLES=ON -DSPIRV_WERROR=OFF -DSPIRV_TOOLS_BUILD_STATIC=ON
cmake --build wasm --parallel "${JOBS:-6}" --target SPIRV-Tools-opt SPIRV-Tools-static
em++ -O2 -DNDEBUG --no-entry "$here/inline.cpp" -Iopt/include -Iopt/external/spirv-headers/include \
    wasm/source/opt/libSPIRV-Tools-opt.a wasm/source/libSPIRV-Tools.a \
    -sMODULARIZE=1 -sEXPORT_ES6=1 -sENVIRONMENT=worker,node -sFILESYSTEM=0 \
    -sSTACK_SIZE=2097152 -sALLOW_MEMORY_GROWTH=1 -sMAXIMUM_MEMORY=268435456 \
    -sEXPORTED_FUNCTIONS=_reserve_input,_optimize,_result -sEXPORTED_RUNTIME_METHODS=HEAPU8 \
    -o inline.mjs
cp opt/LICENSE SPIRV-Tools-LICENSE.txt
cp opt/external/spirv-headers/LICENSE SPIRV-Headers-LICENSE.txt
