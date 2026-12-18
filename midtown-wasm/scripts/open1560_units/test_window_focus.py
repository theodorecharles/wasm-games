"""Isolated SDL3 call, key-queue and menu handoff tests. No device or game."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


if __package__:
    from . import launcher, window_focus
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import launcher
    import window_focus
    from test_paths import ENGINE_ROOT, TEST_ROOT


SOURCE = ENGINE_ROOT / "code/midtown"
SDL = ENGINE_ROOT / "vendor/SDL3/include"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")


class RevisionTests(unittest.TestCase):
    def test_unknown_assembly(self):
        with self.assertRaises(ValueError):
            window_focus.generate('call dword ptr [__imp__SetFocus@4]')


@unittest.skipUnless((SOURCE / "game.asm").is_file(), "requires the supplied Open1560 sources")
class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asm = (SOURCE / "game.asm").read_text()
        cls.cpp = window_focus.generate(cls.asm)

    def test_owner_calls(self):
        signature = "?BeDone@mmInterface@@QAEXXZ"
        source = self.asm.split(signature + " PROC PUBLIC")[1].split(signature + " ENDP")[0]
        owner = re.findall(r"call \?(\w+)@", source)
        done = self.cpp.split("void mmInterface::BeDone()")[1]
        self.assertEqual(owner, ["SetNetName", "GetFileName", "Save", "GetGraphics", "GetAudio", "GetControls",
                                 "GetFileName", "Save", "Save", "Save"])
        self.assertEqual(done.count(".Save("), 4)
        self.assertIn("push 11h\n    call dword ptr [__imp__GetAsyncKeyState@4]", self.asm)
        self.assertIn("GetAsyncKeyState(EQ_VK_CONTROL)", launcher.HOST_UI)
        header = (SOURCE / "mmui/netselect.h").read_text()
        digest, patch = launcher.PORTS["mmui/netselect.h"]
        self.assertEqual(hashlib.sha256(header.encode()).hexdigest(), digest)
        self.assertIn("char net_name_[40]", patch(header))
        for name in ("Sleep(", "HelpWatcher", "CreateThread", "TerminateProcess", "ZoneWatcher", "IsModemDialin"):
            self.assertNotIn(name, self.cpp)

    def test_owner_window_commands(self):
        minimize = self.asm.split("?Minimize@uiNavBar@@QAEXXZ PROC PUBLIC")[1].split(" ENDP")[0]
        restore = self.asm.split("?MessageCallback@mmInterface@@QAEXPAX0@Z PROC PUBLIC")[1].split(" ENDP")[0]
        self.assertIn("push 6\n    push eax\n    call dword ptr [__imp__ShowWindow@8]", minimize)
        self.assertIn("push 9\n    push edx\n    call dword ptr [__imp__ShowWindow@8]", restore)
        self.assertIn("call dword ptr [__imp__SetForegroundWindow@4]", restore)
        self.assertEqual(self.asm.count("call dword ptr [__imp__MessageBoxA@16]"), 2)
        self.assertIn("MessageBoxA(nullptr, AngelReadString(message)->Text, APPTITLE, 0);", launcher.UPDATE)
        self.assertIn("ShowWindow(hwndMain, 6);", launcher.HOST_UI)
        self.assertNotIn("SDL_HideWindow", self.cpp)
        self.assertNotIn("SDL_SyncWindow", self.cpp)

    @unittest.skipUnless(shutil.which(CXX), "requires 32-bit host C++")
    def test_window_events_and_handoff(self):
        # Use the build's actual SDL translator and event hook. Stub the
        # SDL entry points with virtual windows and a synthetic key array.
        sys.path.insert(0, str(Path(launcher.__file__).resolve().parents[1]))
        try:
            from open1560_startup import sdl_input, split_input
            from open1560_video import window
        finally:
            sys.path.pop(0)
        event_source = (SOURCE / "eventq7/sdlevent.cpp").read_text()
        dispatcher, translator = split_input(sdl_input(event_source))
        self.assertIn("MM1ObserveWindowInput(event);", dispatcher)
        window_source = window((SOURCE / "pcwindis/dxinit.cpp").read_text())
        self.assertIn("hwndMain = reinterpret_cast<HWND__*>(static_cast<usize>(SDL_GetWindowID(g_MainWindow)))",
                      window_source)
        host = re.sub(r'^#include "(?!eventq7/).*$', '', self.cpp, flags=re.M)
        declarations = "\n".join(re.findall(
            r"^(?:HWND__\*|i16|i32) ARTS_STDCALL "
            r"(?:GetAsyncKeyState|SetActiveWindow|SetFocus|ShowWindow|MessageBoxA)\(.*?\);$",
            launcher.HOST_UI + launcher.UPDATE, re.M))
        self.assertEqual(len(declarations.splitlines()), 5)
        declarations += "\ni32 ARTS_STDCALL SetForegroundWindow(HWND__*);"
        code = STUB + '\nextern "C" {\n' + declarations + "\n}\n" + host + CASES
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="window-focus-") as tmp:
            path = Path(tmp)
            (path / "types.h").write_text(TYPES)
            (path / "eventq7").mkdir()
            (path / "eventq7/sdl_translate.inl").write_text(translator)
            subprocess.run(["nice", "-n", "15", CXX, "-m32", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I", str(path), "-I", str(SOURCE), "-I", str(SDL),
                            "-x", "c++", "-", str(SOURCE / "eventq7/keys.cpp"), "-include", str(path / "types.h"),
                            "-o", "fixture"], cwd=path, input=code, text=True, timeout=25, check=True,
                           env={**os.environ, "TMPDIR": tmp})
            subprocess.run([str(path / "fixture")], cwd=path, timeout=10, check=True)


TYPES = r"""
#include <cstdint>
using i16 = std::int16_t;
using i32 = std::int32_t;
using u32 = std::uint32_t;
using u8 = std::uint8_t;
using usize = std::uintptr_t;
#define ARTS_STDCALL __attribute__((stdcall))
static_assert(sizeof(void*) == 4);
"""

STUB = r"""
#include <cassert>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <string>
#include <SDL3/SDL_error.h>
#include <SDL3/SDL_events.h>
#include <SDL3/SDL_log.h>
#include <SDL3/SDL_messagebox.h>
#include <SDL3/SDL_keyboard.h>
#include <SDL3/SDL_mouse.h>
#include <SDL3/SDL_video.h>
struct SDL_Window { SDL_WindowID id; };
struct HWND__;
HWND__* hwndMain;
SDL_Window* g_MainWindow;
SDL_Window* focused;
SDL_Window* mouse_focus;
bool allow_raise, deliver_focus, missing_keyboard;
int raises;
SDL_WindowFlags window_flags;
bool allow_change, allow_show, allow_dialog;
std::string actions, diagnostic, dialog_title, dialog_text;
bool keys[SDL_SCANCODE_COUNT];
int key_count = SDL_SCANCODE_COUNT;
SDL_MouseButtonFlags buttons;
extern "C" {
const char* SDLCALL SDL_GetError() { return "fixture denial"; }
void SDLCALL SDL_LogWarn(int category, const char *format, ...) {
    assert(category == SDL_LOG_CATEGORY_APPLICATION);
    char buffer[200];
    std::va_list args;
    va_start(args, format);
    std::vsnprintf(buffer, sizeof buffer, format, args);
    va_end(args);
    diagnostic = buffer;
}
SDL_WindowFlags SDLCALL SDL_GetWindowFlags(SDL_Window* w) { assert(w == g_MainWindow); return window_flags; }
bool SDLCALL SDL_MinimizeWindow(SDL_Window* w) {
    assert(w == g_MainWindow);
    actions += "minimize ";
    return allow_change;
}
bool SDLCALL SDL_RestoreWindow(SDL_Window* w) {
    assert(w == g_MainWindow);
    actions += "restore ";
    return allow_change;
}
bool SDLCALL SDL_ShowWindow(SDL_Window* w) {
    assert(w == g_MainWindow);
    actions += "show ";
    return allow_show;
}
bool SDLCALL SDL_ShowSimpleMessageBox(SDL_MessageBoxFlags flags, const char* title,
                                      const char* message, SDL_Window* parent) {
    assert(flags == SDL_MESSAGEBOX_INFORMATION && !parent);
    actions += "dialog ";
    dialog_title = title;
    dialog_text = message;
    return allow_dialog;
}
SDL_WindowID SDLCALL SDL_GetWindowID(SDL_Window* w) { assert(w); return w->id; }
SDL_Window* SDLCALL SDL_GetKeyboardFocus() { return focused; }
SDL_Window* SDLCALL SDL_GetMouseFocus() { return mouse_focus; }
bool SDLCALL SDL_RaiseWindow(SDL_Window* w) {
    assert(w == g_MainWindow);
    ++raises;
    if (allow_raise && deliver_focus) focused = w;
    return allow_raise;
}
const bool* SDLCALL SDL_GetKeyboardState(int* n) { *n = key_count; return missing_keyboard ? nullptr : keys; }
SDL_MouseButtonFlags SDLCALL SDL_GetMouseState(float*, float*) { return buttons; }
}

std::string logbook;
enum class mmGameState : i32 { Menus = 0, Drive = 1 };
enum class mmGameMode : i32 { Fixture = 4 };
struct State {
    char CarName[80];
    int CurrentColor;
    mmGameMode GameMode;
    int EventId;
    mmGameState GameState;
} MMSTATE;
struct Player {
    bool Loaded;
    char LastCarPicked[80], profile_name[40], local_name[40];
    i32 LastCarColor, LastGamePicked, LastRacePicked;
    char* GetFileName() { logbook += "file "; return profile_name; }
    void SetNetName(char* name) { logbook += "name "; std::strcpy(local_name, name); }
    int Save(char* file, i32 binary) {
        assert(file == profile_name && binary == 1);
        assert(LastCarColor == 7 && LastGamePicked == 4 && LastRacePicked == 9);
        logbook += "player ";
        return 0;
    }
} MMCURRPLAYER;
struct Config {
    void GetGraphics() { logbook += "graphics "; }
    void GetAudio() { logbook += "audio "; }
    void GetControls() { logbook += "controls "; }
    int Save(char* file, i32 binary) {
        assert(file == MMCURRPLAYER.profile_name && binary == 1);
        logbook += "config ";
        return 0;
    }
};
struct Scores {
    const char* expected;
    int Save(char* name, i32 binary) {
        assert(std::strcmp(name, expected)==0 && binary == 1);
        assert(MMSTATE.GameState == mmGameState::Menus);
        logbook += name;
        logbook += " ";
        return 0;
    }
};
struct NetSelectMenu { char net_name_[40] {}; };
struct mmInterface {
    Config PlayerCfg;
    Scores AmateurData {"amateur"}, ProData {"pro"};
    NetSelectMenu* MenuNetSelect {};
    int field_3578C {};
    void BeDone();
};
"""

CASES = r"""
static HWND__* handle(unsigned id) { return reinterpret_cast<HWND__*>(static_cast<usize>(id)); }
static void key(SDL_Scancode code, bool down = true, bool repeat = false, unsigned id = 41)
{
    SDL_Event event {};
    event.key.type = down ? SDL_EVENT_KEY_DOWN : SDL_EVENT_KEY_UP;
    event.key.down = down;
    event.key.scancode = code;
    event.key.windowID = id;
    event.key.repeat = repeat;
    MM1ObserveWindowInput(event);
}

static void windowEvent(SDL_EventType type, unsigned id)
{
    SDL_Event event {};
    event.window.type = type;
    event.window.windowID = id;
    MM1ObserveWindowInput(event);
}

int main()
{
    SDL_Window main_window {41}, other {52};
    assert(!SetFocus(nullptr) && GetAsyncKeyState(EQ_VK_CONTROL) == 0);
    g_MainWindow = &main_window;
    hwndMain = handle(99);
    assert(!SetActiveWindow(hwndMain) && !raises);
    hwndMain = handle(41);
    assert(!SetFocus(nullptr) && !SetFocus(handle(52)) && !raises);
    focused = &other;
    assert(!SetActiveWindow(hwndMain) && raises == 1 && focused == &other);
    allow_raise = true;
    assert(!SetFocus(hwndMain) && raises == 2 && focused == &other);
    deliver_focus = true;
    assert(SetActiveWindow(hwndMain) == handle(52) && raises == 3 && focused == g_MainWindow);
    assert(SetFocus(hwndMain) == hwndMain && raises == 3);
    focused = nullptr;
    assert(!SetFocus(hwndMain) && focused == &main_window && raises == 4);

    // The Emscripten backend can accept a raise but leave focus elsewhere.
    focused = &other;
    deliver_focus = false;
    assert(!SetForegroundWindow(handle(52)) && raises == 4);
    assert(!SetForegroundWindow(hwndMain) && raises == 5 && focused == &other);
    assert(diagnostic.find("keyboard focus") != std::string::npos);
    allow_raise = false;
    assert(!SetForegroundWindow(hwndMain) && raises == 6);
    assert(diagnostic.find("fixture denial") != std::string::npos);
    allow_raise = deliver_focus = true;
    focused = nullptr;
    assert(SetForegroundWindow(hwndMain) && raises == 7 && focused == g_MainWindow);
    assert(SetForegroundWindow(hwndMain) && raises == 7);

    // Minimize and restore are optional backend requests. No fabricated
    // success, forced synchronization or fallback that hides the canvas.
    assert(!ShowWindow(nullptr,6) && !ShowWindow(handle(52),9));
    assert(!ShowWindow(hwndMain,5) && actions.empty());
    assert(!ShowWindow(hwndMain,6) && actions == "minimize ");
    assert(diagnostic.find("minimize game window: fixture denial") != std::string::npos);
    assert(!ShowWindow(hwndMain,9) && actions == "minimize restore ");
    assert(diagnostic.find("restore game window: fixture denial") != std::string::npos);
    actions.clear();
    allow_change = true;
    assert(ShowWindow(hwndMain,6) == 1 && actions == "minimize ");
    window_flags = SDL_WINDOW_MINIMIZED;
    focused = &other;
    assert(ShowWindow(hwndMain,9) == 1 && actions == "minimize restore ");
    assert(focused == g_MainWindow && raises == 8);
    actions.clear();
    window_flags = SDL_WINDOW_HIDDEN;
    assert(!ShowWindow(hwndMain,9) && actions == "restore show ");
    assert(diagnostic.find("show game window: fixture denial") != std::string::npos);
    allow_show = true;
    diagnostic.clear();
    assert(!ShowWindow(hwndMain,6) && actions == "restore show minimize show ");
    assert(diagnostic.empty()); // A previously hidden window returns zero.

    actions.clear();
    assert(!MessageBoxA(hwndMain, "x", "y", 0) && !MessageBoxA(nullptr, "x", "y", 1));
    assert(actions.empty() && diagnostic.find("Unsupported") != std::string::npos);
    assert(!MessageBoxA(nullptr, "x", "y", 0) && actions == "dialog ");
    assert(diagnostic.find("fixture denial") != std::string::npos);
    allow_dialog = true;
    assert(MessageBoxA(nullptr, u8"Véhicule 100% %s", "Title", 0) == 1);
    assert(dialog_title == "Title" && dialog_text == u8"Véhicule 100% %s");
    assert(MessageBoxA(nullptr, nullptr, nullptr, 0) == 1);
    assert(dialog_title == "Error" && dialog_text.empty());

    keys[SDL_SCANCODE_RCTRL] = true;
    key(SDL_SCANCODE_RCTRL);
    assert(GetAsyncKeyState(EQ_VK_CONTROL) == -32767);
    assert(GetAsyncKeyState(EQ_VK_CONTROL) == -32768);
    assert(GetAsyncKeyState(EQ_VK_RCONTROL) == -32767);
    assert(GetAsyncKeyState(EQ_VK_LCONTROL) == 0);
    key(SDL_SCANCODE_RCTRL,true,true);
    assert(GetAsyncKeyState(EQ_VK_CONTROL) == -32768);
    keys[SDL_SCANCODE_RCTRL] = false;
    key(SDL_SCANCODE_RCTRL,false);
    assert(!GetAsyncKeyState(EQ_VK_RCONTROL));
    key(SDL_SCANCODE_LCTRL);
    key(SDL_SCANCODE_LCTRL,false);
    assert(GetAsyncKeyState(EQ_VK_LCONTROL) == 1);
    assert(GetAsyncKeyState(EQ_VK_CONTROL) == 1);
    assert(GetAsyncKeyState(EQ_VK_CONTROL) == 0);
    key(SDL_SCANCODE_A,true,false,52);
    assert(!GetAsyncKeyState(EQ_VK_A));
    key(SDL_SCANCODE_EQUALS);
    key(SDL_SCANCODE_LSHIFT);
    key(SDL_SCANCODE_RALT);
    assert(GetAsyncKeyState(EQ_VK_SHIFT) == 1 && GetAsyncKeyState(EQ_VK_MENU) == 1);
    assert(GetAsyncKeyState(EQ_VK_OEM_PLUS) == 1);
    keys[SDL_SCANCODE_A] = true;
    missing_keyboard = true;
    assert(GetAsyncKeyState(EQ_VK_A) == 0);
    missing_keyboard = false;
    key_count = SDL_SCANCODE_A;
    assert(GetAsyncKeyState(EQ_VK_A) == 0);
    key_count = SDL_SCANCODE_COUNT + 1;
    assert(GetAsyncKeyState(EQ_VK_A) == -32768);
    assert(GetAsyncKeyState(0) == 0 && GetAsyncKeyState(-1) == 0 && GetAsyncKeyState(256) == 0);
    keys[SDL_SCANCODE_A] = false;

    SDL_Event click {};
    click.button.type = SDL_EVENT_MOUSE_BUTTON_DOWN;
    click.button.down = true;
    click.button.button = SDL_BUTTON_RIGHT;
    click.button.windowID = 41;
    buttons = SDL_BUTTON_RMASK;
    mouse_focus = &main_window;
    MM1ObserveWindowInput(click);
    assert(GetAsyncKeyState(EQ_VK_RBUTTON) == -32767);
    assert(!GetAsyncKeyState(EQ_VK_MBUTTON));
    mouse_focus = &other;
    assert(!GetAsyncKeyState(EQ_VK_RBUTTON));

    key(SDL_SCANCODE_A);
    windowEvent(SDL_EVENT_WINDOW_FOCUS_LOST,52);
    assert(GetAsyncKeyState(EQ_VK_A) == 1);
    key(SDL_SCANCODE_A);
    windowEvent(SDL_EVENT_WINDOW_FOCUS_LOST,41);
    assert(!GetAsyncKeyState(EQ_VK_A));
    key(SDL_SCANCODE_A);
    windowEvent(SDL_EVENT_WINDOW_DESTROYED,41);
    assert(!GetAsyncKeyState(EQ_VK_A));
    key(SDL_SCANCODE_A);
    keys[SDL_SCANCODE_A] = true;
    focused = &other;
    assert(!GetAsyncKeyState(EQ_VK_A));
    focused = &main_window;
    keys[SDL_SCANCODE_A] = false;
    assert(!GetAsyncKeyState(EQ_VK_A));
    key(SDL_SCANCODE_A);
    main_window.id = 53;
    hwndMain = handle(53);
    assert(!GetAsyncKeyState(EQ_VK_A));
    g_MainWindow = nullptr;
    assert(!SetActiveWindow(hwndMain) && !GetAsyncKeyState(EQ_VK_A));

    mmInterface menus {};
    menus.BeDone();
    assert(logbook == "amateur pro ");
    assert(menus.field_3578C == 1 && MMSTATE.GameState == mmGameState::Drive);

    MMCURRPLAYER.Loaded = true;
    NetSelectMenu net {};
    menus.MenuNetSelect = &net;
    std::strcpy(net.net_name_, "Local name");
    std::strcpy(MMSTATE.CarName,"fixture");
    std::memset(MMCURRPLAYER.LastCarPicked,'x',80);
    MMSTATE.CurrentColor = 7;
    MMSTATE.EventId = 9;
    MMSTATE.GameMode = mmGameMode::Fixture;
    for (int full : {0,1})
    {
        if (full) std::memset(MMSTATE.CarName,'z',80);
        MMSTATE.GameState = mmGameState::Menus;
        menus.field_3578C = 0;
        logbook.clear();
        menus.BeDone();
        assert(logbook == "name file player graphics audio controls file config amateur pro ");
        assert(std::memcmp(MMCURRPLAYER.LastCarPicked,MMSTATE.CarName,80)==0);
        assert(std::strcmp(MMCURRPLAYER.local_name,"Local name")==0);
        assert(menus.field_3578C == 1 && MMSTATE.GameState == mmGameState::Drive);
    }
}
"""

if __name__ == "__main__":
    unittest.main()
