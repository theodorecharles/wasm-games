#!/usr/bin/env bash
set -euo pipefail

engine_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
port="${1:-8007}"
variant="${2:-suite}"
workspace_dir="$(cd "$engine_dir/../.." && pwd)"
framework_dir="${WASM_FRAMEWORK_DIR:-$workspace_dir/wasm-game-framework}"
data_root="${BUILD_WASM_DATA_ROOT:-/home/ted/wasm-game-data}"
required_framework_version="0.9.6"
required_framework_commit="5284c74"
dist_dir="${BUILD_WASM_BUILD_DIR:-$engine_dir/.work/build}/dist"

if [[ ! -f "$dist_dir/wasm-game.json" ]]; then
    printf 'No browser build found. Run ./build-web.sh first.\n' >&2
    exit 1
fi
if [[ ! -f "$framework_dir/server/static-server.js" ]]; then
    printf 'WASM framework server not found at %s\n' "$framework_dir" >&2
    exit 1
fi
framework_version="$(node -p "require('${framework_dir}/package.json').version")"
framework_commit="$(git -C "$framework_dir" rev-parse --short=7 HEAD)"
if [[ "$framework_version" != "$required_framework_version" || "$framework_commit" != "$required_framework_commit" ]]; then
    printf 'Build WASM requires wasm-game-framework %s at %s; found %s at %s.\n' \
        "$required_framework_version" "$required_framework_commit" "$framework_version" "$framework_commit" >&2
    exit 1
fi
case "$variant" in suite|blood|duke3d) ;; *) printf 'Variant must be suite, blood, or duke3d.\n' >&2; exit 1 ;; esac

mkdir -p "$data_root"
printf '[Build WASM] Serving %s launcher at http://127.0.0.1:%s/\n' "$variant" "$port"
printf '[Build WASM] Persistent private owner-data root: %s\n' "$data_root"
exec env \
    WASM_GAME_SITE_ROOT="$dist_dir" \
    WASM_GAME_SHELL_ROOT="$framework_dir/dist" \
    WASM_GAME_DATA_ROOT="$data_root" \
    WASM_GAME_HTTP_PORT="$port" \
    WASM_GAME_VARIANT="$variant" \
    node "$framework_dir/server/static-server.js"
