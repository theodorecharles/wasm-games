#!/usr/bin/env python3
"""Compile the selected UnifiedCrysis projects. Do not run vendor build steps."""
import argparse
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import json, shlex, subprocess, sys, hashlib
from stage import ROOT, WORK, STAGE, save

os.chdir(ROOT)
os.umask(0o077)
SDK=WORK/'sdk'
if (SDK/'emscripten/em++').exists():
    os.environ['EM_CONFIG']=str(SDK/'.emscripten')
    os.environ['PATH']=str(SDK/'emscripten')+os.pathsep+os.environ['PATH']
os.environ['EMCC_CORES']='2'
FLAGS='-pthread -DLINUX -DLINUX32 -D_RELEASE -DNDEBUG -DNOT_USE_CRY_MEMORY_MANAGER -DCRYENGINE_WASM -D_LIB -ffunction-sections -fdata-sections -fno-strict-aliasing -Wno-everything -ferror-limit=30 -fno-caret-diagnostics -Iplatform -I.work/Code/CryEngine/CryCommon'.split()
# Keep the diagnostic and release objects independent so that comparing
# a release regression does not invalidate all 1,459 object files.
OPT=os.environ.get('CE_OPT','2')
if OPT not in ('0','2'):sys.exit('CE_OPT must be 0 or 2')
OBJECTS=Path('.work/obj-opt' if OPT=='2' else '.work/obj')
BASE_FLAGS=FLAGS
if OPT=='2':FLAGS=FLAGS+['-O2','-fwrapv']

# Preserve the known working compiler settings for the single-player
# local channel and for the level's AI initialization.
BASELINE={'CryNetwork','CryAISystem'}
def object_root(name):
    return Path('.work/obj') if name in BASELINE else OBJECTS

CPP='-std=gnu++14 -D_STLP_NO_THREADS -fms-extensions -fdelayed-template-parsing -include platform/wasm.hpp'.split()
MODULE={
 'CrySoundSystem':['-I.work/deps/libogg-1.3.5/include','-I.work/deps/libvorbis-1.3.7/include'],
 'CryFont':['-I.work/Code/CryEngine/CryFont/FreeType2/include'],
 'CryNetwork':['-D_LINUX'],
 'XRenderD3D9':['-Iplatform/dx9','-I.work/Code/CryEngine/RenderDll/Common/Textures/Image/NVDXT','-I.work/Code/CryEngine/RenderDll','-DDIRECT3D9','-DXRENDERD3D9_EXPORTS','-D_RENDERER','-DENABLE_FRAME_PROFILER'],
 'GameDLL_Crysis':['-DGAMEDLL_EXPORTS'],
}

def arguments(name,info,source):
    cpp=not source.endswith('.c')
    flags=['em++',*CPP] if cpp else ['emcc','-std=gnu11']
    if os.getenv('CE_SAMPLE') and name=='XRenderD3D9' and cpp:
        flags+=['-fsanitize-coverage=trace-pc-guard']
    for inc in dict.fromkeys([str(Path(info['project']).parent),*info['includes']]):
        if inc not in ('CryEngine/CryCommon','CryEngine/CrySoundSystem/oggvorbis/inc'):flags.append('-I.work/Code/'+inc)
    common=BASE_FLAGS if name in BASELINE else FLAGS
    return [*flags,*common,*MODULE.get(name,[]),'-c','.work/Code/'+source]

def build(name,info,source,retry):
    out=object_root(name)/name/source
    out.parent.mkdir(parents=True,exist_ok=True)
    obj=Path(str(out)+'.o')
    dep=Path(str(out)+'.d')
    sign=Path(str(out)+'.key')
    log=Path(str(out)+'.log')
    cmd=arguments(name,info,source)+['-MMD','-MF',str(dep),'-o',str(obj)]
    digest=hashlib.sha256(json.dumps(cmd).encode()).hexdigest()
    if not retry and obj.is_file() and dep.is_file() and sign.is_file() and sign.read_text()==digest:
        t=obj.stat().st_mtime_ns
        inputs=shlex.split(dep.read_text().replace('\\\n',' ').split(':',1)[1])
        if inputs and all(Path(x).is_file() and Path(x).stat().st_mtime_ns<=t for x in inputs):return 0
    sign.unlink(missing_ok=True)
    r=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    save(log,r.stdout)
    if r.returncode or not obj.is_file():
        obj.unlink(missing_ok=True)
        return 1
    save(sign,digest)
    return 0

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('projects',nargs='*')
    ap.add_argument('-j',type=int,default=min(12,os.cpu_count() or 2))
    ap.add_argument('--match',default='')
    ap.add_argument('--force',action='store_true')
    args=ap.parse_args()
    modules=json.loads((WORK/'projects.json').read_text())
    failures=0
    selection=args.projects or list(modules)
    def selected(name):
        info=modules[name]
        return [(name,info,src) for src in info['sources'] if args.match.lower() in src.lower()]
    work=[item for name in selection for item in selected(name)]
    if not work:sys.exit('No matching translation units')
    results=Counter()
    totals=Counter(name for name,_,_ in work)
    print(f'Compiling {len(work)} translation units',flush=True)
    with ThreadPoolExecutor(max_workers=args.j) as pool:
        tasks={pool.submit(build,*job,args.force):job[0] for job in work}
        for task in as_completed(tasks):
            name=tasks[task]
            failed=task.result()
            results[name,failed]+=1
            failures+=failed
            if results[name,0]+results[name,1]==totals[name]:
                print(f'{name:20} {results[name,0]:4}/{totals[name]:4} compiled',flush=True)
    print(f'{len(work)-failures} compiled, {failures} failed',flush=True)
    return int(failures>0)

if __name__=='__main__':sys.exit(main())
