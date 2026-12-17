#!/usr/bin/env python3
"""Install HL2 animation, map, speech, replay and display fixes in the private Source tree."""
import argparse
import json
from pathlib import Path
import subprocess

PACKAGE = Path(__file__).resolve().parents[1]
UNIT = 'game/client/c_baseflex.cpp'
SHADER = 'materialsystem/stdshaders/introscreenspaceeffect.cpp'
COMBO = '\t\t\t\tSET_STATIC_PIXEL_SHADER_COMBO( LINEAR_TO_SRGB, bNeedsSRGBAdapter );'
COLOR = '''#ifdef __EMSCRIPTEN__
\t\t\t\t// Both full-frame textures and the draw target are sRGB in WebGL.
\t\t\t\t// Run the effect's thresholds and blends in its authored space.
\t\t\t\tbNeedsSRGBAdapter = params[ENABLESRGB]->GetIntValue() == 0 &&
\t\t\t\t\tg_pHardwareConfig->SupportsSRGB() && g_pHardwareConfig->CanDoSRGBReadFromRTs() &&
\t\t\t\t\t!g_pHardwareConfig->NeedsShaderSRGBConversion();
#endif'''
HEADER = 'source_wasm_voice_clock.h'
HOOK = '''#ifdef __EMSCRIPTEN__
\t\tstatic SourceWasmVoiceClocks voiceClocks;
\t\ttimesincestart = voiceClocks.Sample( uintptr_t(vd), uintptr_t(vd->GetSource()),
\t\t\tgpGlobals->framecount, gpGlobals->frametime, engine->IsPaused(), timesincestart );
#endif // SOURCE_WASM_VOICE_CLOCK'''


def patch_client(text):
    for anchor, addition in [
        ('#include "toolframework_client.h"', f'#include "{HEADER}"'),
        ('\t\tfloat\ttimesincestart = vd->GetElapsedTime();', HOOK),
    ]:
        if text.count(anchor) != 1:
            raise ValueError(f'Expected one speech timing anchor in {UNIT}: {anchor!r}')
        replacement = anchor + '\n' + addition
        if addition in text:
            if text.count(addition) != 1 or replacement not in text:
                raise ValueError(f'Ambiguous speech clock in {UNIT}')
        elif addition == HOOK and 'voiceClocks.Sample' in text:
            raise ValueError(f'Unexpected speech clock implementation in {UNIT}')
        else:
            text = text.replace(anchor, replacement)
    return text


def patch_shader(text):
    if text.count(COMBO) != 1:
        raise ValueError(f'Expected one intro shader combo in {SHADER}')
    replacement = COLOR + '\n' + COMBO
    if 'bNeedsSRGBAdapter = params' in text:
        if text.count(COLOR) != 1 or replacement not in text:
            raise ValueError(f'Unexpected intro color implementation in {SHADER}')
        return text
    return text.replace(COMBO, replacement)


FLAG = '''#elif defined(__EMSCRIPTEN__)
    // Retail protocol 24 writes the replay flag even if this player omits
    // the replay service. The next message starts immediately after it.
    if ( m_nProtocol == 24 && m_NetChannel->IsPlayback() && m_NetChannel->GetProtocolVersion() == 24 )
        buffer.ReadOneBit();
'''
GUARD = '''#ifdef __EMSCRIPTEN__
        if ( !table )
        {
            Warning( "Unknown Source string table %d\\n", msg->m_nTableID );
            return false;
        }
#endif
'''
START = '''#ifdef __EMSCRIPTEN__
        CommandLine()->CheckParm("+startdemos") ||
#endif'''
ONCE = '''else if ( !demoplayer->ShouldLoopDemos()
#ifdef __EMSCRIPTEN__
            || CommandLine()->CheckParm("-source-wasm-demo-once")
#endif
        )'''
REPORT = '''#ifdef __EMSCRIPTEN__
                if ( CommandLine()->CheckParm("-source-wasm-demo-once") )
                    printf( "[hl2-demo] finished %s tick %d\\n", m_DemoFile.m_szFileName, tick );
#endif
'''
VIEW_OVERRIDE = '\tbHasValidData |= OverrideView( outinfo );'
WEB_VIEW_OVERRIDE = '''\tconst bool bViewOverridden = OverrideView( outinfo );
\tbHasValidData |= bViewOverridden;'''
VIEW_ORIGIN = '\tg_pClientSidePrediction->SetViewOrigin( outinfo.viewOrigin );'
WEB_VIEW_ORIGIN = '''#ifdef __EMSCRIPTEN__
    // The player entity interpolates its position and eye offset together.
    // SetViewOrigin clears that history. Applying the linear demo position
    // over the entity can move the eye for one frame during a crouch-jump.
    const bool usePlayerOrigin = !bViewOverridden && !m_bTimeDemo &&
        cl.m_nMaxClients == 1 && m_LastCmdInfo.flags == FDEMO_NORMAL &&
        demo_interpolateview.GetBool() && !demo_legacy_rollback.GetBool() &&
        CommandLine()->CheckParm( "-source-wasm-demo-once" );
    if ( !usePlayerOrigin )
#endif
    {
        g_pClientSidePrediction->SetViewOrigin( outinfo.viewOrigin );
    }'''
bit = '\t\tm_bIsReplay = buffer.ReadOneBit() != 0;\n\t}\n'
play = '\t\tCommandLine()->CheckParm("+playdemo") ||'
update = '\t\ttable->ParseUpdate( msg->m_DataIn, msg->m_nChangedEntries );'
stop = '\t\t\t\tOnStopCommand();'
DISPLAY_CLAMP = '''\tconfig.m_VideoMode.m_Width = MIN( videoMode.m_Width, config.m_VideoMode.m_Width );
\tconfig.m_VideoMode.m_Height = MIN( videoMode.m_Height, config.m_VideoMode.m_Height );'''
WEB_CLAMP = '''#if defined(__EMSCRIPTEN__)
    // A browser window has a separate WebGL drawing buffer. The virtual
    // desktop size can be smaller than a high-DPI canvas on either axis.
    if ( config.Windowed() )
    {
        videoMode.m_Width = 3840;
        videoMode.m_Height = 2160;
    }
#endif
'''
WINDOW_MODE = 'int CVideoMode_Common::FindVideoMode( int nDesiredWidth, int nDesiredHeight, bool bWindowed )\n{'
WINDOW_LIMIT = '\t\tGetCurrentModeInfo( &displayMode, 0 );'
WEB_LIMIT = '''
#if defined(__EMSCRIPTEN__)
        // The WebGL render target can exceed the CSS display size, but
        // still needs to fit both the texture caps and the web size limit.
        const HardwareCaps_t &caps = g_ShaderDeviceMgrDx8.GetHardwareCaps( nAdapter );
        displayMode.m_nWidth = MIN( caps.m_MaxTextureWidth, 3840 );
        displayMode.m_nHeight = MIN( caps.m_MaxTextureHeight, 2160 );
#endif'''
WEB_WINDOW = '''
#if defined(__EMSCRIPTEN__)
    // SDL's enumerated desktop modes do not include arbitrary viewport
    // sizes. Keep the existing windowed mode slot in sync on live changes.
    if ( bWindowed && nDesiredWidth >= 640 && nDesiredWidth <= 3840 &&
         nDesiredHeight >= 480 && nDesiredHeight <= 2160 )
    {
        RequestedWindowVideoMode().width = nDesiredWidth;
        RequestedWindowVideoMode().height = nDesiredHeight;
        return VIDEO_MODE_REQUESTED_WINDOW_SIZE;
    }
#endif'''
RAM = '\tdataToUpload->SetInt( "ram", GetRam() );'
CPU = '\tdataToUpload->SetString( "cpu", pi.m_szProcessorID );'
BENCH_BEGIN = '\tm_iStartFrame = host_framecount;'
BENCH_END = '\tfloat framerate = numticks / ( realtime - m_flStartTime );'
UPLOAD = 'void CBenchmarkResults::Upload()\n{\n#ifndef SWDS'
UPLOAD_OPTION = '\t\tm_pUploadCheck->SetSelected( true );'
BENCH_INFO = '\tLoadControlSettings("Resource/BenchmarkDialog.res");'
BENCH_ACTIVATE = '\tvirtual void Activate()\n\t{'
BENCH_SCORE = '\t\t\tSetDialogVariable( "framerate", szFrameRate );'
COMMENTARY_PROMPT = 'void CC_CommentaryTestFirstRun( void )\n{'
SAVE_REQUEST = 'int CSaveRestore::IsValidSave( void )\n{'
SAVE_SLOT = '\tif ( save_disable.GetBool()  )'
WEB_STRESS_SAVE = '''#ifdef __EMSCRIPTEN__
    // The hardware test reuses campaign triggers. Never rotate the
    // player's slots, even when a map script issues a save directly.
    if ( sv.IsActive() && !Q_stricmp( sv.GetMapName(), "test_hardware" ) )
        return 0;
#endif'''
WEB_STRESS_COMMENTARY = '''#ifdef __EMSCRIPTEN__
    const char *level = engine->GetLevelName();
    if ( level && !Q_stricmp( level, "maps/test_hardware.bsp" ) )
        return;
#endif'''
WEB_STRESS_CENTER = '''#ifdef __EMSCRIPTEN__
    void OnScreenSizeChanged( int oldWidth, int oldHeight ) override
    {
        BaseClass::OnScreenSizeChanged( oldWidth, oldHeight );
        MoveToCenterOfScreen();
    }
#endif'''
VIDEO_HEADER = 'source_wasm_video_size.h'
DIRECT_HULL = '      if (try_unjumbled){'
RETRY_HULL = '      if ( exitcode || !try_unjumbled) {'
WEB_HULL = '''      bool directHull = try_unjumbled != IVP_FALSE;
#ifdef __EMSCRIPTEN__
      // A projection confined to a line cannot span a 3D simplex. This
      // includes sloped faces as well as faces with a constant coordinate.
      // Avoid a tolerance here so thin solids still get an unmodified hull.
      if ( directHull && numpoints >= 4 )
      {
          for ( int u = 0; u < 3 && directHull; ++u )
          {
              const int v = ( u + 1 ) % 3;
              const double x = points2[u], y = points2[v];
              double dx = 0, dy = 0;
              directHull = false;
              for ( int p = 1; p < numpoints; ++p )
              {
                  const double a = points2[3*p + u] - x, b = points2[3*p + v] - y;
                  if ( dx == 0 && dy == 0 ) { dx = a; dy = b; }
                  else if ( dx * b != dy * a ) { directHull = true; break; }
              }
          }
          // For larger flat sets the first 1e-12 perturbation can still
          // merge the simplex away. Give QJ room above roundoff only on
          // these faces. The ledge still uses the original vertices.
          if ( !directHull && numpoints > 4 && random_eps < 1e-10 )
              random_eps = 1e-10;
      }
#endif
      if (directHull){'''
FONT_CLEAR = 'void CFontTextureCache::Clear()\n{'
FONT_SHUTDOWN = '\tTextureDictionary()->DestroyAllTextures();'
WEB_FONT_RELEASE = '''
#ifdef __EMSCRIPTEN__
    // Clear drops the page records. Their texture dictionary entries own
    // material references, so release them first. The additive style borrows
    // the non-additive style's texture regenerator and must go first.
    for ( int i = 0; i < m_PageList.Count(); ++i )
        for ( int style = vgui::FONT_DRAW_TYPE_COUNT - 1; style >= 0; --style )
            g_MatSystemSurface.DestroyTextureID( m_PageList[i].textureID[style] );
    for ( int i = m_FontPages.FirstInorder(); i != m_FontPages.InvalidIndex(); i = m_FontPages.NextInorder( i ) )
        for ( int style = vgui::FONT_DRAW_TYPE_COUNT - 1; style >= 0; --style )
            g_MatSystemSurface.DestroyTextureID( m_FontPages.Element( i ).textureID[style] );
#endif'''
RESIZE_GUARD = 'defined(__EMSCRIPTEN__) && defined(DX_TO_GL_ABSTRACTION)'
RESIZE_INCLUDE = f'#if {RESIZE_GUARD}\n#include "{VIDEO_HEADER}"\n#endif\n'
RESIZE_METHOD = 'bool CShaderDeviceDx8::ResizeWindow( const ShaderDeviceInfo_t &info )'
CHANGE_CALLBACK = '\tg_pShaderDeviceMgr->InvokeModeChangeCallbacks();'
PURGE = '\t\t// now purge unreferenced materials\n\t\tg_pShaderUtil->UncacheUnusedMaterials( true );'
RELEASE_TARGETS = 'void ReleaseInternalRenderTargets();'
SHADER_DEVICE = 'static CShaderAPIDx8 g_ShaderAPIDX8;'
RESTORE = 'void CMaterialSystem::RestoreShaderObjects( CreateInterfaceFn shaderFactory, int nChangeFlags )\n{'
# A WebGL canvas resize preserves the context. Keep managed textures, meshes,
# lightmaps and shader snapshots alive. Rebuild only the swap surfaces and
# framebuffer-dependent targets, with the original reset path as a fallback.
WEB_RESIZE = '''#if defined(__EMSCRIPTEN__) && defined(DX_TO_GL_ABSTRACTION)
    bool sizeOnly = false;
    D3DPRESENT_PARAMETERS previous = m_PresentParameters;
    D3DPRESENT_PARAMETERS requested = previous;
    if ( ThreadOwnsDevice() && ThreadInMainThread() && !IsDeactivated() &&
         info.m_bWindowed && !info.m_bUsingMultipleWindows && previous.Windowed )
    {
        SetPresentParameters( (VD3DHWND)m_hWnd, m_DisplayAdapter, info );
        requested = m_PresentParameters;
        m_PresentParameters = previous;
        sizeOnly = SourceWasmSizeOnly( previous, requested );
    }
    if ( !sizeOnly )
        g_pShaderUtil->UncacheUnusedMaterials( true );
#endif
''' + CHANGE_CALLBACK + '''
#if defined(__EMSCRIPTEN__) && defined(DX_TO_GL_ABSTRACTION)
    if ( sizeOnly )
    {
        extern void SourceWasmReleaseBackBuffer();
        SourceWasmReleaseBackBuffer();
        m_PresentParameters = requested;
        if ( SUCCEEDED( Dx9Device()->Reset( &m_PresentParameters ) ) )
        {
            ResetRenderState();
            g_pShaderAPI->RestoreShaderObjects();
            ShaderUtil()->RestoreShaderObjects( NULL, SOURCE_WASM_RESTORE_VIDEO_SIZE );
            return true;
        }
        m_PresentParameters = previous;
        g_pShaderUtil->UncacheUnusedMaterials( true );
    }
#endif'''
WEB_RESTORE = '''
#if defined(__EMSCRIPTEN__) && defined(DX_TO_GL_ABSTRACTION)
    if ( nChangeFlags == SOURCE_WASM_RESTORE_VIDEO_SIZE )
    {
        g_pShaderAPI->SetAnisotropicLevel( GetCurrentConfigForVideoCard().m_nForceAnisotropicLevel );
        TextureManager()->RestoreRenderTargets();
        return;
    }
#endif'''
LUMP_HEADER = '\t\t\tg_pFileSystem->Read( &lumpHeader, sizeof( lumpfileheader_t ), lumpFile );'
WEB_ENTITY_LENGTH = '''
#ifdef __EMSCRIPTEN__
            // A standalone v0 entity update contains one text block after
            // the header. In Episode One, ep1_c17_00 counts an absent final
            // NUL and ep1_citadel_01 omits the last key from its byte count.
            // Copy only the actual text. CUtlBuffer::Put adds a terminator.
            if ( lumpHeader.lumpID == LUMP_ENTITIES && lumpHeader.lumpVersion == 0 &&
                 lumpHeader.lumpOffset == sizeof( lumpfileheader_t ) )
            {
                const unsigned int size = g_pFileSystem->Size( lumpFile );
                if ( size > sizeof( lumpfileheader_t ) && size <= 0x7fffffffU )
                    lumpHeader.lumpLength = int( size - sizeof( lumpfileheader_t ) );
            }
#endif'''
GETPOS = '\tconst char *pCommand1 = "setpos";'
WEB_GETPOS = '''#ifdef __EMSCRIPTEN__
    // Use the same sample as getpos. Normal in-game console output may be
    // routed to VGUI alone, so emit one line for an explicit local QA run.
    if ( CommandLine()->FindParm( "-source-wasm-map-check" ) && engine->IsInGame() )
        printf( "[hl2-map] %s %.3f %.3f %.3f %.3f %.3f %.3f\\n",
            engine->GetLevelName(), vecOrigin.x, vecOrigin.y, vecOrigin.z,
            angles.x, angles.y, angles.z );
#endif
'''
FINITE_HEADER = 'source_wasm_finite.h'
MEMORY_HEADER = '#include "tier0/memdbgon.h"'
FINITE_INCLUDE = (MEMORY_HEADER,
                  f'#ifdef __EMSCRIPTEN__\n#include "{FINITE_HEADER}"\n#endif\n' + MEMORY_HEADER)
LAYER_TIMING = '\t\tif (pLayer->start != pLayer->end)'
WEB_LAYER_TIMING = '''#ifdef __EMSCRIPTEN__
\t\tif (SourceWasmTimedLayer(*pLayer))
#else
''' + LAYER_TIMING + '\n#endif'
POSE_SAVE = '\t\tm_flPoseParameter.Set( iParameter, flNewValue );'
WEB_POSE_SAVE = '''#ifdef __EMSCRIPTEN__
        if ( !SourceWasmFinite( flNewValue ) )
            return GetPoseParameter( iParameter );
#endif
''' + POSE_SAVE
POSE_RESTORE = '\tLockStudioHdr();\n\treturn result;'
WEB_POSE_RESTORE = '''\tLockStudioHdr();
#ifdef __EMSCRIPTEN__
    // Older saves may already contain invalid head angles. A value of
    // zero in model space has a different encoding for each parameter.
    for ( int i = 0; i < NUM_POSEPAREMETERS; ++i )
    {
        if ( SourceWasmFinite( m_flPoseParameter[i] ) )
            continue;
        m_flPoseParameter.Set( i, 0.0f );
        CStudioHdr *model = GetModelPtr();
        if ( model && i < model->GetNumPoseParameters() )
            SetPoseParameter( model, i, 0.0f );
    }
#endif
\treturn result;'''
RAY_START = '\tVPROF("EnumerateElementsAlongRay");'
WEB_RAY_CHECK = '''
#ifdef __EMSCRIPTEN__
    // A non-finite axis can prevent voxel traversal from ever reaching
    // its end cell. Zero components are valid, including a stationary ray.
    if ( !SourceWasmFiniteXYZ( ray.m_Start ) || !SourceWasmFiniteXYZ( ray.m_Delta ) ||
         !SourceWasmFiniteXYZ( ray.m_Extents ) )
        return;
#endif'''

ROLLER = 'class C_RollerMine : public C_AI_BaseNPC'
GLOW = '''#ifdef __EMSCRIPTEN__
// Demo playback can draw a rollermine without a local server precaching
// its halo. Hold the original material for the lifetime of this level.
CLIENTEFFECT_REGISTER_BEGIN( SourceWasmRollermineGlow )
    CLIENTEFFECT_MATERIAL( "effects/rollerglow" )
CLIENTEFFECT_REGISTER_END()
#endif

'''

EXPOSURE_HEADER = 'source_wasm_exposure.h'
EXPOSURE_UPDATE = 'void CLuminanceHistogramSystem::Update( void )\n{\n\tUpdateLuminanceRanges();'
EXPOSURE_TARGET = 'float CLuminanceHistogramSystem::GetTargetTonemapScalar( bool bGetIdealTargetForDebugMode = false )\n{'
WEB_EXPOSURE = '''
#ifdef __EMSCRIPTEN__
    if (g_pMaterialSystemHardwareConfig->GetHDRType() == HDR_TYPE_INTEGER) {
        using namespace SourceWasmExposure;
        static unsigned char rgba[Width * Height * 4];
        const float x = g_bFlashlightIsOn ? mat_exposure_center_region_x_flashlight.GetFloat() : mat_exposure_center_region_x.GetFloat();
        const float y = g_bFlashlightIsOn ? mat_exposure_center_region_y_flashlight.GetFloat() : mat_exposure_center_region_y.GetFloat();
        if (Read(rgba, clamp(x, 0.01f, 1.0f), clamp(y, 0.01f, 1.0f))) {
            const int n = mat_tonemap_algorithm.GetInt() == 1 ? N_LUMINANCE_RANGES_NEW : N_LUMINANCE_RANGES;
            Count(CurHistogram, n, rgba, Width * Height);
            for (int i = 0; i < n; ++i)
                CurHistogram[i].m_state = HESTATE_QUERY_DONE;
        }
        return;
    }
#endif
'''
EXPOSURE_PENDING = '''
#ifdef __EMSCRIPTEN__
    // Keep a neutral target until the first asynchronous sample is ready.
    if (g_pMaterialSystemHardwareConfig->GetHDRType() == HDR_TYPE_INTEGER && !CurHistogram[0].ContainsValidData())
        return 1.0f;
#endif
'''

COMMENTARY_RESET = '\tSetAlpha(0);\n\tStopCommentary();'
WEB_COMMENTARY_RESET = '''#ifdef __EMSCRIPTEN__
    // The web menu and the game can use different video modes. Paint sends
    // commentary_finishnode, so dropping a live node here strands its camera.
    if (m_hActiveNode && m_hActiveNode->m_bActive)
    {
        SetPaintBackgroundEnabled(m_bShouldPaint);
        SetAlpha(255);
        return;
    }
#endif
''' + COMMENTARY_RESET
CLIENT_SOUND_SYNC = '\t\tdelay = S_ComputeDelayForSoundtime( soundtime, CLOCK_SYNC_CLIENT );'
WEB_CLIENT_SOUND_SYNC = '''#ifdef __EMSCRIPTEN__
        // After a load the commentary patch supplies the original start time.
        // Clock sync treats long offsets as drift and restarts the audio. Keep
        // the mixer's 250 ms seek threshold and skip to the saved position.
        if ( iChannel == CHAN_STATIC && (iFlags & SND_SHOULDPAUSE) && cl.GetTime() - soundtime >= 0.250f )
            delay = soundtime - cl.GetTime();
        else
#endif
\t''' + CLIENT_SOUND_SYNC
CAPTION_HEADER = 'source_wasm_caption_resize.h'
CAPTION_INCLUDE = (MEMORY_HEADER, f'#ifdef __EMSCRIPTEN__\n#include "{CAPTION_HEADER}"\n#endif\n' + MEMORY_HEADER)
HUD_VIDEO_INIT = 'int CHLClient::HudVidInit( void )\n{\n'
HUD_LAYOUT_RESET = '\tgHUD.ResetHUD();'
CAPTION_SCOPE = '#ifdef __EMSCRIPTEN__\n    SourceWasmCaptionResize captionResize;\n#endif\n'
CAPTION_LAYOUT = '''#ifdef __EMSCRIPTEN__
    void InvalidateLayout()
    {
        m_Work.PurgeAndDeleteElements();
        SetWidth(0);
        SetHeight(0);
        SetSizeComputed(false);
    }
#endif
'''
CAPTION_RESET = 'void CHudCloseCaption::Reset( void )\n{\n'
WEB_CAPTION_RESET = '''#ifdef __EMSCRIPTEN__
    if (SourceWasmCaptionResize::Active())
    {
        // The next paint wraps the original text at the new width. Keep
        // the countdowns, pending loads and commentary lock intact.
        for (int i = 0; i < m_Items.Count(); ++i)
            m_Items[i]->InvalidateLayout();
        return;
    }
#endif
'''

EDITS = {
    'engine/EngineSoundClient.cpp': [(CLIENT_SOUND_SYNC, WEB_CLIENT_SOUND_SYNC)],
    'game/client/cdll_client_int.cpp': [CAPTION_INCLUDE, (HUD_VIDEO_INIT, HUD_VIDEO_INIT + CAPTION_SCOPE)],
    'game/client/game_controls/baseviewport.cpp': [CAPTION_INCLUDE, (HUD_LAYOUT_RESET, CAPTION_SCOPE + HUD_LAYOUT_RESET)],
    'game/client/hud_closecaption.cpp': [
        CAPTION_INCLUDE,
        ('\tvoid\t\tSetSizeComputed( bool computed )', CAPTION_LAYOUT + '\tvoid\t\tSetSizeComputed( bool computed )'),
        (CAPTION_RESET, CAPTION_RESET + WEB_CAPTION_RESET),
    ],
    'game/client/c_point_commentary_node.cpp': [(COMMENTARY_RESET, WEB_COMMENTARY_RESET)],
    'game/client/viewpostprocess.cpp': [
        ('#include "tier0/vprof.h"', f'#ifdef __EMSCRIPTEN__\n#include "{EXPOSURE_HEADER}"\n#endif\n#include "tier0/vprof.h"'),
        (EXPOSURE_UPDATE, EXPOSURE_UPDATE + WEB_EXPOSURE),
        (EXPOSURE_TARGET, EXPOSURE_TARGET + EXPOSURE_PENDING),
    ],
    'game/client/hl2/c_npc_rollermine.cpp': [(ROLLER, GLOW + ROLLER)],
    'public/bone_setup.cpp': [
        FINITE_INCLUDE,
        # The sequence and local layer paths use the same timing calculation.
        *[(LAYER_TIMING + body, WEB_LAYER_TIMING + body) for body in (
            '\n\t\t{\n\t\t\tfloat s = 1.0;\n\t\t\tfloat index;',
            '\n\t\t{\n\t\t\tfloat s = 1.0;\n\n\t\t\tif (cycle < pLayer->start)',
        )],
    ],
    'game/server/baseanimating.cpp': [
        FINITE_INCLUDE, (POSE_RESTORE, WEB_POSE_RESTORE), (POSE_SAVE, WEB_POSE_SAVE),
    ],
    'engine/spatialpartition.cpp': [FINITE_INCLUDE, (RAY_START, RAY_START + WEB_RAY_CHECK)],
    'game/client/view.cpp': [(GETPOS, WEB_GETPOS + GETPOS)],
    'engine/modelloader.cpp': [(LUMP_HEADER, LUMP_HEADER + WEB_ENTITY_LENGTH)],
    'ivp/ivp_compact_builder/ivp_surbuild_pointsoup.cxx': [
        (DIRECT_HULL, WEB_HULL),
        (RETRY_HULL, '      if ( exitcode || !directHull) {'),
    ],
    'vguimatsurface/FontTextureCache.cpp': [(FONT_CLEAR, FONT_CLEAR + WEB_FONT_RELEASE)],
    'vguimatsurface/MatSystemSurface.cpp': [
        (FONT_SHUTDOWN, '#ifdef __EMSCRIPTEN__\n\tg_FontTextureCache.Clear();\n#endif\n' + FONT_SHUTDOWN),
    ],
    'engine/matsys_interface.cpp': [
        (DISPLAY_CLAMP, WEB_CLAMP + DISPLAY_CLAMP),
        # GetRam is a desktop-only symbol. A WASM heap is not host RAM.
        (RAM, '#ifndef __EMSCRIPTEN__\n' + RAM),
        (CPU, CPU + '\n#endif'),
    ],
    'engine/sys_getmodes.cpp': [(WINDOW_MODE, WINDOW_MODE + WEB_WINDOW)],
    'materialsystem/shaderapidx9/shaderdevicedx8.cpp': [
        (WINDOW_LIMIT, WINDOW_LIMIT + WEB_LIMIT),
        (RESIZE_METHOD, RESIZE_INCLUDE + RESIZE_METHOD),
        (CHANGE_CALLBACK, WEB_RESIZE),
        (PURGE, '#if !defined(__EMSCRIPTEN__) || !defined(DX_TO_GL_ABSTRACTION)\n' + PURGE + '\n#endif'),
    ],
    'materialsystem/shaderapidx9/shaderapidx8.cpp': [
        (RELEASE_TARGETS, RELEASE_TARGETS + '''
#if defined(__EMSCRIPTEN__) && defined(DX_TO_GL_ABSTRACTION)
    friend void SourceWasmReleaseBackBuffer();
#endif'''),
        (SHADER_DEVICE, SHADER_DEVICE + '''
#if defined(__EMSCRIPTEN__) && defined(DX_TO_GL_ABSTRACTION)
void SourceWasmReleaseBackBuffer()
{
    g_ShaderAPIDX8.ReleaseInternalRenderTargets();
}
#endif'''),
    ],
    'materialsystem/cmaterialsystem.cpp': [
        (RESTORE, RESIZE_INCLUDE + RESTORE + WEB_RESTORE),
    ],
    'engine/cbenchmark.cpp': [
        (BENCH_BEGIN, BENCH_BEGIN + '''
#ifdef __EMSCRIPTEN__
    printf( "[hl2-bench] start %d %f\\n", host_framecount, realtime );
#endif'''),
        (BENCH_END, BENCH_END + '''
#ifdef __EMSCRIPTEN__
    printf( "[hl2-bench] end %d %f %f\\n", host_framecount, realtime, framerate );
#endif'''),
        (UPLOAD, UPLOAD.replace('#ifndef SWDS', '#if !defined(SWDS) && !defined(__EMSCRIPTEN__)')),
    ],
    'engine/host_saverestore.cpp': [
        (SAVE_REQUEST, SAVE_REQUEST + '\n' + WEB_STRESS_SAVE),
        (SAVE_SLOT, WEB_STRESS_SAVE + '\n' + SAVE_SLOT),
    ],
    'gameui/CommentaryDialog.cpp': [
        (COMMENTARY_PROMPT, COMMENTARY_PROMPT + '\n' + WEB_STRESS_COMMENTARY),
    ],
    'gameui/BenchmarkDialog.cpp': [
        (UPLOAD_OPTION, '''#ifdef __EMSCRIPTEN__
        m_pUploadCheck->SetSelected( false );
        m_pUploadCheck->SetVisible( false );
#else
''' + UPLOAD_OPTION + '\n#endif'),
        (BENCH_INFO, BENCH_INFO + '''
#ifdef __EMSCRIPTEN__
    SetControlString( "Label1", "Run a flythrough to measure your average frame rate. Your results stay in this browser." );
#endif'''),
        (BENCH_ACTIVATE, WEB_STRESS_CENTER + '\n' + BENCH_ACTIVATE),
        (BENCH_SCORE, BENCH_SCORE + '''
#ifdef __EMSCRIPTEN__
            char result[128];
            Q_snprintf( result, sizeof(result), "Your average frame rate was %s FPS.", szFrameRate );
            SetControlString( "Label1", result );
#endif'''),
    ],
    'common/netmessages.cpp': [(bit + '#endif', bit + FLAG + '#endif')],
    'engine/baseclientstate.cpp': [(update, GUARD + update)],
    'engine/cl_main.cpp': [
        (play, play + '\n' + START),
        ('if ( cl.demos[cl.demonum].IsEmpty() || cl.demonum == MAX_DEMOS )',
         'if ( cl.demonum >= MAX_DEMOS || cl.demos[cl.demonum].IsEmpty() )'),
        ('else if ( !demoplayer->ShouldLoopDemos() )', ONCE),
    ],
    'engine/cl_demo.cpp': [
        (stop, REPORT + stop),
        (VIEW_OVERRIDE, WEB_VIEW_OVERRIDE),
        (VIEW_ORIGIN, WEB_VIEW_ORIGIN),
    ],
}


def patch_engine(unit, text):
    for before, after in EDITS[unit]:
        if text.count(after) == 1 and before not in text.replace(after, '', 1):
            continue
        if text.count(before) != 1 or after in text:
            raise ValueError(f'Unexpected engine source in {unit}')
        text = text.replace(before, after)
    return text


def install(root, check):
    unit = root / UNIT
    shader = root / SHADER
    helpers = {root / 'public' / name: (PACKAGE / 'patches/files' / name).read_bytes()
               for name in (HEADER, VIDEO_HEADER, FINITE_HEADER, EXPOSURE_HEADER, CAPTION_HEADER)}
    original = unit.read_text()
    result = patch_client(original)
    original_shader = shader.read_text()
    patched_shader = patch_shader(original_shader)
    changes = {}
    for name in EDITS:
        path = root / name
        # Some engine files contain legacy single-byte comments. Keep every
        # byte outside the ASCII patch anchors unchanged.
        source = path.read_bytes().decode('latin1')
        patched = patch_engine(name, source)
        if source != patched:
            changes[path] = patched
    for header, expected in helpers.items():
        if header.exists() and header.read_bytes() != expected:
            raise ValueError(f'Existing HL2 helper differs: {header}')
    if check:
        if changes or result != original or patched_shader != original_shader or not all(h.is_file() for h in helpers):
            raise ValueError('Missing HL2 patches. Run a full HL2 build first.')
        return
    for header, expected in helpers.items():
        if not header.exists():
            header.write_bytes(expected)
    if result != original:
        unit.write_text(result)
    if patched_shader != original_shader:
        shader.write_text(patched_shader)
    for path, source in changes.items():
        path.write_bytes(source.encode('latin1'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    if root == PACKAGE.parent or PACKAGE.parent in root.parents:
        parser.error('Use a private source tree outside this checkout')
    pin = json.loads((PACKAGE / 'side-module-reference.json').read_text())['sourceCommit']
    actual = subprocess.check_output(['git', '-c', f'safe.directory={root}', '-C', str(root),
                                      'rev-parse', 'HEAD'], text=True).strip()
    if actual != pin:
        parser.error('Wrong private source pin')
    try:
        install(root, args.check)
    except ValueError as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
