#!/usr/bin/env bash
# Compile private offline Portal 2 targets from the supplied POSIX project lists.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
if [[ $# -eq 0 ]]; then set -- engine server client; fi
if [[ $# -eq 1 && ( "$1" == libraries || "$1" == systems ) ]]; then
  mapfile -t libraries < <(PYTHONPATH=scripts python3 -B -c 'import sys, projects; print(*getattr(projects,sys.argv[1].upper()),sep="\n")' "$1")
  [[ ${#libraries[@]} -gt 0 ]]
  set -- "${libraries[@]}"
fi
for role in "$@"; do
  PYTHONPATH=scripts python3 -B -c 'import sys;from projects import PROJECTS;sys.exit(sys.argv[1] not in PROJECTS)' "$role" ||
    { echo "Unknown project $role" >&2; exit 2; }
done
pin=$(node -p "require('./games/portal2/sources.json').localInput.observedCommit")
[[ $(git -C .work/source rev-parse HEAD) == "$pin" && -z $(git -C .work/source status --porcelain) ]] ||
  { echo 'Unexpected or modified source checkout' >&2; exit 1; }
[[ $(df -B1 --output=avail . | tail -1) -gt 268435456000 ]] || { echo 'Low space' >&2; exit 1; }
mkdir -p .work/compile
exec 9>.work/compile/build.lock
flock -n 9 || { echo 'Another compiler is using this output tree' >&2; exit 1; }
python3 -B scripts/wasm-headers.py
docker=(docker)
if ! docker info >/dev/null 2>&1; then docker=(sudo -n docker); fi
image=$("${docker[@]}" image inspect emscripten/emsdk:4.0.23 --format '{{.Id}}')
"${docker[@]}" run --rm --pull=never --network none --cap-drop ALL --security-opt no-new-privileges \
  --user "$(id -u):$(id -g)" --memory=8g --cpus=6 -e HOME=/tmp -e EMCC_CORES=1 \
  -e REVISION="$pin" -e SDK="$image" \
  --mount "type=bind,src=$PWD/.work/source,dst=/src,readonly" \
  --mount "type=bind,src=$PWD/scripts,dst=/build,readonly" \
  --mount "type=bind,src=$PWD/native,dst=/bridge,readonly" \
  --mount "type=bind,src=$PWD/.work/compile,dst=/out" \
  -w /src "$image" python3 -B -u /build/build-native.py "$@"
