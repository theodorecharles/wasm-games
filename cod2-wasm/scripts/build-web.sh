#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source_dir="$("${repo_root}/scripts/fetch-source")"
build_dir="${COD2_WASM_BUILD_DIR:-${repo_root}/out/cod2-wasm-core}"
site_dir="${build_dir}/site"
framework_source_dir="${COD2_WASM_FRAMEWORK_DIR:-/home/ted/Development/wasm-game-framework}"
expected_version="0.9.6"
expected_commit="ebb1ebe35ad8224a9080279a6529414db42d3284"

actual_version="$(git -C "${framework_source_dir}" show "${expected_commit}:package.json" | node -pe 'JSON.parse(fs.readFileSync(0)).version')"
[[ "${actual_version}" == "${expected_version}" ]] || { echo "expected framework ${expected_version}, found ${actual_version}" >&2; exit 1; }

framework_parent="$(mktemp -d -t cod2-wasm-framework.XXXXXX)"
framework_dir="${framework_parent}/framework"
cleanup() {
    rm -rf -- "${framework_parent}" "${metadata_dir:-}"
}
trap cleanup EXIT
mkdir -p "${framework_dir}"
git -C "${framework_source_dir}" archive "${expected_commit}" | tar -xf - -C "${framework_dir}"

gl4es_library="${COD2_GL4ES_LIBRARY:-}"
if [[ "${COD2_ATTEMPT_CLIENT_LINK:-0}" == "1" ]]; then
    if [[ -z "${gl4es_library}" ]]; then
        node - "${repo_root}" <<'NODE'
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = process.argv[2];
const lock = require(path.join(root, 'source-lock.json')).rendererDependency;
const dependency = require(path.join(root, lock.sourceLock))[lock.sourceKey];
assert.equal(dependency.commit, lock.commit);
const patch = fs.readFileSync(path.join(root, lock.patch));
assert.equal(require('node:crypto').createHash('sha256').update(patch).digest('hex'), lock.patchSha256);
NODE
        gl4es_library="${repo_root}/../idtech3-wasm/.sources/gl4es/build/rtcw-webgl/lib/libGL.a"
    fi
    if [[ ! -f "${gl4es_library}" ]]; then
        echo "Build the pinned web GL4ES archive with idtech3-wasm/scripts/build-rtcw-gl4es.sh or set COD2_GL4ES_LIBRARY" >&2
        exit 1
    fi
fi

if ! command -v emcmake >/dev/null 2>&1; then
    emsdk_root="${COD2_WASM_EMSDK:-${EMSDK:-/home/ted/emsdk}}"
    [[ -f "${emsdk_root}/emsdk_env.sh" ]] || { echo "activate Emscripten or set COD2_WASM_EMSDK" >&2; exit 1; }
    export EMSDK_QUIET=1
    # shellcheck disable=SC1091
    source "${emsdk_root}/emsdk_env.sh"
fi

emcmake cmake \
    -S "${repo_root}/downstream/wasm" \
    -B "${build_dir}" \
    -DCOD2_SOURCE_ROOT="${source_dir}" \
    -DCOD2_GL4ES_LIBRARY="${gl4es_library}" \
    -DCMAKE_BUILD_TYPE=Release
cmake --build "${build_dir}" --target cod2_wasm_imports cod2_core_probe --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-2}"

if [[ "${COD2_ATTEMPT_CLIENT_LINK:-0}" == "1" ]]; then
    cmake --build "${build_dir}" --target cod2_client --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-2}"
    node --check "${build_dir}/client/cod2.js"
    node -e 'new WebAssembly.Module(require("node:fs").readFileSync(process.argv[1]))' "${build_dir}/client/cod2.wasm"
    cmake --build "${build_dir}" --target cod2_client_probe --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-2}"
    node "${repo_root}/scripts/test-client.js" "${build_dir}/client"
    if [[ -n "${COD2_OWNER_DATA_DIR:-}" ]]; then
        node "${repo_root}/scripts/test-owner-files.js" "${build_dir}/client" "${COD2_OWNER_DATA_DIR}"
    fi
    echo "Linked and validated the private development client in ${build_dir}/client."
fi

mkdir -p "${site_dir}"
rm -f -- "${site_dir}/index.html" "${site_dir}/asset-validator.js" \
    "${site_dir}/owner-manifest.json" "${site_dir}/service-worker.js" "${site_dir}/app.webmanifest"
install -m 0644 \
    "${repo_root}/site/cod2-diagnostic.svg" \
    "${repo_root}/site/game-adapter.js" \
    "${repo_root}/site/wasm-game-data.json" \
    "${repo_root}/site/wasm-game.json" \
    "${site_dir}/"

metadata_dir="$(mktemp -d -t cod2-wasm-framework-metadata.XXXXXX)"
"${framework_dir}/scripts/install-browser-package.sh" "${metadata_dir}" copy >/dev/null
install -m 0644 "${metadata_dir}/wasm-game-framework.json" "${site_dir}/wasm-game-framework.json"

node "${framework_dir}/scripts/check-game-package.js" "${site_dir}"
"${repo_root}/scripts/test-static.sh" "${site_dir}" "${framework_dir}"

if [[ "${COD2_ATTEMPT_CLIENT_LINK:-0}" == "1" ]]; then
    node "${repo_root}/scripts/stage-client.js" "${build_dir}" "${framework_source_dir}"
    node "${framework_source_dir}/scripts/check-game-package.js" "${build_dir}/preview"
    node "${repo_root}/scripts/test-worker.js" "${build_dir}/preview" "${framework_source_dir}"
    node "${repo_root}/scripts/test-input.js" "${framework_source_dir}"
    node "${repo_root}/scripts/test-license.js" "${build_dir}/preview"
    node "${repo_root}/scripts/test-quality.js" "${build_dir}/preview" "${framework_source_dir}"
fi

echo "Compiled the reconstructed multiplayer object graph and canonical diagnostic package."
echo "The public diagnostic package does not launch the game."
