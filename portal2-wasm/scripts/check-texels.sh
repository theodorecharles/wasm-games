#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p .work
dir=$(mktemp -d .work/texel-check.XXXXXXXX)
trap 'rm -f "$dir/check"; rmdir "$dir"' EXIT
"${CXX:-c++}" -std=c++17 -O2 -Wall -Wextra -Werror test/web-texels.cpp -o "$dir/check"
"$dir/check"
echo 'BGR, BGRA and BGRX checks passed'
