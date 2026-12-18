"""Build selected game objects and their supporting engine libraries."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import re

from compile_flags import options_for

shared = [
    'usercmd','movevars_shared','gamemovement','baseplayer_shared',
    'portal/portal_gamemovement','portal/portal_base2d_shared','portal/portal_shareddefs',
    'portal/portal_placement','portal/portal_player_shared','portal/portalsimulation',
    'portal/portal_collideable_enumerator','portal/portal_util_shared','portal/prop_portal_shared',
    'portal/portal_playeranimstate','portal/paint_power_info','portal/paint_power_user_interface'
]
jobs = []
math_only=sys.argv[1:]==['mathlib']
roles=sys.argv[1:] or ['server','client']
lib=roles[0]+'.a' if len(roles)==1 else 'movement.a'
for role in roles:
    (Path('/out')/role/lib).unlink(missing_ok=True)
    if role=='tier0':
        # Only the top-level POSIX files. The unit test helper is absent
        # from the supplied tree and tier1 already contains pathmatch.
        inc=Path('tier0/tier0.inc').read_text(encoding='latin1').split('$folder')[0]
        units=re.findall(r'^\s*\$File\s+"([a-z0-9_]+\.cpp)"[ \t]*(\[[^\]]+\])?',inc,re.M|re.I)
        files=[src for src,cond in units if not cond or 'POSIX' in cond]
        assert len(files)==32 and len(set(files))==32
        jobs.extend((role,'tier0/'+s) for s in files)
        continue
    if role=='tier1':
        vpc=Path('tier1/tier1.vpc').read_text(encoding='latin1')
        files=re.findall(r'^\s*\$File\s+"([a-z0-9_]+\.cpp)"',vpc,re.M|re.I)
        files.remove('processor_detect.cpp')  # Windows
        assert len(files)==41 and len(set(files))==41
        jobs.extend((role,'tier1/'+s) for s in files)
        continue
    if role=='mathlib':
        # The only platform clauses in this revision select POSIX and non-OSX32.
        vpc=Path('mathlib/mathlib.vpc').read_text(encoding='latin1')
        files=re.findall(r'^\s*\$File\s+"([a-z0-9_]+\.cpp)"',vpc,re.M|re.I)
        assert len(files)==29 and len(set(files))==29
        jobs.extend((role,'mathlib/'+s) for s in files)
        continue
    prefix = 'c_' if role=='client' else ''
    common=['game/shared/'+s+'.cpp' for s in shared]
    local=['game/'+role+'/portal/'+prefix+s+'.cpp' for s in ('portal_player','portal_base2d','prop_portal')]
    if role=='client':
        local.append('game/shared/hl2/hl_gamemovement.cpp')
    jobs.extend((role,src) for src in common+local)

def compile_unit(item):
    role,src=item
    options=options_for(role)
    dest=Path('/out')/role
    dest.mkdir(exist_ok=True)
    obj=dest/(Path(src).stem+'.o')
    log=obj.with_suffix('.log')
    obj.unlink(missing_ok=True)
    with log.open('wb') as err:
        result=subprocess.run(['em++',*options,'-c',src,'-o',obj],stderr=err,stdout=err)
    if result.returncode or not obj.exists() or obj.read_bytes()[:4]!=b'\0asm':
        lines=log.read_text(errors='replace').splitlines()
        reason=next((s for s in lines if 'error:' in s),'See compiler log')
        print(role,src,reason[:180],flush=True)
        return False
    return True

with ThreadPoolExecutor(4) as pool:
    ok=list(pool.map(compile_unit,jobs))
print(sum(ok),'of',len(ok),lib,'objects compiled')
if not all(ok):
    sys.exit(1)
for role in roles:
    archive=Path('/out')/role/lib
    objects=[str(archive.parent/(Path(src).stem+'.o')) for r,src in jobs if r==role]
    subprocess.run(['emar','rcs',str(archive),*objects],check=True)
if math_only or roles==['tier0']:
    directory=Path('/out')/roles[0]
    log=directory/'link.log'
    dest=directory/'check.mjs'
    test='math-check.cpp' if math_only else 'platform-check.cpp'
    with log.open('wb') as err:
        subprocess.run(['em++',*options_for(roles[0]),'/bridge/'+test,str(archive),
                        '-sENVIRONMENT=node','-sEXIT_RUNTIME=1','-o',str(dest)],check=True,stderr=err)
