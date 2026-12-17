#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source_dir="${XASH_SOURCE_DIR:-}"
source_parent=""
build_image="${XASH_BUILD_IMAGE:-goldsource-xash-framework:build}"
output="${XASH_FRAMEWORK_OUTPUT:-${repo_dir}/native/xash-framework.wasm}"
glue_output="${XASH_FRAMEWORK_GLUE_OUTPUT:-${repo_dir}/native/xash-framework.js}"
repository="https://github.com/theodorecharles/xash3d-fwgs.git"
expected_commit="f85aa0c8f7d46c27191132b44d872c8e331308de"

if [[ -z "${source_dir}" || ! -d "${source_dir}/.git" ]]; then
  source_parent="$(mktemp -d -t goldsource-xash-source.XXXXXX)"
  source_dir="${source_parent}/source"
  git clone --filter=blob:none --no-checkout "${repository}" "${source_dir}"
  git -C "${source_dir}" checkout --detach "${expected_commit}"
  git -C "${source_dir}" submodule update --init --recursive --depth 1
fi
if [[ "$(git -C "${source_dir}" rev-parse HEAD)" != "${expected_commit}" ]]; then
  echo "Xash source must be exactly ${expected_commit}." >&2
  exit 2
fi
if git -C "${source_dir}" submodule status --recursive | grep -Eq '^[-+U]'; then
  echo "Initialize every pinned Xash submodule before building." >&2
  exit 2
fi

build_context="$(mktemp -d -t goldsource-xash-build.XXXXXX)"
container_id=""
cleanup() {
  if [[ -n "${container_id}" ]]; then docker rm -f "${container_id}" >/dev/null 2>&1 || true; fi
  rm -rf -- "${build_context}" ${source_parent:+"${source_parent}"}
}
trap cleanup EXIT

cp -a "${source_dir}" "${build_context}/source"
for patch_name in xash-framework-contract.patch xash-no-quit.patch xash-save-hints.patch \
  xash-config-newline.patch xash-uplink-autosave.patch \
  xash-save-decals.patch xash-save-transitions.patch xash-campaign-ammo.patch; do
  patch_file="${repo_dir}/patches/${patch_name}"
  git -C "${build_context}/source" apply --check "${patch_file}"
  git -C "${build_context}/source" apply "${patch_file}"
done
docker build --progress=plain \
  -f "${repo_dir}/native/Dockerfile" \
  -t "${build_image}" "${build_context}"
container_id="$(docker create "${build_image}")"
mkdir -p "$(dirname "${output}")"
# Copy once through stdout so the build user owns every extracted file,
# including when Docker runs through a privileged wrapper.
mkdir -p "${build_context}/out"
docker cp "${container_id}:/xash3d-fwgs/out/." - | tar --no-same-owner -xC "${build_context}/out"
cp "${build_context}/out/xash.wasm" "${output}"
shopt -s nullglob
menus=("${build_context}"/out/{libmenu,menu}*.wasm)
if (( ${#menus[@]} != 1 )); then
  echo "Expected exactly one Xash main menu library." >&2
  exit 1
fi
cp "${menus[0]}" "${repo_dir}/native/menu-framework.wasm"
raw_glue="${build_context}/out/raw.js"
[[ -f "${raw_glue}" ]] || raw_glue="${build_context}/out/xash.js"
node "${repo_dir}/scripts/patch-xash-glue.mjs" "${raw_glue}" "${glue_output}"
echo "Built ${output} and ${glue_output} from Xash3D-FWGS ${expected_commit} with Emscripten 4.0.23."
