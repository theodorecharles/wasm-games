"""Offline Open1560 UI startup checks with no device, asset or live session."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import launcher, menus
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import launcher, menus
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"


class Guards(unittest.TestCase):
    def test_reject_incomplete(self):
        with self.assertRaises(ValueError):
            launcher.generate("??0mmInterface@@QAE@XZ PROC PUBLIC")


@unittest.skipUnless((CODE / "game.asm").is_file(), "requires pinned Open1560 source")
class LauncherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        asm = (CODE / "game.asm").read_text()
        cls.cpp = launcher.generate(asm)
        cls.update = asm.split("?Update@mmInterface@@UAEXXZ PROC PUBLIC", 1)[1].split(
            "?Update@mmInterface@@UAEXXZ ENDP", 1)[0]
        cls.orig = asm.split("??0mmInterface@@QAE@XZ PROC PUBLIC", 1)[1].split(
            "??0mmInterface@@QAE@XZ ENDP", 1)[0]
        cls.init = cls.cpp[cls.cpp.index("char defcarname"):cls.cpp.index("void UIMenu::SetFocusWidget(")]

    def test_sources(self):
        for rel in launcher.SOURCES:
            self.assertTrue((CODE / rel).is_file())
        for rel, (digest, patch) in launcher.PORTS.items():
            source = (CODE / rel).read_text()
            self.assertEqual(hashlib.sha256(source.encode()).hexdigest(), digest)
            self.assertNotEqual(patch(source), source)
            with self.assertRaises(ValueError):
                patch("")
        self.assertNotIn("$asc_", self.cpp)

    def test_menu_order_and_callbacks(self):
        order = re.findall(r"call \?\?0(\w+)@@", self.orig)
        order = order[order.index("MenuManager"):]
        self.assertEqual(re.findall(r"\bnew (\w+)\(", self.init), [x for x in order if x != "Callback"])
        names = re.findall(r"push offset \?(\w+)@mmInterface@@", self.orig)
        self.assertEqual(re.findall(r"\[this\] \{ (\w+)\(", self.init), names)
        self.assertEqual(len(names), 12)
        self.assertEqual(self.init.count("->AssignBackground("), self.orig.count("call ?AssignBackground@"))
        self.assertEqual(self.init.count("->Init(10"), self.orig.count("call ?Init@Dialog_Message"))
        ids = dict(re.findall(r"^\s*(ID[DM]_\w+) = (\d+),", (CODE / "mmwidget/menu.h").read_text(), re.M))
        registered = [int(ids[x]) for x in re.findall(r"new \w+\((ID[DM]_\w+)", self.init)]
        self.assertEqual(registered, [1,34,6,8,9,7,10,2,4,3,5,11,12,13,14,21,16,17,18,19,20,
                                      23,24,22,25,27,28,29,32,33,30,26,31,35])

    @unittest.skipUnless(shutil.which("c++"), "requires a native C++ compiler")
    def test_cached_playback(self):
        self.assertEqual(self.orig.count("[?MMSTATE@@3UmmStatePack@@A+21Eh]"), 1)
        self.assertEqual(re.findall(r"call \?(\w+)@AudManager@@", self.orig), ["AssignCDVolume", "PlayCDTrack"])
        self.assertEqual(self.cpp.count("HasMidtownCD"), 1)
        self.assertEqual(self.cpp.count("AudMgr()->"), 2)
        block = self.init[self.init.index("    const i32 device"):self.init.index("    ReportTimeAlloc(3.0f)")]
        self.compile_and_run(PLAYBACK + block + PLAYBACK_CASES)

    @unittest.skipUnless(shutil.which("c++"), "requires a native C++ compiler")
    def test_driver_and_localization(self):
        driver = self.cpp[self.cpp.index("void DriverMenu::AddPlayer("):self.cpp.index("void DriverMenu::DisplayDriverInfo(")]
        controller = self.cpp[self.cpp.index("char* MenuManager::GetControllerName("):self.cpp.index("DriverMenu::DriverMenu(")]
        locale = self.cpp[self.cpp.index("LocString* AngelReadKeyString("):]
        self.compile_and_run(DRIVER_TEST + menus.SAVE_NAME + controller + driver + locale + DRIVER_CASES, True)

    @unittest.skipUnless(shutil.which("c++"), "requires a native C++ compiler")
    def test_layout_reports(self):
        report = self.cpp[self.cpp.index("namespace {\nPtr<Stream> OpenLayoutReport"):
                          self.cpp.index("LocString* AngelReadKeyString(")]
        self.compile_and_run(LAYOUT + menus.SAVE_NAME + report + LAYOUT_CASES, True)

    @unittest.skipUnless(shutil.which("c++"), "requires a native C++ compiler")
    def test_navigation(self):
        focus = self.cpp[self.cpp.index("void UIMenu::SetFocusWidget("):
                         self.cpp.index("char* MenuManager::GetControllerName(")]
        nav = self.cpp[self.cpp.index("uiNavBar::uiNavBar("):
                       self.cpp.index("namespace {\nPtr<Stream> OpenLayoutReport")]
        self.compile_and_run(NAV_TEST + focus + nav + NAV_CASES)

    @unittest.skipUnless(shutil.which("c++"), "requires a native C++ compiler")
    def test_pointer_palette_and_sound_registration(self):
        code = self.cpp[self.cpp.index("void MenuManager::AllocateMenuSwitchAudio("):
                        self.cpp.index("// The original Win32 window")]
        self.compile_and_run(INPUT_FIXTURE + code + INPUT_CASES)

    def test_help_platform_boundary(self):
        # No process, device or window service is called during this test.
        body = self.cpp.split("void MenuManager::Help()", 1)[1].split("\n}", 1)[0]
        self.assertIn("StartMenuWatcher(sym_705990, HelpWatcher);", body)
        self.assertEqual(body.count("SuperQ->Update(0)"), 2)
        self.assertIn("::SetFocus(hwndMain)", body)
        self.assertIn("GetAsyncKeyState(EQ_VK_CONTROL)", body)
        self.assertIn("ARTS_IMPORT ulong ARTS_STDCALL HelpWatcher(void*);", self.cpp)

    @unittest.skipUnless(shutil.which("c++"), "requires a native C++ compiler")
    def test_watcher_handoff(self):
        handoff = self.cpp[self.cpp.index("#if !defined(__EMSCRIPTEN__)\nnamespace {\nvoid StartMenuWatcher("):
                           self.cpp.index("void MenuManager::Help(")]
        self.assertIn("ARTS_IMPORT ulong ARTS_STDCALL CalibrateWatcher(void*);", self.cpp)
        self.compile_and_run(WATCHER + handoff + WATCHER_CASES)

    def test_update_call_coverage(self):
        owner = set(re.findall(r"call \?(\w+)", self.update))
        self.assertEqual(len(owner), 76)
        staged = set(re.findall(r"\b(\w+)\(", launcher.UPDATE))
        self.assertFalse(owner - staged)
        self.assertNotIn("HasMidtownCD", launcher.UPDATE)
        self.assertNotIn("AudMgr()", launcher.UPDATE)

    @unittest.skipUnless(shutil.which("c++"), "requires a native C++ compiler")
    def test_local_update(self):
        header = (CODE / "mmwidget/menu.h").read_text()
        ids = re.search(r"enum\n\{[^}]*\};", header).group()
        body = self.cpp[self.cpp.index("void mmInterface::Update()"):
                        self.cpp.index("void MenuManager::Init(i32")]
        self.compile_and_run(ids + UPDATE_FIXTURE + body + UPDATE_CASES)

    @staticmethod
    def compile_and_run(source, use_owner=False):
        root = TEST_ROOT / "launcher"
        root.mkdir(parents=True, exist_ok=True)
        flags = ["c++", "-std=c++17"]
        if use_owner:
            flags += ["-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-include", "cstring",
                      "-include", "string", "-include", "string_view", "-include", str(CODE / "arts_pch.h"),
                      "-I" + str(CODE), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                      "-I" + str(ENGINE_ROOT / "vendor/mem")]
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            subprocess.run(flags + ["-x", "c++", "-", "-o", "check"], input=source, text=True,
                           cwd=tmp, env=dict(os.environ, TMPDIR=tmp), check=True, timeout=30)
            subprocess.run(["./check"], cwd=tmp, check=True, timeout=5, stdout=subprocess.PIPE)


WATCHER = r"""
#include <cassert>
#include <cstdlib>
#include <string>
#define ARTS_STDCALL
struct ControlSetup { void LaunchJoyCpl(); };
static int active, replacement, ticket, hwndMain = 5;
static void* volatile sym_7058B4;
static bool refuseStop, refuseStart, replace;
static std::string calls;
// A recorder of requested actions. The watcher must never run.
ulong CalibrateWatcher(void*) { std::abort(); }
void Errorf(const char*) { calls += '!'; }
bool TerminateProcess(void* process, unsigned code) {
    assert(process == &active && code == 0); calls += 'T';
    return !refuseStop;
}
namespace Timer {
void Sleep(unsigned millis) {
    assert(millis == 100); calls += 'W';
    sym_7058B4 = replace ? &replacement : nullptr;
}
}
void* CreateThread(void* opt, unsigned n, ulong (*func)(void*), void* arg, unsigned flags, ulong* id) {
    assert(!opt && !n && func == CalibrateWatcher && !arg && !flags && id);
    calls += 'C';
    return refuseStart ? nullptr : &ticket;
}
void CloseHandle(void* thread) { assert(thread == &ticket); calls += 'R'; }
void ShowWindow(int window, int command) { assert(window == hwndMain && command == 6); calls += 'M'; }
void SetActiveWindow(int window) { assert(window == hwndMain); calls += 'A'; }
void SetFocus(int window) { assert(window == hwndMain); calls += 'F'; }
void Displayf(const char*) { calls += 'D'; }
struct eqEventHandler {
    static eqEventHandler* SuperQ;
    void Update(int mode) { assert(!mode); calls += 'U'; }
} queue;
eqEventHandler* eqEventHandler::SuperQ = &queue;
"""

WATCHER_CASES = r"""
int main()
{
    ControlSetup menu;
    auto run = [&](void* initial, const char* expected) {
        sym_7058B4 = initial;
        calls.clear();
        menu.LaunchJoyCpl();
        assert(calls == std::string(expected) + "DUAFD");
    };
    run(nullptr, "CRM");
    run(&active, "TWCRM");
    refuseStop = true;
    run(&active, "T!");
    assert(sym_7058B4 == &active);
    refuseStop = false;
    replace = true;
    run(&active, "TW");
    assert(sym_7058B4 == &replacement);
    refuseStart = true;
    run(nullptr, "C!");
}
"""

PLAYBACK = r"""
#include <cassert>
#include <cstring>
#include <string>
using i32 = int;
std::string calls;
struct {
    char AudDeviceName[80] = "saved";
    bool HasMidtownCD = false;
    float CDVolume = 0.3125f;
} MMSTATE;
struct Options {
    int device = -1;
    const char* name = "current";
    int FindDevice(const char* value) { assert(value == MMSTATE.AudDeviceName); return device; }
    void SetDevice(int value) { assert(value == device); calls += "select "; }
    const char* GetCurrentDeviceName() { calls += "get "; return name; }
    void ResetCDMusic() { calls += "music "; }
    void ResetSoundFX() { calls += "effects "; }
    void ResetSoundQuality() { calls += "quality "; }
    void ResetStereo() { calls += "stereo "; }
    void ResetCommentary() { calls += "commentary "; }
} options, *MenuAudioOptions = &options;
struct Recorder {
    void AssignCDVolume(float value) { assert(value == MMSTATE.CDVolume); calls += "volume "; }
    void PlayCDTrack(int track, int repeat) { assert(track == 3 && repeat == 1); calls += "play "; }
} recorder;
Recorder* AudMgr() { return &recorder; }
void ReportTimeAlloc(float time) { assert(time == 2.6f); calls += "time "; }
void InitLobby() { calls += "lobby"; }
void arts_strcpy(char* out, const char* value) { std::strcpy(out, value); }
void drive() {
"""

PLAYBACK_CASES = r"""
}
int main() {
    drive();
    assert(calls == "get music effects quality stereo commentary time lobby");
    assert(!std::strcmp(MMSTATE.AudDeviceName, "current"));
    calls.clear();
    options.device = 2;
    MMSTATE.HasMidtownCD = true;
    drive();
    assert(calls == "select music effects quality stereo commentary time volume play lobby");
    assert(MMSTATE.HasMidtownCD);
    calls.clear();
    options.device = -1;
    options.name = nullptr;
    MMSTATE.HasMidtownCD = false;
    drive();
    assert(calls == "get music effects quality stereo commentary time lobby");
    assert(!std::strcmp(MMSTATE.AudDeviceName, "current"));
}
"""

DRIVER_TEST = r"""
#include <cassert>
#include <cstdio>
#include "data7/str.h"
#include "localize/localize.h"
#define X(ID, VALUE) const char LOC_STR_VAR(ID)[] {u8##VALUE};
#include "localize/lang_english.h"
#undef X
LocString* AngelReadString(u32 id) {
    switch(id) {
#define X(ID, VALUE) case ID: return LOC_STRING(ID);
#include "localize/lang_english.h"
#undef X
    }
    assert(false);
    return nullptr;
}
int ConvertDItoString(int key, char* buffer, int length) {
    assert(length == 64);
    std::snprintf(buffer, length, "test-%d", key);
    return true;
}
struct mmCityInfo {
    int BlitzCount = 1, CheckpointCount = 0, CircuitCount = 2;
    string BlitzNames = "east", CheckpointNames = "xyz", CircuitNames = "first|second";
} city;
struct Cities { mmCityInfo* GetCurrentCity(){ return &city; } } cities;
Cities* CityList() { return &cities; }
struct MenuManager {
    string string64, string6C, string74, string7C, string84, string8C, string94, string9C, stringA4, stringAC;
    string controller_names_;
    char* GetControllerName(int);
    void InitGlobalStrings();
    void LoadRaceNames();
};
struct CallbackStub { int times=0; void Call() { ++times; } };
struct Dropdown {
    std::string shown;
    void AssignString(string list) { shown = list.get(); }
};
struct DriverMenu {
    Dropdown* dropdown_;
    string names_;
    CallbackStub on_pick_, on_delete_;
    int selected_ = 0, count_ = 0;
    void AddPlayer(char*);
    void RemoveAllPlayers();
    void RemovePlayer(char*);
    void SetPlayerPick(int);
    void TDPickCB();
    void DeleteCB();
};
"""

DRIVER_CASES = r"""
int main() {
    DriverMenu menu;
    Dropdown dropdown;
    menu.dropdown_ = &dropdown;
    char a[] = "A", b[] = "B", c[] = "C", missing[] = "absent";
    menu.AddPlayer(a); menu.AddPlayer(b); menu.AddPlayer(c);
    assert(menu.selected_ == 2 && dropdown.shown == "A|B|C");
    menu.RemovePlayer(missing);
    assert(menu.count_ == 3 && dropdown.shown == "A|B|C");
    menu.RemovePlayer(b);
    assert(menu.selected_ == 1 && dropdown.shown == "A|C");
    menu.SetPlayerPick(0);
    menu.RemovePlayer(a);
    assert(menu.selected_ == 0 && dropdown.shown == "C");
    menu.RemovePlayer(c);
    assert(!menu.count_ && dropdown.shown.empty());
    menu.AddPlayer(a); menu.AddPlayer(c); menu.RemoveAllPlayers(); menu.AddPlayer(b);
    assert(menu.count_ == 1 && dropdown.shown == "B");
    menu.TDPickCB(); menu.DeleteCB();
    assert(menu.on_pick_.times == 1 && menu.on_delete_.times == 1);
    MenuManager labels;
    labels.InitGlobalStrings();
    assert(!std::strcmp(labels.GetControllerName(0), LOC_STR(MM_IDS_488)));
    assert(!std::strcmp(labels.GetControllerName(4), LOC_STR(MM_IDS_492)));
    assert(labels.string74.NumSubStrings() == 3 && labels.string6C.NumSubStrings() == 4);
    assert(labels.string8C.NumSubStrings() == 8 && labels.string94.NumSubStrings() == 10);
    assert(labels.stringAC.NumSubStrings() == 4 && labels.string84.NumSubStrings() == 5);
    assert(!std::strcmp(labels.string9C.get(), "first|second"));
    assert(!std::strcmp(labels.stringA4.get(), "east") && !labels.string7C.get()[0]);
    city.CheckpointCount = 1;
    labels.LoadRaceNames();
    assert(!std::strcmp(labels.string7C.get(), "xyz"));
    assert(!std::strcmp(AngelReadKeyString(42)->Text, "test-42"));
}
"""


LAYOUT = r"""
#include <cassert>
#include <cstdio>
#include <vector>
#include "data7/str.h"
#include "localize/localize.h"
struct uiWidget {
    const char* Label;
    float X, Y, Width, Height;
    int field_6C;
    const char* description;
    const char* ReturnDescription(){ return description; }
};
struct Name {
    const char* value;
    const char* get() const { return value; }
};
struct UIMenu {
    Name menu_name_, background_name_;
    int id;
    std::vector<uiWidget> widgets;
    int GetMenuID() const { return id; }
    void GetDimensions(float& x, float& y, float& w, float& h) {
       x = .076f; y = .074f; w = .5f; h = .25f;
    }
    int GetWidgetCount() const { return widgets.size(); }
    uiWidget* GetWidget(int i) { return &widgets.at(i); }
};
struct Manager {
    int num_menus_ = 1;
    UIMenu menu {{"one"}, {nullptr}, 1, {{"test\nline", .076f, .074f, .5f, .25f, 0, "hello"},
                                         {nullptr, 0, 0, .25f, .25f, 1, nullptr}}};
    UIMenu nav {{nullptr}, {"back"}, 0, {{"go", 0, .5f, 1, .25f, 0, nullptr}}};
    UIMenu* GetMenuAt(int i) { assert(i == 0); return &menu; }
    UIMenu* GetNavBar() { return &nav; }
} manager;
Manager* MenuMgr() { return &manager; }
struct Dimensions { int GetWidth(){ return 640; } int GetHeight(){return 480;} } dim;
Dimensions* Pipe() { return &dim; }
int errors = 0, opens = 0;
bool fail = false;
std::string path, data;
struct Stream {
    void Write(const char* bytes, int n) { data.append(bytes, n); }
};
void Errorf(const char*, const char*) { ++errors; }
Stream* arts_fopen(const char* file, const char* mode) {
    assert(!std::strcmp(mode,"w"));
    ++opens;
    path = file;
    data.clear();
    return fail ? nullptr : new Stream;
}
struct WArray { void Write(char*); void DumpMenu(Stream*, UIMenu*); };
struct MArray { void Write(char*); };
"""

LAYOUT_CASES = r"""
int main() {
    char menu[] = "menutest", widget[] = "widgettest", other[] = "unknown";
    MArray m;
    WArray w;
    m.Write(menu);
    assert(path == "tune/menutest.csv");
    assert(data == "MENU NAME,BACKGROUND,ID,X,Y,W,H\r\none,UNNAMED,1,48,35,320,120\r\n");
    w.Write(widget);
    assert(path == "tune/widgettest.csv");
    assert(data == "MENU NAME,ID,WIDGET NAME,ID,X,Y,W,H,DESC\r\n"
                   "UNNAMED,0,go,0,0,240,640,120\r\n"
                   "one,1,test,0,49,36,320,120,hello\r\n"
                   "one,1,NONAME,1,0,0,0,0\r\n");
    std::string long_name(1000, 'x');
    manager.menu.widgets[0].Label = long_name.c_str();
    w.Write(widget);
    assert(data.find(long_name) != std::string::npos);
    assert(opens == 3 && errors == 0);
    m.Write(widget);
    w.Write(other);
    m.Write(nullptr);
    assert(opens == 3 && errors == 3);
    fail = true;
    w.Write(widget); m.Write(menu);
    assert(opens == 5 && errors == 5 && data.empty());
}
"""



NAV_TEST = r"""
#include <cassert>
#include <cstring>
#include <cstddef>
using i32 = int;
using f32 = float;
#define LOC_STRING(id) #id
const char* operator""_xconst(const char* name, std::size_t) { return name; }
struct Widget {
    float X=0, Y=0;
    i32 WidgetID=-1, state_=0;
    bool enabled=false;
    void GetHitArea(float& w, float& h) { w = .05f; h = .04f; }
    void SetPosition(float x, float y) { X=x; Y=y; }
    void TurnOn() { enabled=true; }
    void TurnOff() { enabled=false; }
};
struct UIMenu {
    int prev=-1, updates=0, widget_count_=0, focus_widget_index_=0;
    Widget entries[5], *widgets_[5] {};
    explicit UIMenu(int) {}
    int GetPreviousMenuID() { return prev; }
    void SetFocusWidget(int);
    Widget* AddBMButton(int id, const char*, float x, float y, int, void* = nullptr,
                        void* = nullptr, int = -1, int = -1) {
       assert(widget_count_ < 5);
       const int idx=widget_count_++;
       auto* widget=widgets_[idx]=&entries[idx];
       widget->X=x; widget->Y=y; widget->WidgetID=id;
       return widget;
    }
    void SetBstate(int index){ assert(!index); }
    void AssignName(const char*) {}
    void Update() { ++updates; }
};
struct uiNavBar : UIMenu {
    Widget* option_;
    Widget* previous_;
    float previous_x_, previous_y_;
    int previous_off_, option_active_;
    uiNavBar(i32);
    void Update();
    void SetPrevPos(f32, f32);
    void Help();
};
struct Manager {
    UIMenu* active = nullptr;
    int help = 0;
    UIMenu* GetCurrentMenu(){ return active; }
    void Help(){ ++help; }
} manager;
Manager* MenuMgr(){ return &manager; }
"""

NAV_CASES = r"""
int main() {
    uiNavBar nav(0);
    assert(nav.widget_count_ == 5 && nav.previous_->WidgetID == 104 && nav.option_->WidgetID == 100);
    nav.Update();
    assert(!nav.previous_->enabled);
    nav.SetPrevPos(.125f, .25f);
    assert(nav.previous_->X == .125f && nav.previous_->Y == .25f);
    nav.SetPrevPos(0, .5f);
    assert(nav.previous_->X == .9f && nav.previous_->Y == .9f);
    UIMenu active(42);
    manager.active = &active;
    nav.Update();
    assert(!nav.previous_->enabled);
    active.prev = 1;
    nav.option_active_=1;
    nav.Update();
    assert(nav.previous_->enabled && nav.option_->state_==2);
    nav.previous_off_=1;
    nav.option_active_=0;
    nav.Update();
    assert(!nav.previous_->enabled && nav.option_->state_==0);
    nav.option_active_=1;
    nav.option_->state_=1;
    nav.Update();
    assert(nav.option_->state_==3 && nav.updates==5);
    nav.SetFocusWidget(103);
    assert(nav.focus_widget_index_==3);
    nav.SetFocusWidget(1000);
    assert(nav.focus_widget_index_==3);
    nav.Help();
    assert(manager.help==1);
}
"""


INPUT_FIXTURE = r"""
#include <cassert>
#include <string>
#include <vector>
using f32 = float;
using i32 = int;
#define arnew new
struct Vector4 { float x, y, z, w; };
struct AudSound {
    std::vector<std::string> names;
    std::vector<f32> levels;
    static int GetSoft2DFlags() { return 123; }
    AudSound(i32 flags, i32 count, i32 mode) { assert(flags==123 && count==7 && mode==-1); }
    void Load(char* label, i32 index) {
        assert(index==int(names.size()) && names.size()==levels.size());
        names.push_back(label);
    }
    void SetVolume(f32 level, i32 channel) {
        assert(channel==-1 && names.size()==levels.size()+1);
        levels.push_back(level);
    }
};
struct uiWidget {
    int Enabled=1, MouseButton=-1, MouseHit=0;
    float MinX=0, MinY=0, MaxX=1, MaxY=1, MouseX=-1, MouseY=-1;
};
struct MenuManager {
    AudSound* ui_sounds_=nullptr;
    bool is_3D_=false, capture=false;
    uiWidget active;
    Vector4& GetFGColor(i32);
    void AllocateMenuSwitchAudio();
    bool HasFocusedWidget() { return capture; }
    uiWidget* GetActiveWidget() { return &active; }
} manager;
MenuManager* MenuMgr() { return &manager; }
struct UIMenu {
    int widget_count_=2;
    bool enabled=true;
    uiWidget first, second;
    uiWidget* widgets_[2]={&first, &second};
    bool IsNodeActive(){return enabled;}
    uiWidget* MouseHitCheck(i32,f32,f32);
};
"""

INPUT_CASES = r"""
int main(){
    manager.AllocateMenuSwitchAudio();
    auto* audio = manager.ui_sounds_;
    manager.AllocateMenuSwitchAudio();
    assert(audio == manager.ui_sounds_ && audio->names.size()==7);
    assert(audio->names[0]=="Uidriver" && audio->names[6]=="UIRECORDS");
    assert(audio->levels==std::vector<float>({.93f,.9f,.9f,.9f,.87f,.87f,.84f}));
    delete audio;
    auto* shared = &manager.GetFGColor(0);
    auto check = [=](int state,float x,float y,float z) {
        auto& c = manager.GetFGColor(state);
        assert(&c==shared && c.x==x && c.y==y && c.z==z && c.w==1);
    };
    check(0,1,1,1); check(1,.1f,.1f,.1f); check(2,1,1,1); check(3,1,0,0);
    check(4,1,1,0); check(5,1,0,0); check(-1,1,0,0);
    manager.is_3D_=true;
    check(0,1,1,1); check(1,1,1,1); check(5,.35f,.35f,.35f);
    for(int i: {2,3,4,6,-1}) check(i,238.f/255,1,33.f/255);
    UIMenu menu;
    menu.enabled=false;
    assert(!menu.MouseHitCheck(0,.5f,.5f));
    menu.enabled=true;
    assert(!menu.MouseHitCheck(0,0,.5f) && !menu.MouseHitCheck(0,1,.5f));
    assert(!menu.MouseHitCheck(1,.5f,0) && !menu.MouseHitCheck(1,.5f,1));
    assert(menu.MouseHitCheck(2,.4f,.3f)==&menu.first);
    assert(menu.first.MouseHit==1 && menu.first.MouseButton==2 && menu.first.MouseX==.4f);
    assert(!menu.second.MouseHit);
    menu.first.Enabled=0;
    assert(menu.MouseHitCheck(1,.4f,.3f)==&menu.second);
    menu.second.MouseHit=0;
    manager.capture=true;
    manager.active.MaxX=.75f;
    assert(!menu.MouseHitCheck(1,.8f,.5f) && !manager.active.MouseHit);
    assert(!menu.MouseHitCheck(0,.4f,.5f) && manager.active.MouseHit);
    assert(manager.active.MouseButton==0 && manager.active.MouseY==.5f && !menu.second.MouseHit);
}
"""


UPDATE_FIXTURE = r"""
#include <cassert>
#include <cstdlib>
#include <cstring>
#include <string>
using i32 = int;
using u32 = unsigned;
using u8 = unsigned char;
using Str = std::string;
Str calls;
#define LOC_TEXT(t) (t)
#define EXTERNAL(name) template <typename... T> int name(T...) { std::abort(); }
EXTERNAL(ShowWindow)
EXTERNAL(MessageBoxA)
EXTERNAL(StartMenuWatcher)
EXTERNAL(Errorf)
EXTERNAL(IsModemDialin)
int hwndMain, ActiveFlag, APPTITLE, sym_6A6EC0, ZoneWatcher;
struct Label { const char* Text; };
Label* AngelReadString(u32) { std::abort(); }
constexpr u32 MM_IDS_106=106, MM_IDS_107=107;
struct eqEventHandler {
    inline static eqEventHandler* SuperQ=nullptr;
    EXTERNAL(Update)
};
struct {
    bool lobby=false, session=false;
    int ticks=0;
    bool InLobby() { return lobby; }
    bool InSession() { return session; }
    void Update() { ++ticks; }
    EXTERNAL(SetState)
    EXTERNAL(Disconnect)
    EXTERNAL(DestroyPlayer)
    EXTERNAL(IsHost)
    EXTERNAL(GetPlayers)
    EXTERNAL(CloseSession)
    EXTERNAL(WaitForLobbyConnection)
    EXTERNAL(StopSessionsAsynch)
    EXTERNAL(SealSession)
    EXTERNAL(PollLobby)
    EXTERNAL(LocalPlayerID)
} NETMGR;
enum class mmGameState {Menus, Drive};
enum class mmGameMode {Cruise, Checkpoint, CnR, Circuit, Blitz};
struct {
    int NetworkStatus=0, Shutdown=0;
    mmGameState GameState=mmGameState::Drive;
    mmGameMode GameMode=mmGameMode::Cruise;
    char CarName[8] {};
} MMSTATE;
struct {
    bool Loaded=true;
    const char* GetFileName(){return "test";}
} MMCURRPLAYER;
struct Cities {int NumCities=1;} cities;
Cities* CityList(){return &cities;}
struct Vehicles {
    int IsLocked=0;
    Vehicles* GetVehicleInfo(const char*) {std::abort();}
} vehicles;
Vehicles* VehList(){return &vehicles;}
struct UIMenu {
    int id=0, button=0, state=3, action_source_=0, count_=1, protocol_=0, warning_=0, host_=0;
    bool env=true, locked=false, option=false;
    u8 gapC0[44] {};
    int GetMenuID(){ return id; }
    int GetWidgetID(){ return button; }
    int GetState(){ return state; }
    bool IsAnOptionMenu(){return option;}
    void CancelAction(){ calls+="cancel "; }
    void ResetDefaultAction(){ calls+="default "; }
    void Minimize(){ calls+="minimize "; }
    void Help(){ calls+="help "; }
    void SetShowcaseFlag(){ calls+="showcase "; }
    void ClearToolTip(){ calls+="tip "; }
    void ClearAction(){ state=3; calls+="clear "; }
    void SetSubMenu(int id){ assert(!id); calls+="sub "; }
    void SetMultiRaceOptions(int multi){ assert(!multi); calls+="env "; }
    bool IsEnvEnabled(){return env;}
    bool CurrentVehicleIsLocked(){return locked;}
    void DeleteCB(){ calls+="delete "; }
    void VerifyBadAssignment(){ calls+="verify "; }
    void CancelBadAssignment(){ calls+="undo "; }
    void CityChange(){ calls+="city "; }
    EXTERNAL(SetReady)
    EXTERNAL(SetIPAddress)
    EXTERNAL(IPAddressCallback)
    EXTERNAL(ClearProtocol)
    EXTERNAL(ShowTCPIPNetSessions)
    EXTERNAL(GetSessionID)
    EXTERNAL(DisableSessions)
    EXTERNAL(ProtocolBack)
    EXTERNAL(BuildComs)
    EXTERNAL(GetHostJoin)
    EXTERNAL(SetHost)
    EXTERNAL(PostHostSettings)
    EXTERNAL(ResetPlayerRecord)
    EXTERNAL(SetDescription)
};
using OptionsBase=UIMenu;
using RaceMenuBase=UIMenu;
using uiNavBar=UIMenu;
struct MenuManager {
    UIMenu menus[36], nav;
    int current=0, dialog=0, prev=-1;
    UIMenu* underlay_menu_=nullptr;
    void CheckInput(){calls+="input ";}
    void PlayRecordsSound(){calls+="records ";}
    int CurrentMenuSelected(){return dialog ? dialog : current;}
    int GetPreviousMenu(){return prev;}
    UIMenu* GetCurrentMenu(){return &menus[current];}
    uiNavBar* GetNavBar(){return &nav;}
    UIMenu* GetDialogMenu(){return dialog ? &menus[dialog] : nullptr;}
    int MenuState(int id){assert(id==-1);return menus[CurrentMenuSelected()].state;}
    void OpenDialog(int id){dialog=id; menus[id].state=3; calls+="open ";}
    void CloseDialog(){dialog=0;calls+="close ";}
    EXTERNAL(Switch)
} mgr;
MenuManager* MenuMgr(){return &mgr;}
struct mmInterface {
    UIMenu *MenuMain=&mgr.menus[IDM_MAIN], *MenuDriver=&mgr.menus[IDM_DRIVER],
       *MenuRace=&mgr.menus[IDM_RACE], *MenuVehicle=&mgr.menus[IDM_VEHICLE],
       *MenuNetSelect=&mgr.menus[IDM_NET_SELECT], *MenuOptions=&mgr.menus[IDM_OPTIONS],
       *MenuAudioOptions=&mgr.menus[IDM_AUDIO], *MenuGraphicsOptions=&mgr.menus[IDM_GRAPHICS],
       *MenuControlSetup=&mgr.menus[IDM_CONTROLS], *MenuHostRace=&mgr.menus[IDM_HOST_RACE],
       *MenuNetArena=&mgr.menus[IDM_NET_ARENA], *MenuCRSettings=&mgr.menus[IDM_CNR],
       *DlgTCPIP=&mgr.menus[IDD_TCP], *DlgPassword=&mgr.menus[IDD_PASSWORD],
       *DlgRaceEnvironment=&mgr.menus[IDD_RENV];
    struct { int count=1; int GetNumPlayers(){return count;} } PlayerDir;
    struct {
        void SetGraphics(){ calls+="restore-graphics "; }
        void SetControls(){ calls+="restore-controls "; }
        void SetAudio(){ calls+="restore-audio "; }
        void GetGraphics(){ calls+="graphics "; }
        void GetControls(){ calls+="controls "; }
        void GetAudio(){ calls+="audio "; }
        void Save(const char* name, bool binary){ assert(binary && Str(name)=="test"); calls+="save "; }
    } PlayerCfg;
    int NeedsRefresh=0,LobbyStatus=0;
    char JoinOrHostGame[128] {};
    void UpdateLobby(){ calls+="lobby "; }
    void BeDone(){ calls+="done "; }
    void ShowLockedVehicleMessage(){ calls+="locked "; }
    void Switch(int id, int remember) {
        calls+=remember ? "enter " : "return ";
        mgr.current=id;
        mgr.menus[id].state=3;
    }
    void Update();
    EXTERNAL(InitProtocols)
    EXTERNAL(SetProtocol)
    EXTERNAL(SetProtocol2)
    EXTERNAL(CreateSession)
    EXTERNAL(CreatePlayer)
    EXTERNAL(GetUnlockedCar)
    EXTERNAL(JoinGame)
    EXTERNAL(JoinModem)
    EXTERNAL(JoinSerial)
    EXTERNAL(JoinPasswordSession)
    EXTERNAL(MultiStartGame)
    EXTERNAL(PlayerResolveCars)
    EXTERNAL(RefreshSessions)
    EXTERNAL(SendMsg)
    EXTERNAL(SendReadyStatus)
};
"""


UPDATE_CASES = r"""
int main() {
    mmInterface app;
    for(int i=0;i<36;++i) mgr.menus[i].id=i;
    auto pick = [&](int id, int button, const char* expected, int state=4) {
        calls.clear();
        auto& selected=mgr.menus[id];
        if(id<=13 || id==IDM_ABOUT) {
            mgr.current=id;
            mgr.dialog=0;
        } else {
            mgr.dialog=id;
        }
        selected.state=state;
        selected.button=button;
        app.Update();
        assert(calls==Str("input ")+expected);
        return mgr.CurrentMenuSelected();
    };
    assert(pick(IDM_MAIN,100,"sub enter ")==IDM_VEHICLE);
    assert(pick(IDM_MAIN,101,"enter ")==IDM_DRIVER);
    assert(pick(IDM_MAIN,105,"records open clear ")==IDD_HOFF);
    pick(IDD_HOFF,100,"close ");
    assert(pick(IDM_DRIVER,50,"open clear ")==IDD_NEWP);
    pick(IDD_NEWP,200,"close ");
    app.PlayerDir.count=18;
    assert(pick(IDM_DRIVER,50,"open clear ")==IDD_PLIM);
    pick(IDD_PLIM,0,"close ",1);
    assert(pick(IDM_DRIVER,51,"open ")==IDD_LASTP);
    app.MenuDriver->count_=2;
    assert(pick(IDM_DRIVER,51,"open ")==IDD_DELP);
    pick(IDD_DELP,101,"close ");
    pick(IDD_DELP,100,"delete close ");
    assert(pick(IDM_DRIVER,9999,"enter ")==IDM_RACE);
    pick(IDM_RACE,8,"");
    cities.NumCities=2;
    assert(pick(IDM_RACE,8,"open ")==IDD_CENV);
    pick(IDD_CENV,101,"city close ");
    assert(pick(IDM_RACE,7,"env open clear ")==IDD_RENV);
    pick(IDD_RENV,100,"close ");
    assert(pick(IDM_RACE,9999,"sub enter ")==IDM_VEHICLE);
    app.MenuVehicle->locked=true;
    pick(IDM_VEHICLE,9999,"locked ");
    app.MenuVehicle->locked=false;
    pick(IDM_VEHICLE,9999,"done ");
    assert(pick(IDM_VEHICLE,50,"enter ")==IDM_SHOWCASE);
    assert(pick(IDM_SHOWCASE,0,"enter ",1)==IDM_VEHICLE);
    mgr.prev=IDM_MAIN;
    assert(pick(IDM_SHOWCASE,0,"return ",1)==IDM_MAIN);
    assert(pick(IDM_OPTIONS,100,"enter ")==IDM_AUDIO);
    assert(pick(IDM_AUDIO,501,"audio save return ")==IDM_OPTIONS);
    assert(pick(IDM_OPTIONS,101,"enter ")==IDM_CONTROLS);
    assert(pick(IDM_CONTROLS,500,"restore-controls return ")==IDM_OPTIONS);
    assert(pick(IDM_OPTIONS,102,"enter ")==IDM_GRAPHICS);
    assert(pick(IDM_GRAPHICS,502,"open ")==IDD_ODEF);
    pick(IDD_ODEF,100,"default close ");
    pick(IDM_GRAPHICS,0,"cancel return ",1);
    MMCURRPLAYER.Loaded=false;
    pick(IDM_AUDIO,501,"return ");
    app.MenuControlSetup->warning_=1;
    assert(pick(IDM_CONTROLS,0,"open ",3)==IDD_CTRL);
    pick(IDD_CTRL,100,"verify close ");
    app.MenuControlSetup->warning_=2;
    assert(pick(IDM_CONTROLS,0,"open ",3)==IDD_XASSIGN);
    pick(IDD_XASSIGN,100,"undo close ");
    app.MenuControlSetup->warning_=0;
    mgr.nav.state=4; mgr.nav.button=100;
    assert(pick(IDM_VEHICLE,0,"showcase enter tip clear ",3)==IDM_OPTIONS);
    mgr.nav.state=4; mgr.nav.button=102;
    pick(IDM_MAIN,0,"help clear ",3);
    mgr.nav.state=4; mgr.nav.button=103;
    assert(pick(IDM_MAIN,0,"open clear ",3)==IDD_QUIT);
    pick(IDD_QUIT,101,"close ");
    assert(!MMSTATE.Shutdown);
    pick(IDD_QUIT,100,"");
    assert(MMSTATE.Shutdown && MMSTATE.GameState==mmGameState::Menus);
    NETMGR.session=true;
    pick(IDM_MAIN,0,"",3);
    assert(NETMGR.ticks==20);
    NETMGR.lobby=true;
    calls.clear();
    app.Update();
    assert(calls=="lobby " && NETMGR.ticks==20);
}
"""

if __name__ == "__main__":
    unittest.main()
