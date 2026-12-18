"""Compile the Portal 2 renderer against the WebGL ES translation layer."""
from pathlib import Path
import subprocess, ast, re, json
from concurrent.futures import ThreadPoolExecutor
from compile_flags import flags
from hashlib import sha256
import os
out=Path('/out/renderer')
base=out/'togles'
api=Path('materialsystem/shaderapidx9')
alias=out/'public/togl'
if not alias.exists(): alias.symlink_to('togles',target_is_directory=True)
mat=out/'public/materialsystem'
mat.mkdir(exist_ok=True)
name=mat/'IShader.h'
if not name.exists(): name.write_text('#include "materialsystem/ishader.h"\n')
tree=ast.parse((base/'wscript').read_text())
gles,=[ast.literal_eval(n.value) for n in ast.walk(tree) if isinstance(n,ast.Assign)
        and isinstance(n.targets[0],ast.Name) and n.targets[0].id=='source']
shader=[api/name.replace('$SHADERAPIDX9DIR/','') if '$SHADERAPIDX9DIR' in name else Path(name.replace('$SRCDIR/',''))
        for name in re.findall(r'^\s*\$File\s+"([^"]+\.cpp)"[ \t]*$',(api/'shaderapidx9_inc.vpc').read_text().replace('\\','/'),re.M)]
# Exclude the other project's placeholder display database.
sources=[base/path for path in gles if path!='linuxwin/asanstubs.cpp']+shader+[Path('appframework/sdlmgr.cpp'),Path('/bridge/web-window.cpp'),Path('/bridge/web-room.cpp')]
assert len(gles)==12 and len(shader)==17 and len({s.name for s in sources})==31
target=Path('/out/native/shaderapidx9')
target.mkdir(exist_ok=True)
archive=target/'shaderapidx9.a'
archive.unlink(missing_ok=True)
options=['-I/out/renderer/public','-I/out/renderer/togles','-Ipublic/mathlib','-Imaterialsystem','-I'+str(api)]
options+=[x for x in flags if not x.startswith('-Igame/') and x not in ('-DUSES_SAVERESTORE','-DPORTAL')]
options+=['-DTOGLES','-DGL_GLEXT_PROTOTYPES','-Wno-error=c++11-narrowing','-Wno-macro-redefined','-Wno-writable-strings']
# Case-sensitive includes and removed desktop-only APIs. Use the game's
# launcher contract, which owns the window across GL contexts.
for file in ('appframework/AppFramework.h','appframework/IAppSystemGroup.h','tier1/KeyValues.h','inputsystem/ButtonCode.h'):
    header=out/'public'/file
    header.parent.mkdir(exist_ok=True)
    header.write_text('#include "'+file.lower()+'"\n')
from web_display import prepare
patches={
  'sdlmgr.cpp':prepare(out),
  'glentrypoints.cpp':[(r'const int NEED_MINOR = 2;', 'const int NEED_MINOR = 0;'), # WebGL 2 exposes OpenGL ES 3.0.
      (r'\Z','\n#include "/bridge/web-render-check.inc"\n'),(r'#include <GL/glx.h>','#include <emscripten/html5_webgl.h>'),
      (r'static void \*togles_l_gles = NULL;',''),
      (r'togles_l_gles = dlopen\("__main__", RTLD_LAZY\);','gGL_GetProcAddressCallback = callback;'),
      (r'if \(retval != NULL\) okay = true;', ''),
      (r'okay = \(okay && \(retval != NULL\)\);','if (bRequired && !retval) okay = false;'),
      (r'if \(bRequired && !okay\)','if (bRequired && !retval)'),
      (r'dlsym\( togles_l_gles, fn \)','emscripten_webgl_get_proc_address(fn)')],
  'glmgrbasics.cpp':[(r'\btmLeave\(', 'TM_LEAVE('),('#ifdef LINUX\n#include <linux/sysctl.h>','#if defined(LINUX) && !defined(__EMSCRIPTEN__)\n#include <linux/sysctl.h>')],
  'glmgr.cpp':[(r'inline void IncrementWindowRefCount\(\)[\s\S]+?(?=inline void ShowPixels\()', ''),
               (r'^\s*IncrementWindowRefCount\(\);',''),(r'^\s*DecrementWindowRefCount\(\);','')],
  # Link status and the corresponding log belong to a WebGLProgram.
  'cglmprogram.cpp':[
      (r'glGetShaderiv\(m_program, GL_INFO_LOG_LENGTH, &maxLength\)',
       'glGetProgramiv(m_program, GL_INFO_LOG_LENGTH, &maxLength)'),
      (r'Msg\("shader %d link log: %s\\n", m_program, log\);',
       r'printf("WebGL program %d link failure: %s\\n", m_program, log);')],
  'cglmbuffer.cpp':[(r'GLbitfield parms = GL_MAP_WRITE_BIT [^;]+;', '''GLbitfield parms = GL_MAP_WRITE_BIT |
            (pParams->m_bDiscard ? GL_MAP_INVALIDATE_BUFFER_BIT : GL_MAP_INVALIDATE_RANGE_BIT) |
            (m_bEnableExplicitFlush ? GL_MAP_FLUSH_EXPLICIT_BIT : 0);'''),(r'\bMax\( m_nOffset','MAX( m_nOffset')],
  # Shader Model 3 color registers need explicit ES vertex outputs.
  'dx9asmtogl2.cpp':[
      (r'if\( !m_bFrontColor \)(?=[^}]+}\s+PrintToBufWithIndents[^;]*"%s = oTempT)',
       '''if(dwUsageIndex && !m_bFrontSecondaryColor)
                {
                    StrcatToHeaderCode("varying highp vec4 _gl_FrontSecondaryColor;\\\\n");
                    m_bFrontSecondaryColor=true;
                }
                if(!dwUsageIndex && !m_bFrontColor)'''),
      ('"gl_FrontSecondaryColor"', '"_gl_FrontSecondaryColor"')],
  # A tight zero-timeout WebGL fence loop blocks the worker that must
  # yield before a fence status can change. Complete() has synchronous
  # semantics. Leave the asynchronous IsDone() poll on the fast path.
  'cglmquery.cpp':[(r'GLenum syncstate;[\s\S]*?while \(syncstate == GL_TIMEOUT_EXPIRED\);','gGL->glFinish();')],
  'cglmtex.cpp':[(r'(?=^void convert_texture\()', '#include "/bridge/web-texels.h"\n'),
                 (r'(?=^\tswitch\( target \)\n\t\{\n\t\tcase GL_TEXTURE_CUBE_MAP:)',
                   '#include "/bridge/web-upload.inc"\n'),
                 (r'if\( internalformat == GL_SRGB8 && format == GL_RGBA \)',
                   'if (internalformat==GL_RGB8 && format==GL_RGBA) internalformat=GL_RGBA8;\n\t\\g<0>'),
                 ('GL_MAP_UNSYNCHRONIZED_BIT','GL_MAP_INVALIDATE_RANGE_BIT'),('FCVAR_INTERNAL_USE','0')],
  # Portal 2 shadow depth sampler slots differ from legacy ToGLES for
  # worldtwotextureblend (s7 vs s2), lightmappedgeneric (s14 vs s15), and
  # Portal 2 shaders (paintblob, blob, worldimposter, icesurface).
  'dxabstract.cpp':[
      (r'else if \( V_stristr\( pName, "worldtwotextureblend_ps" \) \)\s*\{\s*return \(1<<2\);\s*\}',
       '''else if ( V_stristr( pName, "worldtwotextureblend_ps" ) )
	{
		return (1<<7);
	}
	else if ( V_stristr( pName, "paintblob_ps" ) )
	{
		return (1<<8);
	}
	else if ( V_stristr( pName, "blob_ps" ) )
	{
		return (1<<7);
	}
	else if ( V_stristr( pName, "worldimposter_ps" ) )
	{
		return (1<<2);
	}
	else if ( V_stristr( pName, "icesurface_ps" ) )
	{
		return (1<<8);
	}'''),
      (r'else if \( V_stristr\( pName, "lightmappedgeneric_ps" \) \)\s*\{\s*return \(1<<15\);\s*\}',
       'else if ( V_stristr( pName, "lightmappedgeneric_ps" ) )\n\t{\n\t\treturn (1<<14);\n\t}')],
  # The GL loader and ShaderAPI share a single side module.
  # Desktop GL retains programs for process exit. A worker can repeatedly
  # start a game, so release the actual shader dictionaries before the device.
  'vertexshaderdx8.cpp':[
      (r'(void CShaderManager::DestroyAllShaders\( void \)\s*\{)\s*#ifdef DX_TO_GL_ABSTRACTION\s*return;\s*#endif',r'\1'),
      (r'ConVar mat_autosave_glshaders\( "mat_autosave_glshaders", "1" \);',
       'ConVar mat_autosave_glshaders( "mat_autosave_glshaders", "0" );')],
  'shaderdevicedx8.cpp':[
      # WebGL 2 lacks desktop user clip planes. The GLES translation of
      # GLClipPlaneEquation is a no-op. Advertise zero hardware planes so
      # CMatRenderContext uses the projection matrix for portal exits.
      (r'pCaps->m_MaxUserClipPlanes = caps\.MaxUserClipPlanes;', 'pCaps->m_MaxUserClipPlanes = 0;'),
      # This D3D bridge exposes no vertex texture samplers. The studio
      # and generic SM3 shaders require them, so use Portal 2's SM2b path.
      (r'pCaps->m_SupportsShaderModel_3_0 = IsOSX\(\) \? false : true;', 'pCaps->m_SupportsShaderModel_3_0 = false;'),
      (r'COpenGLEntryPoints \*gGL = NULL;','extern COpenGLEntryPoints *gGL;'),(r'if \( pVendorID > 0 \)','if ( nVendorID > 0 )')],
  # WebGL requires identically sized depth and color attachments, including
  # the smaller render targets allocated during Host_Init.
  'shaderapidx8.cpp':[(r'(bool CShaderAPIDx8::DoRenderTargetsNeedSeparateDepthBuffer\(\) const\s*\{\s*LOCK_SHADERAPI\(\);)\s*return m_PresentParameters.MultiSampleType != D3DMULTISAMPLE_NONE;',
    r'\1\n\treturn true;'),
    (r'SetSamplerStates\( sampler, uTexWrap, vTexWrap, wTexWrap, minFilter, magFilter, mipFilter \)',
    'SetSamplerStates( sampler, uTexWrap, vTexWrap, wTexWrap, minFilter, magFilter, mipFilter, 0, 0.f )')]
}
def source_file(src):
    if src.name not in patches: return src
    text=src.read_text(encoding='latin1')
    for pattern,replacement in patches[src.name]:
        text,n=re.subn(pattern,replacement,text,flags=re.MULTILINE)
        if n!=1: raise ValueError((src,pattern,n))
    derived=out/src.name
    derived.write_text(text,encoding='latin1')
    return derived
options+=['-DIsWasm()=1','-I/out/renderer/togles/linuxwin']
def compile_one(src):
    original=src
    src=source_file(src)
    obj=target/(src.name+'.o')
    log=target/(src.name+'.log')
    local=options+(['-DTOGL_DLL_EXPORT'] if original.is_relative_to(base) or src.name=='sdlmgr.cpp' else ['-DSHADERAPIDX9','-DSHADER_DLL_EXPORT','-DPROTECTED_THINGS_ENABLE'])
    if src.suffix=='.c':
        cmd=['emcc','-pthread','-O1','-fPIC','-c',src,'-o',obj]
    else:
        cmd=['em++',*local,'-c',src,'-o',obj]
    with log.open('wb') as stream:
        rc=subprocess.run(cmd,stdout=stream,stderr=stream).returncode
    if rc:
        return original.name,None,next((l for l in log.read_text(errors='replace').splitlines() if 'error:' in l),'compile failed')
    return original.name,dict(obj=obj.name,sha256=sha256(obj.read_bytes()).hexdigest()),None
with ThreadPoolExecutor(5) as pool:
    results=list(pool.map(compile_one,sources))
objects={k:v for k,v,e in results if v}
failures={k:e for k,v,e in results if e}
(target/'build.json').write_text(json.dumps(dict(source=os.environ['REVISION'],sdk=os.environ['SDK'],
    togles=os.environ['TOGLES'],flags=options,objects=objects,failures=failures,missing=[]),indent=2))
print('WebGL renderer',len(objects),'compiled,',len(failures),'failed')
if failures:
    print(*list(dict.fromkeys(failures.values()))[:6],sep='\n')
    raise SystemExit(1)
subprocess.run(['emar','rcs',archive,*[target/v['obj'] for v in objects.values()]],check=True)
