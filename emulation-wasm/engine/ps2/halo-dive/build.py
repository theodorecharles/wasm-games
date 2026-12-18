#!/usr/bin/env python3
"""Build a small, original EE arcade game and three IOP sound modules."""
import argparse
import hashlib
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile


SOURCE = Path(__file__).resolve().parent
ENTRY = 0x100000
CHIMES = {'LOW': (294, 220), 'HIT': (523, 784), 'HIGH': (659, 988, 1319)}


def linker():
    tool = os.environ.get('LD_LLD') or shutil.which('ld.lld')
    if tool:
        return tool
    if shutil.which('rustc'):
        root = Path(subprocess.check_output(['rustc', '--print', 'sysroot'], text=True).strip())
        for path in (root / 'lib/rustlib').glob('*/bin/gcc-ld/ld.lld'):
            return path
    raise SystemExit('Install lld or specify LD_LLD.')


def executable(segment, module=None):
    # Single loadable segment. The IOP relocates position-independent modules.
    iop = module is not None
    addr, offset = (0, 0x200) if iop else (ENTRY, 0x100)
    header = b'\x7fELF\x01\x01\x01' + bytes(9) + struct.pack('<HHIIIIIHHHHHH',
        0xff80 if iop else 2, 8, 1, addr, 52, 0x60 if iop else 0,
        0x00100001 if iop else 0x20924001, 52, 32, 1, 40, 2 if iop else 0, 0)
    ph = struct.pack('<8I', 1, offset, addr, addr, len(segment), len(segment), 7, offset)
    blob = header + ph
    if iop:
        info = struct.pack('<6IH', 0xffffffff, 0, 0, len(segment), 0, 0, 0x100) + module.encode() + b'\0'
        # Module metadata follows the section table and a null section.
        sh = struct.pack('<10I', 0, 0x70000080, 0, 0, 0xc0, len(info), 0, 0, 4, 0)
        blob = (blob.ljust(0x60 + 40, b'\0') + sh).ljust(0xc0, b'\0') + info
    assert len(blob) <= offset
    return blob.ljust(offset, b'\0') + segment


def note_data(pitches):
    # A short plucked two-partial sound. Each 16-byte SPU block carries
    # 28 signed nibbles, filter zero and an independently chosen amplitude.
    pcm = []
    for freq in pitches:
        for i in range(840):
            envelope = min(1, i / 42) * (1 - i/839)**2
            phase = math.tau * freq * i / 12000
            pcm.append(envelope * (14500 * math.sin(phase) + 3700 * math.sin(2 * phase)))
    stream = bytearray()
    for i in range(0, len(pcm), 28):
        chunk = pcm[i:i+28]
        shift = 0
        while shift < 12 and max(map(abs, chunk)) < (7 << (11-shift)):
            shift += 1
        quant = [max(-7, min(7, round(value / (4096 >> shift)))) & 15 for value in chunk]
        stream.extend([shift, int(i+28 == len(pcm))])
        stream.extend(quant[j] | quant[j+1] << 4 for j in range(0, 28, 2))
    return stream


def build(folder, output, silent):
    def run(*args, asm=None):
        subprocess.run(args, cwd=folder, check=True, input=asm, text=True)

    disc = folder / 'disc'
    disc.mkdir()
    flags = ['--target=mipsel-none-elf', '-march=mips2', '-mabi=32', '-msoft-float',
             '-mno-abicalls', '-fno-pic']
    run('clang', *flags, '-c', SOURCE/'boot.s', '-o', 'boot.o')
    run('clang', *flags, '-G0', '-fno-stack-protector', '-ffreestanding', '-Wall',
        '-Wextra', '-Werror', '-O2', *(['-DSILENT'] if silent else []),
        '-c', SOURCE/'flight.c', '-o', 'flight.o')
    run(linker(), '-m', 'elf32ltsmip', '-T', SOURCE/'game.ld', '-o', 'game.elf', 'boot.o', 'flight.o')
    run('llvm-objcopy', '-O', 'binary', '--only-section=.flight', 'game.elf', 'game.bin')
    raw = (folder/'game.bin').read_bytes()
    assert 131072 <= len(raw) < 512*1024
    assert b'HALO DIVE' in raw and b'COURSE CLEAR' in raw
    (disc/'DIVE.ELF').write_bytes(executable(raw))
    (disc/'SYSTEM.CNF').write_bytes(b'BOOT2 = cdrom0:\\DIVE.ELF;1\r\nVER = 1.00\r\nVMODE = NTSC\r\n')
    if not silent:
        for name, pitches in CHIMES.items():
            data = note_data(pitches)
            (folder/'note.adpcm').write_bytes(data)
            asm = (SOURCE/'sound.s').read_text().replace('NOTE_WORDS', str(len(data)//2))
            run('llvm-mc', '-triple=mipsel', '-mcpu=mips1', '-filetype=obj', '-o', 'tone.o', asm=asm)
            run('llvm-objcopy', '-O', 'binary', '--only-section=.text', 'tone.o', 'tone.bin')
            tone = (folder/'tone.bin').read_bytes()
            assert tone[12:12+len(data)] == data
            (disc/(name+'.IRX')).write_bytes(executable(tone, 'halo'+name.lower()))
    for item in [*disc.iterdir(), disc]:
        os.utime(item, (1735689600, 1735689600))
    run('xorriso', '-as', 'mkisofs', '-quiet', '-V', 'HALO_DIVE', '--set_all_file_dates', '2025010100000000',
        '--modification-date=2025010100000000', '-o', output, disc)
    data = output.read_bytes()
    assert data[32768:32775] == b'\x01CD001\x01'
    assert len(data) % 2048 == 0 and len(data) < 2 * 1024**2
    for item in disc.iterdir():
        assert item.read_bytes() in data
    print(hashlib.sha256(data).hexdigest(), output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('--silent', action='store_true', help='omit the three original SPU2 chimes')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('choose a new ISO output path')
    with tempfile.TemporaryDirectory() as work:
        build(Path(work), args.output.resolve(), args.silent)
