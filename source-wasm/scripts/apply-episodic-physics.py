#!/usr/bin/env python3
"""Verify the constraint fix under fast-math in HL2 and episodic builds."""

import argparse
import hashlib
import io
from pathlib import Path

UNIT = 'ivp/havana/havok/hk_physics/core/rigid_body_core.cpp'
ORIGINAL = '7c0da88421096f468bffcdc6792ba2c4fc64cf06c2b56e5e8b69f9569af5ea3d'
FIXED = 'bb2165588c9ad0e713ec75f00b3728887b17c4fd973160dbb7c7e81071dc6125'
# The pinned Emscripten 4.0.9 leaf function has no call relocations.
# Match its code, independent of changes elsewhere in the physics library.
BODY = '5d185520d41fe52d7a1b44d91727c498533b4aa5701fbfa67882ed6f14308234'
BEFORE = b'\tif ( physical_unmoveable || pinned || isnan(impulse_strength[0]) ) return;\n'
AFTER = b'''\tif ( physical_unmoveable || pinned || input.m_n_queries <= 0 ) return;
\t// Fast-math removes isnan(). Reject nonfinite impulses before changing
\t// either velocity, including later rows in a coupled constraint.
\tstatic_assert(sizeof(hk_real) == sizeof(unsigned int), "Expected binary32 impulses");
\tfor (int row = 0; row < input.m_n_queries; ++row) {
\t\tunsigned int bits;
\t\tconst hk_real *value = &impulse_strength[input.m_vmq[row].m_matrix_index];
\t\t__builtin_memcpy(&bits, value, sizeof(bits));
\t\tif ((bits & 0x7f800000u) == 0x7f800000u) return;
\t}
'''


def digest(b):
    return hashlib.sha256(b).hexdigest()


def source(root, check):
    path = root / UNIT
    if path.resolve() != path:
        raise SystemExit('Expected a regular episodic physics source path')
    old = path.read_bytes()
    if digest(old) == FIXED:
        return
    if digest(old) != ORIGINAL or old.count(BEFORE) != 1:
        raise SystemExit('Unexpected episodic physics source, check the pinned IVP submodule')
    if check:
        raise SystemExit('Unpatched episodic physics source, run a full build')
    new = old.replace(BEFORE, AFTER)
    if digest(new) != FIXED:
        raise SystemExit('The episodic physics correction differs from the reviewed output')
    path.write_bytes(new)


def u32(stream):
    value = 0
    for shift in range(0, 35, 7):
        raw = stream.read(1)
        if not raw or (shift == 28 and raw[0] > 15):
            raise SystemExit('Invalid WASM length in libvphysics.so')
        value |= (raw[0] & 127) << shift
        if raw[0] < 128:
            return value


def check_library(path):
    # A relink can still point at an old Waf install after the source changed.
    binary = path.read_bytes()
    stream = io.BytesIO(binary)
    if stream.read(8) != b'\0asm\1\0\0\0':
        raise SystemExit('Expected WASM libvphysics.so')
    matched = 0
    while kind := stream.read(1):
        length = u32(stream)
        end = stream.tell() + length
        if end > len(binary):
            raise SystemExit('Truncated WASM section in libvphysics.so')
        if kind != b'\x0a':
            stream.seek(end)
            continue
        for _ in range(u32(stream)):
            size = u32(stream)
            if stream.tell() + size > end:
                raise SystemExit('Invalid WASM body in libvphysics.so')
            body = stream.read(size)
            if size == 336 and digest(body) == BODY:
                matched += 1
        if stream.tell() != end:
            raise SystemExit('Invalid WASM code section in libvphysics.so')
    if matched != 1:
        raise SystemExit('Missing or changed HL2 constraint guard in libvphysics.so, run a full build')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--library', type=Path)
    args = parser.parse_args()
    if args.library and not args.check:
        parser.error('--library requires --check')
    source(args.root.resolve(), args.check)
    if args.library:
        check_library(args.library)
