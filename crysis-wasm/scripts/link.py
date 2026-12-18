#!/usr/bin/env python3
"""Link the real CE2 game client, with strict symbol resolution."""
import json, hashlib, shlex, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from interfaces import generate
from compile import WORK,ROOT,CPP,FLAGS,object_root,OPT,save

def platform_object(source):
    obj=WORK/(source.stem+'.o')
    dep=obj.with_suffix('.d')
    key=obj.with_suffix('.key')
    cmd=(['emcc','-pthread','-std=gnu11','-O1','-I.work/deps/vkd3d-1.17/include']
          if source.suffix=='.c' else
          ['em++',*CPP,*FLAGS,'-I.work/generated','-Iplatform/dx9','-I.work/deps/mojo',
           '-I.work/Code/SDKs/DXSDK/Include'])
    if source.name=='launcher.cpp':cmd+=['-I.work/Code/CryEngine/CryAction']
    cmd+=['-MMD','-MF',str(dep),'-c',str(source),'-o',str(obj)]
    digest=hashlib.sha256(json.dumps(cmd).encode()).hexdigest()
    if obj.is_file() and dep.is_file() and key.is_file() and key.read_text()==digest:
        stamp=obj.stat().st_mtime_ns
        inputs=shlex.split(dep.read_text().replace(chr(92)+chr(10),' ').split(':',1)[1])
        if inputs and all(Path(p).is_file() and Path(p).stat().st_mtime_ns<=stamp for p in inputs):return obj
    key.unlink(missing_ok=True)
    subprocess.run(cmd,check=True)
    save(key,digest)
    return obj

def main():
    generate()
    modules=json.loads((WORK/'projects.json').read_text())
    dest=WORK/'runtime'
    dest.mkdir(parents=True,exist_ok=True)
    files=[]
    for name,info in modules.items():
        for src in info['sources']:
            path=object_root(name)/name/(src+'.o')
            if not path.is_file():sys.exit(f'Missing object {path}')
            files.append(path)
    print(f'Linking {len(files)} objects from {len(modules)} modules',flush=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        files.extend(pool.map(platform_object,sorted((ROOT/'platform').glob('*.cpp'))))
    files.extend([WORK/'mojo/mojo.a',WORK/'music/vorbis.a'])
    hlsl=platform_object(ROOT/'platform/hlsl.c')
    compiler=dest/'hlsl.mjs'
    lib=WORK/'vkd/vkd.a'
    if not compiler.exists() or not compiler.with_suffix('.wasm').exists() or compiler.stat().st_mtime<max(x.stat().st_mtime for x in (hlsl,lib,Path(__file__))):
        subprocess.run(['emcc',str(hlsl),str(lib),'--no-entry','-sMODULARIZE=1','-sEXPORT_ES6=1',
            '-sEXPORT_NAME=createCompiler','-sENVIRONMENT=worker,node','-sWASM_ASYNC_COMPILATION=0',
            '-sSTACK_SIZE=4194304','-sALLOW_MEMORY_GROWTH=1','-sMAXIMUM_MEMORY=268435456',
            '-sEXPORTED_FUNCTIONS=_ce_compile,_malloc,_free','-sEXPORTED_RUNTIME_METHODS=HEAPU8,HEAPU32,UTF8ToString',
            '-o',str(compiler)],check=True)
    opts=['-pthread','-sPTHREAD_POOL_SIZE=8','-sDEFAULT_PTHREAD_STACK_SIZE=2097152','--no-entry','-sMODULARIZE=1','-sEXPORT_ES6=1','-sEXPORT_NAME=createCryEngine',
          '-sENVIRONMENT=web,worker,node','-sEXPORTED_RUNTIME_METHODS=FS,WORKERFS,NODEFS,IDBFS,HEAPF32,ccall',
          '-lworkerfs.js','-lnodefs.js','-lidbfs.js','-sDISABLE_DEPRECATED_FIND_EVENT_TARGET_BEHAVIOR=0','-sGL_ENABLE_GET_PROC_ADDRESS=1','-sALLOW_TABLE_GROWTH=1','-sFORCE_FILESYSTEM=1',
          '-sALLOW_MEMORY_GROWTH=1','-sSTACK_SIZE=8388608','-sINITIAL_MEMORY=268435456',
          '-sMAXIMUM_MEMORY=2147483648','-sERROR_ON_UNDEFINED_SYMBOLS=1',
          '-Wl,--error-limit=0','-Wl,-Map=.work/client.map','-fno-strict-aliasing',
          '-sMIN_WEBGL_VERSION=2','-sMAX_WEBGL_VERSION=2','-g2']
    if OPT=='2':opts.append('-O2')
    save(WORK/'client.rsp',''.join('"'+str(p)+'"\n' for p in files))
    with (WORK/'link.log').open('wb') as log:
        result=subprocess.run(['em++','@.work/client.rsp',*opts,'-o',str(dest/'crysis.mjs')],
                            stdout=log,stderr=subprocess.STDOUT)
    if result.returncode:
        raw=(WORK/'link.log').read_text(errors='replace').splitlines()
        print('\n'.join(line[:200] for line in raw[:7]))
        sys.exit('Link failed. Full diagnostics in .work/link.log')
    print('Linked',dest/'crysis.wasm')

if __name__=='__main__':main()
