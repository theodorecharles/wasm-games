#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
out=.work/compile
talker="${PORTAL2_STEAMAPPS:-$HOME/.local/share/Steam/steamapps}/common/Portal 2/portal2/scripts/talker"
[[ $(df -B1 --output=avail . | tail -1) -gt 268435456000 ]] || { echo 'Low space' >&2; exit 1; }
mkdir -p "$out/dialogue"
docker=(docker)
if ! docker info >/dev/null 2>&1; then docker=(sudo -n docker); fi
"${docker[@]}" run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory=3g --cpus=4 -e HOME=/tmp -e EMCC_CORES=3 \
  --mount "type=bind,src=$PWD/$out,dst=/out,readonly" \
  --mount "type=bind,src=$PWD/$out/dialogue,dst=/test" \
  --mount "type=bind,src=$PWD/.work/source,dst=/src,readonly" \
  --mount "type=bind,src=$PWD/native,dst=/bridge,readonly" \
  --mount "type=bind,src=$PWD/scripts,dst=/build,readonly" \
  --mount "type=bind,src=$talker,dst=/talker,readonly" \
  -w /src emscripten/emsdk:4.0.23 sh -ec '
    flags=$(PYTHONPATH=/build python3 -B -c "from compile_flags import options_for; print(*options_for(\"server\"))")
    set --
    for file in response_rules response_criteria eggbot ballbot; do
      set -- "$@" --embed-file "/talker/$file.txt@/scripts/talker/$file.txt"
    done
    em++ $flags /bridge/response-check.cpp "$@" /out/native/tier2/tier2.a /out/native/vstdlib/vstdlib.a \
      /out/native/interfaces/interfaces.a /out/tier1/tier1.a /out/tier0/tier0.a /out/mathlib/mathlib.a \
      -sMODULARIZE=1 -sEXPORT_ES6=1 -sENVIRONMENT=node -sEXIT_RUNTIME=1 -o /test/dialogue.mjs
    node --input-type=module -e "await (await import(\"/test/dialogue.mjs\")).default()"
  '
