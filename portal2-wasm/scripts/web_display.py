"""Use the worker canvas as the SDL launcher's sole display and GL context."""
import re
from pathlib import Path

def prepare(out):
    # Retain the game's SDL event queue, window state, key mapping and display
    # database. The worker already owns presentation and the GL context.
    display=Path('appframework/glmdisplaydb_linuxwin.inl').read_text(encoding='latin1')
    def change(pattern,replacement):
        nonlocal display
        display,count=re.subn(pattern,replacement,display,flags=re.M)
        if count!=1: raise ValueError(('display',pattern,count))
    change(r'm_info\.m_hasMixedAttachmentSizes = .*?;', 'm_info.m_hasMixedAttachmentSizes = true;')
    change(r'm_info\.m_hasBGRA = .*?;', 'm_info.m_hasBGRA = false;')
    change(r'm_info\.m_hasOcclusionQuery = [\s\S]*?m_info\.m_hasUniformBuffers = .*?;', '''m_info.m_hasOcclusionQuery = true;
        m_info.m_hasFramebufferBlit = true;
        GLint aniso=1;
        if(strstr((const char *)gGL->glGetString(GL_EXTENSIONS),"EXT_texture_filter_anisotropic"))
            gGL->glGetIntegerv(0x84ff,&aniso);
        m_info.m_maxAniso = clamp<int>(aniso,1,16);
        m_info.m_hasBindableUniforms = false;
        m_info.m_hasUniformBuffers = true;''')
    change(r'if \( gGL->m_bHave_GL_EXT_framebuffer_multisample_blit_scaled \)[^{]*\{[^}]*\}', '')
    # WebGL has no driver-specific video memory counters. Keep the
    # original fallback budget in PopulateRenderers.
    change(r'DebugPrintf\( "GL_NVX_gpu_memory_info:[\s\S]*?(?=fields\.m_vidMemory = MAX)', '')
    change(r'int nummodes = SDL_GetNumVideoDisplays\(\);[\s\S]*?(?=^        static const struct)',
           'int nummodes=0,cw=0,ch=0;\n        if(canvasSize(cw,ch)) m_modes->AddToTail(new GLMDisplayMode(cw,ch,0));\n')
    (out/'glmdisplaydb_linuxwin.inl').write_text(display,encoding='latin1')

    return [
      (r'#include "SDL_opengl.h"','#include <emscripten/html5_webgl.h>'),
      (r'COpenGLEntryPoints \*gGL = NULL;', '''extern COpenGLEntryPoints *gGL;
static bool canvasSize(int &width,int &height) {
    auto ctx=emscripten_webgl_get_current_context();
    return ctx && emscripten_webgl_get_drawing_buffer_size(ctx,&width,&height)==EMSCRIPTEN_RESULT_SUCCESS
        && width>0 && height>0;
}'''),
      (r'(static int GetLargestDisplaySize\( int& Width, int& Height \)\s*\{)[\s\S]*?^}',r'''\1
    return canvasSize(Width,Height) ? 0 : -1;
}'''),
      (r'(void CSDLMgr::GetNativeDisplayInfo\([^\n]*\)\s*\{)[\s\S]*?^}',r'''\1
    int w=0,h=0;
    canvasSize(w,h);
    nWidth=w; nHeight=h; nRefreshHz=0;
}'''),
      (r'ILauncherMgr \*g_pLauncherMgr = NULL;', 'extern ILauncherMgr *g_pLauncherMgr;'),
      (r'if \(SDL_Init\(SDL_INIT_VIDEO\)', '''// Use SDL for window events only. WebGL draws to the real worker canvas.
        SDL_setenv("SDL_VIDEODRIVER","dummy",1);
        if (SDL_Init(SDL_INIT_VIDEO)'''),
      (r'if \(SDL_GL_LoadLibrary\(NULL\)[\s\S]*?;', ''),
      (r'if \(!CreateHiddenGameWindow\("", true, 640, 480\)\)', '''int cw=0,ch=0;
    if(!canvasSize(cw,ch) || !CreateHiddenGameWindow("",true,cw,ch))'''),
      (r'glDeleteFramebuffersEXT\(', 'glDeleteFramebuffers('),
      (r'SDL_GL_UnloadLibrary\(\);', 'delete m_displayDB; m_displayDB=nullptr;'),
      (r'flags \|= SDL_WINDOW_OPENGL;', ''),
      (r'm_GLContext = SDL_GL_CreateContext\(m_Window\);[\s\S]*?(?=\n#endif // DX_TO_GL_ABSTRACTION)', '''m_GLContext = (SDL_GLContext)emscripten_webgl_get_current_context();
    if (!m_GLContext) return false;
    gGL=GetOpenGLEntryPoints(nullptr);
    if (!gGL || !gGL->m_bHave_OpenGL) return false;
    gGL->glGenFramebuffers(1,&m_readFBO);
    gGL->glViewport(0,0,width,height);
    gGL->glScissor(0,0,width,height);'''),
      (r'return \(PseudoGLContextPtr\) SDL_GL_CreateContext\(m_Window\);','return nullptr; // One context per worker.'),
      (r'if \( \(SDL_GLContext\)hContext != m_GLContext \)[^{]*\{[^}]*\}', 'Assert(!hContext || (SDL_GLContext)hContext==m_GLContext);'),
      (r'return SDL_GL_MakeCurrent\(m_Window, \(SDL_GLContext\)hContext \) == 0;', '''return (!hContext || (SDL_GLContext)hContext==m_GLContext) &&
        emscripten_webgl_make_context_current((EMSCRIPTEN_WEBGL_CONTEXT_HANDLE)hContext)==EMSCRIPTEN_RESULT_SUCCESS;'''),
      (r'void CSDLMgr::ShowPixels\( CShowPixelsParams \*params \)[\s\S]*?^}', '#include "/bridge/web-present.inc"'),
      (r'SDL_GL_MakeCurrent\(m_Window, NULL\);\s+SDL_GL_DeleteContext\(m_GLContext\);', ''),
      (r'^void \*VoidFnPtrLookup_GlMgr\([^\n]*\)\s*\{[\s\S]*?^}', ''),
      (r'\Z','\n#include "/bridge/web-launcher.inc"\n')
    ]
