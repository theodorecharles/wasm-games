"""Synthetic 32-bit menu callback records. No game, network, window or device."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import interface, launcher, menu_events
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, section, stage_headers
else:
    import interface, launcher, menu_events
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class MenuEventTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            menu_events.generate("unexpected")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires original source and multilib")
    def test_owner_declarations(self):
        assembly = ASM.read_text()
        source = menu_events.generate(assembly)
        self.assertNotIn("$asc_", source)
        self.assertEqual(re.findall(r"^void mmInterface::(\w+)\(", source, re.M),
                         ["MessageCallback", "MessageCallback2"])
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            ports = {name: launcher.PORTS[name] for name in ("mmui/cr_settings.h", "mmui/netarena.h")}
            ports["mmwidget/manager.h"] = interface.PORTS["mmwidget/manager.h"]
            # Same declaration-only changes as stage_engine.py.
            ports["mmnetwork/network.h"] = (
                "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e",
                lambda s: s.replace("#include <dplobby.h>", '#include "platform_types.h"')
                .replace("    bool InSession() const", "    DPID LocalPlayerID() const { return player_id_; }\n"
                         "    bool InSession() const")
                .replace("b32 in_session_;", "i32 in_session_;").replace("b32 in_lobby_;", "i32 in_lobby_;"))
            for name, (digest, patch) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = stage / name
                target.unlink()
                target.write_text(patch(raw.decode()))
            cmd = ["nice", "-n", "15", "c++", "-m32", "-std=c++17", "-Wno-invalid-offsetof",
                   "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                   "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                   "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                   "-I" + str(ENGINE_ROOT / "vendor/mem")]
            opts = dict(cwd=tmp, check=True, timeout=30, text=True, env=dict(os.environ, TMPDIR=tmp))
            subprocess.run(cmd + ["-x", "c++", "-c", "-", "-o", "events.o"], input=source, **opts)
            if shutil.which("nm"):
                imports = subprocess.check_output(["nm", "-uC", "events.o"], cwd=tmp, text=True)
                original = section(assembly, "?MessageCallback@mmInterface@@QAEXPAX0@Z PROC PUBLIC",
                                   "?MessageCallback2@mmInterface@@QAEXPAX0@Z ENDP")
                self.assertEqual(set(re.findall(r"asNetwork::(\w+)\(", imports)),
                                 set(re.findall(r"call \?(\w+)@asNetwork@@", original)))
                for name in ("ShowWindow", "SetForegroundWindow", "mmInterface::SendMsg(",
                             "mmInterface::SendReadyStatus(", "mmInterface::GetSessionData(",
                             "mmInterface::MultiStartGame(", "mmInterface::ChangePlayerData(",
                             "mmInterface::LobbySwitch(", "NetArena::AddRosterName(",
                             "CRSettings::SetPlayerScore("):
                    self.assertIn(name, imports)

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires original source and multilib")
    def test_dispatch(self):
        source = menu_events.generate(ASM.read_text())
        locale = (CODE / "localize/lang_english.h").read_text()
        labels = re.findall(r'^X\((MM_IDS_10[234]), ("[^"]+")\)$', locale, re.M)
        self.assertEqual(len(labels), 3)
        program = "\n".join((
            TYPES,
            method((CODE / "mmcityinfo/state.h").read_text(), "enum class mmGameMode : i32") + ";",
            method((CODE / "mmwidget/menu.h").read_text(), "enum\n{\n    IDM_MAIN") + ";",
            method((CODE / "mmnetwork/network.h").read_text(), "struct NETSESSION_DESC\n") + ";",
            section((CODE / "mmgame/netobject.h").read_text(), "enum NetgameMessageId", "class mmNetObject final"),
            section((CODE / "mmcityinfo/vehinfo.h").read_text(), "#define VEH_INFO_FLAG_SIREN", "#define VEH_INFO_FLAG_LARGE"),
            *(f"char {key}[] = {value};" for key, value in labels),
            HOST, source[len(menu_events.HEADERS):], SYSTEM_CHECKS, APP_CHECKS,
        ))
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            opts = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), text=True, check=True, timeout=30)
            compiler = ["nice", "-n", "15", "c++", "-std=c++17", "-m32", "-Wall", "-Wextra", "-Werror",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", "check"]
            subprocess.run(compiler, input=program, **opts)
            subprocess.run(["./check"], **opts)


TYPES = r"""
#include <cassert>
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <string>
using i32 = int;
using u32 = unsigned;
using u8 = unsigned char;
using u16 = unsigned short;
using f32 = float;
using usize = std::size_t;
struct Vector3 { float x, y, z; };
#define LOC_TEXT(value) (value)
#define LOC_STR(value) (value)
"""


HOST = r"""
// Observers only. No platform, audio or transport library is linked.
std::string calls, line, roster;
void expect(const char* wanted)
{
    if (calls != wanted)
        std::fprintf(stderr, "observed [%s], expected [%s]\n", calls.c_str(), wanted);
    assert(calls == wanted);
    calls.clear();
}
struct {
    char NetName[80];
    i32 NetworkStatus, NetworkID;
    mmGameMode GameMode;
} MMSTATE {};
i32 JoinViaZone, ActiveFlag;
int windowToken;
auto* hwndMain = &windowToken;
void ShowWindow(int* window, int command)
{
    assert(window == hwndMain && command == 9);
    calls += "restore ";
}
void SetForegroundWindow(int* window) { assert(window == hwndMain); calls += "focus "; }
void Warningf(const char* text, int slot)
{
    assert(!std::strcmp(text, "setting new index to %d") && slot == MMSTATE.NetworkID);
    calls += "warn ";
}
void Debugf(const char* text, int value)
{
    assert(!std::strcmp(text, "Tx my lobby status %d") && (value == 1 || value == 0));
    calls += "log ";
}

constexpr u32 other = 0x87654321u;
struct {
    bool lobby {}, host {}, joined {}, playerOk {true};
    i32 count {}, slots[8] {}, failAt {-1};
    char* sender {};
    i32 GetPlayerData(u32 id, void* output, int size)
    {
        assert(id == other && size == 0xb4);
        calls += "data ";
        std::memset(output, 'a', 80);
        return playerOk;
    }
    int GetPlayers(void* filter) { assert(!filter); calls += "count "; return count; }
    i32 GetEnumPlayerData(int i, void* output, int size)
    {
        assert(i >= 0 && i < count && i < 8 && size == 0xb4);
        calls += "row ";
        std::memcpy(static_cast<u8*>(output) + 0x54, &slots[i], 4);
        return i != failAt;
    }
    int JoinLobbySession() { calls += "join "; return joined; }
    bool IsHost() { return host; }
    bool InLobby() { return lobby; }
    u32 LocalPlayerID() { return 17; }
    char* GetPlayerName(u32 id) { assert(id == other); calls += "name "; return sender; }
    void GetSessionData(NETSESSION_DESC* out) { *out = {5, 2, 4, 8}; calls += "read "; }
    void Logout() { calls += "logout "; }
    void DestroyPlayer() { calls += "destroy "; }
    void Disconnect() { calls += "disconnect "; }
} NETMGR;

struct Vehicle {
    char Description[40] {"Test car"};
    i32 Flags {};
};
struct Vehicles {
    Vehicle car;
    bool missing {};
    Vehicle* GetVehicleInfo(const char* vehicle)
    {
        assert(std::strlen(vehicle) == 79);
        calls += "car ";
        return missing ? nullptr : &car;
    }
} vehicles;
auto* VehicleListPtr = &vehicles;
struct Menu {
    int selected {}, dialog {};
    int CurrentMenuSelected() { return selected; }
    void OpenDialog(int id) { dialog = id; calls += "open "; }
    void CloseDialog() { dialog = 0; calls += "close "; }
} menu;
Menu* MenuMgr() { return &menu; }
struct Arena {
    void AddGameChatLine(const char* value) { line = value; calls += "chat "; }
    void AddRosterName(const char* name, const char* vehicle, const char* color, u32 id)
    {
        assert(id == other && !std::strcmp(vehicle, "Test car") && !std::strcmp(color, " "));
        roster = name;
        calls += "roster ";
    }
    void PostHostSettings() { calls += "settings "; }
    void SetReady(u32 id, i32 ready) { assert(id == other && ready == -1); calls += "ready "; }
} arena;
struct Teams {
    int team {}, index {}, score {};
    void AddPlayerRecord(char* name, int side, int points, char* vehicle)
    {
        assert(!std::strcmp(vehicle, "Test car") && points == 0);
        roster = name;
        team = side;
        calls += "team ";
    }
    void SetPlayerScore(i32 i, i32 points) { index = i; score = points; calls += "score "; }
} teams;
struct mmInterface {
    Arena* MenuNetArena {&arena};
    Teams* MenuCRSettings {&teams};
    u32 PlayerIDs[8] {};
    i32 LobbyStatus {}, selected {};
    void ChangePlayerData() { calls += "change "; }
    void RefreshPlayers() { calls += "refresh "; }
    void RefreshCRPlayers() { calls += "teams "; }
    void FillCRRoster() { calls += "fill "; }
    void Switch(int id, int flag) { assert(!flag); selected = id; calls += "switch "; }
    void LobbySwitch(int id, int flag) { assert(!flag); selected = id; calls += "lobby "; }
    void SendMsg(int id) { assert(id == 0x1fb); calls += "notice "; }
    void SendReadyStatus() { calls += "status "; }
    void GetSessionData(NETSESSION_DESC session)
    {
        assert(session.GameVersion == 5 && session.dword4 == 2 && session.dword8 == 4 && session.dwordC == 8);
        calls += "apply ";
    }
    void MultiStartGame() { calls += "start "; }
    void MessageCallback(void*, void*);
    void MessageCallback2(void*, void*);
} ui;
"""


SYSTEM_CHECKS = r"""
void event(u32 type, char* name = nullptr)
{
    // Deliberately unaligned, with the name pointer at 0x14.
    alignas(4) u8 record[25] {};
    std::memcpy(record + 1, &type, 4);
    std::memcpy(record + 5, &other, 4);
    std::memcpy(record + 21, &name, 4);
    ui.MessageCallback(nullptr, record + 1);
}

int main()
{
    ui.MessageCallback(nullptr, nullptr);
    ui.MessageCallback2(nullptr, nullptr);
    for (u32 type : {0x2bu, 0x2eu, 0x30u, 0x34u})
        ui.MessageCallback(nullptr, &type);
    for (u32 type : {0x1f4u, 0x1f6u, 0x1f7u, 0x1fau, 0x1fcu, 0x1fdu, 0x1feu, 0x1ffu, 0x205u})
        ui.MessageCallback2(nullptr, &type);
    event(0x2c);
    expect("");

    char name[] = "100%";
    MMSTATE.GameMode = mmGameMode::CnR;
    menu.selected = IDM_NET_ARENA;
    event(0x2c, name);
    expect("data car roster chat ");
    assert(roster == name && line == "100% has joined.");
    menu.selected = IDM_CNR;
    event(0x2c, name);
    expect("data car team ");
    assert(teams.team == 1);
    vehicles.car.Flags = VEH_INFO_FLAG_SIREN | 4;
    event(0x2c, name);
    expect("data car team ");
    assert(teams.team == 0);
    vehicles.missing = true;
    event(0x2c, name);
    expect("data car ");
    vehicles.missing = false;
    NETMGR.playerOk = false;
    event(0x2c, name);
    expect("data ");
    NETMGR.playerOk = true;

    NETMGR.count = 2;
    NETMGR.slots[1] = 2;
    MMSTATE.NetworkID = 2;
    event(0x2d, name);
    expect("count row row warn change chat fill ");
    assert(MMSTATE.NetworkID == 1 && line == "100% has left.");
    MMSTATE.GameMode = mmGameMode::Circuit;
    event(0x2d, name);
    expect("count row row chat refresh ");
    NETMGR.slots[0] = -1;
    event(0x2d);
    expect("count row refresh ");
    NETMGR.slots[0] = 2;
    NETMGR.failAt = 1;
    event(0x2d, name);
    expect("count row row chat refresh ");
    NETMGR.count = 9;
    event(0x2d, name);
    expect("count chat refresh ");
    assert(MMSTATE.NetworkID == 1);

    event(0x31);
    event(0x32);
    expect("settings refresh ");
    event(0x2f);
    expect("chat notice disconnect switch ");
    assert(line == MM_IDS_104 && ui.selected == IDM_NET_SELECT);
    MMSTATE.GameMode = mmGameMode::CnR;
    event(0x32);
    expect("teams ");
    MMSTATE.NetworkStatus = 2;
    event(0x2f);
    expect("notice logout switch open ");
    assert(ui.selected == IDM_MAIN && menu.dialog == IDD_QUIT && JoinViaZone && !MMSTATE.NetworkStatus);
    MMSTATE.GameMode = mmGameMode::Cruise;
    event(0x32);
    expect("");

    ActiveFlag = 7;
    event(0x33);
    expect("restore focus close join ");
    assert(ActiveFlag == 5 && !JoinViaZone && !MMSTATE.NetworkStatus);
    NETMGR.joined = true;
    event(0x33);
    expect("restore focus close join lobby open ");
    assert(ui.selected == IDM_MAIN && menu.dialog == IDD_RETRIEVE && MMSTATE.NetworkStatus == 2);
    NETMGR.host = true;
    event(0x33);
    expect("restore focus close join lobby ");
    assert(ui.selected == IDM_HOST_RACE && !menu.dialog && MMSTATE.NetworkStatus == 2);
"""

APP_CHECKS = r"""
    NETGAME_MSG msg {};
    msg.SenderId = static_cast<i32>(other);
    msg.Score = 65535;
    msg.LastUpdateIdx = ~0u;
    auto app = [&](int id) {
        msg.MessageId = id;
        ui.MessageCallback2(nullptr, &msg);
    };
    ui.PlayerIDs[7] = other;
    app(PlayerUpdate);
    MMSTATE.GameMode = mmGameMode::CnR;
    menu.selected = IDM_NET_ARENA;
    app(PlayerUpdate);
    menu.selected = IDM_CNR;
    msg.SenderId = 17;
    ui.PlayerIDs[0] = 17;
    app(PlayerUpdate);
    msg.SenderId = 52;
    app(PlayerUpdate);
    expect("");
    msg.SenderId = static_cast<i32>(other);
    app(PlayerUpdate);
    expect("score ");
    assert(teams.index == 7 && teams.score == 65535);

    app(Chat);
    expect("name ");
    NETMGR.sender = name;
    std::memcpy(msg.StringValue, "abc", 4);
    app(Chat);
    expect("name chat ");
    assert(line == "100%> abc");
    std::string largeName(120, 'X');
    NETMGR.sender = largeName.data();
    alignas(4) u8 record[256];
    std::memset(record, '%', sizeof(record));
    std::memcpy(record + 1, &msg, offsetof(NETGAME_MSG, StringValue));
    record[sizeof(record) - 1] = 0;
    ui.MessageCallback2(nullptr, record + 1);
    expect("name chat ");
    assert(line == std::string(79, 'X') + "> " + std::string(99, '%'));

    app(0x1f9);
    expect("read apply start ");
    app(0x200);
    expect("close fill ");
    app(0x202);
    expect("ready ");
    ui.LobbyStatus = 0;
    app(0x203);
    assert(ui.LobbyStatus == 1);
    NETMGR.host = false;
    app(0x203);
    expect("status log status log ");
    assert(ui.LobbyStatus == 1);
    ui.LobbyStatus = 0;
    app(0x203);
    expect("status log ");
    assert(ui.LobbyStatus == 0);

    MMSTATE.NetworkStatus = 1;
    for (int id : {0x1fb, int(BootPlayer), 0x204})
    {
        app(id);
        expect("destroy disconnect switch ");
        assert(ui.selected == IDM_NET_SELECT);
    }
    NETMGR.lobby = true;
    app(BootPlayer);
    expect("logout switch open ");
    assert(JoinViaZone && MMSTATE.NetworkStatus == 0 && ui.selected == IDM_MAIN && menu.dialog == IDD_QUIT);
}
"""


if __name__ == "__main__":
    unittest.main()
