#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -s "$root/../../shared/lith-browser.mjs" ]]; then
  install -m 644 "$root/../../shared/lith-browser.mjs" "$root/web/lith-browser.mjs"
fi
test -s "$root/web/lith-browser.mjs"
if ! command -v emcc >/dev/null 2>&1; then
  emsdk_dir="${EMSDK_DIR:-${EMSDK:-${HOME}/emsdk}}"
  if [[ -f "${emsdk_dir}/emsdk_env.sh" ]]; then
    # shellcheck source=/dev/null
    source "${emsdk_dir}/emsdk_env.sh" >/dev/null
  fi
fi
if ! command -v emcmake >/dev/null 2>&1; then
  echo "Activate Emscripten first, or set EMSDK_DIR." >&2
  exit 1
fi
build="${root}/build-web"
emcmake cmake -S "${root}/native" -B "${build}" -DCMAKE_BUILD_TYPE=Release \
  -DNOLF_SOURCE="${NOLF_SOURCE:-$root/vendor/lithtech}"
cmake --build "${build}" --parallel "${NOLF_BUILD_JOBS:-1}"
for file in nolf-game.mjs nolf-game.wasm; do
  test -s "${build}/dist/$file"
done
cp -f "${build}"/dist/nolf-game.{mjs,wasm} "${root}/web/"
echo "NOLF game module staged under web/"
