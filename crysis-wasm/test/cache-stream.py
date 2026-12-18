"""Feed the retail D3D9 cache records to the WASM audit via stdin."""
from pathlib import Path
import os, struct, sys
from zipfile import ZipFile
path=Path(os.environ.get('CRYSIS_GAME',Path.home()/'wasm-game-data/crysis/Game'))
send=sys.stdout.buffer.write
with ZipFile(path/'ShaderCache.pak') as cache:
    for name in cache.namelist():
        if '/D3D9/' not in name or not name.lower().endswith('.fxcb'):continue
        data=cache.read(name)
        marker,version,_,records,i=struct.unpack_from('<4sIIIi',data)
        if marker!=b'CPCK' or version!=2 or records>1000000:raise ValueError(name)
        send(bytes(12))
        seen=set()
        while i>=0:
            if i in seen or i+25>len(data) or len(seen)>=records:raise ValueError(name)
            seen.add(i)
            n,offset,after,_,_,arc,size=struct.unpack_from('<iiiiiiB',data,i)
            key=data[i+25:i+25+size]
            i=after
            if key==b'$HEAD':continue
            if n<1 or offset<0 or offset+n>len(data) or arc not in (0,2):raise ValueError((name,n,offset,arc))
            content=data[offset:offset+n]
            expected=n
            if arc:
                expected=struct.unpack_from('<I',content)[0]
                content=content[4:]
            send(struct.pack('<III',len(content),expected,arc))
            send(content)
