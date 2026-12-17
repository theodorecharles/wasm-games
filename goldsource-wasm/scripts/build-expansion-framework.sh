#!/usr/bin/env bash
set -euo pipefail

# Each expansion needs its own client and server. The base game can render
# the intro maps even if scripted sequences and items will never work.
case "${1:-}" in
  opfor) campaign=opposing-force ;;
  bshift) campaign=blue-shift ;;
  *) echo "Usage: $0 {opfor|bshift}" >&2; exit 2 ;;
esac
expansion="$1"
EMSDK_IMAGE="emscripten/emsdk:4.0.23"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
pin_file="${REPO_DIR}/games/${campaign}/sources.json"
read -r repository commit < <(node -e '
  const sdk = require(process.argv[1]).repositories.find(x => x.name === "hlsdk-portable");
  if (!sdk || !/^[0-9a-f]{40}$/.test(sdk.commit)) process.exit(1);
  console.log(sdk.repository, sdk.commit);
' "${pin_file}")
DEST_DIR="${GOLDSOURCE_NATIVE_DIR:-${REPO_DIR}/native}"
BUILD_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/goldsource-${expansion}-build.XXXXXX")"
SOURCE_DIR="${BUILD_ROOT}/source"
OUTPUT_DIR="${BUILD_ROOT}/output"

cleanup() {
  rm -rf -- "${BUILD_ROOT}"
}
trap cleanup EXIT

git clone --quiet --filter=blob:none --no-checkout "${repository}" "${SOURCE_DIR}"
git -C "${SOURCE_DIR}" checkout --quiet --detach "${commit}"
git -C "${SOURCE_DIR}" config core.abbrev 8
git -C "${SOURCE_DIR}" submodule update --init --recursive --quiet
git -C "${SOURCE_DIR}" apply "${REPO_DIR}/patches/hlsdk-${expansion}-local-callbacks.patch"
if [[ "${expansion}" == opfor ]]; then
  git -C "${SOURCE_DIR}" apply "${REPO_DIR}/patches/hlsdk-opfor-gonome-footsteps.patch"
elif [[ "${expansion}" == bshift ]]; then
  git -C "${SOURCE_DIR}" apply "${REPO_DIR}/patches/hlsdk-bshift-locker.patch"
  git -C "${SOURCE_DIR}" apply "${REPO_DIR}/patches/hlsdk-bshift-landing.patch"
  git -C "${SOURCE_DIR}" apply "${REPO_DIR}/patches/hlsdk-bshift-tuner.patch"
fi
mkdir -p "${OUTPUT_DIR}"

# HLSDK's release step runs host strip on intermediate static archives.
# Only the final em++ link should strip these WebAssembly objects.
docker run --rm --network none \
  --env "expansion=${expansion}" \
  --env "jobs=${GOLDSOURCE_JOBS:-4}" \
  --user "$(id -u):$(id -g)" \
  -v "${SOURCE_DIR}:/hlsdk-portable" \
  -v "${OUTPUT_DIR}:/out" \
  -w /hlsdk-portable \
  "${EMSDK_IMAGE}" bash -elc '
    emcmake cmake -S . -B build-wasm \
      -DCMAKE_BUILD_TYPE=Release \
      -DCMAKE_STRIP=/bin/true \
      -DBUILD_CLIENT=ON \
      -DBUILD_SERVER=ON \
      -DCMAKE_C_FLAGS_RELEASE="-Oz -DNDEBUG -fvisibility=hidden -fno-semantic-interposition -sSIDE_MODULE=1" \
      -DCMAKE_CXX_FLAGS_RELEASE="-Oz -DNDEBUG -fvisibility=hidden -fno-semantic-interposition -fno-threadsafe-statics -sSIDE_MODULE=1"
    emmake cmake --build build-wasm --parallel "$jobs"
    em++ -sSIDE_MODULE=1 -Oz -Wl,-Bsymbolic \
      -Wl,--whole-archive "build-wasm/dlls/${expansion}_emscripten_wasm32.a" build-wasm/game_shared/libvcs_info.a -Wl,--no-whole-archive \
      -o /out/${expansion}-server-framework.wasm
    em++ -sSIDE_MODULE=1 -Oz -Wl,-Bsymbolic \
      -Wl,--whole-archive build-wasm/cl_dll/client_emscripten_wasm32.a build-wasm/game_shared/libvcs_info.a -Wl,--no-whole-archive \
      -o /out/${expansion}-client-framework.wasm
  '

mkdir -p "${DEST_DIR}"
for module in client server; do
  file="${expansion}-${module}-framework.wasm"
  install -m 0644 "${OUTPUT_DIR}/${file}" "${DEST_DIR}/${file}"
done
echo "Built ${campaign} client/server WASM from ${commit}."
