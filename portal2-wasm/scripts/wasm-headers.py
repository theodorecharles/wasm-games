"""Prepare Clang's WebAssembly overlay. Never modify the registered source input."""
from pathlib import Path
import json
import re

base=Path('.work/source')
out=Path('.work/compile/overlay')
out.mkdir(parents=True,exist_ok=True)
roots=[]
edited=set()

def edit(path, changes):
    # Apply multiple passes in order, but never reuse output from an older build.
    source=((out if path in edited else base)/path).read_text(encoding='latin1')
    for pattern,replacement,expected in changes:
        source, count = re.subn(pattern,replacement,source,flags=re.MULTILINE)
        if count!=expected:
            raise ValueError((path,pattern,count,expected))
    dest=out/path
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(source,encoding='latin1')
    if path not in edited:
        edited.add(path)
        roots.append({'type':'file','name':'/src/'+path,'external-contents':'/out/overlay/'+path})

# While carrying a prop in first-person mode, its collisions are disabled.
# The older IVP solver can put the prop to sleep during an idle dialogue.
# Wake it for the next carry update just as the ordinary physics grip does.
# This also reactivates a held body restored asleep from a native save.
edit('game/shared/portal2/portal_grabcontroller_shared.cpp',[
    (r'(bool CGrabController::UpdateObjectVM\([^\n]*\n\{[\s\S]*?IPhysicsObject \*pPhys = pEnt->VPhysicsGetObject\(\);[\s\S]*?)(?=^\tpPhys->GetVelocity\( &vel, &angImpulse \);)',
     r'''\1	if ( pPhys->IsMoveable() && pPhys->IsAsleep() )
		pPhys->Wake();
''',1)])

# Older saves made before the loose model scripts were mounted can
# restore the visible first-person mesh with an empty animation source.
# Rebind it on activation, before selecting the first transition. Preserve
# existing valid assignments and use the installed model definition.
edit('game/server/portal/weapon_portalgun.cpp',[
    (r'(void CWeaponPortalgun::Activate\(\)\n\{[\s\S]*?\n\tif \( pPlayer \)\n\t\{)',r'''\1
        if ( GetModelIndex() == 0 && GetViewModel() && GetViewModel()[0] )
            SetModel( GetViewModel() );''',1)])
# Use a monotonic nanosecond count in place of x86 processor cycles. The
# eventual tier0 clock calibration must use the same 1 GHz tick frequency.
edit('public/tier0/platform.h',[
    # WASM has fixed IEEE rounding and no x87 control register.
    (r'^#ifdef _PS3\n(?=// TODO: PS3 compiler spits out the following errors:\n// .*\n// .*fnstcw)',
     '#if defined(_PS3) || defined(__EMSCRIPTEN__)\n',2),
    (r'^([ \t]*#define DebuggerBreak\(\))\s*__asm__\( "int \$0x3;"\)$',
     r'\1 __builtin_trap()',1),
    (r'^#elif defined\( __i386__ \)\n(?=\s*uint64 val;)',
     '#elif defined(__EMSCRIPTEN__)\n\treturn uint64(emscripten_get_now() * 1e6);\n\\g<0>',1)])
edit('public/tier0/fasttimer.h',[
    (r'^#elif defined\( __GNUC__ \)\n(?=\s*union\s+\{)',
     '#elif defined(__EMSCRIPTEN__)\n\tm_Int64 = Plat_Rdtsc();\n\\g<0>',1)])
for header in ('hardware_clock_fast.h','microprofiler.h'):
    edit('public/tier0/'+header,[
        (r'__asm__ volatile \("\.byte 0x0f, 0x31".*?;', 'nRet = Plat_Rdtsc();',1)])
edit('tier1/pathmatch.cpp',[
    (r'^#define DEBUG_BREAK\(\).*$', '#define DEBUG_BREAK() __builtin_trap()',1)])
edit('public/tier0/threadtools.inl',[(r'\bpthread_yield\(\);','sched_yield();',1)])
# Browser timers report elapsed milliseconds, unrelated to host CPU frequency.
edit('tier0/cpu_posix.cpp',[
    (r'\A[\s\S]+?\Z','#include "tier0/platform.h"\nuint64 CalculateCPUFreq() {return 1000000000ULL;}\n',1)])
edit('tier0/cpu.cpp',[
    (r'(static int64 CalculateClockSpeed\(\)\s*\{)[\s\S]*?^\}',r'\1 return CalculateCPUFreq(); }',1),
    (r'(static bool cpuid\([^\n]+\)\s*\{)[\s\S]*?^\}',r'\1 return false; }',1),
    (r'(static bool CheckSSE2?Technology\(void\)\s*\{)[\s\S]*?^\}',r'\1 return true; }',2),
    (r'(const tchar\* GetProcessorVendorId\(\)\s*\{)[\s\S]*?^\}',r'\1 return "WebAssembly"; }',1),
    (r'^#if defined\( _X360 \)\n(?=\s*pi\.m_nPhysicalProcessors)',
     '#if defined(__EMSCRIPTEN__)\n\tpi.m_nLogicalProcessors = std::max(1, std::min(32, emscripten_num_logical_cores()));\n'
     '\tpi.m_nPhysicalProcessors = pi.m_nLogicalProcessors;\n#elif defined( _X360 )\n',1)])
edit('tier1/strtools.cpp',[
    (r'\bconv_t > 0\b','conv_t != (iconv_t)-1',4)])
# The browser target supports SSE and SSE2 through Emscripten SIMD128.
# Do not dispatch to MMX or 3DNow paths that require native x86 instructions.
edit('tier1/processor_detect_linux.cpp',[
    (r'(bool Check(?:MMX|3DNow)Technology\(void\)\s*\{)[\s\S]*?^\}',r'\1 return false; }',2),
    (r'(bool CheckSSE2?Technology\(void\)\s*\{)[\s\S]*?^\}',r'\1 return true; }',2)])
edit('mathlib/sse.cpp',[
    (r'^#elif POSIX\n(?=\s*__asm__ __volatile__\()',
     '#elif defined(__EMSCRIPTEN__)\n\tradius = hypotf(hypotf(v[0],v[1]),v[2]);\n'
     '\tfor(int i=0;i<3;++i) result[i]=v[i]/radius;\n\\g<0>',1),
    (r'^#elif POSIX\s+(?=v4sf xmm1, xmm2)',
     '#elif defined(__EMSCRIPTEN__)\n\treturn cosf(x);\n\\g<0>',1)])
# Preserve round-to-nearest-even instead of silently truncating fractions.
edit('public/mathlib/mathlib.h',[
    (r'^#elif defined\( GNUC \)\n(?=\s*register double __cosr)',
     '#elif defined(GNUC) && !defined(__EMSCRIPTEN__)\n',1),
    (r'^#elif GNUC\n(?=\s*__asm __volatile__ \(\s*"fistpl)',
     '#elif defined(__EMSCRIPTEN__)\n\tnResult = int(nearbyintf(f));\n\\g<0>',2),
    (r'^#elif defined\( COMPILER_GCC \)\n(?=\s*unsigned char nResult\[8\])',
     '#elif defined(__EMSCRIPTEN__)\n\treturn static_cast<unsigned long>(nearbyintf(f));\n\\g<0>',1)])
edit('public/mathlib/ssemath.h',[
    (r'^\s*__m64 bottom = _mm_cvttps_pi32\( vSrc \);[\s\S]*?_mm_empty\(\);',
     '\n\t_mm_storeu_si128(reinterpret_cast<__m128i *>(pDest), _mm_cvttps_epi32(vSrc));',1)])
edit('public/tier1/utlblockmemory.h',[
    (r'V_swap\( (m_nIndex(?:Mask|Shift)), mem\.\1 \);',
     r'{ const auto old = \1; \1 = mem.\1; mem.\1 = old; }',2)])
edit('public/tier0/threadtools.h',[
    (r'__asm __volatile\(\s*"xchgl %2,\(%1\)"[\s\S]*?"memory"\);',
     'nRet = __atomic_exchange_n(p, value, __ATOMIC_SEQ_CST);',1),
    (r'__asm __volatile\( "pause" \);',
     '__atomic_signal_fence(__ATOMIC_ACQ_REL);',1)])
# Keep the include in sync with the existing game coordinator build option.
edit('game/server/portal/portal_player.cpp',[
    (r'^#include "gc_serversystem.h"$',
     '#ifndef NO_STEAM_GAMECOORDINATOR\n\\g<0>\n#endif',1)])
# A wasm32 member pointer is two words, including virtual dispatch and
# adjustment information. The original POSIX path traps on a nonzero second
# word. Preserve the compiler's opaque representation across the VM boundary.
edit('public/vscript/ivscript.h',[
    (r'^#ifdef _PS3\ntypedef void\* ScriptFunctionBindingStorageType_t;[^\n]*\n#else\ntypedef void\* ScriptFunctionBindingStorageType_t;\n#endif',
     'struct ScriptFunctionBindingStorageType_t { uint32 words[2]; };',1)])
edit('public/vscript/vscript_templates.h',[
    (r'(?<=ScriptConvertFreeFuncPtrToVoid\( FUNCPTR_TYPE pFunc \)\n\{\n)[\s\S]*?(?=^\})',
     '''    ScriptFunctionBindingStorageType_t value{};
    static_assert(sizeof(pFunc) <= sizeof(value), "Unsupported script function pointer");
    __builtin_memcpy(&value, &pFunc, sizeof(pFunc));
    return value;
''',1),
    (r'(?<=ScriptConvertFreeFuncPtrFromVoid\( ScriptFunctionBindingStorageType_t p \)\n\{\n)[\s\S]*?(?=^\})',
     '''    FUNCPTR_TYPE value;
    static_assert(sizeof(value) <= sizeof(p), "Unsupported script function pointer");
    __builtin_memcpy(&value, &p, sizeof(value));
    return value;
''',1)])
# Embed the shipped script helpers that VPC normally converts to C strings.
generated=out.parent/'generated'
generated.mkdir(exist_ok=True)
for role,script in [('server','spawn_helper'),('server','vscript_server'),('client','vscript_client')]:
    raw=(base/'game'/role/(script+'.nut')).read_bytes()
    assert b'\x00' not in raw
    payload=''.join('\\%03o'%b for b in raw)
    (generated/(script+'_nut.h')).write_text('static const char g_Script_'+script+'[]="'+payload+'";\n')
edit('game/server/ai_movesolver.cpp',[(r'\bround\(', 'RoundMoveSolution(',2)])
# Include VScript's own initialization code in its private module.
vm=out.parent/'vscript'
vm.mkdir(exist_ok=True)
squirrel='vscript/languages/squirrel/vsquirrel/'
raw=(base/squirrel/'init.nut').read_bytes()
assert raw and b'\x00' not in raw
(vm/'init_nut.h').write_text('static const char g_Script_init[]="'+''.join('\\%03o'%b for b in raw)+'";\n')
edit('vscript/vscript.cpp',[
    (r'^#if !defined\( _GAMECONSOLE \)(?=\n\t+else if \( .*SL_LUA )',
     '#if !defined(_GAMECONSOLE) && !defined(__EMSCRIPTEN__)',2)])
edit(squirrel+'vsquirrel.cpp',[
    (r'^\t\tif \( m_hDbg \)\n\t\t\{\n\t\t\textern bool g_bSqDbgTerminateScript;[\s\S]*?^\t\t\}$','',1),
    (r'^\t\tif \( m_hDbg \)\n\t\t\{\n\t\t\tsq_rdbg_update[\s\S]*?^\t\t\}$','',1),
    (r'(?<=\tbool ConnectDebugger\(\)\n\t\{\n)[\s\S]*?(?=^\t\}$)','\t\treturn false;\n',1),
    (r'(?<=\tvoid DisconnectDebugger\(\)\n\t\{\n)[\s\S]*?(?=^\t\}$)','',1)])
edit('game/shared/portal/portal_gamerules.cpp',[
    (r'\bNULL, NULL, NULL, 0, 0 \);','nullptr, nullptr, nullptr, 0, 0 );',1)])
edit('game/client/clientmode_shared.cpp',[(r'GetLocalTeam\(\) > 0','GetLocalTeam() != nullptr',1)])
edit('game/client/hud_locator_target.h',[(r'\A', '#include "steam/steam_api.h"\n',1)])
# The client context is still built in the project's NO_STEAM configuration.
# Match its definition in clientsteamcontext.cpp and the GameUI declaration.
# Only query action origins if the controller service is actually present.
# Tie module-owned render resources to the game lifetime. Workers unload
# their material system before the desktop static destructors would run.
edit('public/particles/particles.h',[
    (r'^\t~CParticleSystemMgr\(\);',r'\g<0>\n\tvoid ReleaseShadowDepthMaterial();',1)])
# v128 cannot be passed through a JavaScript import. Keep the eight SIMD
# helpers which PIC would otherwise treat as interposable inside WASM.
edit('mathlib/polyhedron.cpp',[
    (r'^inline void ComputePlanarDistances\(', 'static inline void ComputePlanarDistances(',1)])
local_simd = '__attribute__((visibility("hidden"))) '
edit('raytrace/raytrace.cpp',[
    (r'^void RayTracingEnvironment::Trace4Rays\(const FourRays &rays, fltx4',
     local_simd+r'\g<0>',1)])
edit('blobulator/light_bucket_implementation/light_csection_blob_renderer.cpp',[
    (r'^bool CSectionBlobRenderer::Seed[XYZ]\(int nStartX, int nStartY, int nStartZ, int nMaxIterations, fltx4',
     local_simd+r'\g<0>',3)])
edit('particles/particles.cpp',[
    (r'^\tvirtual void TraceAgainstRayTraceEnv\(', r'\t'+local_simd+'virtual void TraceAgainstRayTraceEnv(',1),
    (r'(bool CParticleSystemMgr::Init\( IParticleSystemQuery)',r'''void CParticleSystemMgr::ReleaseShadowDepthMaterial()
{
    if ( m_bDidInit && m_pShadowDepthMaterial )
    {
        m_pShadowDepthMaterial->Release();
        m_pShadowDepthMaterial = NULL;
    }
}

\1''',1),
    (r'(\t\tm_pShadowDepthMaterial = NULL;\n)\n\t\tif \( g_pMaterialSystem \)\n(\t\t\{[\s\S]*?\n\t\t\})\n(\t\tSeedRandSIMD\( 12345678 \);\n\t\tm_bDidInit = true;\n\t\})',
     r'\1\3\n\tif ( !m_pShadowDepthMaterial && g_pMaterialSystem )\n\2',1)])
edit('game/server/gameinterface.cpp',[
    (r'(void CServerGameDLL::DLLShutdown\( void \)[\s\S]*?IGameSystem::ShutdownAllSystems\(\);)',
     r'\1\n\tg_pParticleSystemMgr->ReleaseShadowDepthMaterial();',1)])
edit('game/client/view.cpp',[
    (r'(void CViewRender::Shutdown\( void \)\s*\{)',
     r'\1\n\textern CMaterialReference g_material_WriteZ;\n\tg_material_WriteZ.Shutdown();',1)])
edit('game/client/portal2/gameui/portal2/transitionpanel.cpp',[
    (r'(CBaseModTransitionPanel::~CBaseModTransitionPanel\(\)\s*\{)',
     r'\1\n\tm_pFromScreenMaterial->Release();\n\tm_pCurrentScreenMaterial->Release();',1)])
edit('game/client/game_controls/vguitextwindow.cpp',[
    (r'^\tg_pFullFileSystem->RemoveFile\( TEMP_HTML_FILE, "DEFAULT_WRITE_PATH" \);',
     r'\tif (g_pFullFileSystem->FileExists(TEMP_HTML_FILE,"DEFAULT_WRITE_PATH"))\n\t\g<0>',1)])
# Propagate partial client initialization to the engine. On desktop the
# client can return true here with a null view, then crash on its first frame.
edit('game/client/cdll_client_int.cpp',[
    (r'(void CHLClient::Shutdown\( void \)[\s\S]*?g_pParticleSystemMgr->UncacheAllParticleSystems\(\);)',
     r'\1\n\tg_pParticleSystemMgr->ReleaseShadowDepthMaterial();',1),
    (r'^\tCOM_TimestampedLog\( "C_BaseAnimating::InitBoneSetupThreadPool" \);',
     r'\tif (!bInitSuccess) return false;\n\g<0>',1)])
edit('game/client/vgui_int.cpp',[
    (r'(bool VGui_Startup\([^\n]+\n\{[\s\S]*?^\})',lambda m:m[0].replace(
        'return false;',r'return printf("Client VGUI initialization failed at line %d\n", __LINE__), false;'),1)])
edit('game/shared/igamesystem.cpp',[
    (r'(\t\tif \( !valid \)\n)\t\t\treturn false;',r'\1\t\t\treturn printf("Game system failed to initialize: %s\\n",sys->Name()), false;',1)])
edit('game/client/cdll_client_int.h',[
    (r'^#ifndef NO_STEAM\nextern CSteamAPIContext \*steamapicontext;\n#endif',
     'extern class CSteamAPIContext *steamapicontext;',1)])
edit('game/client/hud_locator_target.cpp',[
    (r'if \( nBindingLookupFlags == BINDINGLOOKUP_STEAMCONTROLLER_ONLY \)(?=\n\t\{\n\t\tnSteamControllerCount)',
     'if ( nBindingLookupFlags == BINDINGLOOKUP_STEAMCONTROLLER_ONLY && steamapicontext && steamapicontext->SteamController() )',1)])
# Keep the generic joystick baseline and radial menu state initialization.
edit('inputsystem/steamcontroller.cpp',[
    # Use the device's context here too. The file-global SDK context only
    # exists for desktop builds and is separate from CInputSystem's member.
    (r'static void InitDigitalMenuActions\(\)',
     'static void InitDigitalMenuActions(CSteamAPIContext *steamapicontext)',1),
    (r'InitDigitalMenuActions\(\);','InitDigitalMenuActions(steamapicontext);',1),
    (r'^\tif \( !steamapicontext \)\n\t\{\n\t\tSteamAPI_InitSafe\(\);[\s\S]*?^\t\}$',
     r'#ifndef NO_STEAM\n\g<0>\n#else\n\tsteamapicontext = nullptr;\n\tm_unNumConnected = 0;\n#endif',1)])
# The campaign target has no Workshop editor or community quick-play backend.
edit('game/client/in_steamcontroller.cpp',[
    (r'^#include "hud.h"',r'\g<0>\n#include "steam/steam_api.h"',1),
    (r'\( g_pPuzzleMaker->GetActive\(\) && g_pPuzzleMaker->IsVisible\(\) \)\?GAME_ACTION_SET_PUZZLEMAKER:', '',1)])
# The browser keeps side modules resident. Release material references owned
# by static game systems while the material system still exists.
edit('game/client/c_rope.cpp',[
    (r'^static IMaterial \*g_pSplineCableShadowdepth = NULL;',r'''\g<0>
static class CRopeMaterialLifetime final : public CAutoGameSystem {
public:
    void Shutdown() override {
        if(g_pSplineCableShadowdepth) {
            g_pSplineCableShadowdepth->DecrementReferenceCount();
            g_pSplineCableShadowdepth=nullptr;
        }
    }
} s_RopeMaterialLifetime;''',1)])
portal='game/client/portal/'
# In the projection fallback, compare the exit clip plane to the camera
# transformed into that room. The original eye can be hundreds of units
# in front of the exit (a floor portal paired with a high wall, for example).
edit(portal+'portalrenderable_flatbasic.cpp',[
    (r'float flCamDist = DotProduct\( cameraView\.origin, vRemotePortalForward \) - vCustomClipPlane\.w;',
     'float flCamDist = DotProduct( ptPOVOrigin, vRemotePortalForward ) - vCustomClipPlane.w;',1)])
edit(portal+'c_prop_portal.cpp',[
    (r'^\tPropPortalRenderingMaterials_t m_Materials;', r'''\g<0>
    void Shutdown() override {
        for(int i=0;i<2;i++) {
            m_Materials.m_PortalMaterials[i].Shutdown();
            m_Materials.m_PortalRenderFixMaterials[i].Shutdown();
            m_Materials.m_PortalStaticOverlay[i].Shutdown();
            m_Materials.m_PortalStaticGhostedOverlay[i].Shutdown();
        }
        m_Materials.m_PortalStaticOverlay_Tinted.Shutdown();
        m_Materials.m_PortalStaticGhostedOverlay_Tinted.Shutdown();
        m_Materials.m_PortalDepthDoubler.Shutdown();
        m_Materials.m_Portal_Stencil_Hole.Shutdown();
        m_Materials.m_Portal_Refract.Shutdown();
    }''',1)])
edit(portal+'c_portal_base2d.cpp',[
    (r'^\tPortalDrawingMaterials m_Materials;', r'''\g<0>
    void Shutdown() override { m_Materials.m_Portal_Stencil_Hole.Shutdown(); }''',1)])
edit(portal+'c_portal_player.cpp',[
    (r'(class CAutoInitPlayerSilhoutteMaterials : public CAutoGameSystem\n\{\npublic:)', r'''\1
    void Shutdown() override {
        m_pTintVariable=nullptr;
        m_Material.Shutdown();
    }''',1)])
edit(portal+'portalrender.h',[
    (r'^\tvirtual void LevelShutdownPreEntity\(\);', r'''\g<0>
    void Shutdown() override {
        m_Materials.m_Wireframe.Shutdown();
        m_Materials.m_WriteZ_Model.Shutdown();
        m_Materials.m_TranslucentVertexColor.Shutdown();
        m_Materials.m_PortalDepthDoubler.Shutdown();
    }''',1)])
ui='game/client/portal2/gameui/portal2/'
edit(ui+'voptions.cpp',[
    (r'^\tif \( steamapicontext && steamapicontext->SteamController\(\) \)\n\t\{[\s\S]*?^\t\}$',
     r'#ifndef NO_STEAM\n\g<0>\n#endif',1)])
edit(ui+'vingamemainmenu.cpp',[
    (r'^\t\tif \( g_pPuzzleMaker->GetActive\(\) && g_pInputSystem->IsSteamControllerActive\(\) \)\n[\s\S]*?^\t\t\}$',
     r'#ifdef PORTAL2_PUZZLEMAKER\n\g<0>\n#endif',1),
    (r'g_pPuzzleMaker->GetActive\(\)\?GAME_ACTION_SET_PUZZLEMAKER:', '',1)])
for editor in ['vquickplay.cpp','vratemapdialog.cpp']:
    edit(ui+editor,[(r'\A[\s\S]*\Z',r'#ifdef PORTAL2_PUZZLEMAKER\n\g<0>\n#endif\n',1)])
edit(ui+'basemodpanel.cpp',[
    # Workshop logging only starts when the puzzle maker is compiled in.
    (r'^\t// Stop logging\n\tif \( filelogginglistener != NULL \)\n\t\{\n\t\tfilelogginglistener->EndLoggingToFile\( s_WorkshopLogHandle \);\n\t\}',
     r'#ifdef PORTAL2_PUZZLEMAKER\n\g<0>\n#endif',1),
    (r'^#if !defined\(_GAMECONSOLE \)(?=\n\tm_eCurrentQuickPlayEnumerationType = )',
     '#if !defined(_GAMECONSOLE) && !defined(NO_STEAM)',1),
    (r'^\t+CRTime::UpdateRealTime\(\);[ \t]*\n(?=\t+(?:AddCommunityMap|RTime32 currentTime))','',2),
    (r'CRTime::RTime32TimeCur\(\)', 'static_cast<RTime32>(std::time(nullptr))',2),
    (r'^\t\tg_CommunityCoopManager.Dev_SpewParterHistory\(\);',
     r'#ifdef PORTAL2_PUZZLEMAKER\n\g<0>\n#endif',1),
    (r'^\t\t\tif \( g_CommunityCoopManager.IsInPartnerHistoryQueue\( fileID \) \)\n[\s\S]*?^\t\t\t\}',
     r'#ifdef PORTAL2_PUZZLEMAKER\n\g<0>\n#endif',1)])
# Warm only the three transient startup materials before Bind can pin them
# via ArtificialAddRef. Balance the third CreateMaterial on every shutdown.
edit('engine/sys_getmodes.cpp',[
    (r'^\tIMaterial \*pTitleMaterial = g_pMaterialSystem->CreateMaterial\( "__title", pVMTKeyValues \);',
     r'''\g<0>
    pMaterial->GetMappingWidth();
    pLoadingMaterial->GetMappingWidth();
    pTitleMaterial->GetMappingWidth();''',1),
    (r'^    pLoadingMaterial->Release\(\);',r'\g<0>\n    pTitleMaterial->Release();',1)])
# The dedicated worker already receives input events from the tab. The
# development-only desktop debug input thread would block on its own worker.
edit('engine/host.cpp',[
    # The browser owns the front menu. Reopening the desktop UI while
    # unloading the game tries to initialize new shaders during teardown.
    (r'(// Disconnect from server\n\t)Host_Disconnect\(true\);',r'\1Host_Disconnect(false);',1),
    (r'^\tif\( !IsCert\(\) \|\| CommandLine\(\)->FindParm\( "-dbginput" \) \)\n\t\{[\s\S]*?^\t\}',
     r'#if !defined(__EMSCRIPTEN__)\n\g<0>\n#endif',1)])
# Save jobs execute inline on the dedicated browser worker. CThreadPool
# runs queued calls immediately when its worker count is zero.
edit('engine/host_saverestore.cpp',[
    (r'(ConVar save_async\( "save_async", )"1"',r'\1"0"',1),
    (r'threadPoolStartParams\.nThreads = 1;',r'threadPoolStartParams.nThreads = 0;',1)])
edit('engine/traceinit.cpp',[
    (r'\A','#include "tier0/icommandline.h"\n',1),
    (r'(void TraceInit\( const char \*i, const char \*s, int listnum \)\s*\{)',
     r'\1\n\tif (CommandLine()->FindParm("-browser-trace")) printf("Init: %s\\n",i);',1)])
# A worker lacks the native error dialog. Forward the actual fatal reason
# before quitting, even if a failed startup removed the console listener.
edit('engine/sys_dll.cpp',[
    (r'(void Sys_Error_Internal\([^\n]+\n\{[\s\S]*?Q_vsnprintf\( text, sizeof\( text \), error, argsList \);)',
     r'\1\n\tprintf("Engine fatal: %s\\n",text);',1)])
# The native file system resolves only the in-memory, prelinked modules.
# Never interpret a game path or a command-line string as loadable code.
edit('filesystem/basefilesystem.cpp',[
    (r'\A','#include <dlfcn.h>\n',1),
    (r'(CSysModule \*CBaseFileSystem::LoadModule\([^\n]+\n\{)[\s\S]*?^\}',r'''\1
    if (!pFileName) return NULL;
    static const char * const names[] = {
        "matchmaking", "server", "client", "soundemittersystem", "scenefilecache"
    };
    for ( const char *name : names )
    {
        char file[64];
        Q_snprintf( file, sizeof(file), "%s%s", name, DLL_EXT_STRING );
        if ( Q_stricmp(pFileName,file) && Q_stricmp(pFileName,name) ) continue;
        Q_snprintf( file, sizeof(file), "%s.wasm", name );
        return reinterpret_cast<CSysModule *>(dlopen(file, RTLD_NOW | RTLD_LOCAL));
    }
    DevMsg( "No browser module for %s\\n", pFileName );
    return NULL;
}''',1)])
edit('engine/sys_dll2.cpp',[
    # Use the same fixed module resolver during AddSystems. The browser
    # launcher owns the already initialized root services via its factory.
    (r'(\t\tm_bServerOnly\( bServerOnly \)\n\t\{)',r'''\1
        if ( CommandLine()->FindParm( "-browser-init-only" ) )
            AddNonAppSystemFactory( g_AppSystemFactory );
    }
    CSysModule *LoadModuleDLL( const char *name ) override
    {
        return g_pFileSystem->LoadModule( name, "GAMEBIN", false );''',1),
    (r'^static CEngineAPI s_EngineAPI;',r'''static CModAppSystemGroup *browserMod = NULL;
static CreateInterfaceFn browserRootFactory = NULL;
\g<0>''',1),
    (r'^(class CEngineAPI : public CTier3AppSystem< IEngineAPI >\s*\{)',r'\1\n    friend class BrowserHost;',1),
    # The inspection harness calls Init and Shutdown without entering the
    # blocking RunListenServer loop which normally owns OnShutdown.
    (r'(InitReturnVal_t CEngineAPI::Init\(\)[\s\S]*?)(?=^\treturn INIT_OK;)',r'''\1
    if ( CommandLine()->FindParm( "-browser-init-only" ) )
    {
        if ( !ModInit( m_StartupInfo.m_pInitialMod, m_StartupInfo.m_pInitialGame ) )
        {
            OnShutdown();
            return INIT_FAILED;
        }
        Msg( "Engine mod and window initialized\\n" );
        if ( CommandLine()->FindParm( "-browser-game" ) )
        {
            browserRootFactory = g_AppSystemFactory;
            browserMod = new CModAppSystemGroup( false, m_StartupInfo.m_pParentAppSystemGroup );
            g_AppSystemFactory = browserMod->GetFactory();
            if ( browserMod->Startup() != INIT_OK )
            {
                Warning( "Game app systems failed at stage %d\\n", int(browserMod->GetCurrentStage()) );
                Shutdown();
                return INIT_FAILED;
            }
            Msg( "Game app systems started\\n" );
        }
    }
''',1),
    (r'(void CEngineAPI::Shutdown\(\)\s*\{)',r'''\1
    if ( CommandLine()->FindParm( "-browser-init-only" ) )
    {
        if ( browserMod )
        {
            browserMod->Shutdown();
            delete browserMod;
            browserMod = NULL;
            g_AppSystemFactory = browserRootFactory;
            browserRootFactory = NULL;
            Msg( "Game app systems stopped\\n" );
        }
        ModShutdown();
        videomode->SetGameWindow( NULL );
        OnShutdown();
    }''',1),
    # Permit the launcher test to start the engine's real Tier1 command
    # registration independently of graphics and physics initialization.
    (r'\Z','''
#include "engine-browser.inc"
using BrowserConsoleRegistration = CTier1AppSystem<IAppSystem>;
EXPOSE_SINGLE_INTERFACE(BrowserConsoleRegistration, IAppSystem, "BrowserEngineConsole001");
''',1),
    (r'^#if !defined\(NO_STEAM\) && !defined\(_GAMECONSOLE\)[ \t]*\n(?=\s*if \( !CommandLine\(\)->FindParm\( "-nobreakpad" \) \))',
     '#if !defined(NO_STEAM) && !defined(_GAMECONSOLE) && !defined(__EMSCRIPTEN__)\n',2)])
edit('public/togl/linuxwin/dxabstract_types.h',[(r'\A','#include <GLES3/gl3.h>\n',1)])
edit('engine/gl_matsysiface.cpp',[(r'\bs_CrossHairSurfID <= 0','s_CrossHairSurfID == nullptr',1)])
# Use the pinned, public-domain minimp3 header already in the local SDK.
# The browser cannot dynamically load the desktop vaudio_miles library.
import os
from hashlib import sha256
thirdparty=Path(os.environ.get('PORTAL2_THIRDPARTY',
    Path.home()/'.local/share/source-wasm/portal-side-63f8364-20260912/source/thirdparty'))
decoder=(thirdparty/'minimp3/minimp3.h').read_bytes()
if sha256(decoder).hexdigest()!='d8c6b204151cf45c481e7f290f7c4a85a8710995d9de4147637cc35f942fdf6d':
    raise ValueError('Unexpected minimp3 revision')
(out/'minimp3.h').write_bytes(decoder)
roots.append({'type':'file','name':'/src/public/minimp3.h','external-contents':'/out/overlay/minimp3.h'})
edit('engine/audio/private/snd_dma.cpp',[
    (r'^void VAudioInit\(\)\n\{[\s\S]*?^\}',r'''#include "/bridge/browser-mp3.inc"
void VAudioInit()
{
    if (!vaudio) vaudio=new BrowserVAudio;
}''',1),
    (r'^\t\t\tFileSystem_UnloadModule\( g_pVAudioModule \);','',1),
    (r'^\tint nSndShowStart = snd_showstart.GetInt\(\);',r'''\g<0>
    if (CommandLine()->FindParm("-browser-audio-check") &&
        (V_stristr(sndname,"step") || V_stristr(sndname,"elevat") || V_stristr(sndname,"lift")))
        printf("Campaign audio request %s vol %d pitch %d\\n",sndname,vol,params.pitch);''',1),
    (r'^\t\t\t\tWarning\( "\[Sound\] S_StartSound\(\): Failed to load sound[^\n]+',r'''\g<0>
                if (CommandLine()->FindParm("-browser-audio-check"))
                    printf("Campaign audio failed %s %s\\n",sndname,pText);''',1),
    (r'^\tg_pSoundServices->OnSoundStarted\( ch->guid, params, sndname \);',r'''    if (CommandLine()->FindParm("-browser-audio-check"))
        printf("Campaign audio start %s volume %d pitch %d\\n",sndname,ChannelGetMaxVol(ch),params.pitch);
\g<0>''',1)])
# Give the single-threaded browser enough room to keep active waves in
# cache when a scene starts music, speech, ambient loops and effects together.
edit('engine/audio/private/snd_wave_data.cpp',[
    # FileSystem's -noasync reads finish inside CacheLoad on this worker.
    # Do not wait another frame when an evicted wave is already available.
    (r'^\t\tm_source\.CacheLoad\(\);',r'''\g<0>
        if (CommandLine()->FindParm("-noasync")) return m_source.IsCached();''',1),
    (r'^#define DEFAULT_WAV_MEMORY_CACHE[ \t]+\( 20 \* 1024 \* 1024 \)$',
     '#define DEFAULT_WAV_MEMORY_CACHE ( 64 * 1024 * 1024 )',1),
    (r'^\t\t\t\tPurge\( nBytesToPurge \);',
     r'''                if (CommandLine()->FindParm("-browser-audio-check")) {
                    static unsigned count=0;
                    if (++count<=8 || (count%1024)==0)
                        printf("Campaign audio purge %u used %u bytes %u\\n",count,m_nCurrentMemorySize,nBytesToPurge);
                }
\g<0>''',1)])
edit('engine/audio/private/snd_mix.cpp',[
    (r'^\t\tif \( ch->pMixer->IsReadyToMix\(\) \)',r'''        const bool ready=ch->pMixer->IsReadyToMix();
        BrowserChannelState(ch, bPaused && SND_ShouldPause(ch), ready);
        if (ready)''',1),
    (r'^paintbuffer_t \*g_paintBuffers = NULL;',r'''\g<0>
#include "/bridge/browser-sound-meter.inc"''',1),
    (r'^\t\tif \(list.IsQuashed\(i\)\)\n\t\t\{[\s\S]*?^\t\t\}\n\n(?=\t\t// restore to original pitch)',
     r'''        BrowserMixChannel(ch,sampleCount,outputRate,list.IsQuashed(i));

''',1)])
# The native mixer still owns the stereo ring and counts consumed frames.
# In a browser worker the device clock belongs to the page's AudioContext.
# Drain the same callback from the frame pump, without starting an SDL thread.
# All DSP batch callbacks return void. A mismatched return type traps
# on the indirect WASM call as soon as the first ambience is mixed.
edit('engine/audio/private/snd_dsp.cpp',[
    (r'^typedef int \(\*prc_GetNextN_t\)',r'typedef void (*prc_GetNextN_t)',1)])
# This build needs the installed cache. Regenerating it in a browser mount
# can read a full music sample into the native cache builder's 32 KiB buffer.
edit('engine/audio/private/snd_wave_source.cpp',[
    (r'^\t\tWarning\( "  \.cache load failed, forcing rebuild[^\n]+\n\t\tBuildMasterPrecachedSoundsCache\(\);',
     r'''        Error("Missing or incompatible installed sound cache");
        return false;''',1)])
edit('engine/audio/private/snd_dev_sdl.cpp',[
    (r'^\tuint8_t\s+\*m_pBuffer;',r'\tuint8_t *m_pBuffer = nullptr;',1),
    (r'^\tif\( m_devId \)$',r'\tif( ValidWaveOut() )',1),
    (r'^\treturn m_devId != 0;',r'\treturn m_pBuffer != nullptr;',1),
    (r'^void CAudioDeviceSDLAudio::OpenWaveOut\( void \)\s*\{[\s\S]*?^\}',r'''void CAudioDeviceSDLAudio::OpenWaveOut( void )
{
    static_assert(SOUND_DMA_SPEED == 44100, "Review the browser audio rate");
    AllocateOutputBuffers();
}''',1),
    (r'^void CAudioDeviceSDLAudio::CloseWaveOut\( void \)\s*\{[\s\S]*?^\}',r'''void CAudioDeviceSDLAudio::CloseWaveOut( void )
{
    FreeOutputBuffers();
}''',1),
    (r'^\tif \(!m_devId\)$',r'\tif (!ValidWaveOut())',1),
    (r'^\t+SDL_PauseAudioDevice\(m_devId, [01]\);','',2),
    (r'^\tvoid AudioCallback\(Uint8 \*stream, int len\);', r'''\g<0>
    friend int BrowserAudioRead(unsigned char *,int);''',1),
    (r'\Z',r'''
int BrowserAudioRead(unsigned char *out,int frames) {
    if(!g_wave || !g_wave->ValidWaveOut() || !out || frames<1 || frames>8192) return -1;
    if(!g_wave->IsActive()) return 0;
    g_wave->AudioCallback(out,frames*4);
    return frames;
}
''',1)])
# SDL's dummy device never supplies a focus notification. Use the engine's
# normal queued activation event so focus changes also release held inputs.
edit('engine/sys_mainwind.cpp',[
    (r'\Z',r'''
void BrowserFocusEvent(bool active) {
    InputEvent_t event={};
    event.m_nTick=g_pInputSystem->GetPollTick();
    event.m_nType=IE_AppActivated;
    event.m_nData=active;
    g_pInputSystem->PostUserEvent(event);
}
''',1)])
# The game manifest has an empty editor separator between two groups of
# scripts. Do not classify real declarations or unexpected values as markers.
edit('soundemittersystem/soundemittersystembase.cpp',[
    (r'^\t\t\tif \( !Q_stricmp\( sub->GetName\(\), "precache_file" \) \)',r'''
            if (!Q_stricmp(sub->GetName(),"new_sound_scripts_must_go_below_here") && !*sub->GetString()) continue;
\g<0>''',1)])
edit('engine/modelloader.cpp',[
    # Sprite_UnloadModel skips error materials. A missing sprite still took
    # a reference via GL_LoadMaterial, so drop it after reading the metadata.
    (r'^\t\t\tnFrameCount = pMaterial->GetNumAnimationFrames\(\);',
     r'\g<0>\n\t\t\tif (IsErrorMaterial(pMaterial)) GL_UnloadMaterial(pMaterial);',1),
    (r'\Z','\n#include "/bridge/engine-map.inc"\n',1)])
# Observe the real scene outputs. Do not trigger any map logic from the
# browser test or consider a cue in the manifest proof of playback.
edit('game/server/sceneentity.cpp',[
    (r'^\tm_OnStart\.FireOutput\( this, this, 0 \);',
     r'''    if ( CommandLine()->FindParm("-browser-game") )
        { char row[MAX_PATH+40]; Q_snprintf(row,sizeof(row),"Campaign scene start %s",STRING(m_iszSceneFile)); puts(row); }
\g<0>''',1),
    (r'^\tm_OnCompletion\.FireOutput\( this, this, 0 \);',
     r'''    if ( CommandLine()->FindParm("-browser-game") )
        { char row[MAX_PATH+40]; Q_snprintf(row,sizeof(row),"Campaign scene complete %s",STRING(m_iszSceneFile)); puts(row); }
\g<0>''',1),
    (r'^\t\tm_OnCompletion\.FireOutput\( this, this, 0 \);',
     r'''        if ( !canceled && CommandLine()->FindParm("-browser-game") )
            { char row[MAX_PATH+40]; Q_snprintf(row,sizeof(row),"Campaign scene complete %s",STRING(m_iszSceneFile)); puts(row); }
\g<0>''',1)])
edit('game/server/mapentities.cpp',[(r'\Z','\n#include "/bridge/server-map.inc"\n',1)])
# The browser has no desktop Fontconfig service. Keep the game's FreeType
# font loader and select fallbacks from its installed platform files.
edit('vguimatsurface/matsystemsurface.cpp',[
    (r'^#include <fontconfig/fontconfig.h>$','',1),
    (r'(?=^\t// initialize vgui_control interfaces)', '\tFontManager().SetFontDataHelper( &CMatSystemSurface::FontDataHelper );\n',1),
    (r'\Z','\n#include "/bridge/ui-font.inc"\n',1)])
# A mode change clears the amalgam list. Keep handle 0 reserved just
# as the font manager constructor does on the first load.
edit('vgui2/vgui_surfacelib/fontmanager.cpp',[
    (r'(vgui::HFont CFontManager::CreateFont\(\)\s*\{)',
     r'\1\n\tif ( !m_FontAmalgams.Count() ) m_FontAmalgams.AddToTail();',1)])
edit('vgui2/vgui_surfacelib/linuxfont.cpp',[
    (r'^#include <fontconfig/fontconfig.h>$','',1),
    (r'^void CLinuxFont::CreateFontList\(\)[\s\S]*?(?=^bool CLinuxFont::CreateFromMemory)', '',1),
    (r'^char \*CLinuxFont::GetFontFileName\( const char \*windowsFontName, int flags \)\n\{[\s\S]*?^\}$',
     '#include "/bridge/font-path.inc"',1)])
# sp_a1_intro3 uses two relative light origins. Keep the original landmark
# lookup and transmission. Portal 2's client consumes the base entity's world
# position through m_hLightingOrigin and has no DT_InfoLightingRelative.
edit('game/server/baseanimating.cpp',[
    (r'^#if 0(?=\n//-+\n// Relative lighting entity)', '#ifdef __EMSCRIPTEN__',1),
    (r'(class CInfoLightingRelative : public CBaseEntity\n\{\npublic:\n[^\n]+\n[^\n]+\n)\s*DECLARE_SERVERCLASS\(\);',
     r'\1',1),
    (r'CNetworkHandle\( CBaseEntity, m_hLightingLandmark \);','EHANDLE m_hLightingLandmark;',1),
    (r'^IMPLEMENT_SERVERCLASS_ST\(CInfoLightingRelative, DT_InfoLightingRelative\)\n[^\n]+\nEND_SEND_TABLE\(\)','',1)])
edit('inputsystem/joystick_linux.cpp',[
    (r'buttonCode = ((?:alternateButtonCode|buttonCode) \+ joystickIndex \* JOYSTICK_AXIS_BUTTON_COUNT);',
     r'buttonCode = static_cast<ButtonCode_t>(\1);',2)])
# The x86 assembly copies 64 bytes. A DX8 model vertex has only 48, and the
# extra SIMD lane would run past the last vertex in a tightly packed buffer.
# WebGL needs a fragment shader even for a depth-only stencil clear.
# This draw always supplies VERTEX_COLOR. Match the pixel shader's COLOR0
# input while preserving the independent color and alpha write masks.
edit('materialsystem/stdshaders/bufferclearobeystencil_dx9.cpp',[
    (r'SET_STATIC_VERTEX_SHADER_COMBO\( USESCOLOR, bUsesColor \);',
     'SET_STATIC_VERTEX_SHADER_COMBO( USESCOLOR, bUsesColor || g_pHardwareConfig->PlatformRequiresNonNullPixelShaders() );',1)])
# The debug shader project mixes Windows and POSIX include spelling.
for inc in ('public/shaderlib/CShader.h','materialsystem/stdshaders/BaseVSShader.h'):
    assert (base/inc.lower()).is_file()
    roots.append({'type':'file','name':'/src/'+inc,'external-contents':'/src/'+inc.lower()})
# The desktop module loader appends ".so". The browser preloads the renderer
# by its fixed WASM filename and resolves its own, isolated factory.
edit('materialsystem/cmaterialsystem.cpp',[
    # WebGL belongs to this worker. A queued renderer would wait for a
    # desktop service thread which cannot acquire the worker's context.
    (r'^(bool CMaterialSystem::AllowThreading\( bool bAllow, int nServiceThread \)\n\{)',
     r'\1\n\tbAllow=false;',1),
    # During teardown UnbindMaterial may rebind an uncached fallback after
    # UncacheAllMaterials. Drop only the artificial pin set by Bind, if any.
    (r'^\t\tg_pErrorMaterial->DecrementReferenceCount\(\);',
     r'\t\tg_pErrorMaterial->ArtificialRelease();\n\g<0>',1),
    (r'\A','#include <dlfcn.h>\n',1),
    (r'm_ShaderHInst = Sys_LoadModule\( pShaderDLL \);',
     '''if (Q_stricmp(pShaderDLL,"shaderapidx9")) return nullptr;
    m_ShaderHInst = reinterpret_cast<CSysModule *>(dlopen("shaderapidx9.wasm",RTLD_NOW | RTLD_LOCAL));''',1)])
# Only compiled base shader modules are present in the browser package.
edit('materialsystem/shadersystem.cpp',[
    (r'\A','#include <dlfcn.h>\n',1),
    (r'if \( !pFullPath && !pFullPath\[0\] \)','if ( !pFullPath || !pFullPath[0] )',1),
    (r'CSysModule \*hInstance = g_pFullFileSystem->LoadModule\( pFullPath, pPathID, bValidatedDllOnly \);',
     '''if (!bValidatedDllOnly) return false;
    const char *name = !Q_stricmp(pFullPath,"stdshader_dbg") ? "stdshader_dbg.wasm" :
                       !Q_stricmp(pFullPath,"stdshader_dx9") ? "stdshader_dx9.wasm" : nullptr;
    if (!name) return false;
    CSysModule *hInstance = reinterpret_cast<CSysModule *>(dlopen(name,RTLD_NOW | RTLD_LOCAL));''',1)])
edit('public/materialsystem/imesh.h',[
    (r'^#elif defined\(GNUC\)\n(?=\s*const void \*pRead = &vertex;)',
     '#elif defined(__EMSCRIPTEN__)\n\tstatic_assert(sizeof(vertex)==48,"Verify DX8 layout");\n'
     '\tmemcpy(m_pCurrPosition, &vertex, sizeof(vertex));\n\\g<0>',2)])
# Emscripten has neither Linux process accounting nor forked worker processes.
edit('engine/baseserver.cpp',[(r'^#include <asm/param.h>.*$', '',1)])
edit('engine/sv_main.cpp',[(r'^#ifdef _LINUX\n(?=\s*// if we are a child process)',
                          '#if defined(_LINUX) && !defined(__EMSCRIPTEN__)\n',1)])
edit('vstdlib/vstrtools.cpp',[(r'conv_t > 0','conv_t != (iconv_t)-1',6)])
edit('public/xunzip.cpp',[
    (r'struct timeval tv\[2\];(?=\s*tv\[0\].tv_sec = ze.atime;)', 'struct timespec tv[2];',1),
    (r'(tv\[[01]\])\.tv_usec = 0;',r'\1.tv_nsec = 0;',2),
    (r'futimes\( \(int\)h, tv \);','futimens( (int)h, tv );',1)])
# Preserve the paint renderer's integer conversions, including its treatment
# of negative values. Modern cmath defines overloads with the same names.
for folder in ['blobulator','common/blobulator']:
    for file in sorted((base/folder).rglob('*')):
        if file.suffix not in ('.h','.cpp'): continue
        pattern=r'(?<![:.\w])(round|trunc)(?=\(|[ \t]*$)'
        count=len(re.findall(pattern,file.read_text(encoding='latin1'),flags=re.M))
        if count:
            edit(str(file.relative_to(base)),[(pattern,r'Blob_\1',count)])
# Route the movie implementation to our WebM backend. No SDK libraries or
# changes to the checkout are required.
roots.append({'type':'file','name':'/src/avi/bink.cpp','external-contents':'/bridge/web-video.cpp'})
# Implement the runtime pieces missing from the supplied Windows-only
# dialogue library. Use the actual server entity and interface definitions.
edit('game/server/ai_responsesystem.cpp',[
    (r'\Z','\n#include "/bridge/response-server.inc"\n',1)])
edit('common/responserules/response_types_internal.h',[
    # Reset both lookup directions when dialogue scripts reload.
    (r'(?=^[ \t]*I Insert\( const char \*pName, const T &element \))',
     '\t\tvoid RemoveAll() { CUtlMap<unsigned int,T,I>::RemoveAll(); m_ReverseMap.RemoveAll(); }\n',1)])
edit('public/responserules/response_types.h',[
    (r'AI_ResponseFollowup \*m_pFollowup;','AI_ResponseFollowup *m_pFollowup = nullptr;',1),
    # Tree slots need not be contiguous after removal.
    (r'return \( index >= 0 && index < \(\(int\)\(m_Lookup.Count\(\)\)\) \);',
     'return index >= 0 && index <= 32767 && m_Lookup.IsValidIndex(index);',1)])
# Under -noasync, AsyncRead executes StaticPropColorMeshCallback synchronously
# before storing m_hAsyncControl. The callback calls CacheUnlock(), which can
# trigger DataCache EnsureCapacity() eviction and delete pColorMeshData before
# AsyncRead writes pColorMeshData->m_hAsyncControl (use-after-free corrupting
# the allocator). Hold a local CacheLock across AsyncRead so pColorMeshData
# stays alive until m_hAsyncControl is written, and keep refreshed handles and
# lock counts consistent in ComputeStaticLightingState.
edit('engine/l_studio.cpp',[
    (r'^([ \t]*g_pFileSystem->AsyncRead\( fileRequest, &pColorMeshData->m_hAsyncControl \);\r?\n)',
     r'\tCacheLock( colorMeshHandle );\n\1\tCacheUnlock( colorMeshHandle );\n',1),
    (r'([ \t]*if \( UpdateStaticPropColorData\( pRenderable->GetIClientUnknown\(\), hInstance \) \)\r?\n[ \t]*\{\r?\n)[ \t]*ppColorMeshData\[i\] = CacheGet\( pColorMeshHandles\[i\] \);\r?\n[\s\S]*?if \( !CacheLock\( pColorMeshHandles\[i\] \) \)',
     r'''\1					const DataCacheHandle_t oldHandle = pColorMeshHandles[i];
					const bool wasLocked = ( ppColorMeshData[i] != NULL );
					pColorMeshHandles[i] = m_ModelInstances[ hInstance ].m_ColorMeshHandle;
					ppColorMeshData[i] = CacheGet( pColorMeshHandles[i] );
					if ( !( wasLocked && pColorMeshHandles[i] == oldHandle ) && !CacheLock( pColorMeshHandles[i] ) )''',1),
    (r'([ \t]*for \( meshID = startMesh; meshID<pVhvHdr->m_nMeshes; meshID\+\+ \)\r?\n[ \t]*\{\r?\n)',
     r'\1\t\tif ( meshID - startMesh >= pStaticPropContext->m_pColorMeshData->m_nMeshes )\n\t\t\tbreak;\n',1),
    (r'([ \t]*meshBuilder\.Begin\( pStaticPropContext->m_pColorMeshData->m_pMeshInfos\[ nID \]\.m_pMesh, MATERIAL_HETEROGENOUS, numVertexes, 0 \);\r?\n)',
     r'\1\t\tif ( !meshBuilder.VertexSize() ) { meshBuilder.End(); break; }\n',1)])
# Keep static prop color meshes and studio cache resident across large Portal 2
# maps instead of constantly evicting and rebuilding vertex buffers at 32 MB.
edit('datacache/datacache.cpp',[
    (r'ConVar datacachesize\( "datacachesize", "32",',
     'ConVar datacachesize( "datacachesize", "64",',1)])
# WebGL 2 occlusion queries only expose GL_ANY_SAMPLES_PASSED (0 or 1), which
# crushes HDR auto-exposure in dark rooms whenever a single bright light or eye
# is visible. Sample the active HDR scene FBO asynchronously into a 128x72 PBO.
edit('game/client/viewpostprocess.cpp',[
    (r'(^void CTonemapSystem::IssueAndReceiveBucketQueries\(\)\r?\n\{\r?\n\tUpdateBucketRanges\(\);\r?\n)',
     r'''#ifdef __EMSCRIPTEN__
extern "C" int p2_exposure_read( unsigned char *out, int w, int h, float centerX, float centerY );
#endif
\1#ifdef __EMSCRIPTEN__
	if ( g_pMaterialSystemHardwareConfig->GetHDRType() == HDR_TYPE_INTEGER )
	{
		enum { kExposureWidth = 128, kExposureHeight = 72, kExposurePixels = kExposureWidth * kExposureHeight };
		static unsigned char s_rgba[ kExposurePixels * 4 ];
		const float cx = clamp( mat_exposure_center_region_x.GetFloat(), 0.01f, 1.0f );
		const float cy = clamp( mat_exposure_center_region_y.GetFloat(), 0.01f, 1.0f );
		if ( p2_exposure_read( s_rgba, kExposureWidth, kExposureHeight, cx, cy ) )
		{
			static float s_linear[256];
			if ( s_linear[255] == 0.0f )
			{
				for ( int i = 0; i < 256; ++i )
				{
					const float v = i / 255.0f;
					s_linear[i] = v <= 0.04045f ? v / 12.92f : powf( ( v + 0.055f ) / 1.055f, 2.4f );
				}
			}
			const int nBuckets = ( mat_tonemap_algorithm.GetInt() == 1 ) ? NUM_HISTOGRAM_BUCKETS_NEW : NUM_HISTOGRAM_BUCKETS;
			for ( int i = 0; i < nBuckets; ++i )
			{
				m_histogramBucketArray[i].m_nPixels = kExposurePixels;
				m_histogramBucketArray[i].m_nPixelsInRange = 0;
				m_histogramBucketArray[i].m_state = HESTATE_QUERY_DONE;
			}
			for ( int i = 0; i < kExposurePixels; ++i )
			{
				const unsigned char *p = s_rgba + 4 * i;
				const float y = 0.2125f * s_linear[p[0]] + 0.7154f * s_linear[p[1]] + 0.0721f * s_linear[p[2]];
				int b = 0;
				while ( b < nBuckets - 2 && y >= m_histogramBucketArray[b].m_flMaxLuminance )
					++b;
				++m_histogramBucketArray[b].m_nPixelsInRange;
			}
			m_histogramBucketArray[nBuckets - 1].m_nPixelsInRange = kExposurePixels;
		}
		return;
	}
#endif
''',1),
    (r'(^float CTonemapSystem::ComputeTargetTonemapScalar\( bool bGetIdealTargetForDebugMode = false \)\r?\n\{\r?\n)',
     r'''\1#ifdef __EMSCRIPTEN__
	if ( g_pMaterialSystemHardwareConfig->GetHDRType() == HDR_TYPE_INTEGER && !m_histogramBucketArray[0].ContainsValidData() )
		return 1.0f;
#endif
''',1)])
# WebGL 2 render targets are always GL_SRGB8_ALPHA8 (hardware decodes sRGB on
# sample and encodes sRGB on write, with no GL_FRAMEBUFFER_SRGB or
# GL_EXT_texture_sRGB_decode toggle). Enable the shader sRGB adapters that
# Portal 2 gated on IsOSXOpenGL() / IsOSX() && !FakeSRGBWrite().
edit('materialsystem/stdshaders/engine_post_dx9.cpp',[
    (r'bool bForceSRGBReadsAndWrites = IsOSXOpenGL\(\) && g_pHardwareConfig->CanDoSRGBReadFromRTs\(\);',
     'bool bForceSRGBReadsAndWrites = ( IsOSXOpenGL() || ( g_pHardwareConfig->GetHDRType() != HDR_TYPE_FLOAT ) ) && g_pHardwareConfig->CanDoSRGBReadFromRTs();',1),
    (r'bool bLinearInput = IsOSXOpenGL\(\) && g_pHardwareConfig->CanDoSRGBReadFromRTs\(\);',
     'bool bLinearInput = ( IsOSXOpenGL() || ( g_pHardwareConfig->GetHDRType() != HDR_TYPE_FLOAT ) ) && g_pHardwareConfig->CanDoSRGBReadFromRTs();',1),
    (r'bool bLinearOutput = IsOSXOpenGL\(\) && !g_pHardwareConfig->FakeSRGBWrite\(\) && g_pHardwareConfig->CanDoSRGBReadFromRTs\(\);',
     'bool bLinearOutput = ( IsOSXOpenGL() ? !g_pHardwareConfig->FakeSRGBWrite() : ( g_pHardwareConfig->GetHDRType() != HDR_TYPE_FLOAT ) ) && g_pHardwareConfig->CanDoSRGBReadFromRTs();',1)])
edit('materialsystem/stdshaders/downsample_nohdr.cpp',[
    (r'bool bForceSRGBReadAndWrite = IsPlatformOSX\(\) && g_pHardwareConfig->CanDoSRGBReadFromRTs\(\);',
     'bool bForceSRGBReadAndWrite = ( IsPlatformOSX() || ( g_pHardwareConfig->GetHDRType() != HDR_TYPE_FLOAT ) ) && g_pHardwareConfig->CanDoSRGBReadFromRTs();',1),
    (r'bool bForceSRGBReadAndWrite = IsOSX\(\) && g_pHardwareConfig->CanDoSRGBReadFromRTs\(\);',
     'bool bForceSRGBReadAndWrite = ( IsOSX() || ( g_pHardwareConfig->GetHDRType() != HDR_TYPE_FLOAT ) ) && g_pHardwareConfig->CanDoSRGBReadFromRTs();',1)])
edit('materialsystem/stdshaders/blurfilterx.cpp',[
    (r'bool bForceSRGBReadAndWrite = IsOSXOpenGL\(\) && g_pHardwareConfig->CanDoSRGBReadFromRTs\(\);',
     'bool bForceSRGBReadAndWrite = g_pHardwareConfig->CanDoSRGBReadFromRTs();',1)])
edit('materialsystem/stdshaders/blurfiltery.cpp',[
    (r'bool bForceSRGBReadAndWrite = IsOSXOpenGL\(\) && g_pHardwareConfig->CanDoSRGBReadFromRTs\(\);',
     'bool bForceSRGBReadAndWrite = g_pHardwareConfig->CanDoSRGBReadFromRTs();',1)])
edit('materialsystem/stdshaders/introscreenspaceeffect.cpp',[
    (r'if \( params\[ENABLESRGB\]->GetIntValue\(\) \|\| IsOSX\(\) \)',
     'if ( params[ENABLESRGB]->GetIntValue() || IsOSX() || g_pHardwareConfig->CanDoSRGBReadFromRTs() )',1),
    (r'bool bNeedsSRGBAdapter = \( params\[ENABLESRGB\]->GetIntValue\(\) == 0 \) && IsOSX\(\) && !g_pHardwareConfig->FakeSRGBWrite\(\) && g_pHardwareConfig->CanDoSRGBReadFromRTs\(\);',
     'bool bNeedsSRGBAdapter = ( params[ENABLESRGB]->GetIntValue() == 0 ) && g_pHardwareConfig->SupportsSRGB() && g_pHardwareConfig->CanDoSRGBReadFromRTs() && !g_pHardwareConfig->NeedsShaderSRGBConversion();',1)])
# Run the paint blobulator synchronously in single-job mode on WASM and prevent
# any CThreadPool::Start from spawning pthreads inside the game worker (which
# deadlocks in CThread::WaitForCreateComplete without a preallocated pool).
edit('common/blobulator/implicit/impdefines.h',[
    (r'^# ifdef _X360\n#  define BLOB_NUM_JOBS\t\t\t\t5[^\n]*\n# else\n#  define BLOB_NUM_JOBS\t\t\t\t4[^\n]*\n#endif\n\n# define BLOB_FILL_MODE\t\t\t\tBLOB_FILL_MODE_ASYNCHRONOUS',
     '''# if defined(__EMSCRIPTEN__)
#  define BLOB_NUM_JOBS\t\t\t\t1
#  define BLOB_FILL_MODE\t\t\tBLOB_FILL_MODE_SYNCHRONOUS
# elif defined(_X360)
#  define BLOB_NUM_JOBS\t\t\t\t5\t\t// X360 has one main job and 4 threads in the thread pool
#  define BLOB_FILL_MODE\t\t\tBLOB_FILL_MODE_ASYNCHRONOUS
# else
#  define BLOB_NUM_JOBS\t\t\t\t4\t\t// PC has one main job and 3 threads in the thread pool
#  define BLOB_FILL_MODE\t\t\tBLOB_FILL_MODE_ASYNCHRONOUS
# endif''',1),
    (r'^#define UseTwoPassesToDraw\(\)\t\t1$',
     '#ifdef __EMSCRIPTEN__\n#define UseTwoPassesToDraw()\t\t0\n#else\n#define UseTwoPassesToDraw()\t\t1\n#endif',1),
    (r'^#if _PS3\n#define BLOB_CREATE_OWN_THREADPOOL\t0$',
     '#if _PS3 || defined(__EMSCRIPTEN__)\n#define BLOB_CREATE_OWN_THREADPOOL\t0',1)])
edit('vstdlib/jobthread.cpp',[
    (r'^(\tint nThreads = startParams\.nThreads;\n)',
     r'\1#ifdef __EMSCRIPTEN__\n\tnThreads = 0;\n#endif\n',1)])
# Fix CUtlReference copy constructor: calling CUtlReference() in the body
# creates and destroys a temporary, leaving m_pNext/m_pPrev/m_pObject
# uninitialized when other is null.
edit('public/tier1/utlobjectreference.h',[
    (r'(\tFORCEINLINE CUtlReference\( const CUtlReference<T>& other \) \n\t\{\n)\t\tCUtlReference\(\);',
     r'\1\t\tm_pNext = m_pPrev = NULL;\n\t\tm_pObject = NULL;',1)])
# Initialize CNewParticleEffect list/aggregation/matrix fields, guard against
# NULL pDef in CreateOrAggregate / constructors (e.g. missing "portal_success"
# and "error" defs), and guard static_cast<CNewParticleEffect*>(pSystem) on
# DefList walks against child CParticleCollections and dying effects.
edit('game/client/particles_new.cpp',[
    (r'(if \( !g_pResourceAccessControl->IsAccessAllowed\( RESOURCE_PARTICLE_SYSTEM, pEffect->GetName\(\) \) \))',
     r'if ( pEffect && !g_pResourceAccessControl->IsAccessAllowed( RESOURCE_PARTICLE_SYSTEM, pEffect->GetName() ) )',1),
    (r'(if \( !g_pResourceAccessControl->IsAccessAllowed\( RESOURCE_PARTICLE_SYSTEM, pDef->GetName\(\) \) \))',
     r'if ( pDef && !g_pResourceAccessControl->IsAccessAllowed( RESOURCE_PARTICLE_SYSTEM, pDef->GetName() ) )',1),
    (r'bool bCanAggregate = \( pOwner == NULL \) && \( pDef->m_flAggregateRadius > 0\.0 \) && \( cl_aggregate_particles\.GetInt\(\) != 0 \);',
     'bool bCanAggregate = ( pDef != NULL ) && ( pOwner == NULL ) && ( pDef->m_flAggregateRadius > 0.0 ) && ( cl_aggregate_particles.GetInt() != 0 );',1),
    (r'(\t\t\tfor\( CParticleCollection \*pSystem = pDefFallback->FirstCollection\(\); pSystem; pSystem = pSystem->GetNextCollectionUsingSameDef\(\) \)\n\t\t\t\{\n)(\t\t\t\tCNewParticleEffect \*pEffectCheck = static_cast<CNewParticleEffect \*\>\( pSystem \);\n\t\t\t\tif \( ! pEffectCheck->m_bDisableAggregation \))',
     r'\1\t\t\t\tif ( pSystem->m_pParent || !pSystem->m_pRenderable )\n\t\t\t\t\tcontinue;\n\t\t\t\tCNewParticleEffect *pEffectCheck = static_cast<CNewParticleEffect *>( pSystem );\n\t\t\t\tif ( !pEffectCheck->m_bDisableAggregation && !pEffectCheck->GetRemoveFlag() )',1),
    (r'(\tfor\( CParticleCollection \*pSystem = pDef->FirstCollection\(\); pSystem; pSystem = pSystem->GetNextCollectionUsingSameDef\(\) \)\n\t\{\n)(\t\tCNewParticleEffect \*pEffectCheck = static_cast<CNewParticleEffect \*\>\( pSystem \);)',
     r'\1\t\tif ( pSystem->m_pParent || !pSystem->m_pRenderable )\n\t\t\tcontinue;\n\2',1),
    (r'(\tm_RefCount = 0;\n)(\tParticleMgr\(\)->AddEffect\( this \);)',
     r'\1\tm_pNext = NULL;\n\tm_pPrev = NULL;\n\tm_vecAggregationCenter.Init();\n\tSetIdentityMatrix( m_DrawModelMatrix );\n\2',1)])
# Initialize LightmappedGeneric per-material context flags in its constructor.
edit('materialsystem/stdshaders/lightmappedgeneric_dx9_helper.h',[
    (r'(\tCLightmappedGeneric_DX9_Context\( void \)\n\t\{\n\t\tm_pStaticCmds = NULL;\n)',
     r'\1\t\tm_bVertexShaderFastPath = false;\n\t\tm_bPixelShaderFastPath = false;\n\t\tm_bFullyOpaque = false;\n\t\tm_bFullyOpaqueWithoutAlphaTest = false;\n',1)])
# Prevent inline brush model name truncation (>=1000 submodels) and batch stack
# overflow (e.g. sp_a3_00 submodel with 956 faces) in CBrushBatchRender.
edit('engine/brushbatchrender.cpp',[
    (r'\t\tchar szBrushModel\[5\];', '\t\tchar szBrushModel[16];',1),
    (r'\tbrushrendermesh_t tmpMesh\[MAX_VERTEX_FORMAT_CHANGES\];\n\tbrushrenderbatch_t \*pBatch = NULL;\n\tbrushrenderbatch_t tmpBatch\[128\];',
     '\tbrushrendermesh_t tmpMesh[2048];\n\tbrushrenderbatch_t *pBatch = NULL;\n\tbrushrenderbatch_t tmpBatch[2048];',1)])
# Guard CParticleCollection::Init / LinkIntoDefList against NULL pDef (on WASM,
# dereferencing NULL->m_pFirstCollection at address 100 silently built a ghost
# DefList in linear memory that UnlinkFromDefList skipped, causing UAF writes to
# +928 of freed CNewParticleEffect blocks reused by shaders/RecvTables/brushes).
# Also initialize CParticleSystemMgr fallback/level parameters in its ctor.
edit('particles/particles.cpp',[
    (r'(^void CParticleCollection::Init\( CParticleSystemDefinition \*pDef, float flDelay, int nRandomSeed \)\n\{\n)',
     r'\1\tif ( !pDef )\n\t\treturn;\n',1),
    (r'(^bool CParticleCollection::Init\( CParticleSystemDefinition \*pDef \)\n\{\n)',
     r'\1\tif ( !pDef )\n\t\treturn false;\n',1),
    (r'(\tInit\( pDef, 0\.0f, 0 \);\n\treturn IsValid\(\);)',
     r'\tif ( !pDef )\n\t\treturn false;\n\1',1),
    (r'(^void CParticleCollection::LinkIntoDefList\( \)\n\{\n\tAssert\( !m_pPrevDef && !m_pNextDef \);\n)',
     r'\1\tif ( !m_pDef )\n\t\treturn;\n',1),
    (r'(\tm_flLastSimulationDuration = 0\.0f;\n)',
     r'\1\tm_flFallbackBase = 0.0f;\n\tm_flFallbackMultiplier = 1.0f;\n\tm_flSimFallbackBaseMultiplier = 0.0f;\n\tm_flSimThresholdMs = 1000.0f;\n\tm_nCPULevel = 2;\n\tm_nGPULevel = 2;\n',1)])
# Avoid O(N^3) ParseAheadForInterval stall on long pause bursts in demos (e.g.
# solo-037 sp_a2_bts3 has 7,926 consecutive packets at tick 1688): clear
# m_DestCmdInfo on start/stop, reuse already-parsed lookahead past curtick +
# intervalticks, and update same-tick entries in place instead of growing a
# huge duplicate vector that gets wiped and re-scanned on every packet.
edit('engine/cl_demo.cpp',[
    (r'(\tm_DemoFile\.Close\(\);\n\tm_bPlayingBack = false;\n)',
     r'\1\tm_DestCmdInfo.RemoveAll();\n',1),
    (r'(\t// Now read in the directory structure\.\n\tm_bPlayingBack = true;\n)',
     r'\1\tm_DestCmdInfo.RemoveAll();\n',1),
    (r'(\tif \( m_bTimeDemo \) \n\t\treturn false;\n)',
     r'''\1
	if ( m_DestCmdInfo.Count() > 0 )
	{
		const DemoCommandQueue &tail = m_DestCmdInfo[ m_DestCmdInfo.Count() - 1 ];
		if ( tail.filepos >= starting_position && ( tail.tick - curtick ) > intervalticks )
			return true;
	}
''',1),
    (r'''\t\tint i = 0;
\t\tint c =  m_DestCmdInfo\.Count\(\);
\t\tfor \( ; i < c; \+\+i \)
\t\t\{
\t\t\tif \(  m_DestCmdInfo\[ i \]\.filepos == entry\.filepos \)
\t\t\t\tbreak; // cmdinfo is already in list
\t\t\}

\t\tif \( i >= c \)
\t\t\{
\t\t\t// add cmdinfo to list
\t\t\tif \( c > 0 \)
\t\t\t\{
\t\t\t\tif \(  m_DestCmdInfo\[ c - 1 \]\.tick > tick \)
\t\t\t\t\{
\t\t\t\t\t m_DestCmdInfo\.RemoveAll\(\);
\t\t\t\t\}
\t\t\t\}

\t\t\tm_DestCmdInfo\.AddToTail\( entry \);
\t\t\}''',
     r'''		int c = m_DestCmdInfo.Count();
		if ( c > 0 && m_DestCmdInfo[ c - 1 ].tick == tick )
		{
			if ( entry.filepos > m_DestCmdInfo[ c - 1 ].filepos )
			{
				m_DestCmdInfo[ c - 1 ] = entry;
			}
		}
		else
		{
			int i = 0;
			for ( ; i < c; ++i )
			{
				if ( m_DestCmdInfo[ i ].filepos == entry.filepos )
					break; // cmdinfo is already in list
			}

			if ( i >= c )
			{
				// add cmdinfo to list
				if ( c > 0 && m_DestCmdInfo[ c - 1 ].tick > tick )
				{
					m_DestCmdInfo.RemoveAll();
				}

				m_DestCmdInfo.AddToTail( entry );
			}
		}''',1)])
(out.parent/'vfs.json').write_text(json.dumps({'version':0,'use-external-names':False,'roots':roots}))
