"""In-game controls help and SDL stick calibration for the browser port."""

from hashlib import sha256


def generate(assembly):
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 controls assembly")
    return HELP


HELP = r"""
#if defined(__EMSCRIPTEN__)
#include "mminput/io.h"
#include "eventq7/dispatchable.h"
#include <cstdio>
#include <cstring>
#include <emscripten/emscripten.h>

extern "C" i32 ARTS_STDCALL MessageBoxA(HWND__*, const char*, const char*, u32);

// This is only an advisory. Availability and session access remain the
// provider's decision even when the browser reports an online connection.
EM_JS(int, mm1BrowserReportsOffline, (), {
    return typeof navigator !== "undefined" && navigator.onLine === false ? 1 : 0;
});

void mm1DrivingHelp()
{
    const auto* input = GameInput();
    const char* heading = "Driving controls";
    if (!input || !input->IO || !IODev || InputConfiguration < 0 || InputConfiguration >= IODEV_NUM_CONFIGS)
    {
        MessageBoxA(nullptr, "Choose a driver, then open Options and Controls to assign inputs.", heading, 0);
        return;
    }

    char message[4096] {};
    usize length = 0;
    // Keep the player's own bindings and the original localized labels.
    const i32 actions[] {IOID_STR, IOID_STRL, IOID_STRR, IOID_THROT, IOID_BRAKE, IOID_HAND,
        IOID_REV, IOID_TRANS, IOID_UPSH, IOID_DWNS, IOID_CAM, IOID_XVIEW, IOID_LOKB, IOID_HORN, IOID_MAP};
    for (const i32 index : actions)
    {
        if (index >= input->NumControls)
            continue;
        auto& binding = input->IO[index];
        const char* label = binding.Name.get();
        if (!binding.Enabled || !label || !*label)
            continue;
        char assignment[128] {};
        binding.GetDescription(assignment, sizeof(assignment));
        char line[320] {};
        const int n = std::snprintf(line, sizeof(line), "%s    %s\n", label, assignment[0] ? assignment : "Unassigned");
        if (n <= 0 || usize(n) >= sizeof(line) || length + usize(n) + 80 >= sizeof(message))
            continue;
        std::memcpy(message + length, line, n);
        length += n;
    }
    std::snprintf(message + length, sizeof(message) - length, "%sOpen Options and Controls to change a binding.",
                  length ? "\n" : "");
    MessageBoxA(nullptr, message, heading, 0);
}
#endif
"""


# Inserted after ioGamepad is complete. Use the same active SDL handle and
# raw X/Y mapping as the polling path, without reopening any physical device.
CALIBRATION = r"""
#if defined(__EMSCRIPTEN__)
#include "data7/timer.h"
#include <algorithm>
#include <cstdio>
extern "C" i32 ARTS_STDCALL MessageBoxA(HWND__*, const char*, const char*, u32);

namespace {
struct StickCenter
{
    SDL_JoystickID id {};
    i32 x {}, y {};

    static i32 correct(i32 sample, i32 center)
    {
        // Preserve both endpoints after moving neutral to zero.
        if (!center)
            return sample;
        const i32 width = sample < center ? 2000 + center : 2000 - center;
        return (sample - center) * 2000 / width;
    }

    void apply(SDL_JoystickID active, DIJOYSTATE& state) const
    {
        if (id && id == active)
        {
            state.lX = correct(state.lX, x);
            state.lY = correct(state.lY, y);
        }
    }
};

StickCenter calibrated;

SDL_Gamepad* activeController()
{
    auto* input = GameInput();
    auto* joy = input ? input->Joy : nullptr;
    if (!joy || joy->NumSticks < 1 || !joy->Sticks)
        return nullptr;
    auto* device = joy->Sticks[0].Device;
    if (!device || !device->Gamepad)
        return nullptr;
    SDL_Gamepad* pad = device->Gamepad->Active();
    return pad && SDL_GamepadConnected(pad) ? pad : nullptr;
}
}

void mm1CenterStick()
{
    const char* title = "Calibrate steering";
    SDL_Gamepad* start = activeController();
    const auto id = start ? SDL_GetGamepadID(start) : 0;
    if (!id)
    {
        MessageBoxA(nullptr, "Connect a controller and select it in Controls before calibrating.", title, 0);
        return;
    }
    if (!MessageBoxA(nullptr, "Release the left stick and keep it centered. Press OK to measure its resting position.", title, 0))
        return;

    // Take samples across browser frames. A changed controller, displaced
    // stick, or unstable center leaves the previous calibration intact.
    constexpr int samples = 12;
    i32 total[2] {}, low[2] {2000, 2000}, high[2] {-2000, -2000};
    for (int i = 0; i < samples; ++i)
    {
        Timer::Sleep(16);
        SDL_UpdateGamepads();
        SDL_Gamepad* pad = activeController();
        if (!pad || SDL_GetGamepadID(pad) != id)
        {
            MessageBoxA(nullptr, "The controller changed during calibration. Try again.", title, 0);
            return;
        }
        for (int j = 0; j < 2; ++j)
        {
            const auto axis = j ? SDL_GAMEPAD_AXIS_LEFTY : SDL_GAMEPAD_AXIS_LEFTX;
            const i32 value = (i32(SDL_GetGamepadAxis(pad, axis)) + 32768) * 4000 / 65535 - 2000;
            low[j] = std::min(low[j], value);
            high[j] = std::max(high[j], value);
            if (value < -500 || value > 500 || high[j] - low[j] > 64)
            {
                MessageBoxA(nullptr, "The stick moved or was too far from center. Release it and try again.", title, 0);
                return;
            }
            total[j] += value;
        }
    }
    calibrated = {id, total[0] / samples, total[1] / samples};
    char report[192] {};
    std::snprintf(report, sizeof(report),
        "Steering center updated for this controller.\n\nHorizontal offset    %.1f%%\nVertical offset    %.1f%%",
        calibrated.x / 20.0, calibrated.y / 20.0);
    MessageBoxA(nullptr, report, title, 0);
}
#endif
"""
