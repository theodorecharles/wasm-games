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
output="${NOLF2_BUILD_OUTPUT:-${XDG_CACHE_HOME:-$HOME/.cache}/nolf2-engine}"
"$root/scripts/build-engine-web.sh" "$output"
node "$root/test/engine-contract.test.js" "$output/build-web/dist"
for part in nolf2_engine.js nolf2_engine.wasm libobject.so; do
  install -m 644 "$output/build-web/dist/$part" "$root/web/$part"
done
