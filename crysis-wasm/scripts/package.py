#!/usr/bin/env python3
"""Produce the private runtime from the same allowlist as the loopback server."""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from serve import FILES, ROOT

def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()

def integrity(file):
    return 'sha256-'+base64.b64encode(bytes.fromhex(digest(file))).decode('ascii')

def stamp(file,token,replacement):
    source=file.read_text()
    if source.count(token)!=1:
        raise ValueError(f'Expected one {token} in {file.name}')
    file.write_text(source.replace(token,replacement))

def prepare_launcher(site,rows,audio):
    # Use the same scoped manifest as the framework server. The document
    # and web app manifest are live resources outside the Steam file list.
    framework=ROOT.parent.parent/'wasm-game-framework'
    manifest=subprocess.check_output(['node','-e',"""
const {createPwaManifest}=require(process.argv[1])
const url=new URL('https://game.invalid/crysis/')
const selected=require(process.argv[2])
console.log(JSON.stringify(createPwaManifest({selected,url,basePath:url.pathname}),null,2))
""",framework/'server/pwa.js',site/'wasm-game.json'])
    (site/'manifest.json').write_bytes(manifest)
    page=site/'index.html'
    stamp(page,'<!-- packaged web app manifest -->','<link rel="manifest" href="./manifest.json">')
    # Hash the inputs before stamping them. Steam's own revision also
    # covers the finished image, so it is only available after packaging.
    hashes={name:digest(site/name) for name in sorted([*rows,'index.html','manifest.json'])}
    build=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
    stamp(site/'installation.mjs',"const packageBuild=''",f"const packageBuild='{build}'")
    adapter=site/'game-adapter.js'
    with adapter.open('a') as stream:
        stream.write(f'\n// Crysis build {build}\n')
    stamp(page,'id="client"',f'id="client" data-build="{build}" '
          f'data-audio-integrity="{integrity(audio)}" integrity="{integrity(adapter)}"')
    return build

def package(dest):
    site=dest/'site'
    site.mkdir(parents=True,exist_ok=False)
    rows=[]
    for url,(source,_) in sorted(FILES.items()):
        name=url.lstrip('/') or 'index.html'
        data=name=='game-data/files/audio-index'
        if not data and not re.fullmatch(r'(shared-shell/)?[\w.-]+\.(html|css|m?js|wasm|json|ico)',name):
            raise ValueError(name)
        src=ROOT/source
        if src.is_symlink() or not src.is_file() or not src.stat().st_size:
            raise ValueError(f'Missing build input {name}')
        target=site/name
        target.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(src,target)
        target.chmod(0o644)
        # Steam always requests the HTML document live.
        if name!='index.html' and not data:rows.append(name)
    if digest(site/'crysis.ico')!='f88f376ed863ddf6a08fb2ede20caa3d0cfcb57d305aa8374a5551fd7227d65d':
        raise ValueError('Expected the original Crysis launcher icon')
    audio=site/'game-data/files/audio-index'
    info=dict(size=audio.stat().st_size,sha256=digest(audio))
    policy=site/'wasm-game-data.json'
    metadata=json.loads(policy.read_text())
    metadata['files'][0].update(info)
    policy.write_text(json.dumps(metadata,indent=2)+'\n')
    build=prepare_launcher(site,rows,audio)
    status=dict(namespace=metadata['namespace'],build=build,variant='default',variants=['default'],ready=True,
                files=[dict(key='audio-index',valid=True,**info)])
    (site/'game-data/status.json').write_text(json.dumps(status)+'\n')
    rows=[[name,(site/name).stat().st_size,digest(site/name)] for name in rows]
    subprocess.run(['node',ROOT.parent.parent/'wasm-game-framework/scripts/check-game-package.js',site],check=True)
    if b'ce_leaf_frame' in (site/'crysis.wasm').read_bytes() or b'Leaf material %s' in (site/'crysis.wasm').read_bytes():
        raise ValueError('Rebuild without local tracing')
    for name in ['crysis.wasm','hlsl.wasm','codec.wasm','ce-ui_bg.wasm','sfd.wasm']:
        with (site/name).open('rb') as f:
            if f.read(4)!=b'\0asm':raise ValueError(name)
    for name in ['crysis','hlsl','codec','ce-ui','sfd']:
        if str(ROOT).encode() in (site/(name+'.mjs')).read_bytes():
            raise ValueError(f'Local build path in {name}')
    (dest/'files.json').write_text(json.dumps(rows,indent=2)+'\n')
    (dest/'Dockerfile').write_text("""ARG BASE
FROM ${BASE}
COPY --chown=1000:1000 site/ /site/crysis/
USER 1000:1000
ENTRYPOINT ["nginx"]
CMD ["-g","daemon off;"]
""")
    print(len(rows),'install files,',sum(row[1] for row in rows),'bytes')
    print(digest(site/'crysis.wasm'),'crysis.wasm')

if __name__=='__main__':
    import sys
    os.umask(0o077)
    path=Path(sys.argv[1]).resolve()
    if not path.is_relative_to((ROOT/'.work/preview').resolve()):
        raise SystemExit('Use a fresh destination under .work/preview')
    package(path)
