#!/usr/bin/env bash
# Build translated objects in a private, fresh directory outside the worktree.
set -euo pipefail
umask 077
src=$(realpath "${1:?pass a MotoRacerRecomp checkout}")
exe=$(realpath "${2:?pass the installed GOG game.EXE}")
out=$(realpath -m "${3:-$HOME/.local/state/wasm-game-recovery/moto-guest}")
tree=$(cd "$(dirname "$0")/../.." && pwd)
case "$out/" in "$tree/"*) echo 'Choose an output directory outside the game worktree.' >&2; exit 1;; esac
pin=a08ee6efa564137b5342af348c8de687de69d8bd
printf '%s  %s\n' b2f921098f9ba59b076b3dd0bbd013e40b06b8481651b4a7a774757c95cb2187 "$exe" | sha256sum -c -
mkdir -p "$out"
work=$(mktemp -d "$out/guest.XXXXXXXX")
mkdir -p "$work/src" "$work/obj" "$work/gen"
git -C "$src" archive "$pin" | tar -x -C "$work/src"
"${RECOMP_PYTHON:-python3}" -I "$work/src/recompiler/recomp_main.py" "$exe" "$work/gen" --files 64
cd "$work/obj"
find "$work/gen" -name '*.c' -print0 | xargs -0 -n 1 -P "${JOBS:-4}" emcc \
  -O1 -sSUPPORT_LONGJMP=wasm -D_setjmp=setjmp -D_longjmp=longjmp \
  -DRECOMP_COMPACT_GUEST -std=c11 -ffp-contract=off -fno-strict-aliasing \
  -I"$work/src/runtime/include" -I"$work/gen" -c
python3 - <<'PY'
from pathlib import Path
objects = list(Path('.').glob('*.o'))
if len(objects) != 66:
    raise SystemExit(f'Expected 66 objects, got {len(objects)}')
for path in objects:
    with path.open('rb') as f:
        if f.read(4) != b'\x00asm':
            raise SystemExit(f'Unexpected object format in {path}')
PY
emar rcs "$work/rider.a" ./*.o
printf 'Pass this directory as the guest argument to build-web.py\n%s\n' "$work"
