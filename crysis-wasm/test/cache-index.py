#!/usr/bin/env python3
"""Check the retail FXB0 token layout before selecting the GOG cache reader."""
from collections import Counter
from pathlib import Path
from struct import unpack_from
from zipfile import ZipFile
import sys

game=Path(sys.argv[1]) if len(sys.argv)>1 else Path.home()/'wasm-game-data/crysis/Game'
kinds=Counter()
total=0
with ZipFile(game/'Shaders.pak') as src, ZipFile(game/'ShaderCache.pak') as cache:
    sources={Path(n.lower()).name for n in src.namelist()}
    for name in cache.namelist():
        if not name.lower().endswith(('.cfxb','.cfib')):continue
        data=cache.read(name)
        magic,crc,minor,major,strings,words=unpack_from('<4sIHHII',data)
        assert (magic,major,minor)==(b'FXB0',4,4),name
        assert strings==20+4*words and strings<=len(data),name
        assert Path(name.lower()).name[:-1] in sources,name
        total+=words
        keys=set()
        while strings<len(data):
            key,=unpack_from('<I',data,strings)
            assert key not in keys,name
            keys.add(key)
            strings=data.index(b'\0',strings+4)+1
        assert strings==len(data)
        kinds[Path(name).suffix]+=1
assert kinds and total
print('FXB0 v4.4',dict(kinds),total,'tokens, matched source files')
