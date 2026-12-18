"""Read source lists for the pinned Portal 2 POSIX projects without executing VPC.
Only the build-time file selection syntax used by these projects is supported.
"""
import posixpath
import re
from pathlib import Path

LIBRARIES = {
    'interfaces':'interfaces/interfaces.vpc',
    'tier2':'tier2/tier2.vpc', 'tier3':'tier3/tier3.vpc',
    'appframework':'appframework/appframework.vpc', 'choreoobjects':'choreoobjects/choreoobjects.vpc',
    'vgui_controls':'vgui2/vgui_controls/vgui_controls.vpc',
    'matsys_controls':'vgui2/matsys_controls/matsys_controls.vpc',
    # game_controls requires the alternate UISYSTEM2 client, disabled here.
    'bonesetup':'bonesetup/bonesetup.vpc','dmxloader':'dmxloader/dmxloader.vpc',
    'raytrace':'raytrace/raytrace.vpc','meshutils':'meshutils/meshutils.vpc',
    'videocfg':'videocfg/videocfg.vpc','vpklib':'vpklib/vpklib.vpc',
    'bzip2':'utils/bzip2/bzip2.vpc','jpeglib':'utils/jpeglib/jpeglib.vpc',
    'particles':'particles/particles_inc.vpc', 'blobulator':'blobulator/blobulator.vpc',
    'bitmap':'bitmap/bitmap.vpc', 'vtf':'vtf/vtf.vpc', 'vstdlib':'vstdlib/vstdlib.inc'
}
SYSTEMS = {
    'vscript':'vscript/vscript.vpc', 'matchmaking':'matchmaking/matchmaking_portal2_inc.vpc',
    'vgui_surfacelib':'vgui2/vgui_surfacelib/vgui_surfacelib.vpc',
    'vgui2':'vgui2/src/vgui_dll.vpc',
    'vguimatsurface':'vguimatsurface/vguimatsurface.vpc',
    'filesystem_stdio':'filesystem/filesystem_stdio.vpc', 'datacache':'datacache/datacache.vpc',
    'inputsystem':'inputsystem/inputsystem.vpc','studiorender':'studiorender/studiorender.vpc',
    'stdshader_dx9':'materialsystem/stdshaders/stdshader_dx9_inc.vpc',
    'stdshader_dbg':'materialsystem/stdshaders/stdshader_dbg.vpc',
    'materialsystem':'materialsystem/materialsystem.vpc','shaderlib':'materialsystem/shaderlib/shaderlib_inc.vpc',
    'scenefilecache':'scenefilecache/scenefilecache.vpc','soundemittersystem':'soundemittersystem/soundemittersystem.vpc'
}
PROJECTS = {
    **{role:[name] for role,name in LIBRARIES.items()},
    **{role:[name] for role,name in SYSTEMS.items()},
    'matchmaking': ['matchmaking/matchmaking_base_inc.vpc', SYSTEMS['matchmaking']],
    'engine': ['engine/engine_inc.vpc','engine/engine_linux_excludes.vpc'],
    'server': ['game/server/server_base.vpc','game/server/server_portal_base.vpc','game/server/server_portal2.vpc'],
    'client': ['game/client/client_base.vpc','game/client/client_portal_base.vpc','game/client/client_portal2.vpc']
}
TRUE = {'POSIX','LINUX','LINUXALL','PORTAL2','GL','NO_STEAM'}
FALSE = {'WIN32','WIN64','WINDOWS','X360','PS3','OSX','OSXALL','DEDICATED',
         'SOB','NO_CEG','UPLOAD_CEG','CERT','IFDEF_GAMEUI_UISYSTEM2_ENABLED'}

def enabled(expression):
    """Parse the boolean subset used for project and file conditions."""
    tokens = re.findall(r'\$\w+|&&|\|\||[!()]|\S',expression.upper())
    def term():
        t=tokens.pop(0)
        if t=='!':
            return not term()
        if t=='(':
            result=disjunction()
            if tokens.pop(0)!=')':
                raise ValueError(expression)
            return result
        if not t.startswith('$') or t[1:] not in TRUE | FALSE:
            raise ValueError('Unknown platform condition '+t)
        return t[1:] in TRUE
    def conjunction():
        value=term()
        while tokens[:1]==['&&']:
            tokens.pop(0)
            value=term() and value
        return value
    def disjunction():
        value=conjunction()
        while tokens[:1]==['||']:
            tokens.pop(0)
            value=conjunction() or value
        return value
    value=disjunction() if tokens else True
    if tokens:
        raise ValueError(expression)
    return value

def select(project,root=Path('.')):
    active=[True]
    child=True
    mode=None
    for number,raw in enumerate((root/project).read_text(encoding='latin1').splitlines(),1):
        line=raw.partition('//')[0].strip()
        if not line:
            continue
        if line=='{':
            active.append(active[-1] and child)
            child=True
            continue
        if line=='}':
            active.pop()
            child=True
            continue
        conditions=re.findall(r'\[([^\]]+)\]',line)
        if re.match(r'\$(folder|project)\b',line,re.I):
            child=all(enabled(expr) for expr in conditions)
            # The game coordinator is not part of the offline client/server.
            if re.match(r'\$folder\s+"(economy|protobuf files)"',line,re.I):
                child=False
            continue
        match=re.match(r'(-?\$file)\s+(.*)',line,re.I)
        if match:
            mode='remove' if match[1].startswith('-') else 'add'
            line=match[2]
        if mode:
            source=re.match(r'"([^"]+\.(?:cpp|cc|cxx|c))"',line,re.I)
            if source and active[-1] and all(enabled(expr) for expr in conditions):
                path=source[1].replace('\\','/')
                if project.name=='matchmaking_portal2_inc.vpc':
                    path=path.replace('$GAMESUBDIR/','portal2/')
                if project.name=='stdshader_dx9_inc.vpc':
                    path=path.replace('$STDSHADERSDIR/','')
                if project.name=='shaderlib_inc.vpc':
                    path=path.replace('$SHADERLIBDIR/','')
                path=re.sub(r'^\$ESRCDIR/','',path,flags=re.I)
                if path.upper().startswith('$SRCDIR/'):
                    path=path[8:]
                else:
                    path=str(project.parent/path)
                path=posixpath.normpath(path)
                if '$' in path or '/../' in path or path.startswith(('/','../')):
                    raise ValueError((project,number,path))
                yield mode,path
            if not line.endswith('\\'):
                mode=None
    if len(active)!=1:
        raise ValueError('Unbalanced folders in '+str(project))

def inventory(root,role):
    selected={}
    for name in PROJECTS[role]:
        for action,path in select(Path(name),root):
            key=path.lower()
            if action=='remove':
                selected.pop(key,None)
            else:
                selected[key]=path
    if role=='vstdlib':
        # This archive is linked on demand. No campaign target references the
        # old x86 stack switcher. A future consumer must supply a WASM version.
        del selected['vstdlib/coroutine.cpp']
    if role=='vscript':
        # The campaign selects Squirrel. Its TCP debugger is desktop-only.
        selected={key:path for key,path in selected.items()
                  if (key=='vscript/vscript.cpp' or '/squirrel/' in key)
                  and not key.endswith(('/sqrdbg.cpp','/sqdbgserver.cpp'))}
    if role=='server':
        # Authored entities in sp_a2_bts4 and sp_a2_bts5. The implementation
        # is supplied in the checkout but omitted by server_portal2.vpc.
        builder='game/server/hl2/ai_addon_builder.cpp'
        selected[builder]=builder
    if role=='bzip2':
        # Only the bzip2 command-line tool defines main() and consumes the
        # C-only V_isspace symbol. The library API is in bzlib.c.
        del selected['utils/bzip2/bzip2.c']
    available=[]
    missing=[]
    for path in selected.values():
        if (root/path).is_file():
            available.append(path)
        elif (root/path.lower()).is_file():
            available.append(path.lower())
        else:
            missing.append(path)
    return available,missing

if __name__=='__main__':
    for role in PROJECTS:
        paths,absent=inventory(Path.cwd(),role)
        print(role,len(paths),'available',len(absent),'absent',absent[:20])
