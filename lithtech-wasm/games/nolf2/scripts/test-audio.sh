#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
data="${WASM_GAME_DATA_ROOT:?Set WASM_GAME_DATA_ROOT to the private NOLF2 archive directory.}"
output="$(mktemp -d)"
trap 'rm -rf -- "$output"' EXIT
"${CXX:-c++}" -std=c++17 -O2 tests/audio-codec.cpp -o "$output/codec"
"$output/codec"
"${CXX:-c++}" -std=c++17 -O2 tests/music.cpp ../nolf/native/lith_rez.cpp -o "$output/music"
"$output/music" "$data"
