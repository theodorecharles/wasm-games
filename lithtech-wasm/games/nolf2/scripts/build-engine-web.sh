#!/usr/bin/env bash
# Build the full Jupiter client/server into the private output directory.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
output="${1:?Usage: build-engine-web.sh PRIVATE_OUTPUT_DIRECTORY}"
mkdir -p "$output"
output="$(cd "$output" && pwd)"
source_root="$output/lithtech"
pin=0eab18289bed72879eddb648d3311075b108cf46
command -v emcmake >/dev/null
emcc --version | head -1
(cd "$root/patches" && sha256sum -c SHA256SUMS)
if [[ ! -e "$source_root" ]]; then
  git clone --no-checkout https://github.com/theodorecharles/lithtech.git "$source_root"
  git -C "$source_root" checkout --detach "$pin"
  while IFS= read -r patch; do
    [[ -z "$patch" || "$patch" == \#* ]] && continue
    git -C "$source_root" apply --check "$root/patches/$patch"
    git -C "$source_root" apply "$root/patches/$patch"
  done < "$root/patches/series"
  git -C "$source_root" diff --binary --src-prefix=a/ --dst-prefix=b/ > "$output/applied-engine.patch"
  cp "$root/patches/SHA256SUMS" "$output/applied-patch-hashes"
fi
[[ "$(git -C "$source_root" rev-parse HEAD)" == "$pin" ]]
[[ "$(git -C "$source_root" remote get-url origin)" == 'https://github.com/theodorecharles/lithtech.git' ]]
cmp "$root/patches/SHA256SUMS" "$output/applied-patch-hashes"
git -C "$source_root" diff --binary --src-prefix=a/ --dst-prefix=b/ | cmp - "$output/applied-engine.patch"
emcmake cmake -S "$root/port" -B "$output/build-web" -DLT="$source_root" -DCMAKE_BUILD_TYPE=Release
cmake --build "$output/build-web" --target nolf2_engine -j"${NOLF2_BUILD_JOBS:-2}"
sha256sum "$output/build-web/dist/nolf2_engine.js" "$output/build-web/dist/nolf2_engine.wasm" \
  "$output/build-web/dist/libobject.so"
