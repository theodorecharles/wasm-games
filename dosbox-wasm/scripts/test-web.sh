#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
framework_dir="${WASM_FRAMEWORK_DIR:-/home/ted/Development/wasm-game-framework}"
source_dir="${DOSBOX_SOURCE_CHECKOUT:-$repo_dir/.work/source}/vendor/dosbox"

if [[ "${DOSBOX_SKIP_BUILD:-0}" != "1" ]]; then
  EMSDK_DIR="${EMSDK_DIR:-/home/ted/emsdk}" \
  WASM_FRAMEWORK_DIR="$framework_dir" \
  "$repo_dir/scripts/build-web.sh"
fi

node --check "$repo_dir/web/dist/dosbox.js"
node --check "$repo_dir/web/dist/game-adapter.js"
node "$repo_dir/scripts/test-adapter.js" "$repo_dir/web/dist"
node "$repo_dir/scripts/test-recovery.js" "$repo_dir/web/dist"
node "$repo_dir/scripts/test-audio.js" "$repo_dir/web/dist/dosbox.js"
node "$repo_dir/scripts/test-save-edges.js" "$repo_dir/web/dist"
node "$repo_dir/scripts/test-session.js" "$repo_dir/web/dist"
node "$repo_dir/scripts/test-data-manifest.js" "$repo_dir/web/dist"
node "$repo_dir/scripts/test-canvas-listeners.js"
node "$repo_dir/scripts/test-native-interactive.js"
node "$repo_dir/scripts/test-native-counter.js"
node "$repo_dir/scripts/test-timing.js"
node "$repo_dir/scripts/test-native-runtime.js" "$repo_dir/web/dist"
node "$repo_dir/scripts/test-native-runtime.js" "$repo_dir/web/dist" --adapter-keyboard
node "$repo_dir/scripts/test-native-runtime.js" "$repo_dir/web/dist" --controller
node "$repo_dir/scripts/test-native-runtime.js" "$repo_dir/web/dist" --controller-mouse
node "$repo_dir/scripts/test-native-runtime.js" "$repo_dir/web/dist" --pointer
node "$repo_dir/scripts/test-native-runtime.js" "$repo_dir/web/dist" --files
if [[ "${DOSBOX_TEST_INSTALLED_GAMES:-0}" == "1" ]]; then
  for variant in jill1 jill2 jill3 jazz duke1 duke2 gta nfs simcity2000; do
    if [[ "$variant" == gta || "$variant" == nfs ]]; then
      node "$repo_dir/scripts/test-$variant-runtime.js" "$repo_dir/web/dist" "${DOSBOX_DATA_ROOT:-/home/ted/wasm-game-data/dosbox}"
      if [[ "$variant" == nfs ]]; then
        node "$repo_dir/scripts/test-nfs-runtime.js" "$repo_dir/web/dist" "${DOSBOX_DATA_ROOT:-/home/ted/wasm-game-data/dosbox}" --pointer
      fi
      continue
    fi
    timeout 45s node "$repo_dir/scripts/test-installed-runtime.js" \
      "$repo_dir/web/dist" "$variant" "${DOSBOX_DATA_ROOT:-/home/ted/wasm-game-data/dosbox}" 20000
  done
fi
if command -v wasm-validate >/dev/null 2>&1; then
  wasm-validate "$repo_dir/web/dist/dosbox.wasm"
elif command -v wasm-opt >/dev/null 2>&1; then
  wasm-opt "$repo_dir/web/dist/dosbox.wasm" --validate -o /dev/null
else
  node -e 'new WebAssembly.Module(require("fs").readFileSync(process.argv[1]))' \
    "$repo_dir/web/dist/dosbox.wasm"
fi
jq -e '.variants | keys == ["duke1", "duke2", "gta", "jazz", "jill1", "jill2", "jill3", "nfs", "simcity2000"]' "$repo_dir/web/dist/wasm-game.json" >/dev/null
jq -e '.variants | {jill1: (.jill1.files | length), jill2: (.jill2.files | length), jill3: (.jill3.files | length), jazz: (.jazz.files | length), duke1: (.duke1.files | length), duke2: (.duke2.files | length), gta: (.gta.files | length), nfs: (.nfs.files | length), simcity2000: (.simcity2000.files | length)} == {jill1: 28, jill2: 27, jill3: 34, jazz: 66, duke1: 55, duke2: 7, gta: 89, nfs: 360, simcity2000: 30}' "$repo_dir/web/dist/wasm-game-data.json" >/dev/null
jq -e '.controller.mode == "wasdMouse" and .persistence.root == "/persistent/dosbox/{variant}"' \
  "$repo_dir/web/dist/wasm-game.json" >/dev/null

for forbidden in index.html service-worker.js manifest.webmanifest wasm-game-framework.js wasm-game-framework.css; do
  test ! -e "$repo_dir/web/$forbidden"
done
cmp "$framework_dir/dist/wasm-game-framework.js" "$repo_dir/web/dist/shared-shell/wasm-game-framework.js"
cmp "$framework_dir/dist/wasm-game-bootstrap.js" "$repo_dir/web/dist/shared-shell/wasm-game-bootstrap.js"

proprietary_pattern='\.(jn[123]|sha|vcl|ddt|dma|dem|mac|epc|0sc|0fn|mus|int|dn1|cmp|f[1-5]|rat|fon|fxt|gry|raw|sdt|qfs|inv|fsh|tgv|asf|cfm|pdn|pbs|fmm|rpl|sc2|scn|bnk)$|(^|/)(JILL[123]?|JAZZ|DN1|NUKEM2|TNFS|SC2000)\.EXE$|(^|/)GTA\.BAT$'
if git -C "$repo_dir" ls-files | grep -Ei "$proprietary_pattern"; then
  printf 'A proprietary DOS game file is tracked.\n' >&2
  exit 1
fi
if find "$repo_dir/web/dist" -type f | grep -Ei "$proprietary_pattern"; then
  printf 'A proprietary DOS game file entered the web build.\n' >&2
  exit 1
fi
rg -q 'case SDLK_w: event.key.keysym.sym = SDLK_UP' "$source_dir/src/gui/sdlmain.cpp"
rg -Fq 'emscripten_sleep(1)' "$source_dir/src/dosbox.cpp"
rg -q 'QueueWasmControllerEvent' "$source_dir/src/gui/sdlmain.cpp"
rg -q 'DOSBox_WasmAudioCallbacks' "$source_dir/src/hardware/mixer.cpp"
rg -q 'sASYNCIFY=1' "$repo_dir/scripts/build-web.sh"
rg -q 'IDBFS' "$repo_dir/web/dist/dosbox.js"
rg -q 'createDosBoxModule' "$repo_dir/web/dist/dosbox.js"

WASM_FRAMEWORK_DIR="$framework_dir" "$repo_dir/scripts/test-static.sh"
git -C "$repo_dir" diff --check -- . ':(exclude)patches/*.patch'
printf 'DOSBox native build, framework 0.9.6, IDBFS, keyboard/mouse, audio/canvas, HTTP, and game-data checks passed.\n'
