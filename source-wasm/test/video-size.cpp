#include <cassert>
#include <cstddef>
#include "source_wasm_video_size.h"

struct D3DPRESENT_PARAMETERS {
    int BackBufferWidth, BackBufferHeight, BackBufferFormat, BackBufferCount;
    int MultiSampleType, MultiSampleQuality, SwapEffect, hDeviceWindow;
    int Windowed, EnableAutoDepthStencil, AutoDepthStencilFormat, Flags;
    int FullScreen_RefreshRateInHz, PresentationInterval;
};

struct Info {
    bool m_bWindowed = true;
    bool m_bUsingMultipleWindows = false;
};

static int releases;
void SourceWasmReleaseBackBuffer() { ++releases; }
#define SUCCEEDED(result) ((result) >= 0)
using VD3DHWND = int;

struct Device {
    bool owner = true, main = true, deactivated = false;
    int hr = 0, purge = 0, resets = 0, callbacks = 0, defaultState = 0, restored = 0, targets = 0;
    int m_hWnd = 0, m_DisplayAdapter = 0;
    Device *g_pShaderDeviceMgr = this, *g_pShaderUtil = this, *g_pShaderAPI = this;
    D3DPRESENT_PARAMETERS m_PresentParameters = {1280,720,1,1,0,0,1,7,1,1,1,0,0,0};
    D3DPRESENT_PARAMETERS wanted = {1920,1080,1,1,0,0,1,7,1,1,1,0,0,0};

    bool ThreadOwnsDevice() const { return owner; }
    bool ThreadInMainThread() const { return main; }
    bool IsDeactivated() const { return deactivated; }
    void SetPresentParameters(int, int, const Info &) { m_PresentParameters = wanted; }
    void UncacheUnusedMaterials(bool yes) { assert(yes); ++purge; }
    void InvokeModeChangeCallbacks() { assert(m_PresentParameters.BackBufferWidth == 1280); ++callbacks; }
    int Reset(D3DPRESENT_PARAMETERS *requested) { assert(requested == &m_PresentParameters); ++resets; return hr; }
    void ResetRenderState() { ++defaultState; }
    void RestoreShaderObjects() { ++restored; }
    void RestoreShaderObjects(void *factory, int flags) {
        assert(!factory && flags == SOURCE_WASM_RESTORE_VIDEO_SIZE);
        ++targets;
    }
    Device *Dx9Device() { return this; }
    Device *ShaderUtil() { return this; }
    bool resize(const Info &info) {
        (void)info;
        // INSERT_WEB_RESIZE
        return false;
    }
};

int main() {
    int D3DPRESENT_PARAMETERS::*fields[] = {
        &D3DPRESENT_PARAMETERS::BackBufferFormat, &D3DPRESENT_PARAMETERS::BackBufferCount,
        &D3DPRESENT_PARAMETERS::MultiSampleType, &D3DPRESENT_PARAMETERS::MultiSampleQuality,
        &D3DPRESENT_PARAMETERS::SwapEffect, &D3DPRESENT_PARAMETERS::hDeviceWindow,
        &D3DPRESENT_PARAMETERS::EnableAutoDepthStencil, &D3DPRESENT_PARAMETERS::AutoDepthStencilFormat,
        &D3DPRESENT_PARAMETERS::Flags, &D3DPRESENT_PARAMETERS::FullScreen_RefreshRateInHz,
        &D3DPRESENT_PARAMETERS::PresentationInterval
    };
    Device base;
    for (auto field : fields) {
        D3DPRESENT_PARAMETERS modified = base.wanted;
        ++(modified.*field);
        assert(!SourceWasmSizeOnly(base.m_PresentParameters, modified));
    }
    assert(!SourceWasmSizeOnly(base.wanted, base.wanted));
    assert(SourceWasmSizeOnly(base.m_PresentParameters, base.wanted));
    for (int test = 0; test < 13; ++test) {
        Info info;
        Device d;
        releases = 0;
        switch (test) {
            case 1: d.main = false; break;
            case 2: d.owner = false; break;
            case 3: d.deactivated = true; break;
            case 4: info.m_bWindowed = false; break;
            case 5: info.m_bUsingMultipleWindows = true; break;
            case 6: d.m_PresentParameters.Windowed = 0; break;
            case 7: d.wanted.BackBufferWidth = 4096; break;
            case 8: d.wanted.BackBufferHeight = 0; break;
            case 9: d.wanted.Windowed = 0; break;
            case 10: d.hr = -1; break;
            case 11: d.wanted.MultiSampleType = 2; break;
            case 12: d.wanted = d.m_PresentParameters; break;
        }
        const bool applied = d.resize(info);
        assert(d.callbacks == 1);
#if defined(__EMSCRIPTEN__) && defined(DX_TO_GL_ABSTRACTION)
        assert(applied == (test == 0));
        assert(d.purge == int(!applied));
        assert(releases == int(applied || test == 10));
        assert(d.resets == releases);
#else
        assert(!applied && !releases && !d.resets && !d.purge);
#endif
        assert(d.m_PresentParameters.BackBufferWidth == (applied ? 1920 : 1280));
        assert(d.defaultState == int(applied) && d.restored == int(applied) && d.targets == int(applied));
    }
}
