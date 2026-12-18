"""Generate a tiny, original EE/GS controller test disc. No SDK or game assets."""
import argparse
from pathlib import Path
import struct
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('output', type=Path)
output = parser.parse_args().output.resolve()
if output.exists():
    parser.error('choose a new ISO output path')

# Draw two lanes, a timing gate, a moving signal and a controllable marker.
# The program runs on the EE. It submits its own GIF packets each vblank.
registers = [
    (0x4C, 10 << 16), (0x4E, (1 << 32) | 160), (0x18, 0),
    (0x40, (639 << 16) | (447 << 48)), (0x1A, 1), (0x46, 1), (0x47, 3 << 16), (0, 6)
]


def sprite(x, y, w, h, rgb):
    offset = (len(registers) + 1) * 16
    x2, y2 = x + w, y + h
    color = int.from_bytes(bytes.fromhex(rgb + '80'), 'little')
    registers.extend([(1, color), (5, (x << 4) | (y << 20)), (5, (x2 << 4) | (y2 << 20))])
    return offset


sprite(0, 0, 640, 448, '10162d')
sprite(40, 40, 560, 368, '1c2948')
sprite(40, 40, 560, 4, '75e8dc')
sprite(40, 404, 560, 4, '75e8dc')
for x in range(64, 600, 32):
    sprite(x, 222, 2, 12, '697b9b')
for x in [302, 335]:
    sprite(x, 76, 3, 296, 'ffbd69')
for x in [72, 520]:
    for k in range(4):
        sprite(x + k * 12, 84, 8, 18, '526b91')
sprite(64, 158, 512, 4, '425679')
sprite(64, 288, 512, 4, '425679')
ball = sprite(64, 144, 32, 32, 'ffbd69')
pad = sprite(288, 274, 64, 32, '75e8dc')
packet = struct.pack('<QQ', 0x1000000000008000 | len(registers), 0x0E)
packet += b''.join(struct.pack('<QQ', value, reg) for reg, value in registers)
entry = 0x100000
data = entry + 0x1000
gif = data + 0x600
# SIF descriptors use the command buffer returned by SifGetReg. The RPC
# argument buffer and server handle are the ones Play! returns for PADMAN.
sif = bytearray(0x600)
# Treat all keys as released until the first PADMAN update.
sif[0x14A:0x14C] = b'\xff\xff'
struct.pack_into('<4I', sif, 0x280, data + 0x40, 0, 20, 0)
struct.pack_into('<4I', sif, 0x290, data + 0x400, 0xDEADBEF0, 512, 0)
struct.pack_into('<4I', sif, 0x2A0, data + 0x300, 0, 56, 0)
struct.pack_into('<4I', sif, 0x2B0, data + 0x60, 0xDEADBEF0, 32, 0)
struct.pack_into('<4I', sif, 0x2C0, data + 0x80, 0, 56, 0)
struct.pack_into('<14I', sif, 0x300, 56, 0, 0x8000000A, 0, 1, data + 0x300, 1, 0, 0,
                 512, data + 0x260, 8, 0, 0x80000006 ^ 0xACACACAC)
struct.pack_into('12s', sif, 0x408, b'rom0:PADMAN')
struct.pack_into('<5I', sif, 0x40, 20, 0, 0x80000002, 0, data + 0x200)
struct.pack_into('<5I', sif, 0x60, 0x80000100, 0, 0, 0, data + 0x100)
struct.pack_into('<14I', sif, 0x80, 56, 0, 0x8000000A, 0, 1, data + 0x80, 1, 0, 1,
                 32, data + 0x240, 32, 0, 0x80000100 ^ 0xACACACAC)

asm = f"""
    .set noreorder
    .text
    li $sp, 0x1ffff0
    li $s0, {data}
    li $s1, {gif}
    li $s2, 0x12000000
    li $s3, 0x1000a000
    li $s4, 288
    li $s5, 0
    li $t0, 1
    sw $t0, 0($s2)
    sw $zero, 0x20($s2)   # SMODE2: show every line from the guest framebuffer
    li $t0, 5120
    sw $t0, 0x70($s2)
    sw $zero, 0x74($s2)
    sw $zero, 0x80($s2)
    li $t0, {(447 << 12) | 639}
    sw $t0, 0x84($s2)

    li $a0, 2
    li $v1, 0x7a
    syscall
    sw $v0, 0x284($s0)
    sw $v0, 0x2a4($s0)
    sw $v0, 0x2c4($s0)
    addiu $a0, $s0, 0x280
    li $a1, 5
    li $v1, 0x77
    syscall

frame:
    lw $t0, 0x1000($s2)
    andi $t0, $t0, 8
    beq $t0, $zero, frame
    nop
    sw $t0, 0x1000($s2)

    # PADMAN status is active low. The second DMA buffer is the live one.
    lbu $t1, 0x14a($s0)
    lbu $t2, 0x14b($s0)
    andi $t0, $t1, 8
    beq $t0, $zero, done
    nop
    andi $t0, $t1, 0x80
    bne $t0, $zero, right
    nop
    slti $t0, $s4, 68
    bne $t0, $zero, right
    nop
    addiu $s4, $s4, -4
right:
    andi $t0, $t1, 0x20
    bne $t0, $zero, update
    nop
    slti $t0, $s4, 512
    beq $t0, $zero, update
    nop
    addiu $s4, $s4, 4
update:
    addiu $s5, $s5, 1
    andi $s5, $s5, 127
    sll $t0, $s5, 2
    addiu $t0, $t0, 52
    sll $t0, $t0, 4
    sh $t0, {ball + 16}($s1)
    addiu $t0, $t0, 512
    sh $t0, {ball + 32}($s1)
    sll $t0, $s4, 4
    sh $t0, {pad + 16}($s1)
    addiu $t0, $t0, 1024
    sh $t0, {pad + 32}($s1)
    li $t0, 0x80dce875
    andi $t1, $t2, 0x40
    bne $t1, $zero, submit
    nop
    li $t0, 0x809460ff
submit:
    sw $t0, {pad}($s1)
    sw $s1, 0x10($s3)
    li $t0, {len(packet) // 16}
    sw $t0, 0x20($s3)
    li $t0, 0x101
    sw $t0, 0($s3)
    b frame
    nop
done:
    li $t0, 0x110000
    sw $s4, 0($t0)
    li $v1, 4
    syscall
    b done
    nop
"""
with tempfile.TemporaryDirectory() as folder:
    base = Path(folder)
    obj = base / 'ee.o'
    raw = base / 'ee.bin'
    subprocess.run(['llvm-mc', '-triple=mipsel', '-mcpu=mips3', '-filetype=obj', '-o', obj],
                   input=asm, text=True, check=True)
    subprocess.run(['llvm-objcopy', '-O', 'binary', '--only-section=.text', obj, raw], check=True)
    code = raw.read_bytes()
    assert len(code) < data - entry
    segment = code.ljust(data - entry, b'\0') + sif + packet
    header = b'\x7fELF\x01\x01\x01' + bytes(9) + struct.pack('<HHIIIIIHHHHHH',
        2, 8, 1, entry, 52, 0, 0x20924001, 52, 32, 1, 40, 0, 0)
    ph = struct.pack('<8I', 1, 0x100, entry, entry, len(segment), len(segment), 7, 0x100)
    tree = base / 'disc'
    tree.mkdir()
    (tree / 'PAD.ELF').write_bytes((header + ph).ljust(0x100, b'\0') + segment)
    (tree / 'SYSTEM.CNF').write_bytes(b'BOOT2 = cdrom0:\\PAD.ELF;1\r\nVER = 1.00\r\nVMODE = NTSC\r\n')
    subprocess.run(['xorriso', '-as', 'mkisofs', '-o', output, tree], check=True)
