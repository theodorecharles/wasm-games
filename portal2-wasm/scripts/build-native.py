"""Compile the POSIX VPC source sets into private, per-role WASM archives."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import os
import re
import subprocess
import sys
import time
from projects import inventory
from compile_flags import options_for

revision, sdk = os.environ['REVISION'], os.environ['SDK']
src = Path('/src')
out = Path('/out/native')
vfs = json.loads(Path('/out/vfs.json').read_text())
overlays = {str(Path(row['name']).relative_to(src)):sha256(Path(row['external-contents']).read_bytes()).hexdigest()
            for row in vfs['roots']}
for header in list(Path('/bridge').glob('*.h'))+list(Path('/bridge').glob('*.inc')):
    overlays[str(header)]=sha256(header.read_bytes()).hexdigest()

def report_error(log):
    output=log.read_text(errors='replace').splitlines()
    return next((s for s in output if 'error:' in s),output[-1] if output else 'Compiler terminated')[:250]

def compile_role(role):
    began=time.monotonic()
    directory=out/role
    directory.mkdir(parents=True,exist_ok=True)
    paths,missing=inventory(src,role)
    flags=options_for(role)+['-Wno-macro-redefined','-Wno-parentheses-equality',
        '-Wno-expansion-to-defined','-Wno-writable-strings','-Wno-nontrivial-memcall']
    status=directory/'build.json'
    archive=directory/(role+'.a')
    archive.unlink(missing_ok=True)
    cache=json.loads(status.read_text()) if status.exists() else {}
    identity={'source':revision,'sdk':sdk,'flags':flags,
              'generated':{p.name:sha256(p.read_bytes()).hexdigest() for p in Path('/out/generated').glob('*.h')}}
    same=all(cache.get(k)==v for k,v in identity.items()) and 'headers' in cache
    previous=cache.get('objects',{}) if same else {}
    changed={k for k,v in overlays.items() if cache.get('overlays',{}).get(k)!=v}
    changed.update(set(cache.get('overlays',{}))-set(overlays))
    objects={}
    failures={}
    pch=None
    includes_pch=set()
    print(role,len(paths),'files,',len(missing),'missing')
    if role in ('server','client'):
        header='game/'+role+'/cbase.h'
        target=directory/'cbase.pch'
        log=directory/'pch.log'
        # Only use a precompiled header if it is the first directive.
        for name in paths:
            prefix=Path(name).read_bytes()[:4096].decode('latin1')
            if re.match(r'^(?:\s|//[^\n]*\n|/\*.*?\*/)*#\s*include\s+["<]cbase\.h[">]',prefix,re.S):
                includes_pch.add(name)
        with log.open('wb') as stream:
            rc=subprocess.run(['em++',*flags,'-x','c++-header',header,'-o',target],stdout=stream,stderr=stream).returncode
        if not rc and target.exists():
            pch=target
            print('Using PCH for',len(includes_pch),'units')
        else:
            print('PCH unavailable', report_error(log))

    def compile_one(name):
        obj=directory/(name.replace('/','__')+'.o')
        meta=previous.get(name)
        use_pch=bool(pch and name in includes_pch)
        if (meta and obj.is_file() and meta['pch']==use_pch and
                not changed.intersection(cache['headers'][idx] for idx in meta['includes']) and
                not (use_pch and any(s.endswith(('.h','.inl','.hpp')) and not s.startswith('/bridge/') for s in changed)) and
                sha256(obj.read_bytes()).hexdigest()==meta['sha256']):
            return name,meta,None,True
        stat=os.statvfs(directory)
        if stat.f_frsize*stat.f_bavail<250*1024**3:
            raise RuntimeError('Low space')
        log=obj.with_suffix('.log')
        deps=obj.with_suffix('.d')
        args=['emcc' if name.endswith('.c') else 'em++',*flags,'-MMD','-MF',deps]
        if use_pch:
            args+=['-include-pch',pch]
        obj.unlink(missing_ok=True)
        with log.open('wb') as stream:
            rc=subprocess.run([*args,'-c',name,'-o',obj],stdout=stream,stderr=stream).returncode
        if rc or not obj.is_file() or obj.read_bytes()[:4]!=b'\0asm':
            return name,None,report_error(log),False
        # The input checkout is pinned. Overlay edits are the only dependency changes.
        included=deps.read_text().replace('\\\n',' ').split(':',1)[1].split()
        includes=set()
        for path in included:
            path=os.path.normpath(path)
            if path.endswith('.pch'):
                continue
            includes.add(path.removeprefix('/src/').removeprefix('/out/overlay/'))
        row={'obj':obj.name,'pch':use_pch,'sha256':sha256(obj.read_bytes()).hexdigest(),
             'includes':sorted(includes)}
        return name,row,None,False

    def save():
        doc={**identity,'overlays':overlays,'missing':missing,'objects':objects,'failures':failures,
             'headers':list(indices)}
        tmp=status.with_suffix('.tmp')
        tmp.write_text(json.dumps(doc,indent=1)+'\n')
        tmp.replace(status)

    indices={name:idx for idx,name in enumerate(cache.get('headers',[]))} if same else {}
    reused=0
    with ThreadPoolExecutor(6) as pool:
        for i,(name,row,reason,cached) in enumerate(pool.map(compile_one,paths),1):
            if reason:
                failures[name]=reason
                if len(failures)<=4: print(name,reason)
            else:
                if not cached:
                    row['includes']=[indices.setdefault(path,len(indices)) for path in row['includes']]
                objects[name]=row
                reused+=int(cached)
            if i%50==0:
                save()
                print(role,i,'of',len(paths),'failed',len(failures),'cached',reused)
    save()
    print(role,len(objects),'compiled,',len(failures),'failed in',round(time.monotonic()-began,1),'seconds')
    if missing or failures or not paths:
        return False
    subprocess.run(['emar','rcs',archive,*[directory/m['obj'] for m in objects.values()]],check=True)
    return True

if __name__=='__main__':
    ok=[compile_role(role) for role in sys.argv[1:]]
    if not all(ok):
        sys.exit(1)
