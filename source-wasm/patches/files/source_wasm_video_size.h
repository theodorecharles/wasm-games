#ifndef SOURCE_WASM_VIDEO_SIZE_H
#define SOURCE_WASM_VIDEO_SIZE_H

// Private to the paired WebGL shader device and material system modules.
// The public Source restore flag occupies bit zero.
enum { SOURCE_WASM_RESTORE_VIDEO_SIZE = 1 << 16 };

// Only the dimensions may change. Compare every other field in the pinned
// D3DPRESENT_PARAMETERS rather than relying on struct padding or memcmp.
template <class Params>
inline bool SourceWasmSizeOnly(const Params &before, const Params &after)
{
    return before.Windowed && after.Windowed &&
        after.BackBufferWidth >= 640 && after.BackBufferWidth <= 3840 &&
        after.BackBufferHeight >= 480 && after.BackBufferHeight <= 2160 &&
        (before.BackBufferWidth != after.BackBufferWidth ||
         before.BackBufferHeight != after.BackBufferHeight) &&
        before.BackBufferFormat == after.BackBufferFormat &&
        before.BackBufferCount == after.BackBufferCount &&
        before.MultiSampleType == after.MultiSampleType &&
        before.MultiSampleQuality == after.MultiSampleQuality &&
        before.SwapEffect == after.SwapEffect &&
        before.hDeviceWindow == after.hDeviceWindow &&
        before.EnableAutoDepthStencil == after.EnableAutoDepthStencil &&
        before.AutoDepthStencilFormat == after.AutoDepthStencilFormat &&
        before.Flags == after.Flags &&
        before.FullScreen_RefreshRateInHz == after.FullScreen_RefreshRateInHz &&
        before.PresentationInterval == after.PresentationInterval;
}
#endif
