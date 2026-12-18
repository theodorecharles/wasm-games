"""Offline Open1560 roster callback checks. All provider results are synthetic."""
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from . import launcher, lobby_ui, menus, session_create
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import launcher, lobby_ui, menus, session_create
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import state_layout
sys.path.pop(0)

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")


class LobbyRoster(unittest.TestCase):
    def test_guard(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            session_create.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which(CXX), "requires supplied Open1560 and multilib")
    def test_controller(self):
        source = session_create.generate(ASM.read_text())
        self.assertNotIn("$asc_", source)
        self.assertNotIn("JoinSession(", source)
        self.assertNotIn("CreateSession(", source)
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="session-create-") as tmp:
            work = Path(tmp)
            stage_headers(work)
            patches = {
                "mmui/netselect.h": launcher.PORTS["mmui/netselect.h"],
                "mmui/cr_settings.h": launcher.PORTS["mmui/cr_settings.h"],
                "mmcityinfo/state.h": ("0e83469d7d1ba0da9cc8a9166eb853937ebf752bcbaee9acc7f66c2b283b8d5a",
                                      state_layout),
                "mmnetwork/network.h": ("d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e",
                    lambda s: s.replace("#include <dplobby.h>", '#include "platform_types.h"').replace(
                        "    bool InSession() const",
                        "    DPID LocalPlayerID() const { return player_id_; }\n    bool InSession() const")),
            }
            for name, (digest, transform) in patches.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = work / "header.private"
                target.write_text(transform(raw.decode()))
                target.replace(work / name)
            flags = ["nice", "-n", "15", CXX, "-std=c++17", "-m32", "-msse2", "-mfpmath=sse",
                     "-Wno-invalid-offsetof", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                     "-D__wasm__", "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                     "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                     "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            opts = dict(cwd=work, env=dict(os.environ, TMPDIR=tmp), check=True, text=True, timeout=45)
            subprocess.run(flags + ["-c", "-o", "roster.o"], input=source, **opts)
            if shutil.which("nm"):
                symbols = subprocess.run(["nm", "-C", "roster.o"], capture_output=True, **opts).stdout
                for method in session_create.PROCEDURES:
                    self.assertIn(" T mmInterface::" + method.split("@")[0] + "(", symbols)
                for method in ("GetPlayers", "GetEnumPlayerData", "GetEnumPlayer", "CreatePlayer",
                               "CloseSession", "GetNumPlayers", "SetSessionData"):
                    self.assertIn(" U asNetwork::" + method + "(", symbols)
                self.assertIn(" U mmInterface::RefreshPlayers()", symbols)
            desc = re.search(r"struct NETSESSION_DESC\n\{[^}]*\};", (CODE / "mmnetwork/network.h").read_text()).group()
            strings = menus.SAVE_NAME[menus.SAVE_NAME.index("i32 string::NumSubStrings("):
                                      menus.SAVE_NAME.index("i32 string::Contains(")]
            program = "\n".join((desc, HOST, strings, lobby_ui.STATE, source[len(session_create.HEADERS):], CHECKS))
            subprocess.run(flags + ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-o", "check"],
                           input=program, **opts)
            subprocess.run([str(work / "check")], **opts)


HOST = r"""
#include "mmcityinfo/state.h"
#include "localize/localize.h"
#include "data7/str.h"
#include <cassert>
#include <functional>
#include <string>
#include <string_view>

class mmPlayerData { public: char NetName[40] {}; } driver;
mmPlayerData& MMCURRPLAYER = driver;
mmStatePack MMSTATE {};
std::string calls;
struct mmPlayerInfo;
struct Car {
    char Description[40] = "Example car";
    char Colors[80] = "Red|50% Blue|Green";
};
struct Vehicles {
    Car car;
    Car* GetVehicleInfo(const char* name) { return !std::strcmp(name,"test") ? &car : nullptr; }
} vehicles;
auto* VehicleListPtr = &vehicles;
char CityName[40] = "original";
struct City { char MapName[40], RaceDir[40]; };
struct Cities {
    City list[2] = {{"mapA", "dirA"}, {"mapB", "dirB"}};
    int active = 0;
    City* GetCurrentCity() { return &list[active]; }
    int GetCityID(const char* key) {
        for (int i=0; i<2; ++i)
            if (!std::strcmp(key, list[i].RaceDir)) return i;
        return -1;
    }
    void SetCurrentCity(const char* key) { active=GetCityID(key); assert(active>=0); calls+="switch "; }
} cities;
Cities* CityList() { return &cities; }

struct Settings {
    int encoded=0x91, decoded=-1;
    int EncodeCRData() { return encoded; }
    void DecodeCRData(int value) { decoded=value; }
    int GetLimitVal(int& mode) { return 19; }
    int GetGoldMassVal() { return 27; }
} settings;
struct Select {
    char net_name_[40] {};
    void SetNetname(char* text) {
        assert(std::strlen(text)<=12);
        std::strcpy(net_name_,text);
        calls+="name ";
    }
} selection;
struct Arena {
    std::string color;
    void ResetRoster() { calls+="reset "; }
    void AddRosterName(LocString* name, LocString* car, LocString* color, ulong id) {
        assert(!std::strcmp(name->Text,selection.net_name_) && !std::strcmp(car->Text, "Example car"));
        assert(!std::strcmp(color->Text," ") && id==42); calls+="row ";
    }
    void PostPlayerInfo(LocString* name, LocString* car, LocString* variant) {
        assert(!std::strcmp(name->Text,selection.net_name_) && !std::strcmp(car->Text, "Example car"));
        color=variant->Text; calls+="detail ";
    }
} arena;

struct RecordedProvider {
    std::function<void(void*)> sys, app;
    int count=0, total=0, result=1;
    bool host=false;
    const char* rows[10] {};
    const mmPlayerInfo* records[10] {};
    u8 submitted[0xb4] {};
    std::string name;
    NETSESSION_DESC settings {};
    int GetPlayers(void* key) { assert(!key); calls+="list "; return count; }
    const char* GetEnumPlayer(int i) { assert(i>=0 && i<count); return rows[i]; }
    int GetEnumPlayerData(int i, void* out, int bytes) {
        assert(i>=0 && i<count && bytes==0xb4);
        if (!records[i]) { std::memset(out,0xff,bytes); return 0; }
        std::memcpy(out,records[i],bytes); return 1;
    }
    int GetNumPlayers() { calls+="count "; return total; }
    int CreatePlayer(char* who, void* data, int size) {
        assert(size==sizeof(submitted)); std::memcpy(submitted,data,size);
        calls+="create "; name=who ? who : "<none>"; return result;
    }
    void SetSysCallback(std::function<void(void*)> cb) { sys=cb; calls+="sys "; }
    void SetAppCallback(std::function<void(void*)> cb) { app=cb; calls+="app "; }
    int LocalPlayerID() { return 42; }
    bool IsHost() { return host; }
    void SetSessionData(NETSESSION_DESC* desc, char* title) {
        assert(!title); settings=*desc; calls+="settings ";
    }
    void CloseSession() { calls+="close "; }
} NETMGR;

struct mmInterface {
    Select* MenuNetSelect = &selection;
    Settings* MenuCRSettings = &settings;
    Arena* MenuNetArena = &arena;
    int LobbyStatus=17;
    void MessageCallback(void* a,void* b) { assert(!a && b==this); calls+="system "; }
    void MessageCallback2(void* a,void* b) { assert(!a && b==this); calls+="application "; }
    void RefreshPlayers() { calls+="refresh "; }
    void SetCRStateData();
    void GetSessionData(NETSESSION_DESC desc);
    void SetSessionData(NETSESSION_DESC* desc);
    int GetHostPlayerData(mmPlayerInfo&);
    void GetUniquePlayerName();
    int CreatePlayer(int host);
    void LobbyCreate();
} ui;
#define Warningf(format, name) do { assert(std::string(format)=="Setting city to %s" && std::string(name)=="dirB"); calls+="warn "; } while(0)
#define Errorf(format, name) do { assert(std::string(format)=="City %s not installed." && std::string(name)=="unknown"); calls+="error "; } while(0)
"""

CHECKS = r"""

void initial()
{
    NETMGR = {};
    MMSTATE = {};
    ui.LobbyStatus = 17;
    std::strcpy(driver.NetName, "Jo%n");
    std::strcpy(selection.net_name_, "");
    std::strcpy(MMSTATE.CarName, "test");
    MMSTATE.CurrentColor = 1;
    cities.active = 0;
    std::strcpy(CityName, "original");
    calls.clear();
}

mmPlayerInfo submitted()
{
    mmPlayerInfo value {};
    std::memcpy(&value, NETMGR.submitted, sizeof(value));
    assert(!std::strcmp(value.vehicle, "test") && value.color == MMSTATE.CurrentColor);
    assert(!value.ready && !value.team && value.gridSlot == MMSTATE.NetworkID);
    return value;
}

int main()
{
    initial();
    NETMGR.count = 3;
    NETMGR.rows[0] = "Jo%n";
    NETMGR.rows[1] = "Jo%n2";
    NETMGR.rows[2] = "jo%n";
    assert(ui.CreatePlayer(1) == 1);
    assert(calls == "name list name name create refresh ");
    assert(NETMGR.name == "Jo%n24" && NETMGR.name == MMSTATE.NetName);
    auto data = submitted();
    assert(data.host == 1 && !data.gridSlot && !std::strcmp(data.raceDir, "dirA"));
    assert(MMSTATE.NetworkStatus == 1 && ui.LobbyStatus == 0);

    initial();
    std::strcpy(selection.net_name_, "guest");
    NETMGR.count = 2;
    NETMGR.result = 0;
    MMSTATE.NetworkStatus = 9;
    assert(!ui.CreatePlayer(0));
    assert(calls == "list list create " && NETMGR.name == "guest");
    data = submitted();
    assert(!data.host && !*data.raceDir && data.gridSlot == 2 && MMSTATE.NetworkStatus == 9);

    initial();
    const char* longName = "1234567890é";
    std::strcpy(selection.net_name_, longName);
    NETMGR.count = 1;
    NETMGR.rows[0] = longName;
    ui.GetUniquePlayerName();
    assert(!std::strcmp(selection.net_name_, "12345678901"));
    std::strcpy(selection.net_name_, "ABCDEFGHIJKL");
    NETMGR.count = 2;
    NETMGR.rows[0] = "ABCDEFGHIJKL";
    NETMGR.rows[1] = "ABCDEFGHIJK1";
    ui.GetUniquePlayerName();
    assert(!std::strcmp(selection.net_name_, "ABCDEFGHIJK3"));

    initial();
    mmPlayerInfo found {}, guest {}, host {};
    found.color = 9;
    NETMGR.count = 2;
    NETMGR.records[1] = &guest;
    assert(!ui.GetHostPlayerData(found) && found.color == 9);
    host.host = 1;
    std::strcpy(host.raceDir, "dirB");
    NETMGR.count = 3;
    NETMGR.records[2] = &host;
    assert(ui.GetHostPlayerData(found) && found.host && !std::strcmp(found.raceDir, "dirB"));

    initial();
    MMSTATE.GameMode = mmGameMode::Circuit;
    MMSTATE.EventId = 7;
    MMSTATE.TimeOfDay = mmTimeOfDay::Noon;
    MMSTATE.Weather = mmWeather::Rain;
    MMSTATE.TimeLimit = 29.875f;
    MMSTATE.PedDensity = 0.5f;
    MMSTATE.NumLaps = 8;
    MMSTATE.DisableDamage = 1;
    MMSTATE.Difficulty = mmSkillLevel::Professional;
    NETSESSION_DESC state {};
    ui.SetSessionData(&state);
    assert(state.GameVersion == 5 && state.dword4 == 0x3721 && state.dword8 == 0x1d85 && state.dwordC == 127);
    MMSTATE = {};
    ui.GetSessionData(state);
    assert(MMSTATE.GameMode == mmGameMode::Circuit && MMSTATE.EventId == 7);
    assert(MMSTATE.TimeOfDay == mmTimeOfDay::Noon && MMSTATE.Weather == mmWeather::Rain);
    assert(MMSTATE.NumLaps == 8 && MMSTATE.TimeLimit == 29 && MMSTATE.DisableDamage == 1);
    assert(MMSTATE.Difficulty == mmSkillLevel::Professional);
    MMSTATE.GameMode = mmGameMode::CnR;
    MMSTATE.PedDensity = 1.f;
    ui.SetSessionData(&state);
    assert(state.dword4 == 0x2721 && state.dword8 == 0x9105 && state.dwordC == 255);
    assert(MMSTATE.CRScoreLimit == 19 && MMSTATE.CRGoldMass == 27);
    ui.GetSessionData(state);
    assert(settings.decoded == settings.encoded);

    initial();
    std::strcpy(selection.net_name_, "local");
    NETMGR.host = true;
    NETMGR.total = 3;
    NETMGR.result = 0;
    MMSTATE.NetworkID = 7;
    ui.LobbyCreate();
    assert(calls == "sys app reset settings list count create " && MMSTATE.NetworkID == 7);
    for (int count : {-1,8}) {
        NETMGR.total = count;
        calls.clear();
        ui.LobbyCreate();
        assert(calls == "sys app reset settings list count " && MMSTATE.NetworkID == 7);
    }
    NETMGR.result = 1;
    NETMGR.total = 3;
    calls.clear();
    ui.LobbyCreate();
    assert(calls == "sys app reset settings list count create row detail refresh " && MMSTATE.NetworkID == 3);
    assert(arena.color == "50% Blue" && NETMGR.name == "<none>" && NETMGR.settings.GameVersion == 5);
    data = submitted();
    assert(data.host == 1 && !std::strcmp(data.raceDir, "mapA") && data.gridSlot == 3);
    assert(MMSTATE.NetworkStatus == 2 && !ui.LobbyStatus);
    calls.clear();
    NETMGR.sys(&ui);
    NETMGR.app(&ui);
    assert(calls == "system application ");

    initial();
    NETMGR.count = 1;
    NETMGR.total = 2;
    NETMGR.records[0] = &host;
    MMSTATE.CurrentColor = 999;
    ui.LobbyCreate();
    assert(calls == "sys app reset list warn switch count create row detail refresh ");
    assert(arena.color.empty() && cities.active == 1 && !std::strcmp(CityName, "mapB"));
    data = submitted();
    assert(!data.host && !*data.raceDir && data.gridSlot == 2);

    initial();
    NETMGR.count = 1;
    NETMGR.records[0] = &host;
    std::strcpy(host.raceDir, "mapA");
    ui.LobbyCreate();
    assert(calls == "sys app reset list count create row detail refresh ");
    assert(cities.active == 0 && !std::strcmp(CityName, "original"));

    initial();
    NETMGR.count = 1;
    NETMGR.records[0] = &host;
    std::strcpy(host.raceDir,"unknown");
    ui.LobbyCreate();
    assert(calls == "sys app reset list error close ");
    assert(NETMGR.name.empty() && cities.active == 0);
    initial();
    std::strcpy(MMSTATE.CarName, "missing");
    ui.LobbyCreate();
    assert(calls == "sys app reset ");
}

"""
