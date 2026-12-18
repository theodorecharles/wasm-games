"""Offline Open1560 feedback checks with a memory-only DirectInput recorder."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import force_feedback as unit, input as controls
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import force_feedback as unit
    import input as controls
    from test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"
AUDIT = TEST_ROOT / "force-feedback"


class GuardTests(unittest.TestCase):
    def test_reject_unpinned_assembly(self):
        with self.assertRaises(ValueError):
            unit.generate("?DoingFF@mmInput@@QAEHXZ PROC PUBLIC")


@unittest.skipUnless((CODE / "game.asm").is_file(), "requires pinned local Open1560")
class FeedbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpp = unit.generate((CODE / "game.asm").read_text())

    def test_backend_contract(self):
        name = "pcwindis/sdldinput.cpp"
        sdl = controls.PORTS[name][1]((CODE / name).read_text())
        self.assertIn("if (type != DIEFT_PERIODIC)\n        return DIERR_UNSUPPORTED;", sdl)
        self.assertIn("std::memcmp(&guid, &GUID_Sine", sdl)
        self.assertLess(sdl.index("state->lY = get_axis("), sdl.index("ApplyDeadZone(output);"))
        self.assertEqual(sdl.count("ApplyDeadZone(output);"), 1)
        self.assertNotIn("SDL_", self.cpp)
        self.assertNotIn("@DIAGNOSTICS@", self.cpp)
        self.assertEqual(self.cpp.count('Errorf("%s", '), 36)
        self.assertIn("couldn't allocate sufficient memory", self.cpp)

    @unittest.skipUnless(shutil.which("c++"), "requires a host C++ compiler")
    def test_synthetic_effects_and_axes(self):
        # Compile the supplied condition declarations and base class in memory.
        # No SDL runtime, OS input device or game process is used.
        def strip_includes(text):
            return re.sub(r"^#(?:include|pragma once).*", "", text, flags=re.M)

        def original(name):
            path = "mminput/" + name
            text = (CODE / path).read_text()
            if path in controls.PORTS:
                text = controls.PORTS[path][1](text)
            return strip_includes(text)

        enum = controls.SDL_PORT
        enum = enum[enum.index("HRESULT IDirectInputDevice2A::EnumEffects"):
                    enum.index("HRESULT IDirectInputDevice2A::CreateEffect")]
        enum = enum.replace("if (type != DIEFT_PERIODIC)",
                            "if (withConditions && type == 4) return DI_OK;\n    if (type != DIEFT_PERIODIC)")
        stop = original("joystick.cpp")
        stop = stop[stop.index("void mmJoystick::InputStopEffect()"):stop.index("ulong mmJoystick::Poll()")]
        cpp = (TYPES + strip_includes(controls.INPUT_TYPES) + original("effect.h") + original("effect.cpp") +
               original("friction.h") + original("spring.h") + original("joyman.h") + FIXTURE +
               stop + enum + strip_includes(self.cpp) + MAIN)
        AUDIT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=AUDIT) as temp:
            binary = Path(temp) / "feedback"
            subprocess.run(["c++", "-std=c++17", "-O0", "-Wall", "-Wextra", "-Werror",
                            "-x", "c++", "-", "-o", str(binary)], check=True, input=cpp, text=True,
                           cwd=temp, timeout=60)
            subprocess.run([str(binary)], check=True, cwd=temp, timeout=10)


TYPES = r"""
#include <cassert>
#include <cmath>
#include <algorithm>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <string>
#include <vector>
#define ARTS_EXPORT
#define ARTS_IMPORT
#define ARTS_STANDALONE
#define ARTS_STDCALL
#define check_size(...)
#define define_dummy_symbol(...)
using u8 = std::uint8_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
using i32 = std::int32_t;
using b32 = i32;
using ilong = i32;
using f32 = float;
template<class T> using Ptr = std::unique_ptr<T>;
struct GUID { u32 Data1; u16 Data2, Data3; u8 Data4[8]; };
class ioGamepad {};
class ioRumbleEffect {};
std::vector<std::string> errors;
void Errorf(const char* fmt, ...)
{
    char message[1024];
    va_list args;
    va_start(args, fmt);
    std::vsnprintf(message, sizeof(message), fmt, args);
    va_end(args);
    errors.emplace_back(message);
}
void Displayf(const char*, ...) {}
"""

FIXTURE = r"""
constexpr i32 MM_FF_FRICTION=0, MM_FF_COLLIDE=1, MM_FF_ROAD=2, MM_FF_SPRING=3;
enum class mmInputType { Joystick=2, Wheel2Axis=4 };
struct { i32 EnableFF; } MMSTATE;
i32 InputConfiguration;
class mmJoystick {
public:
    IDirectInputDevice2A* Device{};
    b32 HasFF{};
    Ptr<mmEffectFF> SpringFF, FrictionFF, RoadFF, CollideFF;
    i32 SetDeadZone(f32);
    i32 DisableAutoCenter();
    mmEffectFF* GetFFEffect(i32);
    void InputStopEffect();
};
struct mmInput {
    mmJoyMan* Joy{};
    i32 HasForceFeedback{}, UseForceFeedback{};
    f32 ForceFeedbackScale{};
    i32 DoingFF();
    i32 FFPlay(i32);
    i32 FFStop(i32);
    i32 FFSetValues(i32, f32, f32);
    i32 FFIsPlaying(i32);
    i32 ToggleFFEnabled(i32);
    void StopAllFF();
};
mmInput input;
mmInput* GameInput() { return &input; }
bool withConditions=false;
HRESULT createResult=DI_OK, startResult=DI_OK, stopResult=DI_OK, assignResult=DI_OK;
int created=0, released=0, starts=0, stops=0, sets=0;
u32 guidId=0;
DICONDITION assigned{};
HRESULT IDirectInputDevice2A::CreateEffect(const GUID& guid, const DIEFFECT* p, IDirectInputEffect** out, void*)
{
    ++created;
    guidId=guid.Data1;
    assert(withConditions && p && p->dwSize==sizeof(*p));
    assert(p->dwDuration==INFINITE && p->dwTriggerButton==DIEB_NOTRIGGER);
    assert(p->cAxes==1 && p->rgdwAxes[0]==DIJOFS_X && p->rglDirection[0]==0);
    if(guid.Data1==0x13541C2A) assert(p->rgdwAxes[1]==DIJOFS_Y);
    assert(p->dwFlags==(DIEFF_CARTESIAN|DIEFF_OBJECTOFFSETS) && p->dwGain==10000);
    auto c=static_cast<const DICONDITION*>(p->lpvTypeSpecificParams);
    assert(c && p->cbTypeSpecificParams==sizeof(*c));
    assert(!c->lOffset && !c->lPositiveCoefficient && !c->lNegativeCoefficient && !c->lDeadBand);
    assert(c->dwPositiveSaturation==10000 && c->dwNegativeSaturation==0u-10000u);
    *out=FAILED(createResult)?nullptr:new IDirectInputEffect{};
    return createResult;
}
HRESULT IDirectInputEffect::SetParameters(const DIEFFECT* p,DWORD flags)
{
    ++sets;
    assert(flags==DIEP_TYPESPECIFICPARAMS && p->dwSize==sizeof(*p));
    assert(!p->dwFlags && !p->dwGain && !p->cAxes && p->cbTypeSpecificParams==sizeof(assigned));
    assigned=*static_cast<const DICONDITION*>(p->lpvTypeSpecificParams);
    assert(assigned.dwPositiveSaturation==10000 && assigned.dwNegativeSaturation==10000);
    assert(assigned.lPositiveCoefficient==assigned.lNegativeCoefficient);
    return assignResult;
}
HRESULT IDirectInputEffect::Start(DWORD count,DWORD flags)
{
    assert(count==1 && flags==0);
    ++starts;
    return startResult;
}
HRESULT IDirectInputEffect::Stop() { ++stops; return stopResult; }
void IDirectInputEffect::Release() { ++released; delete this; }
"""

MAIN = r"""
int main()
{
    IDirectInputDevice2A device{};
    mmJoystick stick;
    assert(!stick.SetDeadZone(.1f));
    stick.Device=&device;
    assert(!stick.DisableAutoCenter());
    assert(device.SetProperty(9,0,0,0)==DIERR_UNSUPPORTED);
    assert(device.SetProperty(5,2,1,100)==DIERR_INVALIDPARAM);
    assert(device.SetProperty(5,0,0,100)==DIERR_INVALIDPARAM);
    assert(device.SetProperty(5,0,1,10001)==DIERR_INVALIDPARAM);
    assert(stick.SetDeadZone(.1f));
    assert(device.DeadZone[0]==1000 && device.DeadZone[1]==1000);
    assert(!stick.SetDeadZone(-.1f) && !stick.SetDeadZone(1.1f) && !stick.SetDeadZone(NAN));
    DIJOYSTATE axes{};
    axes.lX=200; axes.lY=-199; axes.lRx=18; axes.lZ=7;
    device.ApplyDeadZone(axes);
    assert(!axes.lX && !axes.lY && axes.lZ==7 && axes.lRx==18);
    axes.lX=-1100; axes.lY=1100; device.ApplyDeadZone(axes);
    assert(axes.lX==-1000 && axes.lY==1000);
    axes.lX=-2000; axes.lY=2000; device.ApplyDeadZone(axes);
    assert(axes.lX==-2000 && axes.lY==2000);
    assert(stick.SetDeadZone(1)); device.ApplyDeadZone(axes); assert(!axes.lX && !axes.lY);
    assert(stick.SetDeadZone(0)); axes.lX=-72; axes.lY=1; device.ApplyDeadZone(axes);
    assert(axes.lX==-72 && axes.lY==1);
    mmJoyMan joy;
    input.Joy=&joy; input.HasForceFeedback=1; MMSTATE.EnableFF=1;
    for(InputConfiguration=0;InputConfiguration<6;++InputConfiguration)
        assert(input.DoingFF()==(InputConfiguration==2 || InputConfiguration==4));
    InputConfiguration=2; MMSTATE.EnableFF=0; assert(!input.DoingFF());
    MMSTATE.EnableFF=1; input.HasForceFeedback=0; assert(!input.DoingFF());
    input.HasForceFeedback=1; input.UseForceFeedback=1;
    assert(!input.FFPlay(0)); input.StopAllFF();
    joy.Sticks=&stick;joy.NumSticks=1;
    stick.FrictionFF.reset(new mmFrictionFF());
    stick.SpringFF.reset(new mmSpringFF());
    stick.RoadFF.reset(new mmSpringFF());
    stick.CollideFF.reset(new mmFrictionFF());
    assert(!joy.GetFFEffect(0)); stick.HasFF=1;
    assert(joy.GetFFEffect(0)==stick.FrictionFF.get());
    assert(joy.GetFFEffect(1)==stick.CollideFF.get());
    assert(joy.GetFFEffect(2)==stick.RoadFF.get());
    assert(joy.GetFFEffect(3)==stick.SpringFF.get());
    assert(!input.FFPlay(-1) && !input.FFSetValues(4,1,1));
    for(i32 id : {0,3}) {
        assert(!joy.GetFFEffect(id)->Init(&device));
        assert(!input.ToggleFFEnabled(id) && !input.FFPlay(id));
        assert(!input.FFSetValues(id,.75f,0) && !input.FFIsPlaying(id));
    }
    assert(!created && !sets && !starts);
    withConditions=true;
    assert(stick.FrictionFF->Init(&device) && guidId==0x13541C2A);
    assert(stick.SpringFF->Init(&device) && guidId==0x13541C27);
    input.ForceFeedbackScale=0;
    assert(input.FFPlay(0) && input.FFIsPlaying(0));
    assert(!input.FFPlay(3) && !input.FFSetValues(3,1,0));
    assert(input.FFSetValues(0,.75f,-25) && assigned.lPositiveCoefficient==7500);
    assert(input.FFSetValues(0,2,1) && assigned.lPositiveCoefficient==10000);
    assert(input.FFSetValues(0,-1,1) && assigned.lPositiveCoefficient==0);
    assert(!input.FFSetValues(0,NAN,1));
    input.ForceFeedbackScale=.5f;
    assert(input.FFSetValues(3,.75f,12) && assigned.lPositiveCoefficient==3750);
    assert(input.FFPlay(3) && input.FFIsPlaying(3));
    input.UseForceFeedback=0;
    assert(!input.FFPlay(3) && !input.FFStop(3) && !input.FFSetValues(3,.1f,1));
    assert(!input.FFIsPlaying(3) && joy.FFIsPlaying(3));
    input.StopAllFF();
    assert(stops==2 && !joy.FFIsPlaying(0) && !joy.FFIsPlaying(3));
    input.UseForceFeedback=1;
    assert(!input.ToggleFFEnabled(3) && !input.FFPlay(3) && input.ToggleFFEnabled(3));
    startResult=DIERR_INVALIDPARAM;
    assert(!input.FFPlay(0) && !input.FFPlay(3) && !input.FFIsPlaying(3));
    startResult=DI_OK;
    assert(input.FFPlay(0) && input.FFPlay(3));
    stopResult=DIERR_UNSUPPORTED;
    assert(!input.FFStop(0) && !input.FFIsPlaying(0));
    assert(!input.FFStop(3) && input.FFIsPlaying(3));
    stopResult=DI_OK;
    assignResult=DIERR_INVALIDPARAM;
    assert(!input.FFSetValues(0,1,0) && !input.FFSetValues(3,1,0));
    createResult=DIERR_INVALIDPARAM;
    assert(!stick.SpringFF->Init(&device) && released==1 && !input.FFPlay(3));
    errors.clear(); DecodeDIErrorMFlag(1); assert(errors.size()==3);
    DecodeDIErrorMFlag(DIERR_UNSUPPORTED);
    assert(errors.back().find("not supported")!=std::string::npos);
    DecodeDIErrorMFlag(77);assert(errors.back()=="Unknown Error");
}
mmJoyMan::mmJoyMan() = default;
mmJoyMan::~mmJoyMan() = default;
"""


if __name__ == "__main__":
    unittest.main()
