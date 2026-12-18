#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work_dir="${IDTECH2_SERVER_SOURCE_DIR:-$repo_dir/.work/mods}"
jobs="${IDTECH2_BUILD_JOBS:-$(getconf _NPROCESSORS_ONLN 2>/dev/null || printf '2')}"
frikbot_dir="$work_dir/frikbot"
threezb2_dir="$work_dir/3zb2"
q2_source_dir="${IDTECH2_Q2_SOURCE_DIR:-$repo_dir/.work/source/quake2}"
q2_commit="69599f5a7b3c543f33a5cec34811f09a98fbeb45"

checkout() {
    local repository="$1"
    local commit="$2"
    local destination="$3"
    if [[ ! -d "$destination/.git" ]]; then
        mkdir -p "$(dirname "$destination")"
        git clone --filter=blob:none "$repository" "$destination"
        git -C "$destination" checkout --detach "$commit"
    fi
    [[ "$(git -C "$destination" remote get-url origin)" == "$repository" ]]
    [[ "$(git -C "$destination" rev-parse HEAD)" == "$commit" ]]
}

checkout https://github.com/0xBrsm/FrikBotNex.git \
    deeae8b7eaa5d63572d1065eddddce7ea299d7ac "$frikbot_dir"
checkout https://github.com/yquake2/3zb2.git \
    334a1e635b9dc4926bcb7aa37d02b341ee99a96a "$threezb2_dir"
checkout https://github.com/theodorecharles/idtech2-wasm.git "$q2_commit" "$q2_source_dir"

frikbot_build="$frikbot_dir/src/build/tmp"
if [[ ! -f "$frikbot_build/server/net_udp.c" || ! -f "$frikbot_build/server/Makefile.dedicated" ]]; then
    git -C "$frikbot_dir" submodule update --init -- vendor/NexQuake vendor/recastnavigation
    (cd "$frikbot_dir" && OMP_THREAD_LIMIT="$jobs" OUT="$frikbot_build/bin/nqserver" \
        bash src/build/build-server.sh)
fi
# FrikBot generates its engine under tmp. Apply the server-only fixes there,
# leaving both pinned submodules and the browser patch series untouched.
for patch_file in "$repo_dir"/games/quake/patches/frikbot-{hostname,roster}.patch; do
    if ! patch -s -d "$frikbot_build/server" -p1 --reverse --force --dry-run < "$patch_file" >/dev/null; then
        patch -d "$frikbot_build/server" -p1 --forward < "$patch_file"
    fi
done
if ! cmp -s "$repo_dir/server/native-roster.h" "$frikbot_build/server/native-roster.h"; then
    cp "$repo_dir/server/native-roster.h" "$frikbot_build/server/"
fi
# The build host can have a newer libm than the Debian runtime.
make -C "$frikbot_build/server" -j "$jobs" -f Makefile.dedicated -f - STATIC=1 stage-server <<'MAKE'
.PHONY: stage-server
$(BUILD_DIR)/host.o: native-roster.h
stage-server: $(BUILD_DIR)/nqserver
	install -D -m 755 $< ../bin/nqserver
MAKE
[[ -f "$frikbot_dir/progs.dat" ]]

if [[ ! -f "$threezb2_dir/release/game.so" ]]; then
    make -C "$threezb2_dir" -j "$jobs"
fi
[[ -f "$threezb2_dir/misc/assets.zip" ]]

# Build only q2ded from the pinned, unmodified source tree. The browser's
# patches and the installed expansion game modules remain independent.
q2_build="$(mktemp -d "$work_dir/q2ded.XXXXXX")"
trap 'rm -rf -- "$q2_build"' EXIT
git -C "$q2_source_dir" archive "$q2_commit" Makefile src | tar -xf - -C "$q2_build"
patch -d "$q2_build" -p1 --fuzz=0 < "$repo_dir/games/quake2/patches/q2ded-roster.patch"
cp "$repo_dir/server/native-roster.h" "$q2_build/src/server/"
make -C "$q2_build" -j "$jobs" WITH_SDL3=no server
install -D -m 755 "$q2_build/release/q2ded" "$work_dir/bin/q2ded"

printf '%s\n' "$frikbot_dir" "$threezb2_dir"
