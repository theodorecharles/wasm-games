"""SDL window actions, local key state and the Open1560 menu-to-drive handoff."""
import hashlib
import re


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 window input assembly")
    names = dict(re.findall(r"^(asc_6355AC|asc_6355B4) db '([a-z]+)',0$", assembly, re.M))
    return WINDOW + re.sub(r"\$(asc_[A-F0-9]+)", lambda match: names[match[1]], DONE)


WINDOW = r"""
#include "pcwindis/dxinit.h"
#include "eventq7/keys.h"
#include <SDL3/SDL_error.h>
#include <SDL3/SDL_events.h>
#include <SDL3/SDL_log.h>
#include <SDL3/SDL_messagebox.h>
#include <SDL3/SDL_keyboard.h>
#include <SDL3/SDL_mouse.h>
#include <SDL3/SDL_video.h>
#include "eventq7/sdl_translate.inl"

namespace {
// The SDL event queue and dxiWindowCreate use window IDs as opaque handles.
// Only the game's own live window can receive a focus request.
HWND__* WindowHandle(SDL_WindowID id)
{
    return reinterpret_cast<HWND__*>(static_cast<usize>(id));
}

SDL_WindowID MainWindowID()
{
    if (!g_MainWindow || !hwndMain)
        return 0;
    const SDL_WindowID id = SDL_GetWindowID(g_MainWindow);
    return WindowHandle(id) == hwndMain ? id : 0;
}

struct FocusResult
{
    HWND__* previous;
    bool active;
};

FocusResult RequestWindowFocus(HWND__* target)
{
    if (target != hwndMain || !MainWindowID())
        return {};
    SDL_Window* const previous = SDL_GetKeyboardFocus();
    if (previous == g_MainWindow)
        return {target, true};
    const auto previous_id = previous ? SDL_GetWindowID(previous) : 0;
    if (!SDL_RaiseWindow(g_MainWindow))
    {
        SDL_LogWarn(SDL_LOG_CATEGORY_APPLICATION, "Could not raise the game window: %s", SDL_GetError());
        return {};
    }
    // The Emscripten driver may accept a request without transferring
    // focus. Only actual focus events should update the engine's ActiveFlag.
    if (SDL_GetKeyboardFocus() != g_MainWindow)
    {
        SDL_LogWarn(SDL_LOG_CATEGORY_APPLICATION, "Game window has not received keyboard focus");
        return {};
    }
    return {WindowHandle(previous_id), true};
}

i32 GenericModifier(i32 key)
{
    switch (key)
    {
        case EQ_VK_LCONTROL: case EQ_VK_RCONTROL: return EQ_VK_CONTROL;
        case EQ_VK_LSHIFT: case EQ_VK_RSHIFT: return EQ_VK_SHIFT;
        case EQ_VK_LMENU: case EQ_VK_RMENU: return EQ_VK_MENU;
        default: return 0;
    }
}

i32 WindowVirtualKey(SDL_Scancode scan)
{
    i32 key = 0;
    u8 code = 0;
    TranslateScancode(scan, key, code);
    return key;
}

struct MouseKey
{
    i32 key;
    u8 button;
};

constexpr MouseKey mouse_keys[] {
    {EQ_VK_LBUTTON, SDL_BUTTON_LEFT}, {EQ_VK_MBUTTON, SDL_BUTTON_MIDDLE},
    {EQ_VK_RBUTTON, SDL_BUTTON_RIGHT}, {EQ_VK_XBUTTON1, SDL_BUTTON_X1},
    {EQ_VK_XBUTTON2, SDL_BUTTON_X2},
};

bool WindowKeyHeld(i32 key)
{
    for (const auto& mouse : mouse_keys)
        if (mouse.key == key)
            return SDL_GetMouseFocus() == g_MainWindow &&
                (SDL_GetMouseState(nullptr, nullptr) & SDL_BUTTON_MASK(mouse.button)) != 0;

    int count = 0;
    const bool* keys = SDL_GetKeyboardState(&count);
    if (keys)
    {
        for (int i = 1; i < count && i < SDL_SCANCODE_COUNT; ++i)
        {
            if (!keys[i])
                continue;
            const i32 mapped = WindowVirtualKey(static_cast<SDL_Scancode>(i));
            if (key == mapped || key == GenericModifier(mapped))
                return true;
        }
    }
    return false;
}

// Track edges in the existing main-thread dispatcher. Reading one virtual
// key must not consume a different key or the side-specific modifier bits.
struct WindowPresses
{
    SDL_WindowID window {};
    bool pressed[256] {};

    void record(i32 key)
    {
        if (key > 0 && key < 256)
        {
            pressed[key] = true;
            if (const auto generic = GenericModifier(key))
                pressed[generic] = true;
        }
    }
};

WindowPresses presses;
} // namespace

void MM1ObserveWindowInput(const SDL_Event& event)
{
    if (event.type != SDL_EVENT_KEY_DOWN && event.type != SDL_EVENT_MOUSE_BUTTON_DOWN &&
        event.type != SDL_EVENT_WINDOW_FOCUS_LOST && event.type != SDL_EVENT_WINDOW_DESTROYED)
        return;
    const auto id = MainWindowID();
    if (id != presses.window)
        presses = WindowPresses {id};
    if (!id)
        return;
    if (event.type == SDL_EVENT_KEY_DOWN)
    {
        if (event.key.windowID == id && event.key.down && !event.key.repeat)
            presses.record(WindowVirtualKey(event.key.scancode));
    }
    else if (event.type == SDL_EVENT_MOUSE_BUTTON_DOWN)
    {
        if (event.button.windowID == id && event.button.down)
            for (const auto& mouse : mouse_keys)
                if (mouse.button == event.button.button)
                    presses.record(mouse.key);
    }
    else if (event.window.windowID == id)
        presses = {};
}

extern "C" HWND__* ARTS_STDCALL SetActiveWindow(HWND__* window)
{
    return RequestWindowFocus(window).previous;
}

extern "C" HWND__* ARTS_STDCALL SetFocus(HWND__* window)
{
    return RequestWindowFocus(window).previous;
}

extern "C" i32 ARTS_STDCALL SetForegroundWindow(HWND__* window)
{
    return RequestWindowFocus(window).active;
}

// The owner uses only SW_MINIMIZE (uiNavBar::Minimize) and SW_RESTORE
// (mmInterface::MessageCallback). SDL requests may complete asynchronously.
// Report failures explicitly because these menu handlers ignore return values.
extern "C" i32 ARTS_STDCALL ShowWindow(HWND__* window, i32 command)
{
    if (window != hwndMain || !MainWindowID())
        return 0;
    if (command != 6 && command != 9)
    {
        SDL_LogWarn(SDL_LOG_CATEGORY_APPLICATION, "Unsupported game window command %d", command);
        return 0;
    }
    const bool visible = !(SDL_GetWindowFlags(g_MainWindow) & SDL_WINDOW_HIDDEN);
    const bool minimize = command == 6;
    // A browser may deny both operations. Hiding the canvas in response
    // would leave no taskbar icon from which the player could restore it.
    if (!(minimize ? SDL_MinimizeWindow(g_MainWindow) : SDL_RestoreWindow(g_MainWindow)))
    {
        SDL_LogWarn(SDL_LOG_CATEGORY_APPLICATION, "Could not %s game window: %s",
            minimize ? "minimize" : "restore", SDL_GetError());
        return 0;
    }
    if (!visible && !SDL_ShowWindow(g_MainWindow))
    {
        SDL_LogWarn(SDL_LOG_CATEGORY_APPLICATION, "Could not show game window: %s", SDL_GetError());
        return 0;
    }
    if (!minimize)
        RequestWindowFocus(window);
    // A successful ShowWindow reports previous visibility.
    return visible;
}

// The two mmInterface::Update notices both pass a null owner and MB_OK.
// AngelReadString already supplies UTF-8. Never guess an answer to a
// different dialog type or present a notice on an unrelated window.
extern "C" i32 ARTS_STDCALL MessageBoxA(HWND__* owner, const char* message, const char* caption, u32 flags)
{
    if (owner || flags != 0)
    {
        SDL_LogWarn(SDL_LOG_CATEGORY_APPLICATION, "Unsupported game dialog");
        return 0;
    }
    if (!SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_INFORMATION, caption ? caption : "Error",
                                  message ? message : "", nullptr))
    {
        SDL_LogWarn(SDL_LOG_CATEGORY_APPLICATION, "Could not show game dialog: %s", SDL_GetError());
        return 0;
    }
    return 1; // IDOK
}

extern "C" i16 ARTS_STDCALL GetAsyncKeyState(i32 key)
{
    if (key <= 0 || key >= 256)
        return 0;
    const auto id = MainWindowID();
    if (!id || SDL_GetKeyboardFocus() != g_MainWindow)
    {
        presses = {};
        return 0;
    }
    if (id != presses.window)
        presses = WindowPresses {id};
    const bool pressed = presses.pressed[key];
    presses.pressed[key] = false;
    return static_cast<i16>((WindowKeyHeld(key) ? -32768 : 0) + pressed);
}
"""


DONE = r"""
#include "mmcityinfo/playerdata.h"
#include "mmcityinfo/state.h"
#include "mmgame/interface.h"
#include "mmui/netselect.h"
#include <cstring>

// game.asm 5707–5773. Loaded profiles save first. Both score tables and
// the drive transition are unconditional, even when a write reports failure.
void mmInterface::BeDone()
{
    if (MMCURRPLAYER.Loaded)
    {
        static_assert(sizeof(MMCURRPLAYER.LastCarPicked) == sizeof(MMSTATE.CarName));
        std::strncpy(MMCURRPLAYER.LastCarPicked, MMSTATE.CarName, sizeof(MMCURRPLAYER.LastCarPicked));
        MMCURRPLAYER.LastCarColor = MMSTATE.CurrentColor;
        MMCURRPLAYER.SetNetName(MenuNetSelect->net_name_);
        MMCURRPLAYER.LastGamePicked = static_cast<i32>(MMSTATE.GameMode);
        MMCURRPLAYER.LastRacePicked = MMSTATE.EventId;
        MMCURRPLAYER.Save(MMCURRPLAYER.GetFileName(), 1);
        PlayerCfg.GetGraphics();
        PlayerCfg.GetAudio();
        PlayerCfg.GetControls();
        PlayerCfg.Save(MMCURRPLAYER.GetFileName(), 1);
    }

    char amateur[] = "$asc_6355AC";
    char pro[] = "$asc_6355B4";
    AmateurData.Save(amateur, 1);
    ProData.Save(pro, 1);
    field_3578C = 1;
    MMSTATE.GameState = mmGameState::Drive;
}
"""
