#!/usr/bin/env bash
# Rebuild from the local CE2 source. No game files are downloaded or served.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
if test -x .work/sdk/emscripten/emcc; then
  export EM_CONFIG="$PWD/.work/sdk/.emscripten" PATH="$PWD/.work/sdk/emscripten:$PATH"
fi
command -v em++ >/dev/null
python3 scripts/stage.py
if [[ ! -e .work/mojo/mojo.a || scripts/mojo.sh -nt .work/mojo/mojo.a ]]; then bash scripts/mojo.sh; fi
if [[ ! -e .work/vkd/vkd.a || scripts/vkd.sh -nt .work/vkd/vkd.a ]]; then bash scripts/vkd.sh; fi
if [[ ! -e .work/music/vorbis.a || scripts/vorbis.sh -nt .work/music/vorbis.a ]]; then bash scripts/vorbis.sh; fi
python3 scripts/compile.py -j "${JOBS:-12}"
bash scripts/audio.sh
python3 scripts/flash.py
bash scripts/sfd.sh
python3 scripts/link.py
node test/asset-cache.mjs
node test/isolated.mjs
sha256sum .work/runtime/{crysis,hlsl}.wasm
