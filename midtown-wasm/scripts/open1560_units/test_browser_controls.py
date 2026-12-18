"""Memory-only checks for the browser help, controller and external-menu actions."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import browser_controls, input as controls, launcher, test_launcher
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import browser_controls, input as controls, launcher, test_launcher
    from test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"


def check(source):
    TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=TEST_ROOT) as work:
        subprocess.run(["c++", "-std=c++17", "-m32", "-x", "c++", "-", "-O1",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-o", "check"],
                       cwd=work, input=source, text=True, check=True, timeout=30, env=dict(os.environ, TMPDIR=work))
        subprocess.run(["./check"], cwd=work, check=True, timeout=8)


class BrowserControlsTests(unittest.TestCase):
    def test_control_source(self):
        with self.assertRaises(ValueError):
            browser_controls.generate("")
        self.assertLess(controls.SDL_PORT.index("calibrated.apply"), controls.SDL_PORT.index("ApplyDeadZone"))

    @unittest.skipUnless(CODE.is_dir() and shutil.which("c++"), "requires supplied source and multilib")
    def test_live_labels_and_center(self):
        help_body = browser_controls.generate((CODE / "game.asm").read_text())
        help_body = help_body[help_body.index("void mm1DrivingHelp()"):].split("#endif")[0]
        handler = launcher.HOST_UI.split("void ControlSetup::LaunchJoyCpl()", 1)[1]
        handler = "void ControlSetup::LaunchJoyCpl()" + handler.split("void uiNavBar::Minimize()", 1)[0]
        body = re.sub(r'^#include ".*?"$', '', browser_controls.CALIBRATION, flags=re.M)
        indices = "\n".join(line for line in (CODE/"mminput/input.h").read_text().splitlines()
                            if line.startswith(("#define IOID_", "#define IODEV_NUM_CONFIGS ")))
        check(indices + "\n" + PRELUDE + body + help_body + handler + CASES)

    @unittest.skipUnless(CODE.is_dir() and shutil.which("c++"), "requires supplied source and multilib")
    def test_browser_launcher(self):
        fixture = test_launcher.UPDATE_FIXTURE.replace("EXTERNAL(MessageBoxA)", r"""
int mm1BrowserReportsOffline() {std::abort();}
int MessageBoxA(void*,const char* msg,const char* heading,unsigned opts) {
    assert(!opts && Str(heading) == "Multiplayer" && Str(msg).find("Windows") != Str::npos);
    calls+="notice ";
    return 1;
}
int MessageBoxA(void*,const char*,int,unsigned) {std::abort();}
""")
        cases = test_launcher.UPDATE_CASES.replace('    assert(pick(IDM_MAIN,100,', r"""
    assert(pick(IDM_NET_SELECT,108,"notice clear ")==IDM_NET_SELECT);
    assert(!ActiveFlag && !NETMGR.lobby && !NETMGR.session && !mgr.dialog && !app.NeedsRefresh);
    assert(pick(IDM_MAIN,100,""")
        ids = re.search(r"enum\n\{[^}]*\};", (CODE / "mmwidget/menu.h").read_text()).group()
        generated = launcher.generate((CODE/"game.asm").read_text())
        update = generated[generated.index("void mmInterface::Update()"):generated.index("void MenuManager::Init(i32")]
        check(ids + fixture + "\n#define __EMSCRIPTEN__ 1\n" + update + cases)

    @unittest.skipUnless(shutil.which("node"), "requires Node")
    def test_advisory(self):
        js = browser_controls.HELP.split("EM_JS(int, mm1BrowserReportsOffline, (), {")[1].split("});")[0]
        code = "function offline(navigator) {" + js + "}\n" + """
for (const status of [undefined, {}, {onLine:true}, {onLine:null}])
    if (offline(status) !== 0) throw Error("unsupported or online host");
if (offline({onLine:false}) !== 1) throw Error("missed offline report");
"""
        subprocess.run(["node", "-e", code], check=True, timeout=5)


PRELUDE = r"""
#include <cassert>
#include <cstring>
#include <cstdio>
#include <string>
#include <vector>
#include <algorithm>

#define __EMSCRIPTEN__ 1
#define ARTS_STDCALL
using i32=int;
using u32=unsigned;
using usize=std::size_t;
using SDL_JoystickID=unsigned;
struct HWND__;
struct SDL_Gamepad {unsigned id=57; bool connected=true; int x=0,y=0;} pad;
enum {SDL_GAMEPAD_AXIS_LEFTX, SDL_GAMEPAD_AXIS_LEFTY};
struct DIJOYSTATE {int lX,lY,lZ=123;};
struct Gamepads {SDL_Gamepad* Active() {return &pad;}} collection;
struct Device {Gamepads* Gamepad=&collection;} device;
struct Stick {struct Device* Device=&device;} stick;
struct Joy {int NumSticks=1; Stick* Sticks=&stick;} joy;
struct Name {const char* text; const char* get() const {return text;}};
struct Binding {
    struct Name Name;
    bool Enabled;
    const char* key;
    void GetDescription(char* buf, usize n) {std::snprintf(buf,n,"%s",key);}
} assignments[IOID_COUNT] {};
struct Input {
    struct Joy* Joy=&joy;
    Binding* IO=assignments;
    int NumControls=IOID_COUNT;
} input;
Input* GameInput(){return &input;}
bool IODev=true;
int InputConfiguration=1;
int ticks,updates,changeAt,lostAt,moveAt,pumps;
bool cancel=false;
std::vector<std::string> alerts;
extern "C" int MessageBoxA(HWND__* parent,const char* message,const char* title,u32 options){
    assert(!parent && !options && title && *title);
    alerts.emplace_back(message); return !cancel;
}
namespace Timer { void Sleep(int millis){assert(millis==16); ++ticks;} }
void SDL_UpdateGamepads(){
    ++updates;
    if (ticks == changeAt) ++pad.id;
    if (ticks == lostAt) pad.connected=false;
    if (ticks == moveAt) pad.x+=2000;
}
bool SDL_GamepadConnected(SDL_Gamepad* p){return p->connected;}
SDL_JoystickID SDL_GetGamepadID(SDL_Gamepad* p){return p->id;}
int SDL_GetGamepadAxis(SDL_Gamepad* p,int axis){return axis ? p->y : p->x;}
struct ControlSetup {void LaunchJoyCpl();};
struct MenuManager {void Help();};
struct eqEventHandler {
    static eqEventHandler* SuperQ;
    void Update(int n){assert(!n); ++pumps;}
} queue;
eqEventHandler* eqEventHandler::SuperQ=&queue;
"""

CASES = r"""
int main()
{
    MenuManager menu;
    assignments[IOID_STRL] = {{"Left"},true,"A"};
    assignments[IOID_STRR] = {{"Right"},true,"D"};
    assignments[IOID_CAM] = {{"Camera"},true,""};
    assignments[IOID_STR] = {{"Steering"},false,"disabled"};
    menu.Help();
    assert(alerts.back().find("Left    A\nRight    D\n")!=std::string::npos);
    assert(alerts.back().find("disabled")==std::string::npos);
    assert(alerts.back().find("Camera    Unassigned")!=std::string::npos);
    assignments[IOID_STRL].key="key%new";
    menu.Help();
    assert(alerts.back().find("key%new")!=std::string::npos);
    InputConfiguration=-1;
    menu.Help();
    assert(alerts.back().find("Choose a driver")!=std::string::npos);
    InputConfiguration=2;
    ControlSetup controller;
    joy.NumSticks=0;
    controller.LaunchJoyCpl();
    assert(!calibrated.id && !ticks && pumps==1 && alerts.back().find("Connect")!=std::string::npos);
    joy.NumSticks=1;
    cancel=true;
    controller.LaunchJoyCpl();
    assert(!ticks && !calibrated.id);
    cancel=false;
    pad.x=2048; pad.y=-4096;
    controller.LaunchJoyCpl();
    assert(ticks==12 && updates==12 && calibrated.id==57 && calibrated.x==125 && calibrated.y==-250);
    DIJOYSTATE state {125,-250};
    calibrated.apply(9,state);
    assert(state.lX==125 && state.lY==-250);
    calibrated.apply(57,state);
    assert(!state.lX && !state.lY && state.lZ==123);
    for (int center : {-500,-250,0,125,500}) {
        int prev=-2000;
        assert(StickCenter::correct(-2000,center)==-2000 && StickCenter::correct(2000,center)==2000);
        for(int sample=-2000;sample<=2000;++sample) {
            int current=StickCenter::correct(sample,center);
            assert(current>=prev && current<=2000 && (sample!=center || current==0));
            prev=current;
        }
    }
    moveAt=ticks+2;
    controller.LaunchJoyCpl();
    assert(calibrated.x==125 && alerts.back().find("moved")!=std::string::npos);
    pad.x=25000;
    controller.LaunchJoyCpl();
    assert(calibrated.x==125 && alerts.back().find("moved")!=std::string::npos);
    pad.x=-3000;
    changeAt=ticks+4;
    controller.LaunchJoyCpl();
    assert(pad.id==58 && calibrated.id==57);
    lostAt=ticks+2;
    controller.LaunchJoyCpl();
    assert(!pad.connected && calibrated.id==57 && calibrated.x==125);
}
"""

if __name__ == "__main__":
    unittest.main()
