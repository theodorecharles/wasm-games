"""Isolated 32-bit checks of the supplied menu paths. No game, device or archive is opened."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import race_loop
    from . import dof, interface, launcher, selection, sound, widgets, text_roller, input as events, lamp, suspension
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import race_loop
    import dof, interface, launcher, selection, sound, widgets, text_roller, input as events, lamp, suspension
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"


class SelectionGuardTests(unittest.TestCase):
    def test_unknown_revision(self):
        with self.assertRaises(ValueError):
            selection.generate("")
        for _, patch in selection.PORTS.values():
            with self.assertRaises(ValueError):
                patch("")


@unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires supplied 1560 source and c++")
class SelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asm = (CODE / "game.asm").read_text()
        cls.cpp = selection.generate(cls.asm)

    def test_signatures(self):
        names = re.findall(r"^(?:void|i32|char\*) (\w+)::(\w+)\(", self.cpp, re.M)
        self.assertEqual(len(set(names)), len(names))
        for owner, method in names:
            self.assertRegex(self.asm, rf"(?m)^\?{method}@{owner}@@\S+ PROC PUBLIC$")
        self.assertNotIn("$asc_", self.cpp)
        for name in selection.SOURCES:
            self.assertTrue((CODE / name).is_file())

    def test_race_initialization(self):
        original = self.asm.split("?Init@RaceMenuBase@@QAEXH@Z PROC PUBLIC", 1)[1].split(
            "?Init@RaceMenuBase@@QAEXH@Z ENDP", 1)[0]
        method = self.cpp.split("void RaceMenuBase::Init(i32 host)", 1)[1].split("\n}", 1)[0]
        for name in ("AddTextRoller2", "AddTextDropdown", "AddBrackets", "AddBMLabel",
                     "AddTextField", "SetBstate", "ChangeLocalVals", "CityChange"):
            self.assertEqual(original.count("call ?" + name + "@"), method.count(name + "("), name)
        self.assertIn("host_ ? 5 : 4", method)
        self.assertIn("if (i == 2) SetFocusWidget(-1)", method)
        self.assertLess(method.index("ChangeLocalVals()"), method.index("CityChange()"))

    def test_garage_initialization(self):
        original = self.asm.split("?InitCarSelection@VehicleSelectBase@@QAEXHMMMM@Z PROC PUBLIC", 1)[1].split(
            "?InitCarSelection@VehicleSelectBase@@QAEXHMMMM@Z ENDP", 1)[0]
        method = self.cpp.split("void VehicleSelectBase::InitCarSelection(", 1)[1].split("\n}", 1)[0]
        for name in ("AddBMButton", "AddBMLabel", "AddTextDropdown", "SetLockedLabel", "SetShape",
                     "SetFocusWidget", "GetCarTitle", "SetReadWrite", "FillStats", "SetBstate"):
            self.assertEqual(original.count("call ?" + name + "@"), method.count(name + "("), name)
        self.assertEqual(original.count("call ?AddSlider@"), 5)
        self.assertLess(method.index("SetLockedLabel()"), method.index("SetShape("))
        self.assertLess(method.index("SetShape("), method.index("SetPick("))
        self.assertIn("Viewport Offset = 2.3f", original)
        self.assertIn("offset_ = {0, 2.3f, 0}", method)

    def test_source_headers(self):
        ports = {**selection.PORTS, "mmui/cr_settings.h": launcher.PORTS["mmui/cr_settings.h"]}
        ports["mmwidget/textroller2.h"] = text_roller.PORTS["mmwidget/textroller2.h"]
        ports["mmwidget/bm_button.h"] = widgets.PORTS["mmwidget/bm_button.h"]
        ports["arts7/view.h"] = lamp.PORTS["arts7/view.h"]
        ports["arts7/cullmgr.h"] = lamp.PORTS["arts7/cullmgr.h"]
        ports["mmeffects/damage.h"] = suspension.PORTS["mmeffects/damage.h"]
        ports["eventq7/event.h"] = events.PORTS["eventq7/event.h"]
        ports["arts7/dof.h"] = dof.PORTS["arts7/dof.h"]
        ports["mmaudio/sound.h"] = sound.PORTS["mmaudio/sound.h"]
        ports["arts7/camera.h"] = (
            "2546241d5f2ab1784aa0530a402f2a0849acbc3b395a263c979db00cc1340dd5",
            lambda src: src.replace("    Vector3 bg_color_ {};", "    friend class VehicleSelectBase;\n    Vector3 bg_color_ {};"))
        for name in ("mmui/racebase.h", "mmwidget/manager.h", "mmwidget/textdrop.h"):
            ports[name] = interface.PORTS[name]
        ports["data7/callback.h"] = (
            "d1c028ce6e6301853f010b477084fc8f9778abd5050da6ae284c1f158aabd18f",
            lambda src: src.replace("#else\n#    error This optimisation might not be valid",
                                    "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            for name, (digest, patch) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = Path(tmp) / name
                target.parent.mkdir(exist_ok=True)
                target.write_text(patch(raw.decode()))
            # eventq.h's quoted "event.h" must resolve to the same transformed
            # header used by the unit, as in the actual full-tree stage.
            shutil.copyfile(CODE / "eventq7/eventq.h", Path(tmp) / "eventq7/eventq.h")
            cmd = ["c++", "-m32", "-std=c++17", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                   "-D__wasm__", "-include", "cstring", "-include", "cfloat", "-include", str(CODE / "arts_pch.h"),
                   "-I" + tmp, "-I" + str(CODE), *("-I" + str(CODE / s) for s in ("data7", "mmwidget", "mmui", "arts7", "mmeffects", "mmaudio", "eventq7")),
                   "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                   "-I" + str(ENGINE_ROOT / "vendor/mem"), "-c", "-x", "c++", "-", "-o", "selection.o"]
            opt = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), check=True, timeout=45, text=True)
            subprocess.run(cmd, input=self.cpp, **opt)
            if shutil.which("nm"):
                imports = subprocess.run(["nm", "-uC", "selection.o"], capture_output=True, **opt).stdout
                for call in ("mmVehList::GetVehicleInfo(", "UIBMButton::LoadBitmap(", "UITextDropdown::AssignString(",
                             "mmRaceData::GetNumLaps(", "mmRaceData::GetNumOpponents(",
                             "AudSound::IsPlaying(", "AudSound::PlayOnce(", "mmDamage::Init(",
                             "mmDamage::Reset(", "Vector3::Rotate(", "agiMeshSet::DrawColor(", "agiMeshSet::DrawLitSph(",
                             "agiMeshSet::DrawLit(", "UIMenu::Update(", "agiTexSorter::Cull("):
                    self.assertIn(call, imports)
            for name in selection.SOURCES:
                with self.subTest(source=name):
                    scoped = [cmd[0], "-I" + str(Path(tmp, name).parent), *cmd[1:]]
                    subprocess.run(scoped, input=(CODE / name).read_text(), **opt)

    def test_single_event_defaults(self):
        enums = (CODE / "mmcityinfo/state.h").read_text()
        enum_code = "\n".join(re.search(rf"enum class {name} : i32\s*\{{[^}}]*\}};", enums).group()
                              for name in ("mmGameMode", "mmCRGameClass", "mmWeather", "mmTimeOfDay", "mmSkillLevel"))
        code = HOST.replace("/*ENUMS*/", enum_code)
        code += self.cpp[self.cpp.index("void RaceMenuBase::WidgetOnOff("):self.cpp.index("namespace {")]
        loop = race_loop.generate(self.asm)
        code += "\nstruct mmGame { struct { ::RaceData* data; auto get() { return data; } } RaceData; };\n"
        code += loop[loop.index("static bool RaceSettingsMatch("):loop.index("static i32 RacePassed(")]
        self._probe(code + EVENT_DEFAULTS)

    def test_local_selection(self):
        enums = (CODE / "mmcityinfo/state.h").read_text()
        enum_code = "\n".join(re.search(rf"enum class {name} : i32\s*\{{[^}}]*\}};", enums).group()
                              for name in ("mmGameMode", "mmCRGameClass", "mmWeather", "mmTimeOfDay", "mmSkillLevel"))
        code = HOST.replace("/*ENUMS*/", enum_code) + self.cpp[len(selection.HEADERS):self.cpp.index("namespace {")]
        code += self.cpp[self.cpp.index("void loadRaceTable("):self.cpp.index("UIIcon* raceIcon(")]
        code += self.cpp[self.cpp.index("i32 RaceMenuBase::IsEnvEnabled()"):self.cpp.index("void RaceMenuBase::Init(")]
        code += self.cpp[self.cpp.index("void VehicleSelectBase::SetLockedLabel()"):
                         self.cpp.index("void VehicleSelectBase::InitCarSelection(")]
        code += self.cpp[self.cpp.index("void VehicleSelectBase::PreSetup()"):
                         self.cpp.index("void (*mmVehicleForm::Lighter)")]
        # Exercise the transmission button with the standalone b32=bool ABI.
        body = self.cpp.split("void VehicleSelectBase::InitCarSelection(", 1)[1]
        code += "void VehicleSelectBase::BindTransmission() {\n"
        code += body[body.index("    auto_transmission_ ="):body.index("    FillStats();")]
        self._probe(code + "}\n" + CASES)

    def test_preview(self):
        form = self.cpp[self.cpp.index("void (*mmVehicleForm::Lighter)"):]
        self._probe(PREVIEW_HOST + form + PREVIEW_CASES)

    def _probe(self, code):
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            opts = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), check=True, text=True)
            subprocess.run(["c++", "-m32", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-x", "c++", "-", "-o", "probe"], input=code, timeout=30, **opts)
            subprocess.run(["./probe"], timeout=5, **opts)


HOST = r"""
#include <algorithm>
#include <cassert>
#include <cstring>
#include <functional>
#include <string>
using i16 = short; using i32 = int; using u32 = unsigned; using f32 = float;
static_assert(sizeof(void*) == 4);
/*ENUMS*/
struct {
    mmGameMode GameMode; mmCRGameClass CRGameClass; mmSkillLevel Difficulty;
    mmWeather Weather; mmTimeOfDay TimeOfDay;
    i32 EventId, NumLaps, UnlockAllRaces, CRIsRobber, CurrentCar, CurrentColor;
    char CarName[80]; bool AutoTransmission;
    f32 MaxOpponents, RaceDifficulty, AmbientDensity, CopDensity, PedDensity, TimeLimit;
} MMSTATE;
std::string logbook;
struct uiWidget {
    const char* tag;
    explicit uiWidget(const char* s): tag(s) {}
    void TurnOn() { logbook += tag; logbook += '+'; }
    void TurnOff() { logbook += tag; logbook += '-'; }
};
struct UIBMButton : uiWidget {
    using uiWidget::uiWidget;
    void LoadBitmap(char* name) { logbook += tag; logbook += name; }
    bool IsKilled() const { return killed; }
    bool killed = false;
    void SetReadOnly(int on) { logbook += on ? "ro" : "rw"; }
    void Kill() { killed = true; logbook += "X"; }
    void Unkill() { killed = false; logbook += "O"; }
} blue("B"), red("R"), env("E");
struct CRSettings {
    int team_{};
    UIBMButton *blue_team_ = &blue, *red_team_ = &red;
    void SetTeamWidget(); void SetTeamWidgets();
};
struct UITextDropdown : uiWidget {
    using uiWidget::uiWidget;
    int mask = 555, value = 555;
    void SetDisabledMask(int m) { mask = m; logbook += "mask"; }
    void SetValue(int n) { value = n; logbook += "value"; }
    void AssignString(std::string text) { logbook += text; }
} list("D");
struct Camera {
    float fov_ = 0;
    void SetViewport(f32 x, f32 y, f32 w, f32 h, i32 which) {
        assert(x == 1 && y == 2 && w == 3 && h == 4 && which == 1);
        logbook += "view";
    }
} camera;
struct { int Difficulty; } MMCURRPLAYER;
struct Manager { Camera* GetCamera() { return &camera; } const char *string7C = "check", *string9C = "circuit", *stringA4 = "blitz"; } manager;
Manager* MenuMgr() { return &manager; }
struct {
    struct City {
        const char* RaceDir = "city";
        int CheckpointCount = 0, CircuitCount = 1, BlitzCount = 0;
    } city;
    City* GetCurrentCity() { return &city; }
} cities;
auto* CityListPtr = &cities;
struct RaceData {
    int count, laps, opponents;
    void Load(char* path) { logbook += path; }
    int GetNumRaces() { return count; }
    int GetNumLaps(int, mmSkillLevel s) { return s == mmSkillLevel::Amateur ? laps : 5; }
    int GetNumOpponents(int, mmSkillLevel s) { return s == mmSkillLevel::Amateur ? opponents : 6; }
    int GetNumCops(int e, mmSkillLevel) { return 10 + e; }
    float GetPedDensity(int, mmSkillLevel) { return .75f; }
    float GetAmbientDensity(int, mmSkillLevel) { return .125f; }
    int GetTimeOfDay(int, mmSkillLevel) { return 2; }
    int GetWeather(int, mmSkillLevel) { return 3; }
    float GetTimeLimit(int, mmSkillLevel) { return 99.f; }
    float GetDifficulty(int, mmSkillLevel) { return .375f; }
};
using mmRaceData = RaceData;
UIBMButton blitz_mode("BM"), circuit_mode("CM"), checkpoint_mode("CP");
uiWidget lap("L"), blitz("B"), opponent("O"), team("T"), limit("M");
struct RaceMenuBase {
    UIBMButton* mode_buttons_[3] = {&blitz_mode, &circuit_mode, &checkpoint_mode};
    struct { void Call() { logbook += "setup"; } } on_city_setup_;
    void CityChange();
    int host_ = 0, race_type_ = 0, lap_index_ = 0, opponent_index_ = 0;
    int progress_mask_ = 7, checkpoint_mask_ = 2, circuit_mask_ = 4, blitz_mask_ = 1;
    int weather_index_ = 0, time_index_ = 0;
    RaceData checkpoint_{3,3,3}, circuit_{4,2,4}, blitz_{5,3,2};
    uiWidget *lap_widget_ = &lap, *blitz_widget_ = &blitz, *opponent_widget_ = &opponent;
    uiWidget *team_widget_ = &team, *limit_widget_ = &limit;
    UITextDropdown* race_list_ = &list;
    UIBMButton* environment_ = &env;
    void UsesLobby(int n) { logbook += n ? "yes" : "no"; }
    void WidgetOnOff(i32, uiWidget*); void SetRW(); void FocusDescription(i32);
    void LapsCallback(); void WPCallback(); void AICallback(); void ChangeLocalVals();
    void SetStateRace(); void SyncRaceState(); void GameCallback(); i32 IsEnvEnabled();
};
struct mmVehInfo { i32 IsLocked; char BaseName[40], Description[40], Colors[80];
    i32 Valid=1, Horsepower=200, TopSpeed=110, Mass=3150, Durability=70;
};
struct VehicleList {
    i32 NumVehicles = 2;
    mmVehInfo cars[2]{{0, "0", "First", "red|blue"}, {1, "1", "Second", "white|gray|black"}};
    i32 GetVehicleID(char* n) { return n[0] - '0'; }
    mmVehInfo* GetVehicleInfo(i32 id) { assert(id >= 0 && id < NumVehicles); return cars + id; }
} vehicles;
VehicleList* VehicleListPtr = &vehicles;
struct string : std::string {
    using std::string::operator=;
    int NumSubStrings() const {
        int count = 1;
        for (char c : *this) if (c == '|') ++count;
        return count;
    }
};
struct Node {
    bool active = false;
    float delta_ = 0;
    void SetBitmapName(string* names) { logbook += *names; }
    void ActivateNode() { active = true; }
    void DeactivateNode() { active = false; }
} lock_label, lock_icon;
struct Form {
    int color_index_ = 0;
    bool vehicle_mesh_ = true;
    struct { int state = -1; void Reset(i32 v) { state = v; } } damage_;
};
enum { EQ_KEY_Z = 0x2C, EQ_KEY_X = 0x2D, EQ_KEY_D = 0x20, EQ_KEY_R = 0x13 };
struct eqEventHandler {
    bool key_states_[256] = {};
    static inline eqEventHandler* SuperQ;
} events;
struct UIMenu {
    void Update() { logbook += "update"; }
    std::function<void()> trigger;
    i32* cell = nullptr;
    void AddBMButton(i32 id, const char* name, f32 x, f32 y, i32 kind, std::function<void()> fn,
                     i32* value, i32 choice, i32 sound) {
        assert(id == -1 && !std::strcmp(name, "veh_auto") && x > .299f && x < .301f && y > .899f && y < .901f);
        assert(kind == 6 && choice == -1 && sound == 0);
        trigger = fn;
        cell = value;
    }
};
struct Announcement {
    int ActiveSound = -1, plays = 0;
    bool playing = false;
    bool IsPlaying(int index) { assert(!index); return playing; }
    void PlayOnce(float x, float y) { assert(x == -1 && y == -1); ++plays; playing = true; }
} announcement;
struct VehicleSelectBase : UIMenu {
    string lock_names_;
    i32 label_skill_ = -1, auto_transmission_ = 0;
    f32 view_x_ = 1, view_y_ = 2, view_w_ = 3, view_h_ = 4;
    void SetLockedLabel(); void Update(); void PreSetup(); void PostSetup(); void BindTransmission();
    i32 car_ = 0, picked_car_ = 0, colors_[2] = {}, last_unlocked_ = -1, showcase_ = 0;
    f32 vehicle_stats_[8] = {1,2,3,4,5,6,7,8}, stats_[4] = {}, field_of_view_[2] = {1.5f, 2.5f};
    Form forms_[2];
    f32 stat_min_[4] = {1e6f,1e6f,1e6f,1e6f}, stat_max_[4] = {};
    i32 LoadStats(char*); void AssignVehicleStats(i32, f32, f32, f32, f32);
    Node *lock_label_ = &lock_label, *lock_icon_ = &lock_icon, rotations_[2];
    Announcement* title_sound_ = &announcement;
    UITextDropdown* color_list_ = &list;
    void CarMod(i32&); void SetPick(i32, i16); void SetLastUnlockedVehicle();
    char* GetCarTitle(i32, char*, i16, string*);
    void DecCar(); void IncCar(); void TDPickCB(); void ColorCB(); void SetShowcaseFlag();
    void IncColor(); void DecColor();
    i32 CurrentVehicleIsLocked(); void AllSetCar(char*, i32); void FillStats();
};
"""

EVENT_DEFAULTS = r"""
int main() {
    (void)CityListPtr;
    (void)MMCURRPLAYER;
    RaceMenuBase menu;
    for (int amateur=1; amateur<=7; ++amateur) {
        menu.circuit_.opponents=amateur;
        menu.blitz_.laps=amateur;
        for (auto skill : {mmSkillLevel::Professional, mmSkillLevel::Amateur}) {
            MMSTATE.Difficulty=skill;
            for (auto mode : {mmGameMode::Blitz, mmGameMode::Circuit}) {
                MMSTATE.GameMode=mode;
                MMSTATE.EventId=1;
                auto& data = mode==mmGameMode::Circuit ? menu.circuit_ : menu.blitz_;
                mmGame game{{&data}};
                menu.SyncRaceState();
                assert(RaceSettingsMatch(game, mode));
                assert(menu.lap_index_+1==data.GetNumLaps(1,skill));
                if (mode==mmGameMode::Circuit)
                    assert(menu.opponent_index_+1==data.GetNumOpponents(1,skill));
                ++MMSTATE.NumLaps;
                assert(!RaceSettingsMatch(game, mode));
                menu.SyncRaceState();
                assert(RaceSettingsMatch(game, mode));
                // Custom choices retain the previous range even if this
                // difficulty specifies a smaller default.
                if (mode==mmGameMode::Circuit) {
                    menu.opponent_index_=20;
                    menu.AICallback();
                    assert(MMSTATE.MaxOpponents==std::max(amateur,data.GetNumOpponents(1,skill)));
                } else {
                    menu.lap_index_=20;
                    menu.WPCallback();
                    assert(MMSTATE.NumLaps==std::max(amateur,data.GetNumLaps(1,skill)));
                }
            }
        }
    }
    menu.host_=1;
    menu.blitz_.laps=2;
    menu.circuit_.opponents=3;
    MMSTATE.Difficulty=mmSkillLevel::Professional;
    menu.lap_index_=menu.opponent_index_=9;
    menu.WPCallback();
    menu.AICallback();
    assert(MMSTATE.NumLaps==2 && MMSTATE.MaxOpponents==3);
}
"""

CASES = r"""
void expect(const char* trace) { assert(logbook == trace); logbook.clear(); }
int main() {
    CRSettings cr;
    MMSTATE.CRIsRobber = 1;
    cr.SetTeamWidget();
    assert(cr.team_ == 1);
    cr.SetTeamWidgets(); expect("B-R-");
    MMSTATE.CRGameClass = mmCRGameClass::CopsRobbers;
    cr.SetTeamWidgets(); expect("B+R+Bcrt_copRcrt_robber");
    MMSTATE.CRGameClass = mmCRGameClass::RobberTeams;
    cr.SetTeamWidgets(); expect("B+R+Bcrt_blueRcrt_red");

    RaceMenuBase menu;
    MMSTATE.Difficulty = mmSkillLevel::Professional;
    MMSTATE.EventId = 1;
    MMSTATE.GameMode = mmGameMode::Checkpoint;
    menu.SyncRaceState(); expect("maskvalueyesL-B-O-T-M-rwOD+check");
    assert(menu.race_type_ == 2 && list.value == 1 && list.mask == ~7);
    assert(MMSTATE.MaxOpponents == 6 && MMSTATE.NumLaps == 1);
    assert(MMSTATE.CopDensity == 11 && MMSTATE.TimeLimit == 99 && MMSTATE.RaceDifficulty == .375f);
    assert(MMSTATE.PedDensity == .75f && MMSTATE.AmbientDensity == .125f);
    assert(menu.time_index_ == 3 && menu.weather_index_ == 4);

    MMSTATE.GameMode = mmGameMode::Circuit;
    menu.SyncRaceState(); expect("maskyesL-B-O-T-M-L-O-roXD+circuit");
    assert(menu.race_type_ == 1 && MMSTATE.MaxOpponents == 6 && MMSTATE.NumLaps == 5);
    assert(menu.opponent_index_ == 5 && menu.lap_index_ == 4 && list.mask == 0);
    MMSTATE.EventId = 2;
    menu.SetRW(); expect("L-B-O-T-M-L+O+rwO");
    menu.host_ = 1;
    menu.SetRW(); expect("L-B-O-T-M-L+O+O-rwO");
    menu.host_ = 0;
    MMSTATE.GameMode = mmGameMode::Blitz;
    menu.SyncRaceState(); expect("maskyesL-O-T-M-B-roXD+blitz");
    assert(menu.race_type_ == 0 && MMSTATE.NumLaps == 5 && menu.lap_index_ == 4);
    MMSTATE.UnlockAllRaces = 1;
    menu.SetRW(); expect("L-O-T-M-B+rwO");
    MMSTATE.UnlockAllRaces = 0;
    MMSTATE.EventId = 32;
    menu.SyncRaceState(); expect("yesL-O-T-M-B+rwOD+blitz");
    assert(MMSTATE.EventId == 0);

    MMSTATE.GameMode = mmGameMode::Cruise;
    menu.SyncRaceState(); expect("noL-B-O-T-M-rwOD-");
    assert(menu.race_type_ == 3 && MMSTATE.PedDensity == .25f && MMSTATE.AmbientDensity == .5f);
    assert(MMSTATE.CopDensity == 1 && menu.weather_index_ == 1 && menu.time_index_ == 2);
    MMSTATE.GameMode = mmGameMode::CnR;
    menu.SyncRaceState(); expect("masknoL-B-T+M+roXD-");
    assert(menu.race_type_ == 0 && list.mask == -1);
    menu.host_ = 1;
    menu.SyncRaceState(); expect("masknoL-B-T+M+O-rwOD-");
    assert(menu.race_type_ == 4);
    menu.WidgetOnOff(0, nullptr);
    menu.lap_index_ = -2;
    menu.WPCallback(); assert(menu.lap_index_ == 0 && MMSTATE.NumLaps == 1);
    menu.opponent_index_ = -3;
    menu.AICallback(); assert(menu.opponent_index_ == 0 && MMSTATE.MaxOpponents == 1);
    menu.lap_index_ = 8;
    menu.LapsCallback(); assert(MMSTATE.NumLaps == 9);

    menu.host_ = 0;
    menu.race_type_ = 1;
    MMSTATE.EventId = 3;
    menu.GameCallback(); expect("maskyesL-B-O-T-M-L-O-roXD+circuit");
    assert(MMSTATE.GameMode == mmGameMode::Circuit && MMSTATE.EventId == 0 && !menu.IsEnvEnabled());
    menu.race_type_ = 0;
    menu.GameCallback(); expect("maskyesL-O-T-M-B+rwOD+blitz");
    assert(MMSTATE.GameMode == mmGameMode::Blitz && menu.IsEnvEnabled());

    menu.CityChange(); expect("Xcity\\mmcircuitdataOXsetupnoL-B-O-T-M-rwOD-");
    assert(menu.race_type_ == 3 && MMSTATE.GameMode == mmGameMode::Cruise);
    assert(blitz_mode.killed && checkpoint_mode.killed && !circuit_mode.killed);
    cities.city.CheckpointCount = cities.city.BlitzCount = 1;
    cities.city.CircuitCount = 0;
    menu.race_type_ = 0;
    menu.CityChange(); expect("city\\mmracedataOXcity\\mmblitzdataOsetupmaskyesL-O-T-M-B+rwOD+blitz");
    assert(!blitz_mode.killed && !checkpoint_mode.killed && circuit_mode.killed);

    VehicleSelectBase cars;
    char name[] = "1";
    assert(!cars.CurrentVehicleIsLocked());
    cars.AllSetCar(name, 5); expect("white|gray|black");
    assert(cars.CurrentVehicleIsLocked() && cars.colors_[1] == 5 && cars.stats_[0] == 5 && cars.stats_[3] == 8);
    cars.AllSetCar(name, 6); expect("");
    assert(cars.colors_[1] == 6 && cars.colors_[0] == 0 && MMSTATE.CurrentColor == 0);
    assert(lock_label.active && lock_icon.active && cars.forms_[1].color_index_ == -0xDFDFE0);
    assert(!cars.rotations_[0].active && cars.rotations_[1].active && cars.rotations_[1].delta_ == 1.f);
    assert(announcement.plays == 0 && camera.fov_ == 2.5f && !std::strcmp(MMSTATE.CarName, "1"));
    cars.SetLastUnlockedVehicle(); expect("red|blue");
    assert(!lock_label.active && !lock_icon.active && cars.last_unlocked_ == 0 && cars.car_ == 0);
    assert(announcement.plays == 1 && announcement.ActiveSound == 0 && camera.fov_ == 1.5f);
    cars.DecCar(); expect("white|gray|black");
    assert(cars.car_ == 1 && announcement.plays == 1 && announcement.ActiveSound == 1);
    MMSTATE.CurrentColor = 2; cars.ColorCB();
    cars.IncColor(); assert(MMSTATE.CurrentColor == 0);
    cars.DecColor(); assert(MMSTATE.CurrentColor == 2);
    cars.IncCar(); expect("red|blue");
    assert(cars.car_ == 0);
    cars.picked_car_ = 1;
    cars.TDPickCB(); expect("white|gray|black");
    assert(MMSTATE.CurrentColor == 2);
    cars.SetShowcaseFlag(); assert(cars.showcase_ == 1);
    char caption[80];
    cars.GetCarTitle(1, caption, 0, nullptr);
    assert(!std::strcmp(caption, "Second"));
    MMSTATE.AutoTransmission = true;
    cars.BindTransmission();
    assert(cars.cell && *cars.cell == 1);
    *cars.cell = 0; cars.trigger(); assert(!MMSTATE.AutoTransmission);
    *cars.cell = 1; cars.trigger(); assert(MMSTATE.AutoTransmission);

    cars.PostSetup(); assert(!cars.rotations_[1].active);
    cars.PreSetup(); expect("ulock_am0|ulock_am1viewvalue");
    assert(!cars.showcase_ && cars.car_ == 1 && cars.rotations_[1].active && list.value == 2);
    cars.PostSetup();
    MMSTATE.AutoTransmission = false;
    MMCURRPLAYER.Difficulty = 1;
    cars.PreSetup(); expect("ulock_pr0|ulock_pr1viewred|bluevalue");
    assert(cars.car_ == 0 && cars.rotations_[0].active && !cars.rotations_[1].active && !*cars.cell);
    cars.PreSetup(); expect("viewvalue");

    cars.Update(); expect("update");
    eqEventHandler::SuperQ = &events;
    events.key_states_[EQ_KEY_Z] = events.key_states_[EQ_KEY_X] = true;
    events.key_states_[EQ_KEY_D] = events.key_states_[EQ_KEY_R] = true;
    cars.Update(); expect("update");
    assert(camera.fov_ > 1.489f && camera.fov_ < 1.491f && cars.forms_[0].damage_.state == 1 && cars.forms_[1].damage_.state == -1);
    events.key_states_[EQ_KEY_Z] = events.key_states_[EQ_KEY_D] = false;
    cars.Update(); expect("update");
    assert(camera.fov_ == 1.5f && cars.forms_[0].damage_.state == 0);
    cars.forms_[0].vehicle_mesh_ = false;
    events.key_states_[EQ_KEY_D] = true;
    cars.Update(); expect("update");
    assert(cars.forms_[0].damage_.state == 0);

    vehicles.cars[0].IsLocked = 1;
    cars.last_unlocked_ = -1;
    cars.SetLastUnlockedVehicle(); expect("");
    vehicles.cars[1].Valid = 0;
    assert(cars.LoadStats(nullptr) == 1);
    assert(cars.vehicle_stats_[0] == 200 && cars.vehicle_stats_[1] == 110);
    assert(cars.vehicle_stats_[2] == 70 && cars.vehicle_stats_[3] == 3150);
    assert(cars.vehicle_stats_[4] == 5 && cars.vehicle_stats_[7] == 8);
    cars.AssignVehicleStats(-1, 2000, 2, 3, 4);
    cars.AssignVehicleStats(2, 2000, 2, 3, 4);
    cars.AssignVehicleStats(1, 100, 300, 5000, 40);
    assert(cars.stat_min_[0] == 50 && cars.stat_min_[1] == 55 && cars.stat_min_[2] == 20 && cars.stat_min_[3] == 1575);
    assert(cars.stat_max_[0] == 220 && cars.stat_max_[1] == 330 && cars.stat_max_[2] == 77 && cars.stat_max_[3] == 5500);
    vehicles.NumVehicles = 0;
    cars.AllSetCar(name, 1); cars.ColorCB(); cars.IncColor(); cars.DecColor();
    assert(cars.CurrentVehicleIsLocked());
    cars.SetPick(-1, 0); expect("");
}
"""


PREVIEW_HOST = r"""
#include <cassert>
#include <string>
using u8 = unsigned char; using u32 = unsigned; using i32 = int;
constexpr i32 MESH_SET_KEEP_LOADED=256, MESH_SET_UV=1, MESH_SET_NORMAL=2, MESH_SET_CPV=4;
constexpr u32 MESH_DRAW_CLIP=1, MESH_DRAW_DYNTEX=8;
#define MESH_DRAW_VARIANT(index) ((index)<<4)
std::string trace;
struct Vector3 {} origin;
struct agiTexDef {} reflection;
struct agiMeshSet;
using LighterFn = void (*)(u8*, u32*, u32*, agiMeshSet*);
void agiMeshLighterTriple(u8*, u32*, u32*, agiMeshSet*) { trace+="triple"; }
void agiMeshLighterUpdateColors() { trace+="L"; }
struct {
    bool software = false, stipple = false;
    void SetZWrite(bool value) { assert(value); trace+="W"; }
    void SetZEnable(bool value) { assert(value); trace+="Z"; }
    bool GetSoftwareRendering() { return software; }
    void SetStippledAlpha(bool value) { stipple = value; trace += value ? "+" : "-"; }
} agiCurState;
struct {
    void SetWorld(int world) { assert(world == 123); trace+="C"; }
} camera;
struct { decltype(camera)* current_camera_ = &camera; } manager;
struct { int key = 123; int* GetCurrentMatrix() { return &key; } } simulation;
auto CullMgr() { return &manager; }
auto Sim() { return &simulation; }
u8 stored[1] = {1}, local[1] = {2};
struct agiMeshSet {
    bool shadow;
    u8* TextureIndices = stored;
    u8 VariationCount = 2;
    bool ready[2] = {true, true};
    u32 last = 0;
    bool IsFullyResident(int variant) {
        assert(variant >= 0 && variant < VariationCount);
        trace += shadow ? "s" : variant ? "b" : "a";
        return ready[variant];
    }
    void Draw(u32 flags) {
        assert(TextureIndices == (shadow ? stored : local));
        if (shadow) assert(flags == 1);
        trace += shadow ? "S" : "D";
        last = flags;
    }
    void DrawColor(u32 color, u32 flags) {
        assert(TextureIndices == (shadow ? stored : local));
        assert(agiCurState.stipple == shadow);
        assert(color == (shadow ? 0x80FFFFFFu : 0xFF202020u));
        trace += shadow ? "B" : "K";
        last = flags;
    }
    void DrawLitSph(LighterFn fn, agiTexDef* texture, u32 flags) {
        assert(fn == agiMeshLighterTriple && texture == &reflection && TextureIndices == local);
        trace += "R";
        last = flags;
    }
    void DrawLit(LighterFn fn, u32 flags, void* unused) {
        assert(fn == agiMeshLighterTriple && !unused && TextureIndices == local);
        trace += "H";
        last = flags;
    }
} vehicle{false}, shadow{true};
struct Sorter {
    void Cull(int immediate) {
        assert(immediate && vehicle.TextureIndices == stored);
        trace+="!";
    }
} sorter;
auto TexSorter() { return &sorter; }
agiMeshSet* GetMeshSet(char* name, char* group, Vector3* offset, i32 flags) {
    assert(offset == &origin && flags == 0x107);
    if (!*name) return nullptr;
    assert(std::string(name) == "test");
    if (std::string(group) == "H") { trace+="body"; return &vehicle; }
    assert(std::string(group) == "SHADOW_H");
    trace+="shadow";
    return &shadow;
}
void Errorf(const char* format, char* name, char* group) {
    assert(!*name && *group == 'H' && std::string(format).find("SetShape") != std::string::npos);
    trace+="error";
}
struct mmVehicleForm {
    static LighterFn Lighter;
    static agiTexDef* SphMapTex;
    agiMeshSet* vehicle_mesh_ = nullptr;
    agiMeshSet* shadow_mesh_ = nullptr;
    u32 draw_color_ = 0;
    i32* color_pointer;
    i32 color_index_ = 0;
    struct {
        agiMeshSet* mesh_ = nullptr;
        u8* surfaces_ = local;
        void Init(agiMeshSet* m) { assert(m == &vehicle); mesh_ = m; trace+="init"; }
    } damage_;
    void SetShape(char*,char*,char*,Vector3*);
    void Cull();
};
"""

PREVIEW_CASES = r"""
void expect(const char* events) {
    assert(trace == events);
    assert(vehicle.TextureIndices == stored && !agiCurState.stipple);
    trace.clear();
}
int main() {
    char missing[] = "", name[] = "test", body[] = "H", shade[] = "SHADOW_H";
    mmVehicleForm form;
    i32 color = 1;
    form.color_pointer = &color;
    form.SetShape(missing, body, shade, &origin); expect("error");
    form.SetShape(name, body, shade, &origin); expect("bodyinitshadow");
    vehicle.ready[1] = false;
    form.Cull(); expect("CLbasWZS!H!");
    assert(vehicle.last == 0x09 && form.draw_color_ == 0);
    vehicle.ready[1] = true;
    form.Cull(); expect("CLbbsWZS!H!");
    assert(vehicle.last == 0x19 && form.draw_color_ == 1);
    color = -1;
    form.Cull(); expect("CLbsWZS!H!");
    color = 99;
    form.Cull(); expect("CLbsWZS!H!");
    shadow.ready[0] = false;
    form.Cull(); expect("CLbs");
    shadow.ready[0] = true;
    shadow.VariationCount = 0;
    form.Cull(); expect("CLb");
    shadow.VariationCount = 1;
    agiCurState.software = true;
    form.Cull(); expect("CLbsWZ+B-!D!");
    form.SphMapTex = &reflection;
    form.Cull(); expect("CLbsWZ+B-!R!");
    form.color_index_ = -0xDFDFE0;
    form.Cull(); expect("CLbsWZ+B-!K!");
    assert(vehicle.last == 0x19 && shadow.last == 1);
}
"""
