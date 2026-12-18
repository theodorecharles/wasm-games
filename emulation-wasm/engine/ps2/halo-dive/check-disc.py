#!/usr/bin/env python3
"""Inspect the authored ISO, ELF and sound module structures without launching."""
import argparse
from pathlib import Path
import struct

SECTOR = 2048


def u32(buf, at):
    return struct.unpack_from('<I', buf, at)[0]


def extent(iso, record):
    start = u32(iso, record + 2)
    size = u32(iso, record + 10)
    assert struct.unpack_from('>I', iso, record+6)[0] == start
    assert struct.unpack_from('>I', iso, record+14)[0] == size
    assert start*SECTOR + size <= len(iso)
    return start*SECTOR, size


def read_disc(iso):
    pvd = 16 * SECTOR
    assert iso[pvd:pvd+7] == b'\x01CD001\x01'
    assert iso[pvd+40:pvd+72].rstrip() == b'HALO_DIVE'
    assert u32(iso, pvd+80)*SECTOR == len(iso)
    folder, size = extent(iso, pvd+156)
    result = {}
    cursor = folder
    while cursor < folder+size and iso[cursor]:
        name = iso[cursor+33:cursor+33+iso[cursor+32]]
        if not iso[cursor+25] & 2:
            start, length = extent(iso, cursor)
            assert name not in result
            result[name] = iso[start:start+length]
        cursor += iso[cursor]
    return result


def elf(data, iop):
    assert data[:7] == b'\x7fELF\x01\x01\x01'
    kind, arch, version, entry, program, sections = struct.unpack_from('<HHIIII', data, 16)
    assert kind == (0xff80 if iop else 2)
    assert arch == 8 and version == 1
    assert entry == (0 if iop else 0x100000)
    segment, offset, start, physical, size, memory, flags, align = struct.unpack_from('<8I', data, program)
    assert segment == 1 and (start, physical) == (entry, entry)
    assert size == memory == len(data)-offset
    assert flags == 7 and offset % align == 0
    if iop:
        sh = struct.unpack_from('<10I', data, sections+40)
        assert sh[1] == 0x70000080
        assert u32(data, sh[4]+12) == size
        assert data[sh[4]+26:sh[4]+30] == b'halo'
    return data[offset:]


def check_display(ee):
    # Recover constant MMIO stores from the compiled flight() prologue up
    # to the first call. The old image inherited Play!'s interlace defaults.
    start = (u32(ee, 4) & 0x3ffffff)*4 - 0x100000
    regs, writes = {0: 0}, {}
    for offset in range(start, start+256, 4):
        inst = u32(ee, offset)
        op, rs, rt = inst >> 26, (inst >> 21) & 31, (inst >> 16) & 31
        imm = inst & 65535
        signed = imm - (65536 if imm >= 32768 else 0)
        if op == 3:  # jal
            break
        if op == 15:  # lui
            regs[rt] = imm << 16
        elif op in (9, 13):  # addiu, ori
            value = regs.get(rs)
            regs[rt] = None if value is None else (value+signed if op == 9 else value | imm)
        elif op == 43:  # sw
            if regs.get(rs) is not None:
                writes[regs[rs]+signed] = regs.get(rt)
        else:
            raise ValueError(f'Unexpected instruction before padInit: 0x{inst:08x}')
    assert writes[0x12000000] == 1 and writes[0x12000070] == 10 << 9
    assert writes[0x12000074] == writes[0x12000080] == 0
    display = writes[0x12000084]
    width, height = (display & 4095)+1, (display >> 12)+1
    mode = writes.get(0x12000020, 3)
    if mode & 3 == 3:
        height //= 2
    assert (width, height) == (640, 448), f'SMODE2={mode} presents {width}x{height}'


def check(path, silent):
    records = read_disc(path.read_bytes())
    names = {b'SYSTEM.CNF;1', b'DIVE.ELF;1'}
    sounds = set() if silent else {b'LOW.IRX;1', b'HIT.IRX;1', b'HIGH.IRX;1'}
    assert set(records) == names | sounds
    assert records[b'SYSTEM.CNF;1'].startswith(b'BOOT2 = cdrom0:\\DIVE.ELF;1\r\n')
    ee = elf(records[b'DIVE.ELF;1'], False)
    assert b'HALO DIVE' in ee and b'COURSE CLEAR' in ee
    assert u32(ee, 0) == 0x3c1d01ff and u32(ee, 4) >> 26 == 3
    assert (u32(ee, 4) & 0x3ffffff)*4 in range(0x100000, 0x100000 + len(ee))
    check_display(ee)
    assert (b'.IRX;1' in ee) != silent
    for name in sorted(sounds):
        assert b'cdrom0:\\' + name in ee
        code = elf(records[name], True)
        assert u32(code, 4) >> 16 == 0x0411
        # The first branch skips the sample. The SPU write loop must transfer
        # exactly that many 16-bit words, and the last block marks end of voice.
        target = 8 + (u32(code, 4) & 65535)*4
        sample = code[12:target]
        assert len(sample) % 16 == 0 and any(sample)
        assert u32(code, target+36) == 0x240a0000 | (len(sample)//2)
        assert all(b <= 12 for b in sample[::16])
        assert not any(sample[1:-15:16]) and sample[-15] == 1
        assert struct.unpack_from('<II', code, len(code)-8) == (0x03200008, 0x24020001)
    print(f'Validated {path.name}, 640x448, {len(ee)} EE bytes, {len(sounds)} IOP chimes.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('iso', type=Path)
    parser.add_argument('--silent', action='store_true')
    options = parser.parse_args()
    check(options.iso, options.silent)
