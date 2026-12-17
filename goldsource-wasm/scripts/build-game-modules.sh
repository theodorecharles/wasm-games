#!/usr/bin/env bash
# Rebuild the four DLLs previously distributed in hlsdk-portable and
# cs16-client 0.1.2. The Xash core and expansion SDKs use separate builds.
set -euo pipefail
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
destination="${GOLDSOURCE_NATIVE_DIR:-$repo/native}"
mkdir -p "$destination"
destination="$(cd "$destination" && pwd)"
work="$(mktemp -d "${TMPDIR:-/tmp}/goldsource-game-modules.XXXXXX")"
trap 'rm -rf -- "$work"' EXIT
sdk=emscripten/emsdk:4.0.17

pin() {
  node -e '
    const entry = require(process.argv[1]).repositories.find(r => r.name === process.argv[2]);
    if (!entry || !/^[0-9a-f]{40}$/.test(entry.commit)) process.exit(1);
    console.log(entry.repository, entry.commit);
  ' "$repo/games/$1/sources.json" "$2"
}

checkout() {
  local url commit
  read -r url commit < <(pin "$1" "$2")
  git init --quiet "$work/$1"
  git -C "$work/$1" fetch --quiet --depth=1 "$url" "$commit"
  git -C "$work/$1" checkout --quiet --detach "$commit"
}

# Match the original package build contexts. Git metadata would change the
# version strings in the binaries. Submodule commits come from the parent tree.
stage() {
  local source="$work/$1" dest="$work/$2"
  shift 2
  mkdir -p "$dest"
  git -C "$source" archive HEAD | tar -xC "$dest"
  for dir in "$@"; do
    git -C "$source/$dir" archive HEAD | tar -xC "$dest/$dir"
  done
}

checkout half-life hlsdk-portable
git -C "$work/half-life" submodule update --quiet --init --recursive --depth=1 vgui_support
stage half-life hlsdk-portable vgui_support
checkout counter-strike cs16-client-package-source
read -r ui _ < <(pin counter-strike mainui-cpp)
cs="$work/counter-strike"
git -C "$cs" config submodule.3rdparty/mainui_cpp.url "$ui"
# The old submodule URL disappeared. The parent project still serves the
# exact commit recorded by the package's gitlink.
git -C "$cs" config submodule.3rdparty/ReGameDLL_CS.url https://github.com/rehlds/ReGameDLL_CS.git
git -C "$cs" submodule update --quiet --init --recursive --depth=1 3rdparty/mainui_cpp 3rdparty/ReGameDLL_CS
stage counter-strike cs 3rdparty/mainui_cpp 3rdparty/mainui_cpp/miniutl \
  3rdparty/ReGameDLL_CS 3rdparty/ReGameDLL_CS/regamedll/extra/cssdk

# The browser uses neither the native bots nor their downloaded map graphs.
# Give the version generator the original package epoch for deterministic output.
sed -i '/add_subdirectory(3rdparty\/yapb)/d; /set_target_postfix(yapb)/d; /^set(GRAPHS_OUTPUT/,$d' "$work/cs/CMakeLists.txt"
sed -i 's/date +/date -u -d "@${SOURCE_DATE_EPOCH}" +/g' "$work/cs/3rdparty/ReGameDLL_CS/regamedll/version/appversion.sh"
docker run --rm --network none --user "$(id -u):$(id -g)" \
  -e "jobs=${GOLDSOURCE_JOBS:-4}" -e SOURCE_DATE_EPOCH=1761162323 \
  -v "$work/hlsdk-portable:/hlsdk-portable" -v "$work/cs:/cs" -w /hlsdk-portable \
  "$sdk" bash -elc '
    emconfigure ./waf configure --emscripten -T release
    emmake ./waf -j"$jobs"
    emconfigure ./waf install --destdir out
    cd /cs
    emcmake cmake -S . -B build -DCMAKE_INSTALL_PREFIX=./out -DBUILD_MAINUI=OFF
    cmake --build build --config Release --target install --parallel "$jobs"
  '

cd "$work"
sha256sum --check <<'SUMS'
9899131ff1b213f6116d50abe3cdcffbc02d60a41c7d5fbc88d036aeb7f45e2e  hlsdk-portable/out/valve/cl_dlls/client_emscripten_wasm32.wasm
bf0af8180933d71af77e3215328d54029dc2dde359a5dd0ed208d5229d65a99a  hlsdk-portable/out/valve/dlls/hl_emscripten_wasm32.wasm
3a8b26a14ce562ab3bcfbf2a8f57c2822ae04c2a134caedbb03355003ea5ecf7  cs/out/cstrike/cl_dlls/client_emscripten_wasm32.wasm
9c838823ddec4f65986a0f8e715d7b22f01e2e9dc9de59fe03752bcdebdc0b97  cs/out/cstrike/dlls/cs_emscripten_wasm32.wasm
SUMS
for module in {cs,hlsdk-portable}/out/*/*/*.wasm; do
  install -Dm644 "$module" "$destination/${module#*/out/}"
done
