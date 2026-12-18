#include "browser_host.h"
#include "data7/timer.h"
#include "data7/utimer.h"

#include <emscripten/emscripten.h>
#include <cstdio>
#include <cstdlib>

#ifdef MM1_VERIFY_SDL
#include <SDL3/SDL_version.h>
#include <SDL3/SDL_timer.h>
#endif

EM_JS(void, install_frame_counter, (), {
    globalThis.mm1FrameCount = 0;
    globalThis.requestAnimationFrame = function(callback) {
        setTimeout(function() { ++globalThis.mm1FrameCount; callback(performance.now()); }, 1);
    };
});

EM_JS(int, frame_count, (), { return globalThis.mm1FrameCount; });

EM_JS(void, remove_frame_counter, (), {
    delete globalThis.requestAnimationFrame;
    delete globalThis.mm1FrameCount;
});

// Deliver deterministic display ticks without touching scheduling APIs
// outside this Node fixture. The module setting is independent of physics.
EM_JS(void, virtual_display, (int hz, int target), {
    Module["mm1TargetFps"] = target;
    Module["displayTicks"] = 0;
    globalThis.requestAnimationFrame = callback => {
        queueMicrotask(() => callback(++Module["displayTicks"] * 1000 / hz));
    };
});

EM_JS(int, ticks, (), { return Module["displayTicks"]; });
EM_JS(void, change_target, (int target), { Module["mm1TargetFps"] = target; });
EM_JS(void, clear_target, (), { delete Module["mm1TargetFps"]; });

static void check_ticks(int expected)
{
    if (ticks() != expected)
    {
        std::fprintf(stderr, "Expected %d display ticks, got %d.\n", expected, ticks());
        std::abort();
    }
}

int main()
{
#ifdef MM1_VERIFY_SDL
    if (SDL_GetVersion() != SDL_VERSION || SDL_GetPerformanceFrequency() == 0) return 1;
    std::printf("SDL version %d\n", SDL_GetVersion());
#endif
    Timer clock;
    if (!mm1::containsRange(&clock, sizeof(clock)) ||
        mm1::containsRange(nullptr, 1) || mm1::containsRange(&clock, emscripten_get_heap_size())) return 2;
    const auto start = utimer();
    // Simulate browser scheduling only. The game startup is never linked
    // into this test. The callback must return control before resuming.
    install_frame_counter();
    for (int i = 1; i <= 3; ++i) {
        mm1::nextFrame();
        if (frame_count() != i) return 3;
    }
    if (clock.Time() <= 0 || utimer() <= start) return 4;
    clock.Reset();
    if (clock.WaitUntil(0.002f) < 0.002f) return 5;
    const auto now = adjust_utimer(clock.Time(), start);
    if (!std::isfinite(ut2float) || now <= start) return 6;
    virtual_display(120, 30);
    for (int i=0; i<31; ++i) mm1::nextFrame();
    check_ticks(121);
    change_target(60);
    for (int i=0; i<61; ++i) mm1::nextFrame();
    check_ticks(242);
    change_target(120);
    for (int i=0; i<121; ++i) mm1::nextFrame();
    check_ticks(363);
    virtual_display(75, 30);
    for (int i=0; i<61; ++i) mm1::nextFrame();
    check_ticks(151);
    virtual_display(60, 120);
    for (int i=0; i<61; ++i) mm1::nextFrame();
    check_ticks(61);
    virtual_display(120, -2);
    for (int i=0; i<61; ++i) mm1::nextFrame();
    check_ticks(121);
    clear_target();
    mm1::nextFrame();
    check_ticks(122);
    remove_frame_counter();
    clock.Reset();
    mm1::nextFrame();
    if (clock.TimeMS() < 1.0f) return 7;
    clock.Reset();
    Timer::Sleep(12);
    if (clock.TimeMS() < 5.0f) return 8;
    std::puts("Frame clock passed");
    return 0;
}
