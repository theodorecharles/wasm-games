#include "stdafx.h"
#include "GameClientShell.h"
#include "InterfaceMgr.h"
#include "ProfileMgr.h"
#include "browser_display.h"
#include <emscripten.h>

extern "C" EMSCRIPTEN_KEEPALIVE int nolf2_browser_state()
{
    if (!g_pInterfaceMgr)
        return GS_UNDEFINED;
    const GameState state = g_pInterfaceMgr->GetGameState();
    // The local server pauses briefly during level hookup and autosaves.
    // Treat only a client pause as a dialog. PauseGame sets the pause tint
    // for that case, even after the server has echoed its own pause flag.
    if (state == GS_PLAYING && g_pGameClientShell && g_pGameClientShell->IsGamePaused() &&
        (!g_pGameClientShell->IsServerPaused() || g_pInterfaceMgr->GetFullScreenTint()->IsOn()))
        return GS_PAUSED;
    return state;
}

extern "C" EMSCRIPTEN_KEEPALIVE void nolf2_browser_pause()
{
    if (nolf2_browser_state() == GS_PLAYING)
        g_pInterfaceMgr->SwitchToMenu(MENU_ID_SYSTEM);
}

extern "C" EMSCRIPTEN_KEEPALIVE int nolf2_browser_capture_intent()
{
    if (!g_pInterfaceMgr) return 0;
    const int state = nolf2_browser_state();
    return state == GS_PLAYING || state == GS_LOADINGLEVEL || state == GS_EXITINGLEVEL ||
        (state == GS_SCREEN && g_pInterfaceMgr->GetCurrentScreen() == SCREEN_ID_PRELOAD);
}

// The legacy save title is a single-byte field in a pipe-delimited INI row.
// Keep navigation on the VK queue. Only the visible LTMB_EDIT dialogue can
// consume OnChar here, via CMessageBox::HandleChar. Exclude other receivers.
extern "C" void nolf2_browser_save_text(const char *text, unsigned capacity)
{
    if (!text || !capacity || capacity > 32 || !g_pInterfaceMgr || !g_pInterfaceMgr->IsInitialized() ||
        g_pInterfaceMgr->GetGameState() != GS_SCREEN || !g_pInterfaceMgr->GetScreenMgr() ||
        g_pInterfaceMgr->GetCurrentScreen() != SCREEN_ID_SAVE ||
        !g_pChatInput || g_pChatInput->IsVisible())
        return;
    CBaseScreen *screen = g_pInterfaceMgr->GetScreenMgr()->GetScreenFromID(SCREEN_ID_SAVE);
    if (!screen || screen->GetCapture())
        return;
    unsigned count = 0;
    while (count < capacity && text[count])
        ++count;
    if (count == capacity)
        return;
    for (unsigned i = 0; i < count; ++i) {
        const unsigned char ch = static_cast<unsigned char>(text[i]);
        if (ch >= ' ' && ch <= '~' && ch != '|')
            g_pInterfaceMgr->OnChar(ch);
    }
}

extern "C" EMSCRIPTEN_KEEPALIVE int nolf2_browser_quality(int index)
{
    // Apply once the native profile and renderer are ready. Calling this
    // before startup would let the profile loader overwrite the preset.
    if (index < 0 || index >= browserModeCount || !g_pProfileMgr || !g_pPerformanceMgr ||
        !g_pGameClientShell || !g_pGameClientShell->IsRendererInitted()) return 0;
    const int state=nolf2_browser_state();
    if (state != GS_SCREEN && state != GS_MENU && state != GS_PLAYING) return 0;
    CUserProfile *profile = g_pProfileMgr->GetCurrentProfile();
    if (!profile) return 0;
    // Jupiter has three detail presets. Keep the highest detail for both
    // widescreen outputs and handle the requested display independently.
    g_pPerformanceMgr->SetPerformanceCfg(index > 2 ? 2 : index);
    profile->SetPerformance();
    profile->ApplyPerformance(true);
    const BrowserMode &target = browserModes[index];
    if (profile->m_nScreenWidth != target.width || profile->m_nScreenHeight != target.height) {
        profile->m_nScreenWidth = target.width;
        profile->m_nScreenHeight = target.height;
        profile->ApplyDisplay();
    }
    return 1;
}
