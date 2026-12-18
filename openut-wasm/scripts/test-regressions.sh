#!/usr/bin/env bash
set -euo pipefail
# Run inside the pinned Emscripten image, with openut-wasm mounted at /work.
cd /work
source_dir="${1:?prepared source directory required}"
build_dir="${2:?compiled build directory required}"
case "$source_dir:$build_dir" in .work/*:.work/*) ;; *) exit 2 ;; esac

node --test tests/adapter.test.js tests/validator.test.mjs
node tests/runtime-smoke.cjs "$build_dir"
em++ tests/browser-controls.cpp -std=c++20 -fexceptions -sDISABLE_EXCEPTION_CATCHING=0 -o .work/controls-regression.js
node .work/controls-regression.js

# Preserve selector order across the 64-bit desktop and Wasm32.
widgets="$source_dir/SurrealWidgets"
em++ tests/theme-selectors.cpp "$widgets/src/core/theme_stylesheet_document.cpp" \
  "$widgets/src/core/theme_stylesheet_tokenizer.cpp" -I"$widgets/src/core" -I"$widgets/include" \
  -std=c++20 -O3 -DNDEBUG -fexceptions -sDISABLE_EXCEPTION_CATCHING=0 -sENVIRONMENT=node \
  -sASSERTIONS=1 -sEXIT_RUNTIME=1 -o .work/theme-selectors.js
node .work/theme-selectors.js

em++ tests/aligned-allocation.cpp -I"$source_dir/SurrealEngine" \
  -std=c++20 -fexceptions -sDISABLE_EXCEPTION_CATCHING=0 -o .work/aligned-regression.js
node .work/aligned-regression.js

link_args=( -I"$source_dir/SurrealEngine" -I"$source_dir/SurrealEngine/Package" -I"$source_dir/Thirdparty" \
  -I"$source_dir/SurrealWidgets/include" -std=c++20 -fexceptions \
  -sDISABLE_EXCEPTION_CATCHING=0 -sUSE_SDL=2 -sUSE_WEBGL2=1 -sMAX_WEBGL_VERSION=2 \
  -sALLOW_MEMORY_GROWTH=1 -sSTACK_SIZE=2097152 -lopenal )
libraries=( "$build_dir/libSurrealCommon.a" "$build_dir/SurrealWidgets/libsurrealwidgets.a" \
  "$build_dir/libSurrealVideo.a" "$build_dir/Thirdparty/openmpt/libopenmpt.a" )
em++ tests/ini-roundtrip.cpp "${link_args[@]}" "${libraries[@]}" -o .work/ini-regression.js
node .work/ini-regression.js

# Use the same regression and engine libraries with the original INI writer.
# It must reproduce the browser's bracket-index conversion failure.
git -c safe.directory="/work/$source_dir" -C "$source_dir" show HEAD:SurrealEngine/Package/IniFile.cpp > .work/ini-original.cpp
em++ tests/ini-roundtrip.cpp .work/ini-original.cpp "${link_args[@]}" "${libraries[@]}" -o .work/ini-negative.js
if node .work/ini-negative.js > .work/ini-negative.log 2>&1; then
  echo 'Original INI writer unexpectedly passed' >&2
  exit 1
fi
grep -F 'stoi: no conversion (value = [0])' .work/ini-negative.log
echo 'Allocation and INI regression checks passed; original INI writer reproduced the failure.'
