#!/usr/bin/env bash
# Builds the Counter-Strike menu library (Velaron/mainui_cpp fork) with the
# browser managed-menu and side-module isolation patches applied, producing
# native/cs-menu-framework.wasm.
#
# The cs16-client cmake build compiles the menu as a static archive (the
# emsdk CMake platform disables shared libraries), so the archive is linked
# into a wasm side module by hand with the same flags the engine's waf build
# uses for libmenu (-fPIC -sSIDE_MODULE=1 -Oz).
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Original sources are our forks (see sources.json) so the project controls the
# exact upstream. Override these to point elsewhere if needed.
cs16_repo="${CS16_CLIENT_REPO:-https://github.com/theodorecharles/cs16-client}"
mainui_repo="${MAINUI_CPP_REPO:-https://github.com/theodorecharles/mainui_cpp}"
cs16_commit="${CS16_CLIENT_COMMIT:-d6ff2a863cf38d17f3610114d32bc3bd77ff3afa}"
mainui_commit="${MAINUI_CPP_COMMIT:-024efda8f2078ba27767ce1140d4c6394beeb0f5}"
menu_patch="${CS_MENU_PATCH:-${repo_dir}/games/counter-strike/patches/cs16/main-menu.patch}"
globals_patch="${repo_dir}/games/counter-strike/patches/cs16/menu-globals.patch"
managed_patch="${repo_dir}/games/counter-strike/patches/cs16/managed-menu.patch"
build_image="${CS_MENU_BUILD_IMAGE:-goldsource-cs-menu:build}"
output="${CS_MENU_OUTPUT:-${repo_dir}/native/cs-menu-framework.wasm}"

build_context="$(mktemp -d -t goldsource-cs-menu-build.XXXXXX)"
container_id=""
cleanup() {
  if [[ -n "${container_id}" ]]; then docker rm -f "${container_id}" >/dev/null 2>&1 || true; fi
  rm -rf -- "${build_context}"
}
trap cleanup EXIT

git clone --depth 1 "${cs16_repo}" "${build_context}/src" >/dev/null 2>&1
git -C "${build_context}/src" fetch --depth 1 origin "${cs16_commit}"
git -C "${build_context}/src" checkout --quiet --detach "${cs16_commit}"
test "$(git -C "${build_context}/src" rev-parse HEAD)" = "${cs16_commit}"
git -C "${build_context}/src" config submodule.3rdparty/mainui_cpp.url "${mainui_repo}"
git -C "${build_context}/src" submodule update --init --recursive 3rdparty/mainui_cpp >/dev/null 2>&1
test "$(git -C "${build_context}/src/3rdparty/mainui_cpp" remote get-url origin)" = "${mainui_repo}"
test "$(git -C "${build_context}/src/3rdparty/mainui_cpp" rev-parse HEAD)" = "${mainui_commit}"
git -C "${build_context}/src/3rdparty/mainui_cpp" apply --check "${menu_patch}"
git -C "${build_context}/src/3rdparty/mainui_cpp" apply "${menu_patch}"
git -C "${build_context}/src/3rdparty/mainui_cpp" apply --check "${globals_patch}"
git -C "${build_context}/src/3rdparty/mainui_cpp" apply "${globals_patch}"
git -C "${build_context}/src/3rdparty/mainui_cpp" apply --check "${managed_patch}"
git -C "${build_context}/src/3rdparty/mainui_cpp" apply "${managed_patch}"

cp "${repo_dir}/scripts/cs-menu.Dockerfile" "${build_context}/Dockerfile"

docker build --progress=plain -f "${build_context}/Dockerfile" -t "${build_image}" "${build_context}"
container_id="$(docker create "${build_image}")"
docker cp "${container_id}:/cs/menu_emscripten_wasm32.wasm" - | tar -xO > "${build_context}/menu.wasm"
install -Dm644 "${build_context}/menu.wasm" "${output}"
echo "Built ${output} from cs16-client ${cs16_commit} (mainui_cpp managed browser menu + isolated globals)."
