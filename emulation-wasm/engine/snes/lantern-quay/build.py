"""Build an original 32 KiB SNES LoROM. Requires cc65 and Python 3."""
from pathlib import Path
import struct, subprocess, sys, tempfile
from collections import deque

src=Path(__file__).resolve().parent
# The project’s original 5x7 alphabet is shared with Star Ferry.
glyphs = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ", """
0e11111f111111 1e11111e11111e 0f10101010100f 1e11111111111e
1f10101e10101f 1f10101e101010 0f10101311110f 1111111f111111
0e04040404040e 0101010111110e 11121418141211 1010101010101f
111b1515111111 11191513111111 0e11111111110e 1e11111e101010
0e11111115120d 1e11111e141211 0f10100e01011e 1f040404040404
1111111111110e 11111111110a04 1111111515150a 11110a040a1111
11110a04040404 1f01020408101f 0e11131519110e 040c040404040e
0e11010204081f 1e01010e01011e 02060a121f0202 1f10101e01011e
0e10101e11110e 1f010204080808 0e11110e11110e 0e11110f01010e
00000000000000
""".split()))

colors='0b102b 131d3e 25345d 2f5480 348cad 5cdae8 f8edc1 ffffff 472955 90365c f07064 ffaf59 ffea72 227575 51e5a8 485389'.split()
def palette():
    for c in colors:
        r,g,b=bytes.fromhex(c)
        yield struct.pack('<H', (r>>3)|((g>>3)<<5)|((b>>3)<<10))

def pixels(tile):
    assert len(tile)==8 and all(len(r)==8 for r in tile)
    return bytes(sum(((tile[y][x]>>bit)&1)<<(7-x) for x in range(8))
        for pair in (0,2) for y in range(8) for bit in (pair,pair+1))
tiles=[pixels([[0]*8 for y in range(8)])]
def square(tile):
    assert len(tile)==16 and all(len(row)==16 for row in tile)
    for y in [0,8]:
        for x in [0,8]:
            tiles.append(pixels([r[x:x+8] for r in tile[y:y+8]]))
def overlay(base,lines):
    tile=[row[:] for row in base]
    for y,row in enumerate(lines.split()):
        for x,c in enumerate(row):
            if c!='.':tile[y][x]=int(c,16)
    return tile

wood=[[1 if y%4==3 or (x+8*(y//4))%16==0 else 3 if y%4==0 else 2 for x in range(16)] for y in range(16)]
water=[[0 if y<3 else 1 for x in range(16)] for y in range(16)]
for x,y,c in [(1,6,3),(2,6,4),(3,6,3),(9,10,3),(10,10,4),(11,10,4),(12,10,3),(6,2,2),(7,2,2)]:
    water[y][x]=c
square(wood)
square(water)
square(overlay(wood,"""
.......bb.......
......b11b......
......b11b......
.....888888.....
....9aaaaaa9....
...9bbbbbbbb9...
....8bbbbbb8....
....8bccccb8....
....8bc77cb8....
....8bc77cb8....
....8bccccb8....
....8bbbbbb8....
...8999999998...
....81111118....
......1111......
"""))
square(overlay(wood,"""
....dddddddd....
...deeeeeeeed...
...de66ee66ed...
...de6eeee6ed...
...deeee66eed...
...deee666eed...
...deeee66eed...
...de6eeee6ed...
...de66ee66ed...
...deeeeeeeed...
...dddddddddd...
...dedddddded...
...dddddddddd...
....11111111....
"""))
square(overlay(wood,"""
.......77.......
......7cc7......
.....aaaaaa.....
....9aabbaa9....
....aaaaaaa9....
...9bbbbbbba9...
....66166166....
....66166166....
....66666666....
...5ee66eeee5...
...5eeeeeeee5...
...6deeeeedd6...
....dddddddd....
....ff3..3ff....
....113..311....
"""))
alpha_start=len(tiles)
for glyph in glyphs.values():
    tiles.append(pixels([[0]+[7 if row&(16>>i) else 0 for i in range(5)]+[0,0] for row in bytes.fromhex(glyph)+b'\0']))
def text(line):
    assert len(line)<=32
    return bytes([alpha_start+list(glyphs).index(c) for c in line.center(32)])
def words(raw):
    return b''.join(bytes([c,0]) for c in raw)
rooms=[
 ["################","#...*....#....X#","#.##.###.#.###.#","#..#...#...#.*.#","##.#.#.#####.#.#","#..#.#...*...#.#","#.##.###.#####.#","#*...#...#...#.#","#.####.#.#.#.#.#","#......#...#*..#","################"],
 ["################","#..#......*....#","#..#.####.####.#","#..*.#.X#...*#.#","#.####..####.#.#","#......#...#.#.#","#.####.#.#.#.#.#","#....#...#...#.#","###.##########.#","#.*.........*..#","################"],
 ["################","#...#........*.#","###.#.########.#","#...#...#.*..#.#","#.#####.#.##.#.#","#...*...#..#...#","#.#######.####.#","#.#..*..#....#.#","#.#.###.####.#.#","#.....#......#X#","################"]]
def stage(grid):
    assert all(len(r)==16 for r in grid)
    board=''.join(grid)
    found={17}
    todo=deque(found)
    while todo:
        pos=todo.popleft()
        for neighbor in (pos-16,pos+16,pos+1,pos-1):
            if neighbor not in found and board[neighbor]!='#':
                found.add(neighbor)
                todo.append(neighbor)
    assert all(i in found for i,t in enumerate(board) if t in 'X*')
    assert board[17]=='.' and board.count('X')==1
    return bytes(1+4*'.#*X'.index(c) for c in board)+bytes(256-len(board))
def build(out):
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        work=Path(d)
        for name,data in [('rooms',b''.join(map(stage,rooms))),('colors',b''.join(palette())),('tiles',b''.join(tiles)),
              ('banner',words(text('LANTERN QUAY     PIER 1   0'))),
              ('goal',words(text('GATHER THE LAMPS   FIND GREEN'))),
              ('done',words(text('HARBOR LIT    ENTER TO REPLAY')))]:
            (work/name).write_bytes(data)
        lookup=lambda c:alpha_start+list(glyphs).index(c)
        (work/'constants.inc').write_text('zero = %d\npier = %d\nscore = %d\ncounts: .byte %s\n'%(
            lookup('0'),text('LANTERN QUAY     PIER 1   0').index(lookup('1')),
            text('LANTERN QUAY     PIER 1   0').index(lookup('0')),','.join(str(''.join(g).count('*')) for g in rooms)))
        (work/'game.s').write_bytes((src/'game.s').read_bytes())
        subprocess.run(['ca65','game.s','-o','rom.o'],cwd=work,check=True)
        subprocess.run(['ld65','-C',str(src/'lorom.cfg'),'rom.o','-o','game.sfc'],cwd=work,check=True)
        raw=bytearray((work/'game.sfc').read_bytes())
        assert len(raw)==32768 and raw[0x7ffc:0x7ffe]==b'\x00\x80'
        crc=sum(raw)&65535
        raw[0x7fdc:0x7fe0]=struct.pack('<HH',crc^65535,crc)
        assert sum(raw)&65535==crc
        out.write_bytes(raw)

if __name__=='__main__':
    build(Path(sys.argv[1]))
