"""Open1560 input, from the pinned game.asm and the supplied SDL3 controller backend.

Windows DirectInput cannot be loaded in wasm. Only the owner's SDL implementation
is staged. Missing devices stay absent. Remaining engine calls stay link-visible.
"""
import hashlib
import re


ASSEMBLY_DIGEST = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one input marker {old!r}")
    return text.replace(old, new)


def shutdown(source):
    """Apply to pcwindis/dxinit.cpp after open1560_video.window."""
    return _once(source, 'void dxiShutdown()\n{\n    dxiWindowDestroy();',
                 'void dxiDirectInputRelease();\n\nvoid dxiShutdown()\n{\n'
                 '    dxiDirectInputRelease();\n    dxiWindowDestroy();')


def _input_header(source):
    return _once(source, "    ARTS_IMPORT MetaClass* GetClass() override;",
                 "    void ReleaseHeldControls();\n    VIRTUAL_META_DECLARE;")


def _io_header(source):
    # The binary clamps the index to 0xA4, the last of 165 entries.
    return _once(source, "std::min<i32>(index, IODEV_NUM_CONFIGS * IOID_COUNT)",
                 "std::clamp<i32>(index, 0, IODEV_NUM_CONFIGS * IOID_COUNT - 1)")


def _events(source):
    return _once(source, "    friend class eqEventMonitor;\n\n",
                 "    friend class eqEventMonitor;\n    friend class mmInput;\n"
                 "    friend class PolarCamCS;\n    friend class AICamCS;\n"
                 "    friend class aiMap;\n    friend class sfPointer;\n    friend class UICWArray;\n"
                 "    friend class VehicleSelectBase;\n    friend class PUChat;\n\n")


def _joyman(source):
    # The supplied menu handler can change mode during a held selection.
    return _once(source, "        if (use_mouse)\n            button_button(",
                 """        // Pair the release with the press even if navigation mode changed.
        static bool select_mouse = false;
        if (changed & buttons & ButtonToBit(mmJoyInput::JButton1))
            select_mouse = use_mouse;
        if (select_mouse)
            button_button(""")


def _iodev(source):
    # Invert the same TranslateScancode used for the SDL event path, then
    # ask SDL for the localized label. Keep the original numeric fallback.
    source = _once(source, '#include "core/minwin.h"',
                   '#include <SDL3/SDL_keyboard.h>\n#include "eventq7/sdl_translate.inl"')
    source = source.replace("arts_sprintf(", "std::snprintf(")
    start = source.index("    u32 lparam =")
    end = source.index('    std::snprintf(buffer, buflen, "Key #', start)
    return source[:start] + """    for (int i = 1; i < SDL_SCANCODE_COUNT; ++i)
    {
        auto scan = static_cast<SDL_Scancode>(i);
        i32 vkey = 0;
        u8 mapped = 0;
        TranslateScancode(scan, vkey, mapped);
        if (!mapped || mapped != vsc)
            continue;
        const char* label = SDL_GetScancodeName(scan);
        if (label && *label)
        {
            arts_strcpy(buffer, buflen, label);
            return true;
        }
    }

""" + source[end:]


def _assignments(assembly):
    symbol = "?AttachToPipe@mmInput@@QAEHXZ"
    start = assembly.index(symbol + " PROC PUBLIC")
    end = assembly.index(symbol + " ENDP", start)
    block = assembly[start:end]
    calls = re.findall(
        r"    push ([0-9]+)\n    push ([0-9A-F]+)h\n"
        r"(?:    mov [^\n]+\n)*    call \?AngelReadString@@YAPAULocString@@I@Z\n"
        r"    add esp, 4\n    mov ecx, esi\n    push eax\n    push ([0-9A-F]+h?)\n"
        r"    call \?IOInit@mmInput@@QAEXHPAULocString@@J@Z", block)
    rows = [(int(index.rstrip("h"), 16 if index.endswith("h") else 10), int(label, 16), int(flags))
            for flags, label, index in calls]
    if sorted(row[0] for row in rows) != list(range(33)) or [r[1] for r in rows] != list(range(253, 286)):
        raise ValueError("Unexpected mmInput::AttachToPipe controls")
    return "\n".join(f"    IOInit({idx}, AngelReadString({label}), {flags});" for idx, label, flags in rows)


CORE = r"""// Generated from the supplied Open1560 game.asm, GPL-3.0.
#include "agi/pipeline.h"
#include "arts7/sim.h"
#include "data7/metadefine.h"
#include "eventq7/event.h"
#include "localize/localize.h"
#include "mmaudio/manager.h"
#include "mminput/input.h"
#include "mminput/io.h"
#include "mminput/joyman.h"
#include "mminput/joystick.h"
#include "pcwindis/dxinit.h"
#include "stream/stream.h"
#include <cmath>
#include <cstdlib>
#include <cstring>

static_assert(IOID_COUNT == 33 && IODEV_NUM_CONFIGS == 5);
static_assert(sizeof(mmInput::EventQueue) == 30 * sizeof(i64));
static_assert(sizeof(mmIODev::IoidBits) == 8);

mmIODev* IODev;
i32 InputConfiguration;
i32 UseDIKey;
IDirectInputA* gpdi;
char* LocStrUndef;
char* LocStrButton;
char* LocStrJoystick;
char* LocStrKey;

namespace {
i16 audio_deactivated; // word_719324
char* input_label(u32 id)
{
    const char* label = AngelReadString(id)->Text;
    auto size = std::strlen(label) + 1;
    char* copy = new char[std::max<usize>(size, 32)];
    std::memcpy(copy, label, size);
    return copy;
}
}

void mmInput::ReleaseHeldControls()
{
    // A release outside the focused window may never reach SuperQ. Clear
    // the raw samples too, or ProcessStates will reapply them on resume.
    if (auto* queue = eqEventHandler::SuperQ)
    {
        std::memset(queue->key_states_, 0, sizeof(queue->key_states_));
        queue->prev_buttons_ = queue->buttons_ = 0;
    }
    CurrentState = QueuedEvents = StateCaptured = 0;
    SteeringVal = GamepadSteeringVal = CamPanVal = HandbrakeVal = BrakesVal = ThrottleVal = 0;
    ResetMouse = true;
    if (Events)
        Events->Clear();
    if (IO)
        ClearEventHitFlags();
}

void DeactivateApplication()
{
    if (GameInputPtr)
        GameInputPtr->ReleaseHeldControls();
    if (Pipe())
        Pipe()->Defragment();
    if (AUDMGRPTR && !audio_deactivated)
    {
        audio_deactivated = 1;
        AUDMGRPTR->Disable(-1, -1);
    }
}

void RestoreApplication()
{
    if (AUDMGRPTR && !AUDMGRPTR->field_28 && audio_deactivated)
    {
        audio_deactivated = 0;
        AUDMGRPTR->Enable(nullptr, -1, -1);
    }
}

mmInput::mmInput()
{
    if (GameInputPtr)
        Abortf("!GameInputPtr");
    LocStrUndef = input_label(248);
    LocStrButton = input_label(249);
    LocStrJoystick = input_label(250);
    LocStrKey = input_label(251);
    GameInputPtr = this;
    Joy = nullptr;
    IO = nullptr;
    IODev = nullptr;
    Events = nullptr;
    HasForceFeedback = StateCaptured = WantPoll = field_154 = field_190 = HasCoolie = 0;
    SwapThrottle = false;
    AutoReverse = ResetMouse = true;
    MouseSensitivity = DiscreteSteeringDeltaOut = DiscreteSteeringDeltaIn = 1.0f;
    UserSteeringSensitivity = DiscreteSteeringLimit = ForceFeedbackScale = RoadForceScale = 1.0f;
    SteeringExponent = 2.0f;
    JoyDeadZone = 0.1f;
    UseDIKey = std::atoi(AngelReadString(252)->Text);
    CollidePeriod = 0.1f;
    CollideCooldown = 1.0f;
}

mmInput::~mmInput()
{
    gpdi = nullptr;
    delete Joy;
    delete[] IO;
    delete[] IODev;
    IODev = nullptr;
    delete Events;
    delete[] LocStrUndef;
    delete[] LocStrButton;
    delete[] LocStrJoystick;
    delete[] LocStrKey;
    LocStrUndef = LocStrButton = LocStrJoystick = LocStrKey = nullptr;
    GameInputPtr = nullptr;
}

i32 mmInput::AttachToPipe()
{
    Joy = new mmJoyMan;
    if (!GetParentNode())
    {
        Sim()->InsertChild(1, this);
        gpdi = lpDI;
        Joy->Init(nullptr, hwndMain);
    }
    Events = new eqEventQ(1, -1, 32);
    IODev = new mmIODev[IODEV_NUM_CONFIGS * IOID_COUNT];
    IO = new mmIO[IOID_COUNT];
@ASSIGNMENTS@
    NumControls = IOID_COUNT;
    RestoreDefaultConfig(-1);
    return 1;
}

void mmInput::IOInit(i32 id, LocString* name, ilong flags)
{
    IO[id].Init(name->Text, id, flags);
}

void mmInput::RestoreDefaultConfig(i32 config)
{
    if (config < 0)
    {
        for (i32 i = 0; i < IODEV_NUM_CONFIGS; ++i)
            SetDefaultConfig(i);
    }
    else if (config < IODEV_NUM_CONFIGS)
        SetDefaultConfig(config);
    Ptr<Stream> cfg {arts_fopen("mminput.cfg", "r")};
}

void mmInput::Init(i32 config)
{
    UseForceFeedback = 1;
    if (!GetParentNode())
        Quitf("mmInput::AttachToPipe() required before mmInput::Init()");
    if (config < 0 || config >= IODEV_NUM_CONFIGS || (config > 1 && !DeviceConnected()))
    {
        Errorf("Default config invalid.  No such device!");
        config = 1;
    }
    InputConfiguration = config;
    SteeringVal = GamepadSteeringVal = CamPanVal = HandbrakeVal = BrakesVal = ThrottleVal = 0;
    for (i32 i = 0; i < IOID_COUNT; ++i)
    {
        IO[i].Enabled = true;
        IO[i].MultiAssign = 0;
        // Runtime fields are not part of the saved device/type/component data.
        auto& binding = IO[i].GetIODev();
        binding.IoidBits = 1_i64 << i;
        binding.State = 0;
    }
    if (config == 1)
    {
        SteeringType = 1;
        IO[IOID_STR].Enabled = false;
    }
    else
    {
        SteeringType = 2;
        if (config != 3)
            IO[IOID_STR].MultiAssign = 1;
        IO[IOID_STRL].Enabled = IO[IOID_STRR].Enabled = false;
    }
    if (config != 2)
        IO[IOID_PAN].Enabled = false;
    Flush();
    FlagIODevChanged();
    HasForceFeedback = config != 0 && config != 1 && Joy->NumSticks > 0 &&
        Joy->Sticks && Joy->Sticks->HasFF == 1;
    if (Joy->NumSticks)
        Joy->Sticks->SetDeadZone(JoyDeadZone);
}

void mmInput::Reset()
{
    SwapThrottle = false;
    HandbrakeVal = GamepadSteeringVal = ThrottleVal = BrakesVal = 0;
}

void mmInput::ClearEventHitFlags()
{
    for (i32 i = 0; i < IOID_COUNT; ++i)
        IO[i].Pressed = false;
}

void mmInput::PutEventInQueue(i64 event)
{
    if (QueuedEvents < ARTS_SSIZE(EventQueue))
        EventQueue[QueuedEvents++] = event;
}

i32 mmInput::PopEvent(i32* index)
{
    if (QueuedEvents <= 0)
        return 0;
    *index = static_cast<i32>(EventQueue[--QueuedEvents]) - 1;
    return 1;
}

b32 mmInput::DeviceConnected()
{
    if (Joy && Joy->Sticks)
        for (i32 i = 0; i < Joy->NumSticks; ++i)
            if (auto* device = Joy->Sticks[i].Device; device && device->Connected())
                return true;
    return false;
}
b32 mmInput::JoystickHasCoolie() { return Joy->HasCoolie(); }

i64 mmInput::ProcessStates()
{
    // A disconnected stick has no return-to-center travel. Discard the
    // smoothed turn immediately, then sample any remaining controls.
    if (InputConfiguration == 3 && !DeviceConnected())
        GamepadSteeringVal = 0;
    i64 mask = 0;
    for (i32 i = 0; i < NumControls; ++i)
    {
        mmIO& io = IO[i];
        if (!io.Enabled)
            continue;
        const i32 type = io.GetIODev().IoType;
        if (type == ioType::Discrete)
            mask |= ScanState(&io);
        else if (type == ioType::Continuous)
            PollContinuous(&io);
    }
    return mask;
}

i64 mmInput::ScanState(mmIO* io)
{
    const auto& device = io->GetIODev();
    const auto* queue = eqEventHandler::SuperQ;
    const i32 component = device.Component;
    bool down = false;
    if (device.Device == mmIODevice::Mouse)
        down = (queue->channels_ & 1) && (queue->buttons_ & component);
    else if (device.Device == mmIODevice::Keyboard)
        down = (queue->channels_ & 1) && static_cast<u32>(component) < 256 && queue->key_states_[component];
    else if (device.Device >= mmIODevice::Joystick1 && device.Device <= mmIODevice::Joystick4)
        down = Joy->GetJoyButton(device.Device - mmIODevice::Joystick1, component);
    return down ? device.IoidBits : 0;
}

void mmIODev::Init(i32 type, i64 bits)
{
    IoType = type;
    IoidBits = bits;
}

void mmIODev::Assign(i32 device, i32 component, i32 flags)
{
    const bool joystick = device >= mmIODevice::Joystick1 && device <= mmIODevice::Joystick4;
    const bool mouse_button = device == mmIODevice::Mouse &&
        (component == mmJoyInput::MButtonLeft || component == mmJoyInput::MButtonRight);
    // The owner header places buttons 13–32 after the extra axis codes.
    const bool joy_button = joystick && GetComponentType(device, component) == ioType::Discrete;
    const bool discrete = device == mmIODevice::Keyboard || mouse_button || joy_button;
    if (flags & IO_FLAG_EVENT)
    {
        if (!discrete)
            return;
        IoType = ioType::Event;
    }
    else if (flags & (IO_FLAG_DISCRETE | IO_FLAG_CONTINUOUS))
    {
        if (discrete)
            IoType = ioType::Discrete;
        else if (joystick || (device == mmIODevice::Mouse &&
            (component == mmJoyInput::Xaxis || component == mmJoyInput::Yaxis)))
            IoType = ioType::Continuous;
        else
            return;
    }
    else
        return;
    Device = device;
    Component = component;
}

i32 mmIODev::SanityCheckioType(i32 fix, i32 device, i32 component)
{
    const i32 type = device ? GetComponentType(device, component) : GetComponentType(Device, Component);
    if (IoType == ioType::Event)
        return type == ioType::Continuous ? -1 : 1;
    if (IoType != ioType::Discrete && IoType != ioType::Continuous)
        return 0;
    if (type != IoType && !fix)
        return -1;
    IoType = type;
    return 1;
}

META_DEFINE_CHILD("mmInput", mmInput, asNode)
{
    META_FIELD("MouseSensitivity", MouseSensitivity);
    META_FIELD("DiscreteSteeringDeltaOut", DiscreteSteeringDeltaOut);
    META_FIELD("DiscreteSteeringDeltaIn", DiscreteSteeringDeltaIn);
}

void mmInput::DeclareFields() { MetaData::DeclareFields(); }

mmJoyMan::mmJoyMan() = default;
mmJoyMan::~mmJoyMan() { delete[] Sticks; }
i32 mmJoyMan::HasCoolie() { return NumSticks && Sticks->DevCaps.dwPOVs; }

f32 mmJoyMan::GetJoyAxis(i32 index, i32 axis)
{
    return static_cast<u32>(index) < static_cast<u32>(NumSticks) ? Sticks[index].GetAxis(axis) : 0.f;
}

i32 mmJoyMan::GetJoyButton(i32 index, i32 button)
{
    return static_cast<u32>(index) < static_cast<u32>(NumSticks) ?
        static_cast<i32>(Sticks[index].GetButton(ButtonToBit(button))) : 0;
}

f32 mmJoystick::GetButton(i32 mask) { return (ButtonFlags & mask) ? 1.f : 0.f; }
mmJaxis::mmJaxis() : CapStart(0), Value(0), Range(0), Min(0), Enabled(false) {}

void mmJaxis::SetRange(f32 maximum, f32 minimum)
{
    Min = minimum;
    Range = maximum - minimum;
    Value = 0;
}

void mmJaxis::Normalize(f32 raw)
{
    Value = static_cast<f32>(2.0 * (static_cast<double>(raw) - Min) / Range - 1.0);
}

void mmJaxis::NormalizePOV(ulong raw)
{
    Value = (raw & 0xffff) == 0xffff ? -1.0f :
        static_cast<f32>((static_cast<double>(Range) - raw) / Range);
}

i32 mmJaxis::Capture()
{
    if (!Enabled)
        return 0;
    const double delta = static_cast<double>(Value) - CapStart;
    return delta < DeadMin ? -1 : delta > DeadMax ? 1 : 0;
}

void mmJaxis::ResetCapture()
{
    CapStart = Value;
    DeadMin = -0.125f;
    DeadMax = 0.125f;
}
"""


# Fixed-width fields used by the supplied SDL backend, from the owner's
# vendor/dx6/include/dinput.h. No Windows SDK, DLL lookup, or dummy COM methods.
INPUT_TYPES = r"""
#include "platform_types.h"

using DWORD = u32;
using LONG = i32;
using HRESULT = i32;
using BOOL = i32;
using LPVOID = void*;
using LPGUID = GUID*;
constexpr BOOL FALSE = 0;
constexpr HRESULT DI_OK = 0;
constexpr HRESULT DIERR_INVALIDPARAM = static_cast<i32>(0x80070057u);
constexpr HRESULT DIERR_UNSUPPORTED = static_cast<i32>(0x80004001u);
constexpr bool FAILED(HRESULT result) { return result < 0; }
constexpr DWORD DI_DEGREES = 100, DI_FFNOMINALMAX = 10000, DI_SECONDS = 1000000;
constexpr DWORD DIEB_NOTRIGGER = 0xffffffffu, INFINITE = 0xffffffffu;
constexpr DWORD DIJOFS_X = 0, DIJOFS_Y = 4, DIEFT_PERIODIC = 3;
constexpr DWORD DIEFF_OBJECTOFFSETS = 2, DIEFF_CARTESIAN = 16, DIEFF_POLAR = 32, DIEFF_SPHERICAL = 64;
constexpr DWORD DIEP_DURATION = 1, DIEP_SAMPLEPERIOD = 2, DIEP_GAIN = 4, DIEP_TRIGGERBUTTON = 8;
constexpr DWORD DIEP_TRIGGERREPEATINTERVAL = 16, DIEP_AXES = 32, DIEP_DIRECTION = 64;
constexpr DWORD DIEP_ENVELOPE = 128, DIEP_TYPESPECIFICPARAMS = 256, DIEP_ALLPARAMS = 511, DIEP_START = 0x20000000;
constexpr GUID GUID_Sine {0x13541c23, 0x8e33, 0x11d0, {0x9a, 0xd0, 0, 0xa0, 0xc9, 0xa0, 0x6e, 0x35}};
constexpr GUID GUID_Joystick {0x6f1d2b70, 0xd5a0, 0x11cf, {0xbf, 0xc7, 0x44, 0x45, 0x53, 0x54, 0, 0}};
struct DIJOYSTATE
{
    LONG lX, lY, lZ, lRx, lRy, lRz, rglSlider[2];
    DWORD rgdwPOV[4];
    u8 rgbButtons[32];
};
struct DIDEVCAPS
{
    DWORD dwSize, dwFlags, dwDevType, dwAxes, dwButtons, dwPOVs, dwFFSamplePeriod;
    DWORD dwFFMinTimeResolution, dwFirmwareRevision, dwHardwareRevision, dwFFDriverVersion;
};
struct DIDEVICEINSTANCEA
{
    DWORD dwSize;
    GUID guidInstance, guidProduct;
    DWORD dwDevType;
    char tszInstanceName[260], tszProductName[260];
    GUID guidFFDriver;
    u16 wUsagePage, wUsage;
};
static_assert(sizeof(DIJOYSTATE) == 0x50 && sizeof(DIDEVCAPS) == 0x2c);
static_assert(sizeof(DIDEVICEINSTANCEA) == 0x244);
struct DIPERIODIC { DWORD dwMagnitude; LONG lOffset; DWORD dwPhase, dwPeriod; };
using LPDIPERIODIC = DIPERIODIC*;
struct DICONDITION
{
    LONG lOffset, lPositiveCoefficient, lNegativeCoefficient;
    DWORD dwPositiveSaturation, dwNegativeSaturation;
    LONG lDeadBand;
};
struct DIENVELOPE { DWORD dwSize, dwAttackLevel, dwAttackTime, dwFadeLevel, dwFadeTime; };
struct DIEFFECT
{
    DWORD dwSize, dwFlags, dwDuration, dwSamplePeriod, dwGain, dwTriggerButton, dwTriggerRepeatInterval, cAxes;
    DWORD* rgdwAxes;
    LONG* rglDirection;
    DIENVELOPE* lpEnvelope;
    DWORD cbTypeSpecificParams;
    void* lpvTypeSpecificParams;
};
struct DIEFFECTINFOA
{
    DWORD dwSize;
    GUID guid;
    DWORD dwEffType, dwStaticParams, dwDynamicParams;
    char tszName[260];
};
using LPCDIEFFECTINFOA = const DIEFFECTINFOA*;
struct HWND__;
struct IDirectInputA;
class ioRumbleEffect;
class ioGamepad;
struct IDirectInputEffect
{
    Ptr<ioRumbleEffect> Effect;
    HRESULT SetParameters(const DIEFFECT*, DWORD);
    HRESULT Start(DWORD, DWORD);
    HRESULT Stop();
    void Release();
};
struct IDirectInputDevice2A
{
    Ptr<ioGamepad> Gamepad;
    DWORD DeadZone[2] {};
    HRESULT SetProperty(DWORD key, DWORD offset, DWORD how, DWORD value);
    void ApplyDeadZone(DIJOYSTATE& state) const;
    HRESULT EnumEffects(BOOL (*callback)(LPCDIEFFECTINFOA, void*), void* context, DWORD type);
    HRESULT CreateEffect(const GUID&, const DIEFFECT*, IDirectInputEffect**, void*);
    bool Connected() const;
    void Poll(DIJOYSTATE&);
    void Release();
};
"""


def _sdl_header(source):
    return _once(source, "#include <dinput.h>", INPUT_TYPES)


def _direct_input(source):
    return _once(source, "#include <dinput.h>", '#include "pcwindis/sdldinput.h"')


def _effects(source):
    source = _once(_direct_input(source), "BOOL PASCAL inputEnumEffectTypeProc", "BOOL inputEnumEffectTypeProc")
    return _once(source, "class mmEffectFF\n{", "class mmEffectFF\n{\n    friend class mmJoyMan;")


def _joystick(source):
    # The concrete SDL Poll and GetDeviceState methods always call Update
    # and fill the fixed DIJOYSTATE directly. They never acquire a HWND.
    source = _once(source, "        Device->Unacquire();\n", "")
    start = source.index("    HRESULT error = Device->Poll();")
    end = source.index("    ButtonFlags = 0;", start)
    return source[:start] + "    Device->Poll(JoyState);\n\n" + source[end:]


def _sdl(source):
    if __package__:
        from .browser_controls import CALIBRATION
    else:
        from browser_controls import CALIBRATION
    header = source[:source.index("static HRESULT DoFunctionNotImplemented")]
    header += """
#include "pcwindis/dxinit.h"
#include "mminput/joyman.h"
#include "mminput/joystick.h"
#include "mminput/input.h"
#include <cstring>

"""
    # Keep the original gamepad selection, rumble timing and normalization.
    # Clang requires the destructor body to be separate from a pure specifier.
    controller = source[source.index("class ioRumbleEffect;"):source.index("template <typename Self, typename ComType>")]
    controller = _once(controller, "virtual ~ioRumbleEffect() = 0", "virtual ~ioRumbleEffect()")
    controller = _once(controller, "virtual f32 GetSustainLevel() const\n    {\n        return static_cast",
                       "f32 GetSustainLevel() const override\n    {\n        return static_cast")
    controller = _once(controller, "        bool active = false;",
                       """        if (!SDL_GamepadConnected(gamepad))
            continue;
        // A second controller may only be steering, without any button held.
        bool active = !SDL_GamepadConnected(Active());""")
    controller = _once(controller, "    if (CanRumble)\n    {",
                       "    if (CanRumble && SDL_GamepadConnected(Active()))\n    {")
    state = source[source.index("        *state = {};"):source.index("    STDMETHOD(GetDeviceData)")]
    state = _once(state, "        SDL_Gamepad* gamepad = Gamepad.Active();",
                  """        SDL_Gamepad* gamepad = Gamepad->Active();
        if (!SDL_GamepadConnected(gamepad))
        {
            state->rgdwPOV[0] = 0xffffffffu;
            return;
        }""")
    state = state[:state.index("        return DI_OK;")]
    opening = source[source.index("            int num_gamepads = 0;"):source.index("            SDL_free(gamepads_ids);")]
    opening = _once(opening, """                    *lplpDirectInputDevice = new ioGamepad_DIDevice2A(std::move(gamepads));
                    result = DI_OK;""", """                    device = new IDirectInputDevice2A {arnew ioGamepad(std::move(gamepads))};""")
    return header + controller + CALIBRATION + SDL_PORT.replace("@POLL@", state).replace("@OPEN@", opening)


SDL_PORT = r"""
HRESULT IDirectInputEffect::SetParameters(const DIEFFECT* params, DWORD flags)
{
    Effect->SetParameters(*params, flags);
    return DI_OK;
}

HRESULT IDirectInputEffect::Start(DWORD count, DWORD)
{
    Effect->Start(ioRumbleEffect::Now(), count);
    return DI_OK;
}

HRESULT IDirectInputEffect::Stop()
{
    Effect->Stop();
    return DI_OK;
}

void IDirectInputEffect::Release()
{
    ArWithStaticHeap heap;
    delete this;
}

HRESULT IDirectInputDevice2A::EnumEffects(BOOL (*callback)(LPCDIEFFECTINFOA, void*), void* ctx, DWORD type)
{
    if (type != DIEFT_PERIODIC)
        return DIERR_UNSUPPORTED;
    DIEFFECTINFOA info {sizeof(info), GUID_Sine, DIEFT_PERIODIC, 0, 0, "Sine"};
    callback(&info, ctx);
    return DI_OK;
}

HRESULT IDirectInputDevice2A::CreateEffect(const GUID& guid, const DIEFFECT* params, IDirectInputEffect** out, void*)
{
    ArWithStaticHeap heap;
    *out = nullptr;
    if (std::memcmp(&guid, &GUID_Sine, sizeof(GUID)) != 0)
        return DIERR_INVALIDPARAM;
    Ptr<ioRumbleEffect> effect {arnew ioSineRumbleEffect(Gamepad.get())};
    if (params)
    {
        DWORD flags = DIEP_ALLPARAMS;
        if (!params->lpvTypeSpecificParams)
            flags &= ~DIEP_TYPESPECIFICPARAMS;
        effect->SetParameters(*params, flags);
    }
    *out = new IDirectInputEffect {std::move(effect)};
    return DI_OK;
}

bool IDirectInputDevice2A::Connected() const
{
    if (Gamepad)
        for (auto* pad : Gamepad->Gamepads)
            if (SDL_GamepadConnected(pad))
                return true;
    return false;
}

void IDirectInputDevice2A::Poll(DIJOYSTATE& output)
{
    Gamepad->Update();
    auto* state = &output;
@POLL@
#if defined(__EMSCRIPTEN__)
    calibrated.apply(SDL_GetGamepadID(gamepad), output);
#endif
    ApplyDeadZone(output);
}

void IDirectInputDevice2A::Release()
{
    ArWithStaticHeap heap;
    delete this;
}

struct IDirectInputA
{
    IDirectInputDevice2A* Open()
    {
        ArWithStaticHeap heap;
        IDirectInputDevice2A* device = nullptr;
@OPEN@
        SDL_free(gamepads_ids);
        return device;
    }
};

IDirectInputA* Create_SDL_IDirectInput2A()
{
    ArWithStaticHeap heap;
    if (!SDL_WasInit(SDL_INIT_GAMEPAD) && !SDL_InitSubSystem(SDL_INIT_GAMEPAD))
    {
        Errorf("SDL gamepad init failed: %s", SDL_GetError());
        return nullptr;
    }
    return new IDirectInputA;
}

static mem::cmd_param PARAM_sdljoy {"sdljoy"};

void dxiDirectInputRelease()
{
    ArWithStaticHeap heap;
    if (gpdi == lpDI)
        gpdi = nullptr;
    delete lpDI;
    lpDI = nullptr;
}

void dxiDirectInputCreate()
{
    if (lpDI)
        dxiDirectInputRelease();
    if (!PARAM_sdljoy.get_or(true))
        return;
    lpDI = Create_SDL_IDirectInput2A();
    if (lpDI && SDL_HasGamepad())
        Displayf("Using SDL dinput wrapper");
}

i32 mmJoyMan::Init(HINSTANCE__*, HWND__* window)
{
    NumSticks = 0;
    if (!gpdi || !SDL_HasGamepad())
        return 0;
    IDirectInputDevice2A* device = gpdi->Open();
    if (!device)
    {
        Displayf("No JOYSTICK device found: %s", SDL_GetError());
        return 0;
    }
    NumSticks = 1;
    Sticks = new mmJoystick[NumSticks];
    return Sticks[0].Init(device, window);
}

i32 mmJoystick::Init(IDirectInputDevice2A* device, HWND__*)
{
    Device = device;
    // The SDL backend exposes one fixed data format, with no native window.
    static_assert(sizeof(JoyState) == sizeof(DIJOYSTATE));
    DevCaps = {sizeof(DevCaps)};
    DevCaps.dwDevType = 0x0404;
    DevCaps.dwAxes = 5;
    DevCaps.dwPOVs = 1;
    DevCaps.dwButtons = 10;
    auto& gamepad = *Device->Gamepad;
    if (gamepad.CanRumble)
        DevCaps.dwFlags |= 0x100;
    DevInfo = {sizeof(DevInfo)};
    DevInfo.guidInstance = GUID_Joystick;
    DevInfo.dwDevType = DevCaps.dwDevType;
    const char* name = gamepad.Gamepads.size() == 1 ? SDL_GetGamepadName(gamepad.Active()) : nullptr;
    arts_sprintf(DevInfo.tszInstanceName, "%s (SDL)", name ? name : "Unified Game Controller");
    PrintDeviceCaps();
    if (!inputPrepareDevice())
    {
        Errorf("Device preparation failed");
        return 0;
    }
    HasFF = (DevCaps.dwFlags & 0x100) != 0;
    if (HasFF)
    {
        Displayf("ForceFeedback device found.\n");
        InputCreateEffect();
        InputInitEffect();
    }
    Displayf("Joystick Init succeeded");
    return 1;
}
"""


PORTS = {
    "mminput/joyman.cpp": ("4c47e904b511232abd75aef467c82ef007c39f2b531f5ec64b3a09382eb93a0f", _joyman),
    "mminput/input.h": ("c9db55f595576f8c97f723acf587f24959149816b33f93b33b8027412073f432", _input_header),
    "mminput/io.h": ("b63ea48109422a1f689c5bbd1806bb1cc657e3131d2dcc0a8b06c362cc891e3e", _io_header),
    "mminput/iodev.cpp": ("a369c61f00e775e6ad29d4ffe3dba9c430dbb79d46f93b65319a63c2608a18fa", _iodev),
    "mminput/joystick.h": ("9937956afaeee5272ea91a07007835b33dbea6c8b032d9d4a01ed6729b4c05d5", _direct_input),
    "mminput/joystick.cpp": ("badb60b6b6891bec1a490424a757a1499efd34f59c70a66e503196a13fdd0b63", _joystick),
    "mminput/effect.h": ("993de8c03ed767a2d0f161107e223fb8b74c6990d33bd6ca1e9ca317c1fef877", _effects),
    "mminput/effect.cpp": ("f2664b4d2038ed65b7985ca6af8642311106f90ff5eadd2a51471cb670af774b", lambda s: _once(s, "BOOL PASCAL inputEnumEffectTypeProc", "BOOL inputEnumEffectTypeProc")),
    "eventq7/event.h": ("c4446e5588c06e163544205e1abb6ba96995021cfa58bbd5a7fb09828a364b5a", _events),
    "pcwindis/sdldinput.h": ("003e5a6ba8cfc27f0a424556e3278c51c340f05867d1c081a0149b4ad61810ff", _sdl_header),
    "pcwindis/sdldinput.cpp": ("fcabecf502dc4eeae6b8396f2d963ad4f83d10655fe3a4d07b47368dbee02c89", _sdl),
}
SOURCES = (
    "mminput/input.cpp", "mminput/io.cpp", "mminput/iodev.cpp", "mminput/joyman.cpp",
    "mminput/joystick.cpp", "mminput/effect.cpp", "mminput/road.cpp", "mminput/collide.cpp",
    "pcwindis/sdldinput.cpp",
)


POLLING = r"""
f32 testValue;

i32 mmInput::ReturnStateCaptured() { return WantPoll ? StateCaptured : 0; }

void mmInput::CaptureState(i32 enable)
{
    Flush();
    WantPoll = enable;
    Joy->SetCapture(enable != 0);
}

void mmJoyMan::SetCapture(i32 enable)
{
    for (i32 i = 0; i < NumSticks; ++i)
    {
        auto& stick = Sticks[i];
        if (enable)
        {
            stick.Poll();
            stick.Capture = 1;
            stick.ResetAxisCapture();
        }
        else
            stick.Capture = 0;
    }
}

void mmJoystick::ResetAxisCapture()
{
    Poll();
    XAxis.ResetCapture();
    YAxis.ResetCapture();
    ZAxis.ResetCapture();
    RAxis.ResetCapture();
    Displayf("X CapStart = %f, Y CapStart = %f, Z CapStart = %f", XAxis.CapStart, YAxis.CapStart, ZAxis.CapStart);
}

i32 mmJoystick::inputPrepareDevice()
{
    if (!Device)
        return 0;
    // SDLDInput::GetDeviceState supplies the fixed range directly.
    auto enable = [](mmJaxis& axis) {
        axis.SetRange(2000.f, -2000.f);
        axis.Enabled = true;
    };
    enable(XAxis);
    enable(YAxis);
    if (DevCaps.dwAxes > 2)
    {
        enable(ZAxis);
        enable(RAxis);
    }
    if (DevCaps.dwPOVs)
    {
        PovAxis.SetRange(36000.f, 0);
        PovAxis.Enabled = true;
    }
    SetDeadZone(1.0f);
    DisableAutoCenter();
    return 1;
}

void mmJoystick::PrintDeviceCaps()
{
    Displayf("JOYSTICK DEVICE DESCRIPTION:");
    Displayf("%s", DevInfo.tszInstanceName);
    Displayf("%s", DevInfo.tszProductName);
    Displayf("GUID Product Code = %x", DevInfo.guidProduct.Data1);
    Displayf("Axes = %d, Butons = %d, POVs = %d", DevCaps.dwAxes, DevCaps.dwButtons, DevCaps.dwPOVs);
    Displayf("The Joystick Sub-type returned indicates:");
    switch ((DevInfo.dwDevType >> 8) & 0xff)
    {
        case 2: Displayf("A traditional joystick."); break;
        case 3: Displayf("A joystick optimized for flight simulation."); break;
        case 4: Displayf("A device whose primary purpose is to provide button input."); break;
        case 5: Displayf("A device for yaw control."); break;
        case 6: Displayf("A steering wheel."); break;
        case 7: Displayf("A device that tracks the movement of the user's head"); break;
        default: Displayf("The subtype could not be determined."); break;
    }
    Displayf("Device Caps::Flags indicate device has:");
@CAPS@
}

i32 mmJoyMan::PollJoyButtons()
{
    for (i32 i = 0; i < NumSticks; ++i)
    {
        if (Sticks[i].ButtonFlags)
        {
            i32 button = GetOneButton(Sticks[i].ButtonFlags);
            return button > 0 ? ((i + 1) << MM_POLL_JOY_BUTTON_INDEX_SHIFT) + button : 0;
        }
    }
    return 0;
}

i32 mmJoyMan::PollJoyAxes()
{
    for (i32 i = 0; i < NumSticks; ++i)
        if (Sticks[i].State > 0)
            return (MM_POLL_JOY_AXES_INDEX << i) | Sticks[i].State;
    return 0;
}

i32 mmInput::PollSuperQ()
{
    i32 key = 0;
    for (i32 i = 0; i < 255; ++i)
    {
        if (eqEventHandler::SuperQ->key_states_[i])
        {
            if (key > 0)
                return 0;
            key = i;
        }
    }
    return key;
}

i32 mmInput::PollStates()
{
    static i32 mouse_capture;
    i32 state = PollSuperQ();
    if (state)
        state |= MM_POLL_KEYBOARD;
    CaptureEvent.Key.Type = eqEventType::Keyboard;
    CaptureEvent.Key.Key = state;
    if (state)
        return state;
    const auto buttons = eqEventHandler::SuperQ->buttons_;
    if (buttons && buttons != 3 && !mouse_capture)
        return mouse_capture = MM_POLL_MOUSE | buttons;
    mouse_capture = 0;
    if (InputConfiguration <= 1)
        return 0;
    Joy->Update();
    if ((state = Joy->PollJoyButtons()) != 0)
        Displayf("Poll button: %x", state);
    else
        state = Joy->PollJoyAxes();
    return state ? MM_POLL_JOYSTICK | state : 0;
}

void mmInput::ProcessJoyEvents()
{
    static bool axis_held;
    static f32 axis_time;
    for (i32 i = 0; i < NumControls; ++i)
    {
        auto& dev = IO[i].GetIODev();
        if (dev.IoType != ioType::Event || dev.Device < mmIODevice::Joystick1 || dev.Device > mmIODevice::Joystick4)
            continue;
        const i32 stick = dev.Device - mmIODevice::Joystick1;
        const i32 key = dev.Component;
        if (dev.GetComponentType(dev.Device, key) == ioType::Discrete)
        {
            if (!Joy->GetJoyButton(stick, key))
                dev.State = 0;
            else if ((dev.State & 0x7fffffffu) == 0)
            {
                dev.State = 0x3f800000u; // The original stores 1.0f in the low word.
                PutEventInQueue(i + 1);
            }
        }
        else if (key >= mmJoyInput::XaxisLeft && key <= mmJoyInput::YaxisDown)
        {
            axis_time += Sim()->GetUpdateDelta();
            if (axis_time <= 0.8f)
                continue;
            const bool x = key <= mmJoyInput::XaxisRight;
            const f32 value = Joy->GetJoyAxis(stick, x ? mmJoyInput::Xaxis : mmJoyInput::Yaxis);
            const bool positive = key == mmJoyInput::XaxisLeft || key == mmJoyInput::YaxisUp;
            if (!axis_held && (positive ? value > 0.75f : value < -0.75f))
            {
                PutEventInQueue(i + 1);
                axis_held = true;
                axis_time = 0;
            }
            else if (axis_held)
            {
                axis_held = false;
                axis_time = 0;
            }
        }
    }
}

void mmInput::PollContinuous(mmIO* io)
{
    const auto& dev = io->GetIODev();
    double value = 0;
    if (dev.Device == mmIODevice::Mouse)
    {
        const auto* queue = eqEventHandler::SuperQ;
        const bool x = dev.Component == mmJoyInput::Xaxis;
        if (dxiIsFullScreen())
        {
            auto& previous = x ? MousePrevX : MousePrevY;
            const auto position = x ? queue->GetMouseVirtualX() : queue->GetMouseVirtualY();
            const double center = x ? ScreenCenterX : ScreenCenterY;
            value = (static_cast<double>(position) - previous) / MouseSensitivity;
            if (value < -center || value > center)
            {
                const double limited = std::clamp(value, -center, center);
                const double shifted = previous + (value - limited);
                if (shifted >= -2147483648.0 && shifted <= 2147483647.0)
                    previous = static_cast<i32>(shifted);
                value = limited;
            }
            value *= x ? InvScreenCenterX : InvScreenCenterY;
        }
        else
        {
            value = x ? (static_cast<double>(queue->mouse_x_) - queue->center_x_) * queue->scale_x_ :
                        (static_cast<double>(queue->mouse_y_) - queue->center_y_) * queue->scale_y_;
            value = std::clamp(value, -1.0, 1.0);
        }
    }
    else if (dev.Device >= mmIODevice::Joystick1 && dev.Device <= mmIODevice::Joystick4)
        value = Joy->GetJoyAxis(dev.Device - mmIODevice::Joystick1, dev.Component);
    switch (dev.IoidBits)
    {
        case 1_i64 << IOID_STR:
            if (InputConfiguration != 1)
                SteeringVal = static_cast<f32>(value);
            break;
        case 1_i64 << IOID_THROT:
            // Gamepad allows an analog trigger instead of the default button.
            ThrottleVal = static_cast<f32>(std::clamp(value, 0.0, 1.0));
            break;
        case 1_i64 << IOID_BRAKE:
            testValue = BrakesVal = static_cast<f32>(std::clamp(value, 0.0, 1.0));
            break;
        case 1_i64 << IOID_HAND:
            HandbrakeVal = static_cast<f32>(std::clamp(value, 0.0, 1.0));
            break;
        case 1_i64 << IOID_PAN:
            CamPanVal = static_cast<f32>(std::clamp(value, 0.0, 1.0));
            break;
    }
}

f32 mmInput::GetThrottle() { return SwapThrottle ? GetBrakesVal() : GetThrottleVal(); }

f32 mmInput::GetThrottleVal()
{
    switch (IO[IOID_THROT].GetIODev().IoType)
    {
        case ioType::Discrete: return IsInputPressed(IOID_THROT) ? 1.f : 0.f;
        case ioType::Continuous: return ThrottleVal;
    }
    return 0.f;
}

f32 mmInput::GetHandBrake()
{
    switch (IO[IOID_HAND].GetIODev().IoType)
    {
        case ioType::Discrete: return IsInputPressed(IOID_HAND) ? 1.f : 0.f;
        case ioType::Continuous: return HandbrakeVal;
    }
    return 0.f;
}

namespace {
// FilterDiscreteSteering and FilterGamepadSteering use independent state
// and the same asymmetric slew rate. The original stores the per-frame step
// in a float before testing the higher precision difference.
f32 steerToward(const mmInput& input, f32& current, f32 target)
{
    const bool outward = std::abs(target) >= std::abs(current) && (target < 0) == (current < 0);
    const f32 rate = outward ? input.DiscreteSteeringDeltaOut : input.DiscreteSteeringDeltaIn;
    const f32 step = rate * Sim()->GetUpdateDelta();
    const double diff = static_cast<double>(target) - current;
    if (std::abs(diff) > step)
        current += diff < 0 ? -step : step;
    else
        current = target;
    const double magnitude = std::pow(std::abs(static_cast<double>(current)), input.SteeringExponent);
    return static_cast<f32>(current < 0 ? -magnitude : magnitude);
}
}

f32 mmInput::FilterDiscreteSteering(f32 target)
{
    return steerToward(*this, SteeringVal, target);
}

f32 mmInput::FilterGamepadSteering()
{
    return steerToward(*this, GamepadSteeringVal, SteeringVal);
}

f32 mmInput::GetSteering()
{
    if (SteeringType == 2)
        return InputConfiguration == 3 ? FilterGamepadSteering() : SteeringVal;
    if (SteeringType != 1)
        return 0.f;
    if (IsInputPressed(IOID_STRL))
        return FilterDiscreteSteering(-DiscreteSteeringLimit);
    if (IsInputPressed(IOID_STRR))
        return FilterDiscreteSteering(DiscreteSteeringLimit);
    return FilterDiscreteSteering(0.f);
}

f32 mmInput::GetCamPan()
{
    if (CamPanVal)
        return CamPanVal;
    const bool left = IsInputPressed(IOID_LOKL), right = IsInputPressed(IOID_LOKR);
    if (IsInputPressed(IOID_LOKB))
        return left ? 0.375f : right ? 0.625f : 0.5f;
    if (IsInputPressed(IOID_LOKF))
        return left ? 0.125f : right ? 0.875f : 0.f;
    return left ? 0.25f : right ? 0.75f : 0.f;
}
"""


def _capabilities(assembly):
    start = assembly.index("?PrintDeviceCaps@mmJoystick@@QAEXXZ PROC PUBLIC")
    end = assembly.index("?PrintDeviceCaps@mmJoystick@@QAEXXZ ENDP", start)
    flags = re.findall(r"test b([lh]), ([0-9A-F]+h?)\n    jz \w+\n    push offset (asc_[0-9A-F]+)", assembly[start:end])
    if len(flags) != 11:
        raise ValueError("Unexpected device capability flags")
    strings = dict(re.findall(r"^(asc_645\w+) db '([^']*)',0$", assembly, re.MULTILINE))
    lines = []
    for byte, value, label in flags:
        mask = int(value.rstrip("h"), 16 if value.endswith("h") else 10) << (8 if byte == "h" else 0)
        lines.append(f'    if (DevCaps.dwFlags & {mask:#x}) Displayf("{strings[label]}");')
    return "\n".join(lines)


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != ASSEMBLY_DIGEST:
        raise ValueError("Expected supplied Open1560 assembly")
    return CORE.replace("@ASSIGNMENTS@", _assignments(assembly)) + POLLING.replace("@CAPS@", _capabilities(assembly))
