"""Offline driver and Hall of Fame tests. Only synthetic profiles and UI observers."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import dialogs, menus, profile
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_profile_write import BUFFER_OUTPUT
else:
    import dialogs
    import menus
    import profile
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_profile_write import BUFFER_OUTPUT

PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"
CODE = ENGINE_ROOT / "code/midtown"


def method(source, signature):
    start = source.index(signature)
    return source[start:source.index("\n}", start) + 2] + "\n"


class DialogTests(unittest.TestCase):
    def test_guard(self):
        with self.assertRaises(ValueError):
            dialogs.generate("?PlayerFillStats@mmInterface@@AAEXXZ PROC PUBLIC")
        for _, patch in dialogs.PORTS.values():
            with self.assertRaises(ValueError):
                patch("")

    @unittest.skipUnless(CODE.is_dir(), "requires supplied 1560 source")
    def test_layout(self):
        for path, (digest, patch) in dialogs.PORTS.items():
            raw = (CODE / path).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), digest)
            with self.assertRaises(ValueError):
                patch(patch(raw.decode()))

    def check_cpp(self, code):
        scratch = TEST_ROOT / "dialogs"
        scratch.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            binary = Path(directory) / "check"
            command = ["c++", "-m32", "-ffp-contract=off", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                       "-I" + str(PORT), "-x", "c++", "-", "-o", str(binary)]
            subprocess.run(command, input=code, text=True, cwd=directory,
                           env=dict(os.environ, TMPDIR=directory), timeout=30, check=True)
            subprocess.run([str(binary)], cwd=directory, timeout=5, check=True)

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_filters_and_scrolling(self):
        source = dialogs.generate((CODE / "game.asm").read_text())
        methods = [method(source, sig) for sig in (
            "void mmCompRaceRecord::SelectIfRaceType", "void Dialog_HallOfFame::SetSortState",
            "void Dialog_DriverRec::SetSortState", "void mmCompDRecord::Cull",
            "template <typename Row>\nstatic Row** appendRow",
        )]
        scroll = source[source.index("void UICompositeScroll::RemoveAllComponentChildren"):
                        source.index("void UICompositeScroll::CaptureAction")]
        self.check_cpp(_HEAD + _LIST + "".join(methods) + scroll + _LIST_CHECKS)

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_profile_and_leaderboard(self):
        source = dialogs.generate((CODE / "game.asm").read_text())
        methods = [method(source, sig) for sig in (
            "void Dialog_NewPlayer::PreSetup", "void Dialog_NewPlayer::EnterNewPlayer", "void Dialog_Message::Init",
        )]
        code = (_HEAD + _PROFILE + "".join(methods) + dialogs._RESULTS + dialogs._STORAGE
                + dialogs._PROFILE + dialogs._LOAD)
        self.check_cpp(code + _PROFILE_CHECKS)


    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_confirmed_driver_archive(self):
        # Use the actual Open1560 directory layout and binary codec. An isolated
        # temporary working directory stands in for the browser filesystem.
        header = (CODE / "mmcityinfo/playerdir.h").read_text()
        header = header[header.index("class mmPlayerDirectory final"):header.index("check_size(")]
        destructor = menus.DESTRUCTION
        destructor = destructor[destructor.index("mmPlayerDirectory::~"):destructor.index("WArray::~")]
        paths = profile.PRELUDE[profile.PRELUDE.index("namespace {\nconstexpr i32 configVersion"):]
        storage = dialogs._STORAGE[:dialogs._STORAGE.index("bool profileFileMissing")]
        storage += method(dialogs._STORAGE, "bool validDriverIndex") + "}\n"
        self.check_cpp(_HEAD + _ARCHIVE_IO + BUFFER_OUTPUT + header.replace(" override", "") + paths
                       + profile.DIRECTORY + destructor + _ARCHIVE_UI + storage
                       + dialogs._ARCHIVE + _ARCHIVE_CHECKS)


_HEAD = r"""
#include <cassert>
#include <algorithm>
#include <string>
#include <cstring>
#include <cstdio>
#include <vector>
using f32 = float;
using i32 = int;
using b32 = bool;
using u32 = unsigned;
using i8 = signed char;
#define LOC_TEXT(s) (s)
struct Callback { int count = 0; void Call() { ++count; } };
"""

_LIST = r"""
struct eqEvent { struct { int Modifiers, Key; } Key; struct { int Buttons; } Mouse; };
struct VSWidget {
    int segments_ = 20, span_ = 1, changes = 0;
    float left_ = 0, right_ = 0, top_ = 0, bottom_ = 0;
    void SetTrough(float f) { span_ = std::clamp(int(f * segments_) - 1, 1, segments_ - 1); }
    void Switch(int,float,float) {}
    bool Action(eqEvent,float,float,int) { return false; }
    void Dec() { --changes; }
    void Inc() { ++changes; }
};
struct Manager {
    bool HasFocusedWidget() { return false; }
    void RegisterWidgetFocus(int,float,float,float,float,void*) {}
    void PlaySound(int) {}
} manager;
Manager* MenuMgr() { return &manager; }
const char* AngelReadString(int index) { return index == 325 ? "Score" : "Time"; }
struct Pipeline {
    int frame_y = -1, draws = 0;
    void CopyBitmap(int,int,void*,int,int y,int,int) { frame_y = y; ++draws; }
} pipeline;
Pipeline* Pipe() { return &pipeline; }
struct mmTextNode {
    std::string lines[10];
    void SetString(int i, const char* text) { assert(i >= 0 && i < 10); lines[i] = text; }
};
struct mmCompBase {
    int category_ = 0, selected_ = 1;
    bool active = false;
    std::string label;
    float y = 0;
    void ActivateNode() { active = true; }
    void DeactivateNode() { active = false; }
    void SetPosition(mmTextNode* node, int line, float) { node->SetString(line,label.c_str()); }
    void SetBltXY(float,float value) { y = value; }
    void SetGeometry(float,float,float,float) {}
    void DisableBlt() {}
};
struct mmCompDRecord : mmCompBase {
    void* icon_ = this;
    int status_ = 0, image_x_ = 0, image_y_ = 0, frame_height_ = 12, image_width_ = 10;
    void Cull();
};
struct mmCompRaceRecord : mmCompBase { void SelectIfRaceType(int,int); };
struct asNode {
    int children = 0;
    void RemoveChild(mmCompBase*) { --children; }
    void AddChild(mmCompBase*) { ++children; }
    void Reset() {}
    void Update() {}
};
struct UICompositeScroll : asNode {
    mmCompBase** rows_ = nullptr;
    mmTextNode text, *text_ = &text;
    VSWidget bar, *scrollbar_ = &bar;
    Callback callback_;
    int Active = 0, count_ = 0, offset_ = 0, matching_ = 0, visible_ = 2, highlighted_ = -1;
    int selected_ = 0, thumb_ = 0, selection = -1, *selection_ = &selection, MouseButton = 0;
    float left_ = .125f, top_ = .25f, row_height_ = .125f, width_ = .5f, height_ = .25f;
    float MouseX = 0, MouseY = 0;
    void SetHightlight() {}
    void RemoveAllComponentChildren(); void AddComponent(mmCompBase*);
    void SetPosition(int); void Redraw(); void Reset(); void Clear(); void Update();
    int GetSelectedCount(); int GetHit(float,float); void Action(eqEvent); void Switch(b32);
    void SetVScrollVals(); void SetVScrollPos(); void VScrollCB();
};
struct Dialog_HallOfFame {
    mmCompRaceRecord* rows_[6] {};
    int count_ = 6, category_ = 4, ranking_ = 1;
    UICompositeScroll* scroll_;
    mmTextNode* headings_;
    void SetSortState();
};
struct Dialog_DriverRec {
    mmCompDRecord* rows_[3] {};
    int count_ = 3, category_ = 4;
    UICompositeScroll* scroll_;
    void SetSortState();
};
"""

_LIST_CHECKS = r"""
int main() {
    UICompositeScroll list;
    list.Switch(true);
    assert(list.Active);
    list.Switch(false);
    assert(!list.Active);
    mmTextNode headings;
    Dialog_HallOfFame hall;
    hall.headings_ = &headings;
    hall.scroll_ = &list;
    mmCompRaceRecord rows[6];
    const int keys[] {0x10400, 0x20400, 0x10401, 0x30100, 0x10402, 0x10403};
    for (int i = 0; i < 6; ++i) {
        rows[i].category_ = keys[i];
        rows[i].label = std::to_string(i);
        hall.rows_[i] = &rows[i];
        list.AddComponent(&rows[i]);
    }
    const auto& lines = list.text.lines;
    hall.SetSortState();
    assert(list.matching_ == 4 && lines[0] == "0" && lines[5] == "2");
    assert(rows[0].active && !rows[1].active && rows[2].active && !rows[4].active);
    assert(rows[0].y == .25f && rows[2].y == .375f && headings.lines[2] == "Time");
    list.SetPosition(1);
    assert(list.offset_ == 1 && lines[0] == "2" && lines[5] == "4");
    list.thumb_ = 10;
    list.VScrollCB();
    assert(list.offset_ == 2 && lines[0] == "4" && lines[5] == "5");
    list.SetPosition(999);
    assert(list.thumb_ == 10 && list.offset_ == 2);
    assert(list.GetHit(.12f, .25f) == -1 && list.GetHit(.2f, .5f) == -1);
    list.MouseX = .25f;
    list.MouseY = .375f;
    list.Action({{0,0},{1}});
    assert(list.selection == 3 && list.callback_.count == 1);
    list.Action({{1,13},{0}});
    assert(list.callback_.count == 2);
    list.Action({{1,37},{0}});
    assert(list.bar.changes == -1);
    list.Action({{1,39},{0}});
    assert(list.bar.changes == 0);
    hall.ranking_ = 2;
    hall.SetSortState();
    assert(list.matching_ == 1 && list.offset_ == 0 && list.thumb_ == 0);
    assert(lines[0] == "1" && lines[5].empty());
    list.Action({{0,0},{1}});
    assert(list.callback_.count == 2);
    hall.ranking_ = 3;
    hall.SetSortState();
    assert(list.matching_ == 0 && headings.lines[2] == "Score");
    for (auto& label : lines) assert(label.empty());
    for (auto& row : rows) assert(!row.active);
    hall.category_ = 1;
    hall.SetSortState();
    assert(list.matching_ == 1 && lines[0] == "3");
    list.RemoveAllComponentChildren();
    list.Clear();
    assert(!list.rows_ && !list.children && list.selection == -1 && lines[0].empty());

    Dialog_DriverRec driver;
    driver.scroll_ = &list;
    list.scrollbar_ = nullptr;
    mmCompDRecord records[3];
    for (int i = 0; i < 3; ++i) {
        records[i].category_ = i ? 4 : 3;
        records[i].label = std::to_string(i);
        list.AddComponent(driver.rows_[i] = &records[i]);
        records[i].status_ = i;
        records[i].Cull();
        assert(pipeline.frame_y == (i == 2 ? 24 : i == 1 ? 0 : 12));
    }
    records[0].status_ = -1;
    records[0].Cull();
    assert(pipeline.draws == 3);
    driver.SetSortState();
    assert(list.matching_ == 2 && lines[0] == "1" && lines[5] == "2");
    driver.category_ = 3;
    driver.SetSortState();
    assert(list.matching_ == 1 && lines[0] == "0" && lines[5].empty());
    list.Clear();
    assert(!list.rows_ && !list.children);
}
"""

_PROFILE = r"""
#include "wasm_files.h"
#include <memory>
static const char* rejectSuffix;
static bool stageFile(const char* stem, const char* ext) {
    if (!rejectSuffix) return true;
    if (!std::strcmp(rejectSuffix, ext)) return false;
    const auto target = std::string("players/") + stem + "." + ext;
    const int fd = ::open(target.c_str(), O_CREAT|O_EXCL|O_WRONLY, 0600);
    assert(fd>=0 && !::close(fd));
    return true;
}
const char* FQN(const char* path) { return path; }
void Warningf(const char*,...) {}
void ReportTimeAlloc(float) {}
struct Input { int setups = 0; void AutoSetup() { ++setups; } } input;
Input* GameInput() { return &input; }
enum class mmGameMode { Cruise, Checkpoint, CnR, Circuit, Blitz };
enum class mmSkillLevel { Amateur, Professional };
enum { IDD_DUPP = 29, IDD_PLIM = 33 };
const char* operator""_xconst(const char* s, size_t) { return s; }
#define arts_strcpy(dst, src) std::strcpy(dst, src)
char defcarname[80] = "Unknown";
char* GetLocTime(float t) { static char text[32]; std::snprintf(text, sizeof(text), "%.2f", t); return text; }
struct LocString { char Text[12]; };
LocString* AngelReadString(int index) {
    static LocString initial[] {{"Guest 1"},{"Guest"},{"Choose"}};
    if (index <= 101) return &initial[index-99];
    static LocString labels[] {{"Guest"},{"CnR"},{"Cruise"},{"Pro"},{"Amateur"}};
    return &labels[index - 108];
}
struct string {
    std::string text;
    string SubString(int index) const {
        size_t from = 0;
        while (--index > 0) {
            from = text.find('|',from);
            if (from == std::string::npos) return {};
            ++from;
        }
        return {text.substr(from, text.find('|',from) - from)};
    }
    char* get() { return text.data(); }
    void operator=(const char* value) { text = value; }
};
struct {
    mmGameMode GameMode = mmGameMode::Circuit;
    int EventId = 0;
    mmSkillLevel Difficulty = mmSkillLevel::Professional;
    char CarName[80] {};
    int CurrentColor = 3;
} MMSTATE;
struct Manager {
    int dialog = 0;
    string string84 {"Blitz|Circuit|Checkpoint"};
    void CloseDialog() { dialog = 0; }
    void OpenDialog(int id) { dialog = id; }
    char* GetControllerName(int index) { static char label[] = "Keyboard"; assert(index == 1); return label; }
} manager;
Manager* MenuMgr() { return &manager; }
struct Button {
    std::string name;
    bool active = true, killed = false;
    void LoadBitmap(char* text) { name = text; }
    void ActivateNode() { active = true; }
    void DeactivateNode() { active = false; }
    void Kill() { killed = true; }
    void Unkill() { killed = false; }
};
struct Dialog_Message {
    Button done, cancel, *done_ = &done, *cancel_ = &cancel;
    void Init(int,char*,char*);
};
struct Dialog_NewPlayer {
    char name_[40] {};
    int field_E8 = 1, field_F8 = 1;
    struct Input { std::string name = "Prior"; void SetField(char* text) { name = text; } } input, *input_ = &input;
    Callback on_create_;
    void EnterNewPlayer(); void PreSetup();
} create;
struct Vehicle {
    char BaseName[40] = "car", Description[40] = "Coupe";
    int changes = 0;
    void AllSetCar(char* name, int variant) { assert(!std::strcmp(name,BaseName) && !variant); ++changes; }
    Vehicle* GetVehicleInfo(int i) { assert(i == 0); return this; }
    Vehicle* GetVehicleInfo(const char* name) { return std::strcmp(name,BaseName) ? nullptr : this; }
} vehicle;
Vehicle* VehList() { return &vehicle; }
struct City {
    int CheckpointCount = 2, CircuitCount = 1, BlitzCount = 2;
    string CheckpointNames {"C0|C1"}, CircuitNames {"L0"}, BlitzNames {"B0|B1"};
    char RaceDir[40] = "chicago";
    City* GetCurrentCity() { return this; }
    City* GetCityInfo(const char* name) { assert(!std::strcmp(name, "chicago")); return this; }
} city;
City* CityList() { return &city; }
struct mmRecord {
    int value, Passed;
    char car[8] = "car", driver[8] = "Driver";
    int GetScore() { return value; }
    float GetTime() { return value; }
    char* GetCarName() { return car; }
    char* GetName() { return driver; }
};
struct mmMiscData {
    int base, loads = 0, saves = 0;
    void SetIOPath(const char* path) { assert(!std::strcmp(path,"players\\chicago")); }
    bool Load(char*) { ++loads; return false; }
    bool Save(char*,int) { ++saves; return true; }
    mmRecord GetBestRaceTime(int i,int j) { return {base + 10*i+j,0}; }
    mmRecord GetBestRaceScore(int i,int j) { return {base + 100 + 10*i+j,1}; }
    mmRecord GetBestCircuitTime(int i,int j) { return {base + 200 + 10*i+j,1}; }
    mmRecord GetBestCircuitScore(int i,int j) { return {base + 300 + 10*i+j,1}; }
    mmRecord GetBestBlitzTime(int i,int j) { return {base + 400 + 10*i+j,1}; }
    mmRecord GetBestBlitzScore(int i,int j) { return {base + 500 + 10*i+j,1}; }
};
struct Hall {
    struct Entry { int key, status; std::string type, event, driver, score, car; };
    std::vector<Entry> entries;
    void ResetRaceRecord() { entries.clear(); }
    void AddRaceRecord(int key,char* type,char* name,char* user,int status,char* score,char* car) {
        entries.push_back({key,status,type,name,user,score,car});
    }
} hall;
struct DriverRecords {
    struct Entry { int mode, status, points; float time; std::string event, car; };
    std::vector<Entry> entries;
    int ranked = -1, position = -1;
    void InitDriverRecord(int value) { ranked = value; }
    void ResetDriverRecord() { entries.clear(); }
    int AddDriverRecord(int mode, char* event, int status, float time, char* car, int points) {
        entries.push_back({mode,status,points,time,event,car ? car : ""});
        return int(entries.size() - 1);
    }
    void SetRecordPosition(int line) { position = line; }
} records;
struct mmPlayerRecord { unsigned char gap88[0x5c] {}; };
struct mmPlayerData {
    inline static bool readable = true;
    inline static std::string diskName = "Taylor";
    bool Loaded = false;
    int LastCarColor = 0, Progress = 7;
    void SetIOPath(const char* path) { assert(!std::strcmp(path, "players")); }
    bool Load(char*) { name = diskName; file = "stale"; return Loaded = readable; }
    int GetBlitzMask() { return 11; }
    int GetCircuitMask() { return 21; }
    int GetCheckpointMask() { return 31; }
    char LastCarPicked[80] = "car";
    int LastGamePicked = 4, LastRacePicked = 1, Difficulty = 1;
    mmPlayerRecord CheckpointRecords[12], CircuitRecords[12], BlitzRecords[12];
    std::string name = "Taylor", net = "T", file;
    int saves = 0;
    bool GetCheckpointProgress(int i) { return i == 0; }
    char* GetNetName() { return net.data(); }
    char* GetName() { return name.data(); }
    char* GetFileName() { return file.data(); }
    void SetName(char* s) { name = s; Loaded = true; }
    void SetNetName(char* s) { net = s; }
    void SetFileName(char* s) { file = s; }
    void Reset() { name.clear(); net.clear(); file.clear(); }
    bool Save(char* path, int binary) { assert(path == file && binary); ++saves; return stageFile(path,"sav"); }
} MMCURRPLAYER;
struct Drivers {
    std::string skill, event, car, controller;
    std::vector<std::string> names;
    int points = 0, selected_ = 0;
    void DisplayDriverInfo(char* s,char* e,char* c,char* ctrl,char*,int n) {
        skill = s; event = e; car = c; controller = ctrl; points = n;
    }
    void AddPlayer(char* s) { names.emplace_back(s); }
    void RemoveAllPlayers() { names.clear(); }
    void SetPlayerPick(int i) { selected_ = i; }
} drivers;
struct mmPlayerDirectory {
    std::vector<std::string> names {"Taylor"}, files {"player0"};
    std::string last = "Taylor";
    int saves = 0;
    bool readable = true;
    void SetIOPath(const char* path) { assert(!std::strcmp(path,"players")); }
    bool Load(char*) { return readable; }
    int GetNumPlayers() { return int(names.size()); }
    bool AddPlayer(char* name) {
        if (std::find(names.begin(),names.end(),name) != names.end()) return false;
        files.emplace_back("player" + std::to_string(names.size()));
        names.emplace_back(name);
        return true;
    }
    void SetLastPlayer(char* name) { last = name; }
    char* GetLastPlayer() { return last.data(); }
    bool RemovePlayer(char* name) {
        assert(!names.empty() && names.back()==name);
        names.pop_back();
        files.pop_back();
        return true;
    }
    bool Save(char* name,int) { ++saves; return stageFile(name,"dir"); }
    char* GetFileName(int index) { return files.at(index).data(); }
    char* GetFileName(char* name) {
        for (int i = 0; i < GetNumPlayers(); ++i)
            if (names[i] == name) return GetFileName(i);
        return nullptr;
    }
    char* GetPlayer(int i) { return i < 0 || i >= GetNumPlayers() ? nullptr : names[i].data(); }
};
struct Race {
    int progress_mask_ = 0, blitz = 0, circuit = 0, checkpoint = 0;
    void SetProgressMask(int value) { progress_mask_ = value; }
    void SetBlitzMask(int value) { blitz = value; }
    void SetCircuitMask(int value) { circuit = value; }
    void SetCheckpointMask(int value) { checkpoint = value; }
};
struct mmInterface {
    Race race, host, *MenuRace = &race, *MenuHostRace = &host;
    struct Selection { int calls = 0; void SetComs() { ++calls; } } selection, *MenuNetSelect = &selection;
    char JoinOrHostGame[128] {};
    mmPlayerDirectory PlayerDir;
    void PlayerLoad(char*); void InitPlayerInfo(); void CitySetupCB(); void PlayerGraphicsCB();
    Dialog_NewPlayer* DlgNewPlayer = &create;
    DriverRecords* DlgDriverRec = &records;
    Drivers* MenuDriver = &drivers;
    Vehicle* MenuVehicle = &vehicle;
    Hall* DlgHallOfFame = &hall;
    int CheckpointScore = 15, CircuitScore = 25, BlitzScore = 10;
    mmMiscData AmateurData {0}, ProData {20};
    struct {
        struct { int InputType = 1; } Controls;
        struct { int HudmapMode = 0; } ViewSettings;
        std::string events;
        void GetControls() { events += 'c'; }
        void GetAudio() { events += 'a'; }
        void GetGraphics() { events += 'g'; }
        void Reset() { events += 'r'; ViewSettings.HudmapMode = 0; }
        bool readable = true;
        void SetIOPath(const char* path) { assert(!std::strcmp(path,"players")); }
        bool Load(char*) { events += 'l'; return readable; }
        void DefaultViewSettings() { events += 'd'; }
        bool Save(char* file,int) { events += 's'; return stageFile(file,"cfg"); }
    } PlayerCfg;
    int applied = 0;
    void PlayerSetState() { ++applied; }
    char* GetRaceName(mmGameMode,int);
    void GetRaceString(int,char*); void GetTimeString(float,char*); void GetScoreString(int,char*);
    void RaceFillRecords(); void PlayerFillStats(); void PlayerReadState(); int PlayerCreate(char*);
    void PlayerCreateCB(); void PlayerLoadCB(); void RefreshDriverList();
};
"""

_PROFILE_CHECKS = r"""
void fixture(const char* path) {
    int fd = ::open(path, O_CREAT | O_EXCL | O_WRONLY, 0600);
    assert(fd >= 0 && ::write(fd, "broken", 6) == 6 && !::close(fd));
}
void checkInitialization() {
    // All filesystem probes are confined to check_cpp's fresh temporary directory.
    MMCURRPLAYER = mmPlayerData{};
    mmInterface fresh;
    fresh.PlayerDir.names.clear();
    fresh.PlayerDir.files.clear();
    fresh.PlayerDir.readable = false;
    fresh.InitPlayerInfo();
    assert(input.setups == 1 && fresh.applied == 1 && fresh.PlayerDir.saves == 1);
    assert(fresh.selection.calls == 1 && !std::strcmp(fresh.JoinOrHostGame, "Choose"));
    assert(MMCURRPLAYER.Loaded && MMCURRPLAYER.name == "Guest 1" && MMCURRPLAYER.file == "player0");
    assert(fresh.PlayerCfg.ViewSettings.HudmapMode == 1 && fresh.PlayerCfg.events == "cagdsl");
    assert(fresh.AmateurData.saves == 1 && fresh.ProData.saves == 1);
    fresh.CitySetupCB();
    assert(fresh.race.progress_mask_ == 7 && fresh.host.progress_mask_ == 7);
    assert(fresh.race.blitz == 11 && fresh.race.circuit == 21 && fresh.race.checkpoint == 31);
    std::strcpy(city.RaceDir, "other");
    fresh.CitySetupCB();
    assert(fresh.race.progress_mask_ == -1 && fresh.host.progress_mask_ == -1);
    assert(fresh.race.blitz == -1 && fresh.race.circuit == -1 && fresh.race.checkpoint == -1);
    std::strcpy(city.RaceDir,"chicago");
    std::strcpy(MMSTATE.CarName,"coupe");
    MMSTATE.CurrentColor = 5;
    MMSTATE.GameMode = mmGameMode::Blitz;
    MMSTATE.EventId = 2;
    fresh.PlayerGraphicsCB();
    assert(MMCURRPLAYER.saves == 2 && !std::strcmp(MMCURRPLAYER.LastCarPicked,"coupe"));
    assert(MMCURRPLAYER.LastRacePicked == 2 && MMCURRPLAYER.LastGamePicked == 4 && MMCURRPLAYER.LastCarColor == 5);

    MMCURRPLAYER = mmPlayerData{};
    mmPlayerData::diskName = "Taylor";
    mmInterface valid;
    valid.PlayerCfg.readable = false;
    valid.InitPlayerInfo();
    assert(MMCURRPLAYER.Loaded && MMCURRPLAYER.name == "Taylor" && MMCURRPLAYER.file == "player0");
    assert(valid.applied == 1 && valid.PlayerCfg.events == "lcags");
    valid.PlayerDir.names.push_back("Sam");
    valid.PlayerDir.files.push_back("player1");
    drivers.selected_ = 1;
    mmPlayerData::readable = false;
    mmPlayerData::diskName = "Sam";
    valid.PlayerLoadCB();
    assert(MMCURRPLAYER.Loaded && MMCURRPLAYER.name == "Taylor" && drivers.selected_ == 0);
    assert(valid.PlayerDir.saves == 1 && valid.PlayerDir.names.size() == 2 && valid.applied == 1);
    mmPlayerData::readable = true;
    fixture("players/Player1.CFG");
    drivers.selected_ = 1;
    valid.PlayerLoadCB();
    assert(valid.PlayerCfg.events == "lcagsl" && valid.applied == 1 && valid.PlayerDir.last == "Taylor");
    assert(MMCURRPLAYER.name == "Taylor" && drivers.selected_ == 0);
    mmPlayerData::readable = false;
    drivers.selected_ = 0;
    valid.PlayerLoadCB();
    valid.PlayerGraphicsCB();
    assert(MMCURRPLAYER.saves == 0 && valid.PlayerDir.saves == 1);
    mmPlayerData::readable = true;
    assert(validDriverIndex(valid.PlayerDir));
    valid.PlayerDir.files[1] = "PLAYER0";
    assert(!validDriverIndex(valid.PlayerDir));
    valid.PlayerDir.files[1] = "player1";
    fixture("players/player2.sav");
    char newName[] = "Jules";
    assert(valid.PlayerCreate(newName) < 0 && valid.PlayerDir.names.size() == 2);

    MMCURRPLAYER = mmPlayerData{};
    mmInterface corrupt;
    corrupt.PlayerDir.names.clear();
    corrupt.PlayerDir.files.clear();
    corrupt.PlayerDir.readable = false;
    fixture("players/player0.sav");
    corrupt.InitPlayerInfo();
    assert(input.setups == 1 && !corrupt.PlayerDir.saves && !MMCURRPLAYER.saves);
    fixture("players/Players.DIR");
    fixture("players/chicago/Pro.dat");
    corrupt.InitPlayerInfo();
    corrupt.PlayerGraphicsCB();
    assert(input.setups == 1 && !corrupt.applied && !corrupt.PlayerDir.saves && !MMCURRPLAYER.saves);
    assert(corrupt.ProData.loads == 2 && corrupt.ProData.saves == 1);
    assert(corrupt.PlayerCreate(newName) < 0 && !corrupt.PlayerDir.saves);
}
int main() {
    mmInterface ui;
    directoryReady = true;
    ui.RaceFillRecords();
    auto& rows = hall.entries;
    assert(rows.size() == 75);
    assert(rows[0].key == 0x10100 && rows[0].event == "C0" && rows[0].type == "Checkpoint");
    assert(rows[0].score == "  ---  " && rows[0].status == 1);
    assert(rows[1].key == 0x20100 && rows[1].score == "20.00");
    assert(rows[2].key == 0x30100 && rows[2].score == "120" && rows[2].status == 2);
    assert(rows[30].key == 0x10300 && rows[30].event == "L0" && rows[30].type == "Circuit");
    assert(rows.back().key == 0x30401 && rows.back().event == "B1" && rows.back().score == "534");
    assert(rows.back().car == "Coupe" && rows.back().driver == "Driver" && rows.back().type == "Blitz");
    ui.RaceFillRecords();
    assert(rows.size() == 75);

    int points = 42, passed = 1;
    float time = 17.5f;
    auto* data = MMCURRPLAYER.CircuitRecords[0].gap88;
    std::memcpy(data, &time, sizeof(time));
    std::memcpy(data + 4, "missing", 8);
    std::memcpy(data + 0x54, &points, sizeof(points));
    std::memcpy(data + 0x58, &passed, sizeof(passed));
    ui.PlayerFillStats();
    assert(drivers.skill == "Pro" && drivers.event == "B1" && drivers.car == "Coupe");
    assert(drivers.points == 50 && drivers.controller == "Keyboard");
    assert(records.ranked && records.position == 2 && records.entries.size() == 5);
    assert(records.entries[0].status == 1 && records.entries[1].status == 0);
    auto& lap = records.entries[2];
    assert(lap.event == "L0" && lap.mode == 3 && lap.status == 2 && lap.points == 42);
    assert(lap.time == time && lap.car == "Unknown");
    MMCURRPLAYER.Difficulty = 0;
    MMCURRPLAYER.LastGamePicked = 0;
    ui.PlayerFillStats();
    assert(!records.ranked && records.entries.size() == 5 && drivers.event == "Cruise");
    assert(drivers.points == -1 && drivers.skill == "Amateur");

    Dialog_Message message;
    char done[] = "ok", cancel[] = "back";
    message.Init(100, done, nullptr);
    assert(message.done.name == "ok" && !message.cancel.active && message.cancel.killed);
    message.Init(101, nullptr, cancel);
    assert(message.done.name == "ok" && message.cancel.name == "back");
    assert(message.cancel.active && !message.cancel.killed);
    create.PreSetup();
    assert(!create.field_E8 && !create.field_F8 && create.input.name.empty());
    assert(MMSTATE.Difficulty == mmSkillLevel::Amateur);
    create.field_F8 = 1;
    create.EnterNewPlayer();
    assert(MMSTATE.Difficulty == mmSkillLevel::Professional && create.on_create_.count == 1);
    assert(ui.PlayerCreate(create.name_) == -2);
    std::strcpy(create.name_, "Taylor");
    ui.PlayerCreateCB();
    assert(manager.dialog == IDD_DUPP && !ui.PlayerDir.saves && !MMCURRPLAYER.saves);
    std::strcpy(create.name_, "Reese");
    ui.PlayerCreateCB();
    assert(!manager.dialog && MMCURRPLAYER.Difficulty == 1 && ui.PlayerDir.last == "Reese");
    assert(MMCURRPLAYER.file == "player1" && MMCURRPLAYER.net == "Guest");
    assert(MMCURRPLAYER.saves == 1 && ui.PlayerDir.saves == 1 && ui.applied == 1);
    assert(vehicle.changes == 1 && !MMSTATE.CurrentColor && ui.PlayerCfg.events == "cagrs");
    ui.RefreshDriverList();
    assert(drivers.names.size() == 2 && drivers.selected_ == 1);
    mmPlayerData::diskName = "Reese";
    ui.PlayerLoadCB();
    assert(ui.applied == 2 && MMCURRPLAYER.name == "Reese" && MMCURRPLAYER.file == "player1");
    create.PreSetup();
    std::strcpy(create.name_, "Avery");
    ui.PlayerCreateCB();
    assert(!MMCURRPLAYER.Difficulty && ui.PlayerCfg.ViewSettings.HudmapMode == 1);
    ui.PlayerDir.names.resize(18);
    ui.PlayerCreateCB();
    assert(manager.dialog == IDD_PLIM && ui.PlayerDir.saves == 3);
    assert(makeProfileFolder("players"));
    for (const char* suffix: {"cfg","sav","dir"}) {
        mmInterface draft;
        directoryReady=true;
        canSaveGraphics=true;
        MMCURRPLAYER = mmPlayerData{};
        MMCURRPLAYER.Loaded=true;
        MMCURRPLAYER.file="player0";
        MMSTATE.CurrentColor=3;
        std::strcpy(MMSTATE.CarName,"coupe");
        const auto changes=vehicle.changes;
        draft.PlayerCfg.events="previous";
        rejectSuffix=suffix;
        char testName[]="Retry";
        assert(draft.PlayerCreate(testName)==-2);
        assert(draft.PlayerDir.GetNumPlayers()==1 && draft.PlayerDir.last=="Taylor");
        assert(draft.PlayerCfg.events=="previous" && !draft.applied);
        assert(MMCURRPLAYER.file=="player0" && MMCURRPLAYER.name=="Taylor" && MMCURRPLAYER.Loaded);
        assert(vehicle.changes==changes && MMSTATE.CurrentColor==3 && !std::strcmp(MMSTATE.CarName,"coupe"));
        assert(directoryReady && canSaveGraphics && canCreateDriver(draft.PlayerDir));
        assert(drivers.names.size()==1 && drivers.names.front()=="Taylor");
        rejectSuffix=nullptr;
        assert(draft.PlayerCreate(testName)==1 && draft.PlayerDir.last=="Retry");
    }
    for (const char* suffix: {"cfg","sav","dir"}) {
        mmInterface first;
        first.PlayerDir.names.clear();
        first.PlayerDir.files.clear();
        first.PlayerDir.readable=false;
        MMCURRPLAYER=mmPlayerData{};
        rejectSuffix=suffix;
        first.InitPlayerInfo();
        assert(!directoryReady && !canSaveGraphics && !first.applied && !MMCURRPLAYER.Loaded);
        assert(!first.PlayerDir.GetNumPlayers() && canCreateDriver(first.PlayerDir));
        rejectSuffix=nullptr;
        first.InitPlayerInfo();
        assert(directoryReady && canSaveGraphics && first.applied && MMCURRPLAYER.Loaded);
        assert(first.PlayerDir.GetNumPlayers()==1 && first.PlayerDir.last=="Guest 1");
    }
    input.setups=0;
    checkInitialization();
}
"""

_ARCHIVE_IO = r"""
#include "wasm_files.h"
#include <memory>
#include <fstream>
#include <iterator>
#define ARTS_IMPORT
#define ARTS_EXPORT
#define ArAssert(cond, message) assert(cond)
using usize = size_t;
using isize = ptrdiff_t;
using u8 = unsigned char;
template<class T> using Ptr = std::unique_ptr<T>;
char* arts_strdup(const char* s) { return ::strdup(s); }
void arts_free(char* s) { std::free(s); }
struct MetaClass;
struct mmInfoBase {
    i32 Type = 1234;
    std::string folder;
    char FilePath[128] {};
    void SetIOPath(const char* path) { std::strcpy(FilePath,path); }
    bool Save(char*) { assert(false); return false; }
};
static bool failFlush, failCommitRead;
static unsigned moves, failMove, rollbackFault;
static std::string projectRoot = ".";
const char* FQN(const char* name) {
    static std::string result;
    result = projectRoot + "\\" + name;
    return result.c_str();
}
struct Stream {
    std::FILE* file;
    Stream(std::FILE* fp): file(fp) {}
    ~Stream() { std::fclose(file); }
    isize Read(void* ptr,isize n) { return std::fread(ptr,1,n,file); }
    isize Write(const void* ptr,isize n) { return std::fwrite(ptr,1,n,file); }
    isize Flush() { return failFlush || std::fflush(file) ? -1 : std::ftell(file); }
};
Ptr<Stream> arts_fopen(const char* name, const char* mode) {
    const auto path = mm1::mountedPath(name);
    if (failCommitRead && moves == 4 && path == "players/players.dir") return nullptr;
    if (auto* f = std::fopen(path.c_str(),mode)) return std::make_unique<Stream>(f);
    return nullptr;
}
int archiveTestRename(const char* from, const char* to) {
    if (++moves == failMove || moves == rollbackFault) { errno = EIO; return -1; }
    return ::rename(from,to);
}
void Warningf(const char*,...) {}
void Errorf(const char*,...) {}
"""

_ARCHIVE_UI = r"""
struct mmPlayerData : mmInfoBase {
    bool Loaded = true;
    std::string file = "player0", name = "Jamie";
    char* GetFileName() { return file.data(); }
    char* GetName() { return name.data(); }
    bool Load(char* stem) {
        std::ifstream input("players/" + std::string(stem) + ".sav");
        return bool(input >> file >> name);
    }
} MMCURRPLAYER;
struct mmPlayerConfig : mmInfoBase {
    std::string current = "player0";
    bool Load(char* stem) {
        std::ifstream input("players/" + std::string(stem) + ".cfg");
        return bool(input >> current) && current == stem;
    }
};
enum { IDD_DELP = 28 };
struct Dialog {
    int state = 4, widget = 100;
    int GetMenuID() { return IDD_DELP; }
    int GetState() { return state; }
    int GetWidgetID() { return widget; }
} dialog;
struct Manager {
    Dialog* current = &dialog;
    Dialog* GetDialogMenu() { return current; }
} manager;
Manager* MenuMgr() { return &manager; }
struct Drivers {
    int selected_ = 0, count_ = 2;
    struct Names {
        std::string rows[2] {"Jamie", "Morgan"};
        struct Value { std::string name; char* get() { return name.data(); } };
        Value SubString(int i) { return {rows[i-1]}; }
    } names_;
    void SetPlayerPick(int pick) { selected_ = pick; }
    void RemovePlayer(char* name) {
        assert(names_.rows[selected_] == name);
        names_.rows[0] = names_.rows[1-selected_];
        --count_;
    }
} drivers;
struct mmInterface {
    Drivers* MenuDriver = &drivers;
    Dialog* DlgDelete = &dialog;
    mmPlayerDirectory PlayerDir;
    mmPlayerConfig PlayerCfg;
    int applied = 0;
    void PlayerRemove(char*); void PlayerRemoveCB();
    void PlayerSetState() { ++applied; }
};
// Enable only the browser path check below. All includes have already been
// processed, and the child process runs inside a new temporary directory.
#define __EMSCRIPTEN__ 1
#define rename archiveTestRename
"""

_ARCHIVE_CHECKS = r"""
#undef rename
#undef __EMSCRIPTEN__
std::string bytes(const char* path) {
    std::ifstream input(path,std::ios::binary);
    assert(input);
    return std::string(std::istreambuf_iterator<char>(input), {});
}
void seed(mmInterface& ui) {
    canSaveGraphics = directoryReady = true;
    failFlush = failCommitRead = false;
    moves = failMove = rollbackFault = 0;
    MMCURRPLAYER = mmPlayerData{};
    drivers = Drivers{};
    assert(!::mkdir("players",0700));
    std::ofstream("players/player0.sav") << "player0 Jamie";
    std::ofstream("players/player0.cfg") << "player0";
    std::ofstream("players/player1.sav") << "player1 Morgan";
    std::ofstream("players/player1.cfg") << "player1";
    char index[] = "players", first[] = "Jamie", second[] = "Morgan";
    ui.PlayerDir.SetIOPath(index);
    ui.PlayerCfg.SetIOPath(index);
    assert(ui.PlayerDir.AddPlayer(first) && ui.PlayerDir.AddPlayer(second));
    ui.PlayerDir.SetLastPlayer(first);
    assert(ui.PlayerDir.Save(index,1));
}
void runCase(int n) {
    mmInterface ui;
    seed(ui);
    const auto original = bytes("players/players.dir");
    if (n == 0) {
        dialog.widget = 101;
        ui.PlayerRemoveCB();
        dialog.widget = 100;
        manager.current = nullptr;
        ui.PlayerRemoveCB();
        manager.current = &dialog;
        projectRoot = "other";
        ui.PlayerRemoveCB();
        projectRoot = ".";
        drivers.selected_ = -1;
        ui.PlayerRemoveCB();
        drivers.selected_ = 0;
        drivers.names_.rows[0] = "Unrelated";
        ui.PlayerRemoveCB();
        drivers.names_.rows[0] = "Jamie";
        ui.PlayerRemove(ui.PlayerDir.GetPlayer(1));
        assert(!moves);
        assert(!canonicalDriverSlot("player01") && !canonicalDriverSlot("player18") &&
               !canonicalDriverSlot("PLAYER0") && !canonicalDriverSlot("../player1"));
    } else if (n <= 4) failMove = n;
    else if (n == 5) failFlush = true;
    else if (n == 6) failCommitRead = true;
    else if (n == 7) {
        assert(!::mkdir("players/removed-player0-1",0700));
        std::ofstream("players/removed-player0-1/players.dir") << "older";
    } else if (n == 8) drivers.selected_ = 1;
    else if (n == 9) {
        std::ofstream("players/player0.sav") << "player0 Wrong";
        ui.PlayerRemoveCB();
        assert(!moves && bytes("players/player0.sav") == "player0 Wrong");
        return;
    } else if (n == 10) {
        std::ofstream("players/player1.cfg") << "unreadable";
        ui.PlayerRemoveCB();
        assert(!moves && bytes("players/player1.cfg") == "unreadable");
        return;
    } else if (n == 11) {
        char name[] = "Jamie", slot[] = "player2";
        ui.PlayerDir.SetPlayer(0,name,slot);
        ui.PlayerRemoveCB();
        assert(!moves && bytes("players/players.dir") == original);
        return;
    } else if (n == 12) {
        assert(!::rename("players/player0.sav","players/real.sav"));
        assert(!::symlink("real.sav","players/player0.sav"));
        ui.PlayerRemoveCB();
        assert(!moves && bytes("players/players.dir") == original);
        return;
    } else if (n == 13) {
        std::ofstream("players/player0.sav") << "player1 Jamie";
        ui.PlayerRemoveCB();
        assert(!moves && bytes("players/players.dir") == original);
        return;
    } else if (n == 14) {
        failMove = 3;
        rollbackFault = 4;
        ui.PlayerRemoveCB();
        assert(!directoryReady && !canSaveGraphics);
        assert(bytes("players/players.dir") == original);
        assert(bytes("players/removed-player0-1/player0.cfg") == "player0");
        assert(bytes("players/player0.sav") == "player0 Jamie");
        return;
    } else if (n == 15) {
        ui.PlayerDir.SetIOPath("elsewhere");
        ui.PlayerRemoveCB();
        assert(!moves && bytes("players/players.dir") == original);
        return;
    }
    if (n) ui.PlayerRemoveCB();

    if (n == 7 || n == 8) {
        assert(moves == 4 && ui.PlayerDir.GetNumPlayers() == 1 && drivers.count_ == 1);
        assert(ui.applied == 1 && !drivers.selected_ && bytes("players/players.dir") != original);
        if (n == 7) {
            assert(MMCURRPLAYER.name == "Morgan" && ui.PlayerCfg.current == "player1");
            assert(bytes("players/removed-player0-1/players.dir") == "older");
            assert(bytes("players/removed-player0-2/players.dir") == original);
            assert(bytes("players/removed-player0-2/player0.sav") == "player0 Jamie");
            assert(bytes("players/removed-player0-2/player0.cfg") == "player0");
            assert(bytes("players/player1.sav") == "player1 Morgan");
            assert(::access("players/player0.sav", F_OK) != 0 && errno == ENOENT);
        } else {
            assert(MMCURRPLAYER.name == "Jamie" && ui.PlayerCfg.current == "player0");
            assert(bytes("players/removed-player1-1/player1.sav") == "player1 Morgan");
            assert(bytes("players/removed-player1-1/player1.cfg") == "player1");
            assert(bytes("players/player0.sav") == "player0 Jamie");
        }
        ui.PlayerRemoveCB();
        assert(moves == 4 && ui.PlayerDir.GetNumPlayers() == 1);
        return;
    }
    if (n >= 1 && n <= 4) assert(moves == unsigned(2*n-1));
    if (n == 6) assert(moves == 8);
    assert(directoryReady && canSaveGraphics && !ui.applied && ui.PlayerDir.GetNumPlayers() == 2);
    assert(drivers.count_ == 2 && MMCURRPLAYER.name == "Jamie" && ui.PlayerCfg.current == "player0");
    assert(bytes("players/players.dir") == original);
    assert(bytes("players/player0.sav") == "player0 Jamie" && bytes("players/player0.cfg") == "player0");
    assert(bytes("players/player1.sav") == "player1 Morgan" && bytes("players/player1.cfg") == "player1");
}
int main() {
    for (int n = 0; n < 16; ++n) {
        const auto folder = std::to_string(n);
        assert(!::mkdir(folder.c_str(),0700) && !::chdir(folder.c_str()));
        runCase(n);
        assert(!::chdir(".."));
    }
}
"""

if __name__ == "__main__":
    unittest.main()
