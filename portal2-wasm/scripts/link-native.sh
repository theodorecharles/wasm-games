#!/usr/bin/env bash
# Standalone dynamic modules are an intermediate product. Each library still
# needs its real imports resolved and its startup sequence exercised.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
out=.work/compile
[[ $(df -B1 --output=avail . | tail -1) -gt 268435456000 ]] || { echo 'Low space' >&2; exit 1; }
exec 9>"$out/build.lock"
flock -n 9 || { echo 'Another compiler is using this output tree' >&2; exit 1; }
runtime=$(node scripts/runtime-list.mjs)
if [[ $# -eq 0 ]]; then
  mapfile -t all <<<"$runtime"
  set -- "${all[@]}"
fi
if [[ "${!#}" == systems ]]; then
  systems=$(node scripts/runtime-list.mjs systems)
  mapfile -t support <<<"$systems"
  set -- "${@:1:$#-1}" "${support[@]}"
fi
for role in "$@"; do
  [[ "$role" =~ ^[a-z0-9_]+$ ]] && grep -Fxq -- "$role" <<<"$runtime" ||
    { echo "Unknown project $role" >&2; exit 2; }
  [[ -s "$out/native/$role/$role.a" ]]
done
docker=(docker)
if ! docker info >/dev/null 2>&1; then docker=(sudo -n docker); fi
image=$("${docker[@]}" image inspect emscripten/emsdk:4.0.23 --format '{{.Id}}')
"${docker[@]}" run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory=8g --cpus=6 -e HOME=/tmp -e EMCC_CORES=4 -e BINARYEN_CORES=4 \
  --mount "type=bind,src=$PWD/$out,dst=/out" -w /out "$image" sh -ec '
  failed=0
  for role in "$@"; do
    base=native/$role/$role
    rm -f "$base.wasm" "$base.imports.json"
    libs="interfaces bitmap dmxloader tier2 tier3 vgui_controls"
    case "$role" in
      engine) libs="$libs appframework matsys_controls videocfg vtf bzip2 jpeglib" ;;
      server) libs="$libs bonesetup choreoobjects particles meshutils blobulator" ;;
      client) libs="$libs bonesetup choreoobjects particles meshutils blobulator matsys_controls raytrace videocfg vtf jpeglib vpklib" ;;
      filesystem_stdio) libs="interfaces tier2 vpklib" ;;
      inputsystem|soundemittersystem|vscript|vphysics) libs="interfaces tier2" ;;
      matchmaking) libs="interfaces tier2 tier3" ;;
      datacache|studiorender) libs="interfaces tier2 tier3 bitmap" ;;
      shaderapidx9) libs="interfaces bitmap tier2 vtf videocfg bzip2" ;;
      materialsystem|stdshader_dbg|stdshader_dx9) libs="interfaces bitmap tier2 shaderlib vtf" ;;
      scenefilecache) libs="interfaces tier2 choreoobjects" ;;
      vgui2) libs="interfaces tier2 tier3 vgui_surfacelib" ;;
      vguimatsurface) libs="$libs vgui_surfacelib vtf" ;;
    esac
    archives=""
    for lib in $libs; do
      test -s "native/$lib/$lib.a"
      archives="$archives native/$lib/$lib.a"
    done
    case "$role" in
      vphysics) archives="$archives ivp/libhavana_constraints.a ivp/libhk_math.a ivp/libhk_base.a ivp/libivp_compactbuilder.a ivp/libivp_physics.a" ;;
      vgui2|vguimatsurface) archives="$archives freetype/dist/lib/libfreetype.a" ;;
    esac
    # Client and server share class names but must keep their own factories,
    # entity tables, constructors and instances.
    if em++ -pthread -msimd128 -O1 --profiling-funcs -sSIDE_MODULE=2 -Wl,--export=CreateInterface -Wl,-Bsymbolic \
       -Wl,--whole-archive "$base.a" -Wl,--no-whole-archive $archives tier1/tier1.a mathlib/mathlib.a \
       -Wl,--fatal-warnings -Wl,--error-limit=80 -o "$base.wasm" >"$base.link.log" 2>&1; then
      echo "$role linked"
    else
      failed=1
      head -15 "$base.link.log" | cut -c1-220
    fi
  done
  exit "$failed"
  ' link "$@"
node scripts/module-audit.mjs "$@"
