"""Read the pinned IVP project's literal build inputs without executing Waf."""
import ast
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess

source = Path('/ivp')
dest = Path('/out')
flags = ['-std=gnu++11', '-O2', '-fno-strict-aliasing', '-fPIC', '-msimd128', '-msse',
         '-DPOSIX=1', '-D_POSIX=1', '-DPLATFORM_POSIX=1', '-DGNUC', '-DNDEBUG',
         '-Wno-register','-Wno-deprecated-register','-Wno-unused-value','-Wno-parentheses']
if os.environ.get('IVP_THREADED') == '1':
    dest = dest / 'ivp'
    dest.mkdir(exist_ok=True)
    flags.append('-pthread')

def build(folder):
    project = source / folder
    tree = ast.parse((project / 'wscript').read_text())
    params = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            key = node.targets[0].id
            if key in ('PROJECT_NAME', 'source', 'includes'):
                params[key] = ast.literal_eval(node.value)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'append_unique':
            if ast.literal_eval(node.args[0]) == 'DEFINES':
                params['defines'] = ast.literal_eval(node.args[1])
    name = params['PROJECT_NAME']
    inc = ['-I' + str(project / d) for d in params['includes']]
    defs = ['-D' + d for d in params['defines']]
    def compile_one(file):
        path = (project / file).resolve()
        if not path.is_relative_to(source) or not path.is_file():
            raise ValueError(path)
        obj = Path('/tmp') / (name + '-' + path.name + '.o')
        subprocess.run(['em++', *flags, *inc, *defs, '-c', str(path), '-o', str(obj)],check=True)
        if obj.read_bytes()[:4] != b'\0asm':
            raise ValueError('Non-WASM object')
        return obj
    files = params['source']
    assert len({Path(f).name for f in files}) == len(files)
    with ThreadPoolExecutor(4) as workers:
        objs = list(workers.map(compile_one,files))
    archive = dest / ('lib' + name + '.a')
    archive.unlink(missing_ok=True)
    subprocess.run(['emar','rcs',archive,*objs],check=True)
    print(name,len(objs),'WASM objects',archive.stat().st_size,'bytes',flush=True)

for folder in ('ivp_physics','ivp_compact_builder','havana/havok/hk_base','havana/havok/hk_math','havana'):
    build(folder)
