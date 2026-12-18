#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -s "$root/../../shared/lith-browser.mjs" ]]; then
  install -m 644 "$root/../../shared/lith-browser.mjs" "$root/web/lith-browser.mjs"
fi
test -s "$root/web/lith-browser.mjs"
image="${1:-nolf2-wasm-wasm:dev}"
for part in nolf2_engine.js nolf2_engine.wasm libobject.so; do
  if [[ ! -s "${root}/web/${part}" ]]; then
    echo "Missing ${part}. Run npm run build:web to stage the native engine." >&2
    exit 1
  fi
done
node "$root/test/engine-contract.test.js" "$root/web"
framework_root="${WASM_GAME_FRAMEWORK_ROOT:-}"
if [[ -n "${framework_root}" && -x "${framework_root}/scripts/build-static-image.sh" ]]; then
  "${framework_root}/scripts/build-static-image.sh" "${root}/web" "${image}"
  exit 0
fi
echo "Building ${image} from Dockerfile (expects wasm-game-framework:0.9.6 or WASM_GAME_FRAMEWORK_IMAGE)"
docker build --build-arg "FRAMEWORK_IMAGE=${WASM_GAME_FRAMEWORK_IMAGE:-wasm-game-framework:0.9.6}" --tag "${image}" "${root}"
