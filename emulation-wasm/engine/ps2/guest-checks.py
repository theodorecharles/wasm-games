from pathlib import Path
import struct
import sys

# A minimal EE guest writes its color index in RAM, then calls the HLE Exit syscall.
root = Path(sys.argv[1])
entry = 0x100000


def save_guest(name, code):
    header = b'\x7fELF\x01\x01\x01'+bytes(9)+struct.pack('<HHIIIIIHHHHHH',
        2, 8, 1, entry, 52, 0, 0x20924001, 52, 32, 1, 40, 0, 0)
    segment = struct.pack('<8I', 1, 0x100, entry, entry, len(code), len(code), 5, 0x100)
    (root/(name+'.elf')).write_bytes((header+segment).ljust(0x100,b'\0')+code)


for name, color in [('red', 3), ('green', 5)]:
    save_guest(name, struct.pack('<9I', 0x3c1d001f, 0x37bdfff0, 0x24080000 | color, 0x3c090011,
                                0xad280000, 0x24030004, 0x0000000c, 0x1000ffff, 0))

# Call one guest function twice without resetting the VM. Between calls the
# program replaces its first instruction in RAM, changing the return from 3
# to 5. The result word must be 0x0305. A stale compiled block gives 0x0303.
target = 0x50
call = 0x0c000000 | ((entry + target) >> 2)
save_guest('reload', struct.pack('<23I',
    0x3c1d001f, 0x37bdfff0, 0x3c090011, call, 0, 0xad280000,
    0x3c0a0010, 0x3c0b2408, 0x356b0005, 0xad4b0000 | target, call, 0,
    0x8d2a0000, 0x000a5200, 0x010a4025, 0xad280000, 0x24030004, 0x0000000c, 0x1000ffff, 0,
    0x24080003, 0x03e00008, 0))
