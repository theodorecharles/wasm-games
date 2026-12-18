#!/usr/bin/env bash
set -euo pipefail

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source_dir="${DSDA_SOURCE_DIR:-${repo_dir}/references/dsda-doom}"
source_url="https://github.com/kraflab/dsda-doom.git"
source_commit="ae7c280cd08047c399283bebcfaeeb3e9ecb8e6d"

if [[ ! -d "${source_dir}/.git" ]]; then
    mkdir -p "$(dirname "${source_dir}")"
    git clone --filter=blob:none --no-checkout "${source_url}" "${source_dir}"
    git -C "${source_dir}" remote rename origin upstream
    git -C "${source_dir}" remote set-url --push upstream DISABLED
    git -C "${source_dir}" fetch --depth=1 upstream "${source_commit}"
    git -C "${source_dir}" switch --detach "${source_commit}"
fi

actual_commit="$(git -C "${source_dir}" rev-parse HEAD)"
if [[ "${actual_commit}" != "${source_commit}" ]]; then
    echo "DSDA source is ${actual_commit}; expected pinned ${source_commit}." >&2
    echo "Use a clean checkout at the pinned revision; this script will not overwrite local work." >&2
    exit 1
fi

patch_files=("${repo_dir}"/patches/dsda-{wasm,browser-menu,browser-pacing}.patch)
# The pacing patch edits the original browser loop. Reverse-check the whole
# series in one stream so Git verifies the overlapping hunks in reverse order.
if ! cat "${patch_files[@]}" | git -C "${source_dir}" apply --reverse --check 2>/dev/null; then
    for patch_file in "${patch_files[@]}"; do
        if git -C "${source_dir}" apply --check "${patch_file}" 2>/dev/null; then
            git -C "${source_dir}" apply "${patch_file}"
        elif ! git -C "${source_dir}" apply --reverse --check "${patch_file}" 2>/dev/null; then
            echo "DSDA source changes do not match ${patch_file}." >&2
            exit 1
        fi
    done
    cat "${patch_files[@]}" | git -C "${source_dir}" apply --reverse --check
fi

grep -Fq 'I_BrowserMenuCaptureTarget' "${source_dir}/prboom2/src/m_menu.c"
grep -Fq 'I_BrowserSaveDefaults' "${source_dir}/prboom2/src/m_misc.c"
grep -Fq 'I_BrowserSetTargetFPS' "${source_dir}/prboom2/src/d_main.c"

printf '%s\n' "${source_dir}"
