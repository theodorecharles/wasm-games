#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
mkdir -p .work
tmp=$(mktemp -d .work/compile-XXXXXXXX)
trap 'rm -f -- "$tmp/check.o" "$tmp/map-check.wasm"; rmdir -- "$tmp"' EXIT
if command -v "${WASM_LD:-wasm-ld}" >/dev/null; then
  link=("${WASM_LD:-wasm-ld}")
elif command -v rustc >/dev/null; then
  host=$(rustc -vV | awk '/^host:/ {print $2}')
  link=("$(rustc --print sysroot)/lib/rustlib/$host/bin/rust-lld" -flavor wasm)
else
  echo 'Install wasm-ld or set WASM_LD to a WebAssembly linker.' >&2
  exit 1
fi
"${CLANG:-clang}" --target=wasm32-unknown-unknown -std=c11 -ffreestanding -Oz -Wall -Wextra -Werror -c native/map-check.c -o "$tmp/check.o"
"${link[@]}" --no-entry --export-memory --export=input --export=header_size --export=check \
  --strip-all "$tmp/check.o" -o "$tmp/map-check.wasm"
node -e 'new WebAssembly.Module(require("node:fs").readFileSync(process.argv[1]))' "$tmp/map-check.wasm"
mv "$tmp/map-check.wasm" .work/map-check.wasm
echo 'Built the single-player map checker (no playable engine).'
