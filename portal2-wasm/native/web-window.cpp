// POSIX ShaderAPI uses the D3D window helpers even when drawing through
// OpenGL. The browser sees a canvas and a bounded WASM address space.
#include "winutils.h"
#include "tier0/threadtools.h"
#include <emscripten/heap.h>
#include <SDL.h>

void GlobalMemoryStatus(MEMORYSTATUS *out) {
    *out = {};
    out->dwTotalPhys = emscripten_get_heap_max();
}

void Sleep(unsigned int milliseconds) {
    ThreadSleep(milliseconds);
}

bool IsIconic(VD3DHWND handle) {
    auto *window = static_cast<SDL_Window *>(handle);
    return window && (SDL_GetWindowFlags(window) & (SDL_WINDOW_MINIMIZED | SDL_WINDOW_HIDDEN));
}
