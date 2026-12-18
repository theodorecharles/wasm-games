"""Check the final GIF sprite in a controller test snapshot. Requires Python 3.14."""
import io
import json
import struct
import sys
from xml.etree import ElementTree
from zipfile import ZipFile


with ZipFile(io.BytesIO(sys.stdin.buffer.read())) as archive:
    regs = archive.read('gs/regs')
    private = ElementTree.fromstring(archive.read('gs/privregs.xml'))


def register(index):
    return struct.unpack_from('<Q', regs, index * 8)[0]


display = {element.attrib['Name']: int(element.attrib['Value'], 16) for element in private}
assert display['SMODE2'] & 3 == 0, 'The controller guest requires full-height progressive output'
assert display['DISPLAY1'] == ((447 << 12) | 639) << 32, 'Expected 640x448 without magnification'
xyz = register(5)
print(json.dumps({
    'primitive': register(0),
    'rgba': register(1),
    'right': (xyz & 65535) // 16,
    'bottom': ((xyz >> 16) & 65535) // 16,
    'display': display['DISPFB1'],
    'frame': register(0x4c)
}))
