"""Offline generator checks and isolated arithmetic tests for mmInput."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import input as unit, setup_controls
else:
    import input as unit, setup_controls

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, section, stage_headers
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
AUDIT = TEST_ROOT / "input"


class GuardTests(unittest.TestCase):
    def test_reject_unexpected_sources(self):
        with self.assertRaises(ValueError):
            unit.generate("??0mmInput@@QAE@XZ PROC PUBLIC")
        with self.assertRaises(ValueError):
            unit.shutdown("")
        for name, (_, transform) in unit.PORTS.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                transform("")


@unittest.skipUnless((CODE / "game.asm").is_file(), "requires pinned local Open1560")
class InputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asm = (CODE / "game.asm").read_text()
        cls.cpp = unit.generate(cls.asm)

    @unittest.skipUnless(shutil.which("c++"), "requires a host C++ compiler")
    def test_extended_buttons(self):
        header = (CODE / "mminput/input.h").read_text()
        enums = header[header.index("namespace _io"):header.index("// ?InputConfiguration")]
        flags = "\n".join(re.findall(r"^#define IO_FLAG_(?:DISCRETE|CONTINUOUS|EVENT) .*", header, re.M))
        def method(code, name):
            return code[code.index(name):code.index("\n}", code.index(name)) + 2]
        methods = "\n".join((
            method((CODE / "mminput/iodev.cpp").read_text(), "i32 mmIODev::GetComponentType"),
            method((CODE / "mminput/joyman.cpp").read_text(), "i32 mmJoyMan::ButtonToBit"),
            method(self.cpp, "void mmIODev::Assign"),
            method(self.cpp, "void mmInput::ProcessJoyEvents"),
        ))
        program = "#include <cassert>\nusing i32=int;using f32=float;\n" + enums + flags + "\n" + BUTTONS + methods
        AUDIT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=AUDIT) as folder:
            exe = Path(folder) / "button_mapping"
            subprocess.run(["c++", "-x", "c++", "-std=c++17", "-m32", "-fsanitize=undefined",
                            "-fno-sanitize-recover=all", "-o", str(exe), "-"], cwd=folder,
                           input=program, text=True, check=True, timeout=20)
            subprocess.run([str(exe)], cwd=folder, check=True, timeout=5)

    def test_sources(self):
        for name, (expected, transform) in unit.PORTS.items():
            raw = (CODE / name).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), expected)
            cpp = transform(raw.decode())
            self.assertNotIn("#include <dinput.h>", cpp)
            self.assertNotIn('#include "core/minwin.h"', cpp)
            with self.subTest(name=name), self.assertRaises(ValueError):
                transform(cpp)
        for name in unit.SOURCES:
            self.assertTrue((CODE / name).is_file())
        self.assertNotRegex(self.cpp, r"@[A-Z]+@")
        self.assertNotIn("mmInput* GameInputPtr;", self.cpp)

    def test_control_ids_and_masks(self):
        calls = re.findall(r"IOInit\((\d+), AngelReadString\((\d+)\), (\d+)\);", self.cpp)
        self.assertEqual(sorted(int(i) for i, _, _ in calls), list(range(33)))
        self.assertEqual([int(label) for _, label, _ in calls], list(range(253, 286)))
        self.assertEqual(calls[0], ("10", "253", "1"))
        self.assertEqual(calls[-1], ("32", "285", "1"))
        self.assertIn(("7", "257", "6"), calls)
        self.assertIn(("30", "282", "4"), calls)
        missing = self.asm.replace("    call ?IOInit@mmInput@@QAEXHPAULocString@@J@Z", "", 1)
        with self.assertRaises(ValueError):
            unit._assignments(missing)

    @unittest.skipUnless(shutil.which("c++"), "requires a 32-bit host compiler")
    def test_sdl_disconnect_and_second_controller(self):
        name = "pcwindis/sdldinput.cpp"
        expected, stage = unit.PORTS[name]
        raw = (CODE / name).read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), expected)
        source = stage(raw.decode())
        def method(name):
            begin = source.index(name)
            return source[begin:source.index("\n}", begin)+2]
        sample = method("void IDirectInputDevice2A::Poll(")
        buttons = sorted(set(re.findall(r"SDL_GAMEPAD_BUTTON_[A-Z_]+", sample)))
        axes = sorted(set(re.findall(r"SDL_GAMEPAD_AXIS_[A-Z_]+", sample)))
        code = (PAD.replace("@BUTTONS@", ", ".join(buttons)).replace("@AXES@", ", ".join(axes)) +
                method("void ioGamepad::Update()") + method("bool IDirectInputDevice2A::Connected()") +
                sample + PAD_CASES)
        AUDIT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=AUDIT) as folder:
            subprocess.run(["c++", "-x", "c++", "-std=c++17", "-m32", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-o", "pads", "-"],
                           input=code, text=True, cwd=folder, check=True, timeout=20)
            subprocess.run(["./pads"], cwd=folder, check=True, timeout=5)

    def test_sdl_real_devices_and_release(self):
        name = "pcwindis/sdldinput.cpp"
        source = unit.PORTS[name][1]((CODE / name).read_text())
        for call in ("SDL_GetGamepads(", "SDL_OpenGamepad(", "SDL_CloseGamepad(", "SDL_HasGamepad()",
                     "SDL_GetGamepadAxis(", "SDL_GetGamepadButton(", "SDL_UpdateGamepads()"):
            self.assertIn(call, source)
        self.assertIn("if (!gpdi || !SDL_HasGamepad())", source)
        self.assertNotIn("LoadLibrary", source)
        self.assertEqual(source.count("state->rgbButtons["), 10)
        self.assertIn("return DIERR_UNSUPPORTED;", source)
        shutdown = unit.shutdown("void dxiShutdown()\n{\n    dxiWindowDestroy();\n}\n")
        self.assertLess(shutdown.index("    dxiDirectInputRelease();"), shutdown.index("    dxiWindowDestroy();"))
        with self.assertRaises(ValueError):
            unit.shutdown(shutdown)

    @unittest.skipUnless(shutil.which("c++"), "requires a host C++ compiler")
    def test_isolated_focus_queue_axis_and_steering(self):
        # No game runtime, SDL initialization, event reader or device access.
        def segment(start, end):
            pos = self.cpp.index(start)
            return self.cpp[pos:self.cpp.index(end, pos)]

        methods = segment("void DeactivateApplication()", "mmInput::mmInput()")
        methods += segment("void mmInput::PutEventInQueue", "b32 mmInput::DeviceConnected")
        methods += segment("mmJaxis::mmJaxis()", "f32 testValue;")
        methods += self.cpp[self.cpp.index("namespace {\n// FilterDiscreteSteering"):]
        labels = re.findall(r"^#define IOID_(?:STR[LR]|LOK[LRBF])\s+[0-9]+", (CODE / "mminput/input.h").read_text(), re.M)
        test = FIXTURE + "\n".join(labels) + "\n" + methods + CHECKS
        AUDIT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=AUDIT) as folder:
            exe = Path(folder) / "input_arithmetic"
            subprocess.run(["c++", "-x", "c++", "-std=c++17", "-m32", "-Wall", "-Wextra", "-Werror",
                            "-pedantic", "-fsanitize=undefined", "-fno-sanitize-recover=all",
                            "-o", str(exe), "-"], cwd=folder, text=True, input=test, check=True, timeout=20)
            subprocess.run([str(exe)], cwd=folder, check=True, timeout=5)

    @unittest.skipUnless(shutil.which("c++"), "requires a 32-bit host compiler")
    def test_driving_bindings_and_menu_release(self):
        # Use the original default table, IO ids, scancodes and axis directions.
        # Only the frame clock, input samples and event sinks are synthetic.
        AUDIT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=AUDIT) as folder:
            stage = Path(folder)
            stage_headers(stage)
            ports = {name: pair for name, pair in unit.PORTS.items()
                     if name.endswith(".h") or name == "mminput/joyman.cpp"}
            ports["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>",
                                    "struct EAX_REVERBPROPERTIES;").replace(
                                        "AudSound** Streams;", "AudStream** Streams;"))
            for name, (expected, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), expected)
                private = stage / (name + ".private")
                with private.open("x") as output:
                    output.write(transform(raw.decode()))
                private.replace(stage / name)
            flags = ["c++", "-std=c++17", "-m32", "-Wno-invalid-offsetof",
                     "-Wno-deprecated-declarations", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                     "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                     "-I" + folder, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                     "-I" + str(ENGINE_ROOT / "vendor/mem")]
            options = dict(cwd=folder, env=dict(os.environ, TMPDIR=folder), text=True, check=True, timeout=25)
            subprocess.run(flags + ["-fsyntax-only", "mminput/joyman.cpp", "-x", "c++", "-"],
                           input=self.cpp, **options)

            def owner(name):
                return (CODE / "mminput" / name).read_text()

            joy = (stage / "mminput/joyman.cpp").read_text()
            defaults = owner("input.cpp")
            calls = re.findall(r"IOInit\((\d+), AngelReadString\(\d+\), (\d+)\);", self.cpp)
            initialize = "\n".join(f"    input.IO[{i}].Init(nullptr, {i}, {flags});" for i, flags in calls)
            ui = setup_controls.generate(self.asm)
            event_source = (CODE / "eventq7/sdlevent.cpp").read_bytes()
            self.assertEqual(hashlib.sha256(event_source).hexdigest(),
                             "c3e7ec031aec242cc0e096d1ae1fb46fbe7f9bbedab38dfe286b135e3df585c3")
            probe = "\n".join((
                '#include "eventq7/keys.h"\n#include <cmath>\n#include <utility>\nclass mmIODev;',
                section(owner("input.h"), "#define IO_FLAG_EVENT", "// ?InputConfiguration"),
                section((CODE / "mmcityinfo/state.h").read_text(), "enum class mmInputType", "enum class mmCRGameClass"),
                CONTROLS.replace("@GET@", section((stage / "mminput/io.h").read_text(),
                                                  "    inline mmIODev& GetIODev()", "\n};")),
                method(owner("iodev.cpp"), "i32 mmIODev::GetComponentType"),
                method(owner("joystick.cpp"), "f32 mmJoystick::GetAxis"),
                method(joy, "i32 mmJoyMan::ButtonToBit"),
                method(joy, "void mmJoyMan::GenerateEvents"),
                section(owner("io.cpp"), "void mmIO::Init(", "void mmIO::InitDev("),
                method(owner("io.cpp"), "void mmIO::InitDev("),
                method(owner("io.cpp"), "void mmIO::Assign("),
                method(owner("io.cpp"), "b32 mmIO::CompareComponent("),
                method(self.cpp, "i32 mmIODev::SanityCheckioType("),
                method(self.cpp, "i32 mmJoyMan::PollJoyAxes("),
                ui[ui.index("namespace {\nbool variableControl("):],
                defaults[defaults.index("#define kEvent"):],
                section(defaults, "void mmInput::FlagIODevChanged(", "b32 mmInput::GamepadConnected("),
                section(defaults, "f32 mmInput::GetBrakes(", "b32 mmInput::JoystickConnected("),
                section(self.cpp, "void mmInput::Init(", "void mmInput::Reset("),
                method(self.cpp, "void mmInput::ReleaseHeldControls()"),
                section(self.cpp, "void mmInput::ClearEventHitFlags(", "b32 mmInput::DeviceConnected("),
                section(self.cpp, "b32 mmInput::DeviceConnected()", "b32 mmInput::JoystickHasCoolie()"),
                FOCUS,
                section(self.cpp, "void DeactivateApplication()", "mmInput::mmInput()"),
                "void focus(bool focused) { int window_id = 0; switch(0) {case 0: " +
                section(event_source.decode(), "            if (focused)", "            EQ_SEND(Refocus,") +
                "break; } }",
                section(self.cpp, "i64 mmInput::ProcessStates(", "i32 mmIODev::SanityCheckioType("),
                section(self.cpp, "f32 mmJoyMan::GetJoyAxis(", "mmJaxis::mmJaxis()"),
                self.cpp[self.cpp.index("void mmInput::ProcessJoyEvents()"):],
                DRIVING.replace("@INIT@", initialize),
            ))
            subprocess.run(flags + ["-x", "c++", "-", "-fsanitize=undefined", "-fno-sanitize-recover=all",
                                    "-o", "drive"], input=probe, **options)
            subprocess.run(["./drive"], **options)


CONTROLS = r"""
#include <cstdio>
struct Clock { f32 GetUpdateDelta() const { return .25f; } };
Clock* Sim() { static Clock clock; return &clock; }
struct { bool get_or(bool v) { return v; } } PARAM_joynav;
bool dxiIsFullScreen() { return false; }
i32 InputConfiguration;
f32 testValue;
struct eqEvent {};
struct eqEventHandler {
    int channels_ = 1, buttons_ {}, mouse_x_ {}, mouse_y_ {}, center_x_ {}, center_y_ {};
    int prev_buttons_ {}, pending {};
    f32 scale_x_ = 1, scale_y_ = 1;
    bool key_states_[256] {};
    int mouseDown = 0, mouseUp = 0, keyDown = 0, keyUp = 0;
    static eqEventHandler* SuperQ;
    bool Pop(eqEvent*) { return false; }
    void Clear() { pending = 0; }
    int GetMouseVirtualX() const { return mouse_x_; }
    int GetMouseVirtualY() const { return mouse_y_; }
    int GetMouseX() const { return mouse_x_; }
    int GetMouseY() const { return mouse_y_; }
    void WarpMouse(int x, int y, bool) { mouse_x_ = x; mouse_y_ = y; }
    void SendMousePress(void*, int button, bool down) {
        if (button == EQ_BUTTON_LEFT) down ? ++mouseDown : ++mouseUp;
    }
    void SendKeyPress(void*, int mods, int key, int) {
        if (key == EQ_VK_GAMEPAD_A) (mods & EQ_KMOD_DOWN) ? ++keyDown : ++keyUp;
    }
};
eqEventHandler queue;
eqEventHandler* eqEventHandler::SuperQ = &queue;
struct mmIODev {
    i32 IoType {}, Device {}, Component {};
    i64 IoidBits {};
    u64 State {};
    i32 GetComponentType(i32, i32);
    i32 SanityCheckioType(i32, i32, i32);
    void Init(i32, i64);
    void Assign(i32, i32, i32);
};
mmIODev devices[IODEV_NUM_CONFIGS * IOID_COUNT];
mmIODev* IODev = devices;
struct mmIO {
    char* Name {};
    u32 IoIndex {}, Flags {}, MultiAssign {};
    bool Enabled {}, Changed {}, Pressed {};
    void Init(char*, i32, ilong);
    void InitDev(i32, i64, i32, i32, i32 = 0);
    void Assign(i32, i32);
    b32 CompareComponent(i32);
@GET@
};
struct PadStatus { bool live = true; bool Connected() const { return live; } } pad;
struct mmJoystick {
    PadStatus* Device = &pad;
    struct Axis { f32 Value {}; } XAxis, YAxis, ZAxis, RAxis, UAxis, VAxis, PovAxis;
    i32 ButtonFlags {}, State {}, HasFF {};
    f32 GetAxis(i32);
    f32 GetButton(i32);
    void SetDeadZone(f32) {}
} stick;
struct mmJoyMan {
    i32 NumSticks = 1;
    mmJoystick* Sticks = &stick;
    i32 GetJoyButton(i32, i32);
    f32 GetJoyAxis(i32, i32);
    i32 ButtonToBit(i32);
    void GenerateEvents();
    i32 PollJoyAxes();
} joy;
struct mmInput {
    mmJoyMan* Joy = &joy;
    mmIO bindings[IOID_COUNT] {};
    mmIO* IO = bindings;
    i32 NumControls = IOID_COUNT;
    eqEventHandler* Events = &queue;
    bool UseForceFeedback {}, HasForceFeedback {}, SwapThrottle {};
    bool ResetMouse {};
    i32 SteeringType {}, MousePrevX {}, MousePrevY {}, QueuedEvents {};
    f32 MouseSensitivity = 1, ScreenCenterX {}, ScreenCenterY {}, InvScreenCenterX {}, InvScreenCenterY {};
    f32 SteeringVal {}, GamepadSteeringVal {}, CamPanVal {}, HandbrakeVal {}, BrakesVal {}, ThrottleVal {};
    f32 JoyDeadZone = .1f, SteeringExponent = 2, DiscreteSteeringLimit = 1;
    f32 DiscreteSteeringDeltaIn = 1, DiscreteSteeringDeltaOut = 1;
    i64 CurrentState {}, EventQueue[30] {};
    bool GetParentNode() const { return true; }
    b32 DeviceConnected();
    bool IsInputPressed(i32 index) const { return (CurrentState >> index) & 1; }
    void Init(i32);
    void SetDefaultConfig(i32);
    i32 StateCaptured {}, LastUnassigned {}, CaptureDevice {}, CaptureComponent {};
    i32 SanityCheck(mmIO*, i32, i32);
    i32 IsAlreadyAssigned(mmIO*, i32, i32, i32);
    void AssignIO(mmIO*, i32, i32);
    void ForceAssignment(mmIO*);
    i32 BuildCaptureIO(i32, mmIO*, eqEvent);
    void FlagIODevChanged();
    void ReleaseHeldControls();
    void Flush();
    void ClearEventHitFlags();
    void PutEventInQueue(i64);
    i32 PopEvent(i32*);
    i64 ProcessStates();
    i64 ScanState(mmIO*);
    void PollContinuous(mmIO*);
    void ProcessJoyEvents();
    f32 GetThrottle();
    f32 GetThrottleVal();
    f32 GetBrakes();
    f32 GetBrakesVal();
    f32 GetHandBrake();
    f32 FilterDiscreteSteering(f32);
    f32 FilterGamepadSteering();
    f32 GetSteering();
    f32 GetCamPan();
};
#undef Quitf
#undef Errorf
#define Quitf(...) std::abort()
#define Errorf(...) ((void)0)
"""

PAD = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <vector>
using LONG=int; using DWORD=unsigned; using Uint8=unsigned char;
using f32=float; using u16=uint16_t; using u64=uint64_t; using usize=size_t;
enum SDL_GamepadButton {@BUTTONS@, SDL_GAMEPAD_BUTTON_COUNT};
enum SDL_GamepadAxis {@AXES@, SDL_GAMEPAD_AXIS_COUNT};
struct SDL_Gamepad {
    bool live=true;
    int axes[SDL_GAMEPAD_AXIS_COUNT]{};
    bool buttons[SDL_GAMEPAD_BUTTON_COUNT]{};
};
void SDL_UpdateGamepads() {}
bool SDL_GamepadConnected(SDL_Gamepad* p) { return p && p->live; }
int SDL_GetGamepadAxis(SDL_Gamepad* p, SDL_GamepadAxis n) { assert(p->live); return p->axes[n]; }
bool SDL_GetGamepadButton(SDL_Gamepad* p, SDL_GamepadButton n) { assert(p->live); return p->buttons[n]; }
void SDL_RumbleGamepad(SDL_Gamepad* p, int,int,int) { assert(p->live); }
struct ioRumbleEffect { static u64 Now(){return 0;} f32 Update(u64){return 0;} };
struct ioGamepad {
    std::vector<SDL_Gamepad*> Gamepads;
    std::vector<ioRumbleEffect*> Effects{};
    bool CanRumble=true;
    SDL_Gamepad* Active() const { return Gamepads.front(); }
    void Update();
};
struct DIJOYSTATE {
    int lX,lY,lZ,lRx,lRy;
    unsigned rgdwPOV[4];
    Uint8 rgbButtons[32];
};
struct IDirectInputDevice2A {
    ioGamepad* Gamepad;
    bool Connected() const;
    void Poll(DIJOYSTATE&);
    void ApplyDeadZone(DIJOYSTATE&) const {}
};
"""

PAD_CASES = r"""
int main() {
    SDL_Gamepad first, next;
    first.axes[SDL_GAMEPAD_AXIS_LEFTX]=32767;
    first.axes[SDL_GAMEPAD_AXIS_RIGHT_TRIGGER]=32767;
    first.buttons[SDL_GAMEPAD_BUTTON_SOUTH]=true;
    first.buttons[SDL_GAMEPAD_BUTTON_DPAD_RIGHT]=true;
    next.axes[SDL_GAMEPAD_AXIS_LEFTX]=-32768;
    ioGamepad pads{{&first,&next}};
    IDirectInputDevice2A device{&pads};
    DIJOYSTATE state{};
    device.Poll(state);
    assert(device.Connected() && state.lX==2000 && state.lZ==-2000);
    assert(state.rgbButtons[0]==128 && state.rgdwPOV[0]==9000);
    first.live=false;
    device.Poll(state);
    assert(device.Connected() && state.lX==-2000 && !state.lZ && !state.rgbButtons[0]);
    next.live=false;
    for(int i=0;i<8;++i) {
        device.Poll(state);
        assert(!device.Connected() && !state.lX && !state.lY && !state.lZ);
        assert(state.rgdwPOV[0]==0xffffffffu);
        for(auto b:state.rgbButtons) assert(!b);
    }
    first.live=true;
    device.Poll(state);
    assert(device.Connected() && state.lX==2000 && state.lZ==-2000);
}
"""

FOCUS = r"""
mmInput* GameInputPtr;
struct Hook {
    void Defragment() {}
    void Disable(short,short) {}
    void Enable(void*,short,short) {}
    int field_28 = 0;
} *AUDMGRPTR;
Hook* Pipe() { return nullptr; }
i16 audio_deactivated;
i32 ActiveFlag=1;
decltype(PARAM_joynav) PARAM_pause;
"""

DRIVING = r"""
int main() {
    int failures = 0;
#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "%s\n", #expr); ++failures; } } while (false)
    mmInput input;
@INIT@
    for (int i = 0; i < IODEV_NUM_CONFIGS; ++i) input.SetDefaultConfig(i);
    auto poll = [&] { input.CurrentState = input.ProcessStates(); };
    GameInputPtr = &input;

    input.Init(mmiKEYBOARD);
    queue.key_states_[EQ_KEY_LEFT] = queue.key_states_[EQ_KEY_UP] = true;
    poll();
    CHECK(input.GetSteering() < 0 && input.GetThrottle() == 1 && input.GetBrakes() == 0);
    // No key-up events arrive while blurred. A fresh sample must stay
    // neutral, and a camera event queued before the blur must not replay.
    input.PutEventInQueue(IOID_CAM + 1);
    input.IO[IOID_CAM].Pressed = true;
    queue.pending = 1;
    focus(false);
    focus(false);
    CHECK(!ActiveFlag);
    focus(true);
    CHECK(ActiveFlag == 1);
    CHECK(!input.CurrentState && !input.QueuedEvents && !queue.pending && !input.IO[IOID_CAM].Pressed);
    CHECK(input.ResetMouse && !input.GetSteering());
    poll();
    CHECK(!input.GetSteering() && !input.GetThrottle() && !input.GetBrakes());
    queue.key_states_[EQ_KEY_DOWN] = true;
    poll();
    CHECK(input.GetThrottle() == 0 && input.GetBrakes() == 1);
    queue.key_states_[EQ_KEY_DOWN] = false;

    // Reconstruct runtime masks for a profile containing only persisted fields.
    input.IO[IOID_BRAKE].Assign(MM_KEYBOARD, EQ_KEY_A);
    auto& brake = input.IO[IOID_BRAKE].GetIODev();
    brake.IoidBits = 0;
    input.Init(mmiKEYBOARD);
    queue.key_states_[EQ_KEY_A] = true;
    poll();
    CHECK(brake.Component == EQ_KEY_A && input.GetBrakes() == 1);
    queue.key_states_[EQ_KEY_A] = false;

    input.Init(mmiJOYSTICK);
    stick.XAxis.Value = .5f;
    stick.ZAxis.Value = -.75f;
    poll();
    CHECK(input.GetSteering() == .5f && input.GetThrottle() == .75f && input.GetBrakes() == 0);
    stick.ZAxis.Value = .25f;
    poll();
    CHECK(input.GetBrakes() == .25f && input.GetThrottle() == 0);
    input.Init(mmiGAMEPAD);
    stick.XAxis.Value = -1;
    stick.ButtonFlags = 1;
    poll();
    CHECK(input.GetSteering() < 0 && input.GetThrottle() == 1 && input.GetBrakes() == 0);
    stick.ButtonFlags = 2;
    poll();
    CHECK(input.GetThrottle() == 0 && input.GetBrakes() == 1);

    // Disconnect after reaching full lock while accelerating. A zero SDL
    // sample alone used to leave the filtered steering in the previous turn.
    stick.ButtonFlags = 1;
    for (int i=0;i<6;++i) { poll(); input.GetSteering(); }
    CHECK(input.GetThrottle()==1 && input.GetSteering() < -.99f);
    pad.live=false;
    stick.XAxis.Value = 0;
    stick.ButtonFlags = 0;
    poll();
    CHECK(!input.DeviceConnected());
    CHECK(input.GetSteering()==0 && input.GetThrottle()==0 && input.GetBrakes()==0);
    input.Init(mmiGAMEPAD);
    CHECK(InputConfiguration == mmiKEYBOARD);
    pad.live = true;
    CHECK(input.DeviceConnected());
    input.Init(mmiGAMEPAD);
    for (int i=0;i<20;++i) {
        stick.XAxis.Value = i%2 ? -.75f : .75f;
        stick.ButtonFlags = 1;
        poll();
        CHECK(input.GetThrottle()==1 && input.GetSteering()!=0);
        focus(false);
        CHECK(!input.CurrentState && input.GetSteering()==0 && input.GetThrottle()==0);
        stick.XAxis.Value = 0;
        stick.ButtonFlags = 0;
        focus(true);
        poll();
        CHECK(!input.GetSteering() && !input.GetThrottle());
    }

    auto& camera = input.IO[IOID_CAM].GetIODev();
    camera.State = 1;
    stick.ButtonFlags = 0;
    input.Init(mmiGAMEPAD);
    CHECK(!camera.State);

    // The settings UI permits both pedals on a gamepad axis.
    stick.State = kZaxisUp;
    CHECK(input.BuildCaptureIO(MM_POLL_JOYSTICK | joy.PollJoyAxes(), &input.IO[IOID_THROT], {}) == 1);
    stick.State = kZaxisDown;
    CHECK(input.BuildCaptureIO(MM_POLL_JOYSTICK | joy.PollJoyAxes(), &input.IO[IOID_BRAKE], {}) == 1);
    input.Init(mmiKEYBOARD);
    CHECK(input.GetSteering() == 0);
    input.Init(mmiGAMEPAD);
    stick.ZAxis.Value = -.625f;
    poll();
    CHECK(InputConfiguration == mmiGAMEPAD && input.GetThrottle() == .625f && input.GetBrakes() == 0);
    stick.ZAxis.Value = .875f;
    poll();
    CHECK(input.GetThrottle() == 0 && input.GetBrakes() == .875f);
    input.Init(mmiWHEEL2AXIS);
    stick.YAxis.Value = -.5f;
    poll();
    CHECK(InputConfiguration == mmiWHEEL2AXIS && input.GetThrottle() == .5f);
    input.Init(IODEV_NUM_CONFIGS);
    CHECK(InputConfiguration == mmiKEYBOARD);
    input.Init(-1);
    CHECK(InputConfiguration == mmiKEYBOARD);
    joy.NumSticks = 0;
    input.Init(mmiGAMEPAD);
    CHECK(InputConfiguration == mmiKEYBOARD);
    input.Init(mmiMOUSE);
    CHECK(InputConfiguration == mmiMOUSE);
    queue.prev_buttons_ = queue.buttons_ = EQ_BUTTON_LEFT;
    poll();
    CHECK(input.GetThrottle() == 1 && !input.GetBrakes());
    input.SwapThrottle = true;
    focus(false); focus(true);
    poll();
    CHECK(input.SwapThrottle && !queue.prev_buttons_ && !queue.buttons_);
    CHECK(!input.GetThrottle() && !input.GetBrakes());
    input.SwapThrottle = false;

    // Hold selection across a navigation change, in both directions.
    joy.NumSticks = 1;
    stick = {};
    input.Init(mmiGAMEPAD);
    stick.XAxis.Value = 1;
    joy.GenerateEvents();
    stick.XAxis.Value = 0;
    stick.ButtonFlags = 1;
    joy.GenerateEvents();
    CHECK(queue.mouseDown == 1 && !queue.keyDown);
    stick.PovAxis.Value = .25f;
    joy.GenerateEvents();
    stick.ButtonFlags = 0;
    joy.GenerateEvents();
    CHECK(queue.mouseUp == 1 && !queue.keyUp);
    queue.mouseUp = queue.keyUp = 0;
    stick.PovAxis.Value = -1;
    joy.GenerateEvents();
    stick.ButtonFlags = 1;
    joy.GenerateEvents();
    CHECK(queue.keyDown == 1 && queue.mouseDown == 1);
    stick.XAxis.Value = -1;
    joy.GenerateEvents();
    stick.ButtonFlags = 0;
    joy.GenerateEvents();
    CHECK(queue.keyUp == 1 && !queue.mouseUp);
    return failures;
}
"""


BUTTONS = r"""
struct mmIODev {
    i32 IoType {}, Device {}, Component {};
    unsigned State {};
    i32 GetComponentType(i32, i32);
    void Assign(i32, i32, i32);
    mmIODev& GetIODev() { return *this; }
};
struct mmJoyMan {
    unsigned flags {};
    i32 ButtonToBit(i32);
    bool GetJoyButton(i32 stick, i32 component) {
        assert(!stick);
        return flags & ButtonToBit(component);
    }
    f32 GetJoyAxis(i32, i32) { assert(false); return 0; }
};
struct Clock { f32 GetUpdateDelta() { return 0.f; } };
Clock* Sim() { static Clock c; return &c; }
struct mmInput {
    mmJoyMan* Joy;
    i32 NumControls = 1, events {};
    mmIODev IO[1] {};
    void ProcessJoyEvents();
    void PutEventInQueue(i32 id) { assert(id == 1); ++events; }
};
int main() {
    mmJoyMan joy;
    mmInput input {&joy};
    auto& dev = input.IO[0];
    for (int n = 0; n < 32; ++n) {
        int key = n < 12 ? mmJoyInput::JButton1 + n : mmJoyInput::JButton13 + n - 12;
        joy.flags = 1u << n;
        assert(static_cast<unsigned>(joy.ButtonToBit(key)) == joy.flags);
        dev.Assign(mmIODevice::Joystick1, key, IO_FLAG_EVENT);
        assert(dev.IoType == ioType::Event && dev.Component == key);
        input.ProcessJoyEvents();
        input.ProcessJoyEvents();
        assert(input.events == n + 1);
        joy.flags = 0;
        input.ProcessJoyEvents();
        assert(!dev.State);
    }
    for (i32 key = mmJoyInput::JButton12 + 1; key < mmJoyInput::JButton13; ++key) {
        assert(!joy.ButtonToBit(key));
        dev.Assign(mmIODevice::Joystick1, key, IO_FLAG_CONTINUOUS);
        assert(dev.IoType == ioType::Continuous);
    }
}
"""

FIXTURE = r"""
#include <cassert>
#include <cmath>
using f32 = float;
using i32 = int;
using i64 = long long;
using ulong = unsigned long;
struct AudioCalls {
    int field_28 = 0, disabled = 0, enabled = 0;
    void Disable(short first, short second) {
        assert(first == -1 && second == -1);
        ++disabled;
    }
    void Enable(char* name, short first, short second) {
        assert(!name && first == -1 && second == -1);
        ++enabled;
    }
} audio;
struct PipeCalls {
    int count = 0;
    void Defragment() { ++count; }
} pipeline;
AudioCalls* AUDMGRPTR;
PipeCalls* activePipe;
PipeCalls* Pipe() { return activePipe; }
short audio_deactivated;
#define ARTS_SSIZE(a) static_cast<int>(sizeof(a) / sizeof((a)[0]))
struct mmJaxis {
    f32 CapStart, Value, Range, Min, DeadMin, DeadMax;
    bool Enabled;
    mmJaxis();
    void SetRange(f32, f32);
    void Normalize(f32);
    void NormalizePOV(ulong);
    i32 Capture();
    void ResetCapture();
};
struct mmInput {
    i64 EventQueue[30] {};
    int focusLosses {};
    void ReleaseHeldControls() { ++focusLosses; }
    i32 QueuedEvents = 0;
    i32 SteeringType = 1;
    f32 SteeringVal = 0, GamepadSteeringVal = 0, CamPanVal = 0;
    f32 DiscreteSteeringDeltaOut = 2, DiscreteSteeringDeltaIn = 1, SteeringExponent = 2, DiscreteSteeringLimit = 1;
    i64 CurrentState = 0;
    bool IsInputPressed(i32 index) const { return (CurrentState >> index) & 1; }
    void PutEventInQueue(i64);
    i32 PopEvent(i32*);
    f32 FilterDiscreteSteering(f32);
    f32 FilterGamepadSteering();
    f32 GetSteering();
    f32 GetCamPan();
};
mmInput* GameInputPtr;
struct Frame { f32 delta; f32 GetUpdateDelta() const { return delta; } } frame{.25f};
Frame* Sim() { return &frame; }
i32 InputConfiguration = 1;
"""

CHECKS = r"""
int main() {
    DeactivateApplication();
    RestoreApplication();
    assert(!audio_deactivated);
    mmInput input;
    GameInputPtr = &input;
    activePipe = &pipeline;
    AUDMGRPTR = &audio;
    RestoreApplication();
    assert(!audio.enabled);
    DeactivateApplication();
    DeactivateApplication();
    assert(input.focusLosses == 2);
    assert(pipeline.count == 2 && audio.disabled == 1);
    audio.field_28 = 1;
    RestoreApplication();
    assert(audio_deactivated && !audio.enabled);
    audio.field_28 = 0;
    RestoreApplication();
    RestoreApplication();
    assert(audio.enabled == 1 && !audio_deactivated);

    i32 out = -1;
    for (i32 i = 1; i <= 31; ++i) input.PutEventInQueue(i);
    assert(input.QueuedEvents == 30);
    for (i32 i = 29; i >= 0; --i) assert(input.PopEvent(&out) && out == i);
    assert(!input.PopEvent(&out));

    mmJaxis axis;
    assert(axis.Capture() == 0);
    axis.SetRange(2000, -2000);
    axis.Enabled = true;
    axis.Normalize(0);
    axis.ResetCapture();
    axis.Normalize(-250); assert(axis.Capture() == 0);
    axis.Normalize(-251); assert(axis.Capture() == -1);
    axis.Normalize(251); assert(axis.Capture() == 1);
    axis.SetRange(36000, 0);
    axis.NormalizePOV(0xffffffffu); assert(axis.Value == -1);
    axis.NormalizePOV(9000); assert(axis.Value == .75f);

    input.CurrentState = (1 << IOID_STRL) | (1 << IOID_STRR);
    assert(input.GetSteering() == -.0625f);
    assert(input.GetSteering() == -.5625f);
    input.CurrentState = 0;
    assert(input.GetSteering() == -.25f);
    InputConfiguration = 3;
    input.SteeringType = 2;
    input.SteeringVal = .75f;
    assert(input.GetSteering() == .25f);
    assert(input.GetSteering() == .5625f);
    input.CurrentState = (1 << IOID_LOKL) | (1 << IOID_LOKB);
    assert(input.GetCamPan() == .375f);
    input.CamPanVal = .875f;
    assert(input.GetCamPan() == .875f);
}
"""

if __name__ == "__main__":
    unittest.main()
