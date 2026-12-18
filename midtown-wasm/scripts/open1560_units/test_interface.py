"""Offline tests of the pinned interface port against local typed test doubles."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import interface, menus
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import interface, menus
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"


class Guards(unittest.TestCase):
    def test_source_guard(self):
        with self.assertRaises(ValueError):
            interface.generate("??0mmPopup@@QAE@PAVmmGame@@MMMM@Z")


@unittest.skipUnless((CODE / "game.asm").is_file(), "requires pinned Open1560 source")
class InterfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asm = (CODE / "game.asm").read_text()
        cls.cpp = interface.generate(cls.asm)

    def test_staging(self):
        for rel, (digest, transform) in interface.PORTS.items():
            source = (CODE / rel).read_text()
            self.assertEqual(hashlib.sha256(source.encode()).hexdigest(), digest)
            self.assertNotEqual(transform(source), source)
            with self.assertRaises(ValueError):
                transform("")
        for rel in interface.SOURCES:
            self.assertTrue((CODE / rel).is_file())
        self.assertNotIn("$asc_", self.cpp)
        self.assertNotIn("mmInterface::mmInterface(", self.cpp)
        self.assertEqual(re.findall(r"AudManager::(\w+)", self.cpp), ["GetStereoOnMask"])
        self.assertEqual(self.cpp.count("MMSTATE.HasMidtownCD"), 1)
        self.assertIn("if (MMSTATE.HasMidtownCD)", self.cpp)

    @unittest.skipUnless(shutil.which("c++"), "requires a native C++ compiler")
    def test_ownership(self):
        # Compile the supplied node list operations and the generated cleanup
        # paths. The test never initializes a renderer or opens game files.
        def routine(body, prefix):
            start = body.index(prefix)
            return body[start:body.index("\n}", start) + 2] + "\n"

        src = (CODE / "arts7/node.cpp").read_text()
        code = LIFETIME_FIXTURE
        for symbol in ("asNode::~asNode()", "b32 asNode::AddChild(", "void asNode::AdoptChild(",
                       "void asNode::RemoveAllChildren()", "b32 asNode::RemoveChild("):
            code += routine(src, symbol)
        manager = interface.PORTS["mmwidget/manager.cpp"][1]((CODE / "mmwidget/manager.cpp").read_text())
        code += routine(manager, "void MenuManager::Kill()")
        code += routine(menus.generate(self.asm), "MenuManager::~MenuManager()")
        code += routine(self.cpp, "mmPopup::~mmPopup()")
        begin = self.cpp.index("    Ptr<MenuManager> manager = arnew")
        ctor = self.cpp[begin:self.cpp.index("    MenuMgr()->Init(", begin)]
        begin = self.cpp.index("    popup_camera_ = camera;")
        camera = self.cpp[begin:self.cpp.index("    start_x_ = x;", begin)]
        code += LIFETIME_CASES.replace("/*ATTACH*/", ctor).replace("/*BORROW*/", camera)
        self.compile_and_run(code)

    @unittest.skipUnless(shutil.which("c++"), "requires a native C++ compiler")
    def test_layout_tables(self):
        headers = []
        for rel in ("mmwidget/mstore.h", "mmwidget/wstore.h"):
            source = interface.PORTS[rel][1]((CODE / rel).read_text())
            headers.append(source.split('#include "vector7/vector4.h"', 1)[1])
        dtor = re.search(r"WArray::~WArray\(\) = default;", menus.DESTRUCTION).group()
        self.compile_and_run(LAYOUT_FIXTURE + "\n".join(headers) + dtor + interface.LAYOUT + LAYOUT_CASES)

    @unittest.skipUnless(shutil.which("c++"), "requires a native C++ compiler")
    def test_keyboard_mouse(self):
        keys = (CODE / "eventq7/keys.h").read_text()
        defines = re.findall(r"^#define EQ_VK_(?:TAB|RETURN|ESCAPE|UP|DOWN|F4|F12)\s+0x\w+", keys, re.M)
        self.assertEqual(len(defines), 7)
        methods = self.cpp[self.cpp.index("void UIMenu::SetAction("):self.cpp.index('#include "mmgame/gameman.h"')]
        mouse = self.cpp[self.cpp.index("void MenuManager::NotifyMouseSelect("):
                         self.cpp.index("void UITextField::SetField(")]
        self.compile_and_run("\n".join(defines) + KEYS_FIXTURE + methods + mouse + KEYS_CASES)

    def test_popup_construction(self):
        original = self.asm.split("??0mmPopup@@QAE@PAVmmGame@@MMMM@Z PROC PUBLIC", 1)[1].split(" ENDP", 1)[0]
        order = re.findall(r"call \?\?0(PU\w+)@@", original)
        self.assertEqual(len(order), 13)  # Two layout variants of PUKey.
        ctor = self.cpp.split("mmPopup::mmPopup(", 1)[1].split("\n}", 1)[0]
        self.assertEqual(re.findall(r"arnew (PU\w+)\(", ctor), order)
        for threshold in (512, 640):
            self.assertIn("], " + format(threshold, "X") + "h", original)
            self.assertIn(f"GetWidth() < {threshold}", ctor)
        self.assertIn("Chat->on_chat_ = [this] { ChatCB(); }", ctor)
        self.assertIn("Debug->on_record_ = [this] { RecordPosition(); }", ctor)

    @unittest.skipUnless(shutil.which("c++"), "requires a native C++ compiler")
    def test_offline_actions(self):
        def enum(rel):
            header = (CODE / rel).read_text()
            return re.search(r"enum\n\{[^}]*\};", header).group()

        source = "\n".join(enum(rel) for rel in ("mmwidget/menu.h", "mmgame/popup.h",
                                                   "mmui/pu_main.h", "mmui/pu_results.h")) + FIXTURE
        source += "void UIMenu::SetBstate" + self.cpp.split("void UIMenu::SetBstate", 1)[1].split("\n}", 1)[0] + "\n}\n"
        source += interface.POPUP
        controller = self.cpp.split('#include "mmwidget/navbar.h"', 1)[1].split('#include "agi/pipeline.h"', 1)[0]
        source += controller
        source += interface.POPUP_INPUT.split('#include "mmaudio/manager.h"', 1)[1]
        source += "void mmPopup::ShowResults()" + interface.RESULTS.split("void mmPopup::ShowResults()", 1)[1]
        source += self.cpp[self.cpp.index("void mmInterface::ShowLockedVehicleMessage()"):
                           self.cpp.index("void MenuManager::PlaySound(")]
        source += self.cpp[self.cpp.index("void PUResults::AddName("):]
        source += ACTIONS
        self.compile_and_run(source)

    @staticmethod
    def compile_and_run(source):
        root = TEST_ROOT / "interface"
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as d:
            env = dict(os.environ, TMPDIR=d)
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-x", "c++", "-",
                            "-o", "check"], input=source, text=True, cwd=d, env=env, check=True)
            subprocess.run(["./check"], cwd=d, env=env, check=True, timeout=5)


FIXTURE = r"""
#include <cassert>
#include <cstdint>
#include <cstring>
#include <string>
#include <cstdio>
#define LOC_TEXT(text) text
using f32 = float;
const char* GetLocTime(float t) { assert(t == 2.5f); return "test-time"; }
template<size_t N> void arts_sprintf(char (&dst)[N],const char* fmt, int n) {
    std::snprintf(dst, N, fmt, n);
}
struct Scores {
    std::string rows[30];
    void SetString(int index, const char* value) {
        assert(index >= 0 && index < 30);
        rows[index] = value;
    }
} scores;
using i32 = int32_t;
struct PUResults {
    Scores* Names = &scores;
    void AddName(i32,char*,f32);
    void AddName(i32,char*,i32);
};
using u32 = uint32_t;
using i8 = int8_t;
using u8 = uint8_t;
enum class mmSkillLevel { Amateur, Professional };
enum class mmGameMode { Cruise, Checkpoint, CnR, Circuit, Blitz };
std::string calls;
struct UIMenu {
    int index = 0, widget_count_ = 3, *p_b_state_ = &index;
    void SetBstate(i32);
    int widget_id = 0;
    int GetWidgetID() { return widget_id; }
    void ClearAction() { calls += "clear "; }
};
struct Manager {
    int current = IDD_PU_MAIN;
    int switched = 0, previous = 0;
    bool open = false;
    int state = 0;
    int MenuState(int id) { assert(id == -1); return state; }
    void CheckInput() { calls += "input "; }
    void Update() { calls += "update "; }
    void Help() { calls += "help "; }
    UIMenu menu;
    i32 CurrentMenuSelected() { return current; }
    bool IsPopupOpen() { return open; }
    void EnablePU() { calls += "open "; open = true; }
    void Switch(i32 value) { switched = value; calls += "switch "; }
    void Flush() { calls += "flush "; }
    void SetPreviousMenu(i32 value) { previous = value; calls += "back "; }
    Manager* GetNavBar() { return this; }
    void EnableNavBar() { calls += "nav "; }
    void DisableNavBar() { calls += "hide "; }
    void OptionInActive() { calls += "idle "; }
    void OptionActive() { calls += "active "; }
    void TurnOffPrev() { calls += "off "; }
    void OpenDialog(int id) {
        assert(id == IDD_QUIT || id == IDD_LOCKED);
        calls += id == IDD_QUIT ? "quit " : "locked ";
    }
    UIMenu* GetCurrentMenu() { return &menu; }
} manager;
Manager* MenuMgr() { return &manager; }
struct PopupObjects : UIMenu {
    void RosterRO(int value) { calls += value ? "locked " : "allowed "; }
    void ClearChat() { calls += "clearchat "; }
    PopupObjects* GetWidget(int id) { assert(!id); return this; }
    void Switch(bool enabled) { assert(enabled); calls += "focus "; }
    void Flush() { calls += "input-flush "; }
    void Update() { calls += "input-update "; }
    void EnableExit() { calls += "exit "; }
    void Reset() { calls += "reset "; }
    void StopAllFF() { calls += "stop "; }
    void Disable(int mode) { calls += mode ? "pause-hud " : "hud "; }
    void Deactivate() { calls += "map "; }
} objects;
PopupObjects* GameInput() { return &objects; }
struct PlayerObjects { PopupObjects Hud, HudMap; } player;
struct GameObjects {
    PlayerObjects* Player = &player;
    bool ShowResults = false;
    void Reset() { calls += "game-reset "; }
    void NextRace() { calls += "next "; }
} game;
GameObjects* GameMgr() { return &game; }
int ScreenClearCount = 0;
struct Simulation {
    bool paused = false;
    bool IsPaused() { return paused; }
    void TogglePause() { calls += "pause "; }
} simulation;
Simulation* Sim() { return &simulation; }
struct Audio {
    void StopCD() { calls += "stop-playback "; }
    void GetCDPosition(u8*, u8*, u8*, u8*) { calls += "remember "; }
    void PlayCDTrack(int n, bool restart) { assert(n == 3 && restart); calls += "play "; }
} audio;
Audio* AudMgr() { return &audio; }
int PopupEnabled = 0;
struct mmPopup {
    GameObjects* Game = &game;
    PopupObjects *Main = &objects, *Results = &objects;
    PopupObjects *Chat = &objects, *Roster = &objects, *Options = &objects, *Quit = &objects, *Exit = &objects;
    bool WantsFlush = true, Locked = true, WasPaused = false;
    void DisablePU(bool resume) { calls += resume ? "resume " : "close "; }
    void ProcessEscape(i32);
    void ProcessKeymap(i32);
    void ProcessChat();
    void Update();
    void ShowResults();
    void ForceRoster();
    void Unlock();
    void ShowRoster();
    void Reset();
};
struct mmPlayerRecord { u8 gap88[0x5C] {}; };
struct mmPlayerData {
    mmPlayerRecord BlitzRecords[12], CheckpointRecords[12], CircuitRecords[12];
    i32 GetBlitzMask();
    i32 GetCheckpointMask();
    i32 GetCircuitMask();
    i32 Progress = 42, LastGamePicked = 4, LastRacePicked = 7, LastCarColor = 6;
    i8 Difficulty = 1;
    bool Loaded = true;
    char LastCarPicked[80] {}, NetName[40] = "test";
} MMCURRPLAYER;
enum class mmGameState { Menus, Drive };
struct State {
    bool HasMidtownCD = false;
    i32 Shutdown = 0;
    mmGameState GameState = mmGameState::Drive;
    i32 EventId = -1, CurrentColor = -1, NetworkStatus = 0;
    char CarName[80] {}, NetName[80] {};
    mmSkillLevel Difficulty = mmSkillLevel::Amateur;
    mmGameMode GameMode = mmGameMode::Cruise;
} MMSTATE;
template<size_t N> void arts_strcpy(char (&dst)[N],const char* src) {
    assert(std::strlen(src) < N);
    std::strcpy(dst, src);
}
struct RaceMenu {
    i32 progress_mask_=0, blitz_mask_=0, circuit_mask_=0, checkpoint_mask_=0;
    void SetProgressMask(i32);
    void SetBlitzMask(i32);
    void SetCircuitMask(i32);
    void SetCheckpointMask(i32);
    void SetStateRace() { calls += "state "; }
    void SetRW() { calls += "rw "; }
    void SyncRaceState() { calls += "sync "; }
} race, host;
struct City {
    char RaceDir[40] = "chicago";
    City* GetCurrentCity() { return this; }
} city;
City* CityList() { return &city; }
struct Net {
    int id = 0;
    bool in = false, lobby = false;
    int LocalPlayerID() { return id; }
    bool InSession() { return in; }
    bool InLobby() { return lobby; }
    void DestroyPlayer() { calls += "destroy "; }
    void Disconnect() { calls += "disconnect "; }
} NETMGR;
struct Widgets : UIMenu {
    int prev_menu_id_ = 0;
    bool IsLocked = false;
    Widgets* GetVehicleInfo(const char*) { return this; }
    bool CurrentVehicleIsLocked() { return IsLocked; }
    void AllSetCar(char* car, i32 color) { assert(*car && (color == 0 || color == 6)); calls += "car "; }
    void SetNetname(char* name) { assert(std::strcmp(name, "test") == 0); calls += "name "; }
    void SetReady(i32 id,i32 status) { assert(id == NETMGR.id && status == 4); calls += "ready "; }
    void PostHostSettings() { calls += "post "; }
    void SetTeamWidget() { calls += "team "; }
    void SetTeamWidgets() { calls += "teams "; }
    void ResetGameChat() { calls += "reset-chat "; }
    void DisableSessions() { calls += "disable "; }
    void ClearProtocol() { calls += "protocol "; }
} widgets;
Widgets* VehList() { return &widgets; }
void Errorf(const char*) { calls += "error "; }
struct Config {
    void SetControls() { calls += "ctrl "; }
    void SetAudio() { calls += "audio "; }
    void SetGraphics() { calls += "gfx "; }
    void SetViewSettings() { calls += "view "; }
};
struct mmInterface {
    Config PlayerCfg;
    RaceMenu *MenuRace = &race, *MenuHostRace = &host;
    Widgets *MenuVehicle = &widgets, *MenuNetArena = &widgets, *MenuNetSelect = &widgets, *MenuCRSettings = &widgets;
    int LobbyStatus = 4;
    i32 CheckpointScore{}, CircuitScore{}, BlitzScore{}, CheckpointsWon{}, CircuitsWon{}, BlitzWon{};
    void PlayerResolveScore();
    void PlayerFillStats() { calls += "stats "; }
    void PlayerResolveCars() { calls += "cars "; }
    void ShowLockedVehicleMessage();
    void ChangePlayerData() { calls += "data "; }
    void RefreshPlayers() { calls += "refresh "; }
    void SendReadyReq() { calls += "req "; }
    void RequestProverb() { calls += "proverb "; }
    void InitNetwork() { calls += "init "; }
    void GetUnlockedCar();
    void ClearSessions() { calls += "clear-sessions "; }
    void InitProtocols() { calls += "protocols "; }
    void PlayerSetState();
    void Switch(i32, i32);
    void LobbySwitch(i32, i32);
};
"""


ACTIONS = r"""
void expect(const char* sequence) {
    assert(calls == sequence);
    calls.clear();
}
int main() {
    UIMenu menu;
    menu.SetBstate(-1); assert(menu.index == 0);
    menu.SetBstate(1); assert(menu.index == 1);
    menu.SetBstate(10); assert(menu.index == 2);
    menu.widget_count_ = 0;
    menu.SetBstate(1); assert(menu.index == -1);
    menu.SetBstate(0); assert(menu.index == 0);

    mmPopup popup;
    popup.ShowRoster(); expect("flush ");
    assert(!popup.WantsFlush && !PopupEnabled);
    popup.ShowRoster(); expect("open stop switch hud map flush ");
    assert(PopupEnabled && manager.switched == IDD_PU_ROSTER);
    popup.ShowRoster(); expect("");
    popup.Reset(); expect("exit reset ");
    assert(!popup.Locked && !popup.WantsFlush && current_popup == &popup);

    manager.open = false;
    popup.ProcessEscape(1); expect("open stop pause input-flush input-update pause-hud map flush ");
    assert(!popup.WasPaused);
    popup.ProcessEscape(1); expect("");
    manager.open = false;
    simulation.paused = true;
    MMSTATE.HasMidtownCD = true;
    popup.ProcessKeymap(0); expect("open stop flush switch hud map flush ");
    assert(popup.WasPaused && manager.switched == IDD_PU_KEY);
    manager.current = IDD_PU_KEY;
    popup.ProcessKeymap(1); expect("resume ");
    manager.open = false;
    simulation.paused = false;
    manager.current = IDD_PU_MAIN;
    popup.ProcessChat();
    expect("open stop flush switch clearchat focus stop-playback remember play input-flush input-update flush ");
    assert(manager.switched == IDD_PU_CHAT);
    manager.current = IDD_PU_CHAT;
    popup.ProcessChat(); expect("resume ");
    manager.current = IDD_PU_MAIN;
    manager.open = false;
    popup.Update(); expect("");
    popup.ShowResults(); expect("open stop flush switch locked hud map ");
    assert(manager.switched == IDD_PU_RESULTS);
    manager.current = IDD_PU_RESULTS;
    manager.state = 4;
    objects.widget_id = IDC_PU_RESULTS_NEXT;
    popup.Update(); expect("input next update ");
    objects.widget_id = IDC_PU_RESULTS_ROSTER;
    popup.Update(); expect("input update ");
    MMSTATE.NetworkStatus = 1;
    popup.Update(); expect("input open stop switch hud flush update ");
    assert(manager.switched == IDD_PU_ROSTER && ScreenClearCount == 3);
    manager.current = IDD_PU_MAIN;
    objects.widget_id = IDC_PU_MAIN_RESTART;
    popup.Update(); expect("input game-reset close exit flush update ");
    manager.state = 1;
    popup.Locked = true;
    game.ShowResults = true;
    popup.Update(); expect("input switch update ");
    assert(manager.switched == IDD_PU_RESULTS);

    mmInterface ui;
    PUResults results;
    char name[] = "driver";
    results.AddName(1,name,2.5f);
    assert(scores.rows[0] == "1" && scores.rows[1] == name && scores.rows[2] == "test-time");
    results.AddName(10,name,2147483647);
    assert(scores.rows[27] == "10" && scores.rows[28] == name && scores.rows[29] == "2147483647");
    results.AddName(10,name,-1);
    assert(scores.rows[27].empty() && scores.rows[28].empty() && scores.rows[29].empty());
    results.AddName(0,name,0);
    results.AddName(11,name,2.5f);

    MMCURRPLAYER.BlitzRecords[11].gap88[0x58] = 1;
    MMCURRPLAYER.CheckpointRecords[3].gap88[0x58] = 1;
    MMCURRPLAYER.CircuitRecords[7].gap88[0x58] = 1;
    MMCURRPLAYER.CircuitRecords[2].gap88[0x58] = 1;
    MMCURRPLAYER.BlitzRecords[11].gap88[0x54] = 15;
    MMCURRPLAYER.CircuitRecords[7].gap88[0x54] = 4;
    MMCURRPLAYER.CircuitRecords[2].gap88[0x54] = 3;
    MMCURRPLAYER.CheckpointRecords[11].gap88[0x54] = 8;
    ui.PlayerSetState();
    assert(ui.BlitzScore == 0 && ui.BlitzWon == 0 && ui.CircuitScore == 7 && ui.CircuitsWon == 2);
    assert(ui.CheckpointScore == 8 && ui.CheckpointsWon == 1);
    expect("ctrl audio gfx view stats cars car name state rw rw rw sync ");
    assert(!std::strcmp(MMSTATE.CarName, "vpbug") && MMSTATE.CurrentColor == 0);
    assert(MMSTATE.GameMode == mmGameMode::Blitz && MMSTATE.EventId == 7);
    assert(race.progress_mask_ == 42 && host.progress_mask_ == 42);
    assert(race.blitz_mask_ == 2048 && race.checkpoint_mask_ == 8 && race.circuit_mask_ == 132);
    std::strcpy(city.RaceDir, "chicago2");
    std::strcpy(MMCURRPLAYER.LastCarPicked, "testcar");
    ui.PlayerSetState();
    expect("ctrl audio gfx view stats cars car name state rw rw rw sync ");
    assert(!std::strcmp(MMSTATE.CarName, "testcar") && MMSTATE.CurrentColor == 6);
    assert(race.progress_mask_ == -1 && host.progress_mask_ == -1);
    assert(race.blitz_mask_ == -1 && race.checkpoint_mask_ == -1 && race.circuit_mask_ == -1);

    manager.current = IDM_VEHICLE;
    widgets.IsLocked = true;
    ui.LobbySwitch(IDM_NET_ARENA, 1); expect("locked clear clear ");
    ui.Switch(IDM_CNR, 1); expect("nav idle locked clear clear ");
    widgets.IsLocked = false;
    NETMGR.id = 9;
    ui.Switch(IDM_NET_ARENA, 1); expect("nav idle data ready refresh req post back switch ");
    assert(manager.previous == IDM_NET_ARENA && manager.switched == IDM_NET_ARENA);
    manager.current = IDM_MAIN;
    ui.Switch(IDM_NET_ARENA, 0); expect("nav idle reset-chat req post switch ");
    ui.LobbySwitch(IDM_NET_ARENA, 0); expect("req post switch ");
    ui.Switch(IDD_QUIT, 1); expect("nav idle quit clear ");
    ui.Switch(IDM_HOST_RACE, 1); expect("nav idle destroy disconnect protocol clear-sessions protocols switch ");
    assert(manager.switched == IDM_NET_SELECT);
    MMSTATE.GameMode = mmGameMode::CnR;
    MMSTATE.NetworkStatus = 1;
    ui.Switch(IDM_VEHICLE, 0); expect("nav idle switch ");
    assert(MMSTATE.GameMode == mmGameMode::CnR);
    ui.Switch(IDM_RACE, 0); expect("nav idle sync switch ");
    assert(MMSTATE.GameMode == mmGameMode::Cruise && !MMSTATE.NetworkStatus);
}
"""


KEYS_FIXTURE = r"""
#include <cassert>
#include <memory>
#include <string>
using i32 = int;
using b32 = bool;
#define LOC_TEXT(TEXT) TEXT
struct Maker {
    template<class T> std::unique_ptr<T> operator->*(T* value) { return std::unique_ptr<T>(value); }
};
#define arnew Maker{}->*new
enum class eqEventType { Mouse };
struct eqEvent { struct { eqEventType Type; int Buttons; } Mouse; };
int captured, mouse_actions, errors, logs;
void Errorf(const char*) { ++errors; }
void Displayf(const char*,const char*,int) { ++logs; }
struct mmTextNode {
    std::string text;
    void Init(float,float,float,float,int,int) {}
    void AddText(void*,const char*,int,float,float) {}
    void SetString(int,const char* name) { text = name; }
};
struct Debug {
    bool enabled = false;
    bool IsDebug() const { return enabled; }
} debug;
Debug* Sim() { return &debug; }
struct Widget {
    int MouseHit=0, MouseButton=0, WidgetID=0;
    bool Active=false;
    void Switch(bool active) { Active=active; }
    void CaptureAction(eqEvent event) { assert(event.Mouse.Buttons == 1); ++captured; }
};
struct UIMenu {
    enum class eSource { Keyboard,Mouse };
    int state_=0,action_source_=-1,backs=0,index=0,*p_b_state_=&index;
    int selected=0,widget_id_=0,widget_count_=2;
    bool field_68=false, enabled_=false;
    Widget first,second;
    Widget* widgets_[2] = {&first,&second};
    struct { const char* get() const { return "sample"; } } menu_name_;
    bool Increment() { ++index; return index == 2; }
    bool Decrement() { --index; return index < 0; }
    void ClearSelected() { --selected; }
    void SetSelected() { ++selected; }
    void ClearAction() { state_=2; }
    void BackUp() { ++backs; }
    Widget* GetActiveWidget() { return widgets_[index]; }
    void MouseAction(eqEvent event) { assert(event.Mouse.Type==eqEventType::Mouse); ++mouse_actions; }
    void SetAction(eSource);
    void CheckMouseHits();
};
struct MenuManager {
    UIMenu current,next,*active_menu_=&current,*dialog_menu_=nullptr;
    std::unique_ptr<UIMenu> nav_bar_=std::make_unique<UIMenu>();
    std::unique_ptr<mmTextNode> debug_text_;
    Widget focused,active;
    bool has_focused_widget_=false,is_3D_=false;
    int num_menus_=2,active_menu_id_=1,played=-1,toggles=0,registered=0;
    UIMenu* GetCurrentMenu() { return &current; }
    UIMenu* GetMenu(i32 index) { return index==2 ? &next : nullptr; }
    bool HasFocusedWidget() { return has_focused_widget_; }
    Widget* GetActiveWidget() { return &active; }
    Widget* GetFocusedWidget() { return &focused; }
    void RegisterWidgetFocus(bool,int,int,int,int,void*) { ++registered; }
    void PlaySound(int id) { played=id; }
    void ToggleFocus(int direction) { toggles += direction < 0 ? -1 : 1; }
    void CloseDialog() { dialog_menu_=nullptr; }
    void OpenDialog(int id) { dialog_menu_=active_menu_=GetMenu(id); }
    void AddChild(mmTextNode*) {}
    void* GetFont(int) { return nullptr; }
    void Disable(int) {}
    void Switch(int id) { active_menu_=GetMenu(id); active_menu_id_=id; }
    void ForceCurrentFocus() {}
    bool ScanGlobalKeys(i32);
    void SwitchFocus(UIMenu*);
    void NotifyMouseSelect(UIMenu*);
} manager;
MenuManager* MenuMgr() { return &manager; }
"""

KEYS_CASES = r"""
int main() {
    auto& m=manager;
    auto& menu=m.current;
    assert(!m.ScanGlobalKeys(5));
    m.has_focused_widget_=true;
    assert(!m.ScanGlobalKeys(EQ_VK_RETURN));
    m.active.MouseHit=1;
    menu.CheckMouseHits();
    assert(captured==1 && !m.active.MouseHit);
    m.has_focused_widget_=false;
    assert(m.ScanGlobalKeys(EQ_VK_TAB));
    assert(m.played==0 && m.registered==1 && menu.index==1 && menu.state_==2);
    assert(m.ScanGlobalKeys(EQ_VK_DOWN) && m.toggles==1);
    menu.index=0;
    assert(m.ScanGlobalKeys(EQ_VK_UP) && m.toggles==0);
    menu.index=0;
    m.dialog_menu_=&m.next;
    assert(m.ScanGlobalKeys(EQ_VK_DOWN) && menu.index==0 && m.next.index==1);
    m.dialog_menu_=nullptr;
    assert(m.ScanGlobalKeys(EQ_VK_RETURN) && m.played==1 && menu.state_==4 && menu.action_source_==0);
    m.active_menu_=m.nav_bar_.get();
    assert(m.ScanGlobalKeys(EQ_VK_ESCAPE) && m.active_menu_==&menu && menu.backs==1);
    m.SwitchFocus(&menu); assert(errors==1);
    assert(m.ScanGlobalKeys(EQ_VK_F4) && menu.state_==4);
    m.is_3D_=true;
    assert(m.ScanGlobalKeys(EQ_VK_F4) && menu.state_==6);
    m.is_3D_=false;
    menu.first.Active=true;
    menu.second.WidgetID=52;
    menu.second.MouseButton=menu.second.MouseHit=1;
    menu.CheckMouseHits();
    assert(!menu.first.Active && menu.second.Active && menu.index==1 && menu.widget_id_==52);
    assert(!menu.second.MouseHit && menu.action_source_==1 && mouse_actions==1);
    menu.first.MouseHit=1;
    menu.CheckMouseHits();
    assert(menu.state_==2 && mouse_actions==2 && menu.index==0 && !menu.first.MouseHit);
    assert(m.ScanGlobalKeys(EQ_VK_F12) && !m.debug_text_);
    debug.enabled=true;
    m.num_menus_=0;
    assert(m.ScanGlobalKeys(EQ_VK_F12) && !logs);
    m.num_menus_=2;
    m.next.field_68=true;
    assert(m.ScanGlobalKeys(EQ_VK_F12) && logs==1 && m.dialog_menu_==&m.next);
    assert(m.debug_text_->text=="sample");
}
"""


LAYOUT_FIXTURE = r"""
#include <cassert>
#include <cmath>
#include <cstdint>
#include <memory>
using i32 = int32_t;
using f32 = float;
using usize = size_t;
template<class T> using Ptr = std::unique_ptr<T>;
struct Vector4 { float x, y, z, w; };
struct Maker {
    template<class T> Ptr<T[]> operator->*(T* value) { return Ptr<T[]>(value); }
};
#define arnewa Maker{}->*new
#define ARTS_IMPORT
#define ARTS_EXPORT
#define check_size(TYPE,SIZE)
[[noreturn]] void Abortf(const char*, ...) { throw 1; }
"""

LAYOUT_CASES = r"""
int main() {
    static_assert(sizeof(WArray::Entry) == 24 && sizeof(MArray::Entry) == 20);
    WArray widgets;
    MArray menus;
    float x=.5f,y=.5f,w=.5f,h=.5f;
    assert(!widgets.RetrieveWidgetData(1,2,x,y,w,h));
    widgets.Init(2);
    menus.Init(1);
    Vector4 pos = {.501f,.5f,.5f,.501f};
    widgets.AddWidgetData(1,2,pos,nullptr);
    menus.AddMenuData(1,pos,nullptr);
    assert(widgets.RetrieveWidgetData(1,2,x,y,w,h) && x == .5f && y == .501f);
    pos = {0.f,.65f,.75f,.6f};
    widgets.AddWidgetData(1,3,pos,nullptr);
    assert(!widgets.RetrieveWidgetData(2,3,x,y,w,h));
    h=0;
    assert(widgets.RetrieveWidgetData(1,3,x,y,w,h));
    assert(x == .6f && y == .501f && w == .65f && h == 0);
    try { widgets.AddWidgetData(1,4,pos,nullptr); assert(false); }
    catch (int) {}
    try { menus.AddMenuData(1,pos,nullptr); assert(false); }
    catch (int) {}
    widgets.Init(1);
    assert(!widgets.RetrieveWidgetData(1,2,x,y,w,h));
}
"""


LIFETIME_FIXTURE = r"""
#include <cassert>
#include <memory>
#include <utility>
using b32 = bool;
template<class T> using Ptr = std::unique_ptr<T>;
constexpr int NODE_FLAG_OWNED = 2;
void Errorf(const char*) { assert(false); }
void Quitf(const char*) { assert(false); }
struct asNode {
    asNode *parent_node_ = nullptr, *next_node_ = nullptr, *child_node_ = nullptr;
    bool owned = false;
    virtual ~asNode();
    b32 AddChild(asNode*);
    void AdoptChild(Ptr<asNode>);
    b32 RemoveChild(asNode*);
    void RemoveAllChildren();
    bool TestNodeFlag(int flag) { assert(flag == NODE_FLAG_OWNED); return owned; }
    void SetNodeFlag(int flag) { assert(flag == NODE_FLAG_OWNED); owned = true; }
};
int menus_deleted, cameras_deleted, managers_deleted;
struct UIMenu : asNode { ~UIMenu() { ++menus_deleted; } };
struct Camera { ~Camera() { ++cameras_deleted; } };
struct ManagerWitness { ~ManagerWitness() { ++managers_deleted; } };
struct mmText { static void DeleteFont(int) {} };
struct MenuManager : asNode {
    static inline MenuManager* Instance = nullptr;
    ManagerWitness counted;
    Ptr<Camera> menu_camera_;
    Camera* popup_camera_ = nullptr;
    bool borrows_popup_menus_ = false;
    bool is_3D_ = false;
    Ptr<UIMenu*[]> menus_ {new UIMenu*[2]{}};
    int num_menus_ = 0;
    Ptr<int> nav_bar_,pointer_,widget_array_,ui_sounds_,event_q_,menu_cs_,lamps_,lcss_;
    Ptr<int> move_selector_sound_,selection_made_sound_,switch_sound_;
    int *active_widget_ = new int;
    int font_size_24_{},font_size_20_{},font_size_16_{},font_size_32_{},font_size_48_{},font_size_64_{};
    ~MenuManager() override;
    void Kill();
    void borrow(Camera* camera);
    void add(UIMenu* menu) { assert(AddChild(menu)); menus_[num_menus_++] = menu; }
};
struct mmPopup : asNode {
    Ptr<UIMenu> Main {new UIMenu}, Results {new UIMenu};
    int *Game = nullptr;
    void attach(int* game);
    ~mmPopup() override;
};
mmPopup* current_popup = nullptr;
struct Maker {
    Ptr<MenuManager> operator->*(MenuManager* m) const { return Ptr<MenuManager>(m); }
};
#define arnew Maker{}->*new
"""

LIFETIME_CASES = r"""
void MenuManager::borrow(Camera* camera) {
    /*BORROW*/
    assert(is_3D_ && popup_camera_ == camera && !menu_camera_);
}
void mmPopup::attach(int* game) {
    /*ATTACH*/
    auto* manager_ptr = MenuManager::Instance;
    manager_ptr->add(Main.get());
    manager_ptr->add(Results.get());
    current_popup = this;
}
int main() {
    // Interface menus and camera are owned by the front-end manager.
    auto* front = MenuManager::Instance = new MenuManager;
    front->menu_camera_ = std::make_unique<Camera>();
    front->add(new UIMenu);
    front->add(new UIMenu);
    delete front;
    assert(menus_deleted == 2 && cameras_deleted == 1 && managers_deleted == 1);
    assert(!MenuManager::Instance);

    // The player and camera disappear before Popup in the game destructor.
    auto popup = std::make_unique<mmPopup>();
    popup->attach(nullptr);
    auto camera = std::make_unique<Camera>();
    MenuManager::Instance->borrow(camera.get());
    camera.reset();
    popup.reset();
    assert(menus_deleted == 4 && cameras_deleted == 2 && managers_deleted == 2);
    assert(!current_popup && !MenuManager::Instance);

    // Explicit manager destruction must unlink it without deleting the
    // popup's two menus or borrowed camera. Kill is safe to repeat.
    popup = std::make_unique<mmPopup>();
    popup->attach(nullptr);
    camera = std::make_unique<Camera>();
    auto manager = MenuManager::Instance;
    manager->borrow(camera.get());
    manager->Kill();
    assert(!manager->popup_camera_);
    delete manager;
    assert(!MenuManager::Instance && !popup->child_node_);
    assert(menus_deleted == 4 && cameras_deleted == 2 && managers_deleted == 3);
    popup.reset();
    camera.reset();
    assert(menus_deleted == 6 && cameras_deleted == 3 && managers_deleted == 3);

    // Tearing down an old tree does not clear a replacement's globals.
    auto old = std::make_unique<mmPopup>();
    old->attach(nullptr);
    popup = std::make_unique<mmPopup>();
    popup->attach(nullptr);
    auto* replacement = MenuManager::Instance;
    old.reset();
    assert(current_popup == popup.get() && MenuManager::Instance == replacement);
    popup.reset();
    assert(menus_deleted == 10 && managers_deleted == 5);
    assert(!MenuManager::Instance && !current_popup);
}
"""


if __name__ == "__main__":
    unittest.main()
