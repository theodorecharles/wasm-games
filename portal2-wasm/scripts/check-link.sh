#!/usr/bin/env bash
# Strict main-module link. Never serve the intermediate WASM left by a failed
# JS link. A passing link still needs a real launcher and gameplay checks.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
out=.work/compile
[[ $(df -B1 --output=avail . | tail -1) -gt 268435456000 ]] || { echo 'Low space' >&2; exit 1; }
exec 9>"$out/build.lock"
flock -n 9 || { echo 'Another compiler is using this output tree' >&2; exit 1; }
modules=()
runtime=$(node scripts/runtime-list.mjs)
while read -r name; do
  modules+=("native/$name/$name.wasm")
done <<<"$runtime"
for file in sdl/libSDL2.a tier0/tier0.a tier1/tier1.a mathlib/mathlib.a native/vstdlib/vstdlib.a \
  native/interfaces/interfaces.a "${modules[@]}"; do
  [[ -s "$out/$file" ]] || { echo "Missing $file" >&2; exit 1; }
done
docker=(docker)
if ! docker info >/dev/null 2>&1; then docker=(sudo -n docker); fi
image=$("${docker[@]}" image inspect emscripten/emsdk:4.0.23 --format '{{.Id}}')
runtime="$out/launcher"
mkdir -p "$runtime"
rm -f -- "$runtime/linked.sha256"
tmp=$(mktemp -d "$runtime/link-XXXXXXXX")
trap 'rm -f -- "$tmp"/check.{wasm,mjs}; rmdir -- "$tmp"' EXIT
sdk="$out/pic-${image#sha256:}"
mkdir -p "$sdk"
status=0
"${docker[@]}" run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory=6g --cpus=5 -e HOME=/tmp -e EMCC_CORES=4 -e BINARYEN_CORES=4 \
  --mount "type=bind,src=$PWD/$out,dst=/out,readonly" \
  --mount "type=bind,src=$PWD/$sdk,dst=/emsdk/upstream/emscripten/cache/sysroot/lib/wasm32-emscripten/pic" \
  --mount "type=bind,src=$PWD/native,dst=/bridge,readonly" \
  --mount "type=bind,src=$PWD/$tmp,dst=/link" -w /out "$image" \
  em++ -pthread -msimd128 -O1 -sMAIN_MODULE=2 -sERROR_ON_UNDEFINED_SYMBOLS=1 \
    -sMIN_WEBGL_VERSION=2 -sMAX_WEBGL_VERSION=2 -sFULL_ES3=1 -sGL_ENABLE_GET_PROC_ADDRESS=1 \
    -sENVIRONMENT=web,worker -sMODULARIZE=1 -sEXPORT_ES6=1 --no-entry --js-library /bridge/web-video.js \
    -Wl,--whole-archive tier0/tier0.a native/vstdlib/vstdlib.a -Wl,--no-whole-archive \
    native/interfaces/interfaces.a tier1/tier1.a mathlib/mathlib.a sdl/libSDL2.a \
    "${modules[@]}" \
    -o /link/check.mjs >"$runtime/link.log" 2>&1 || status=$?
sed -nE 's/^error: undefined symbol: ([^ ]+) .*/\1/p' "$runtime/link.log" | sort -u > "$runtime/needs.txt"
if (( status )); then
  grep -m6 'error:' "$runtime/link.log" | cut -c1-180 || tail -5 "$runtime/link.log"
  echo "$(wc -l <"$runtime/needs.txt") unresolved names. See $runtime/link.log" >&2
  exit "$status"
fi
[[ -s "$tmp/check.mjs" && -s "$tmp/check.wasm" && ! -s "$runtime/needs.txt" ]]
node -e 'new WebAssembly.Module(require("node:fs").readFileSync(process.argv[1]))' "$tmp/check.wasm"
(cd "$out" && sha256sum "${modules[@]}") > "$runtime/linked.sha256"
echo 'Strict import check passed. Launcher and gameplay checks are separate.'
