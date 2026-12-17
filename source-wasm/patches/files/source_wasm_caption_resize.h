#pragma once

// Source resets the HUD from both the viewport's scheme reload and the
// client's video initialization. Only those synchronous calls should retain
// caption text. Save restores, level shutdown and server resets still clear it.
class SourceWasmCaptionResize {
public:
    SourceWasmCaptionResize() : previous(Flag()) { Flag() = true; }
    ~SourceWasmCaptionResize() { Flag() = previous; }
    SourceWasmCaptionResize(const SourceWasmCaptionResize&) = delete;
    SourceWasmCaptionResize& operator=(const SourceWasmCaptionResize&) = delete;

    static bool Active() { return Flag(); }

private:
    static bool& Flag() {
        static bool resizing = false;
        return resizing;
    }
    const bool previous;
};
