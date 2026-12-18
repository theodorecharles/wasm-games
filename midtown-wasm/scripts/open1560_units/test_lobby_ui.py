"""Exercise the supplied lobby menu layout with local action recorders."""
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
    from . import interface, launcher, lobby_ui
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import interface, launcher, lobby_ui
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import state_layout
sys.path.pop(0)

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class LobbyChecks(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            lobby_ui.generate("")

    @unittest.skipUnless(ASM.exists() and shutil.which("c++"), "requires owner sources and multilib")
    def test_offline_dispatch(self):
        source = lobby_ui.generate(ASM.read_text())
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as scratch:
            work = Path(scratch)
            stage_headers(work)
            patches = {
                "mmwidget/manager.h": interface.PORTS["mmwidget/manager.h"],
                "mmui/cr_settings.h": launcher.PORTS["mmui/cr_settings.h"],
                "mmcityinfo/state.h": ("0e83469d7d1ba0da9cc8a9166eb853937ebf752bcbaee9acc7f66c2b283b8d5a",
                                      state_layout),
                "mmnetwork/network.h": ("d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e",
                    lambda t: t.replace("#include <dplobby.h>", '#include "platform_types.h"').replace(
                        "    bool InSession() const",
                        "    DPID LocalPlayerID() const { return player_id_; }\n    bool InSession() const")),
            }
            for name, (digest, patch) in patches.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                (work / name).unlink()
                (work / name).write_text(patch(raw.decode()))
            flags = ["c++", "-std=c++17", "-m32", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                     "-D__wasm__", "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                     "-I" + scratch, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                     "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            opts = dict(cwd=work, env=dict(os.environ, TMPDIR=scratch), check=True, text=True, timeout=30)
            subprocess.run(flags + ["-c", "-o", "lobby.o"], input=source, **opts)
            imports = subprocess.run(["nm", "-C", "-u", "lobby.o"], stdout=subprocess.PIPE, **opts).stdout
            for method in ("asNetwork::Update(", "asNetwork::GetSessionData(", "mmInterface::LobbyCreate(",
                           "mmInterface::SendReadyStatus(", "mmInterface::SendMsg("):
                self.assertIn(method, imports)
            ids = re.search(r"enum\n\{[^}]*\};", (CODE / "mmwidget/menu.h").read_text()).group()
            record = re.search(r"struct NETSESSION_DESC\n\{[^}]*\};", (CODE / "mmnetwork/network.h").read_text()).group()
            program = "\n".join((ids, record, PRELUDE, lobby_ui.STATE, lobby_ui.DISPATCH, CASES))
            subprocess.run(flags + ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-o", "check"],
                           input=program, **opts)
            subprocess.run([str(work / "check")], **opts)


PRELUDE = r"""
#include "mmcityinfo/state.h"
#include <cassert>
#include <string>
mmStatePack MMSTATE {};
std::string calls;
float frand() { return 0.875f; }
struct {
    NETSESSION_DESC desc {};
    int players = 0, ticks = 0;
    bool host = false;
    bool IsHost() const { return host; }
    int GetNumPlayers() const { return players; }
    int LocalPlayerID() const { return 37; }
    void Update() { ++ticks; }
    void SealSession() { calls += "seal "; }
    void GetPlayers(void* filter) { assert(!filter); calls += "players "; }
    void GetSessionData(NETSESSION_DESC* out) { *out = desc; }
} NETMGR;
struct Menu {
    int state = 0, button = 0, host_ = 0, mode = 0, limit = 0, mass = 0;
    bool locked = false, env = true;
    int GetState() { return state; }
    int GetWidgetID() { return button; }
    void ClearAction() { state = 0; }
    void Minimize() { calls += "min "; }
    void Help() { calls += "help "; }
    void SetSubMenu(int n) { calls += n ? "sub " : "main "; }
    void SetHost(int n) { host_ = n; }
    bool IsEnvEnabled() { return env; }
    bool CurrentVehicleIsLocked() { return locked; }
    void ResetPlayerRecord() { calls += "reset "; }
    void ResetGameChat() { calls += "chat "; }
    void SetMultiRaceOptions(int n) { assert(n == 1); calls += "env "; }
    void CityChange() { calls += "city "; }
    void SetReady(int who, int flag) { assert(who == 37); calls += flag ? "yes " : "no "; }
    void DecodeCRData(int n) {
        mode = (n >> 2) & 3;
        MMSTATE.CRLimitMode = static_cast<mmCRLimitMode>(mode);
        limit = n & 3;
        mass = (n >> 4) & 3;
    }
    int GetLimitVal(int& m) { assert(mode == m); return limit; }
    int GetGoldMassVal() { return mass; }
};
struct Manager {
    Menu menus[36], nav;
    int current = 0, prev = 0;
    Menu* underlay_menu_ {};
    void CheckInput() {}
    int CurrentMenuSelected() { return current; }
    int GetPreviousMenu() { return prev; }
    Menu* GetNavBar() { return &nav; }
    Menu* GetDialogMenu() { return &menus[current]; }
    Menu* GetCurrentMenu() { return &menus[current]; }
    int MenuState(int id) { assert(id == -1); return menus[current].state; }
    void OpenDialog(int n) { current = n; menus[n].state = 0; calls += "open "; }
    void CloseDialog() { calls += "close "; }
} mgr;
Manager* MenuMgr() { return &mgr; }
struct mmInterface {
    int LobbyStatus = 0;
    Menu *MenuHostRace = &mgr.menus[IDM_HOST_RACE], *MenuNetArena = &mgr.menus[IDM_NET_ARENA],
         *MenuVehicle = &mgr.menus[IDM_VEHICLE], *MenuCRSettings = &mgr.menus[IDM_CNR],
         *MenuRace = &mgr.menus[IDM_RACE], *DlgRaceEnvironment = &mgr.menus[IDD_RENV];
    void SetCRStateData();
    void GetSessionData(NETSESSION_DESC data);
    void UpdateLobby();
    void Switch(int n, int remember) { assert(remember); mgr.current = n; calls += "switch "; }
    void LobbySwitch(int n, int remember) {
        mgr.current = n; mgr.menus[n].state = 0;
        calls += remember ? "next " : "back ";
    }
    void ShowLockedVehicleMessage() { calls += "locked "; }
    void FillCRRoster() { calls += "roster "; }
    void LobbyCreate() { calls += "create "; }
    void MultiStartGame() { calls += "start "; }
    void BeDone() { calls += "done "; }
    void SendMsg(int id) { assert(id == 505); calls += "signal "; }
    void SendReadyStatus() { calls += "ready "; }
};
"""

CASES = r"""
int main()
{
    mmInterface app;
    auto step = [&](int id, int button, const char* expected, int state = 4) {
        calls.clear();
        int before = NETMGR.ticks;
        mgr.current = id;
        mgr.menus[id].state = state;
        mgr.menus[id].button = button;
        app.UpdateLobby();
        assert(calls == expected);
        assert(NETMGR.ticks == before + 20);
    };
    for (int n=0; n<256; ++n)
    {
        app.GetSessionData({5, 0x4912, (n << 8) | 0x65, n});
        assert(MMSTATE.GameMode == mmGameMode::Blitz && MMSTATE.EventId == 9);
        assert(int(MMSTATE.Weather) == 1 && int(MMSTATE.TimeOfDay) == 2);
        assert(MMSTATE.NumLaps == 6 && MMSTATE.TimeLimit == n && MMSTATE.DisableDamage);
        // x87 may keep intermediate results in extended precision.
        volatile f32 density = n * (1.f / 255.f);
        assert(MMSTATE.PedDensity == density);
        assert(int(MMSTATE.Difficulty) == 1);
    }
    step(IDM_DRIVER, 0, "open ", 1);
    assert(mgr.current == IDD_QUIT);
    step(IDM_HOST_RACE, 7, "env open ");
    assert(mgr.current == IDD_RENV);
    app.MenuHostRace->env = false;
    step(IDM_HOST_RACE, 7, "");
    step(IDM_HOST_RACE, 8, "open ");
    mgr.underlay_menu_ = app.MenuHostRace;
    step(IDD_CENV, 101, "city close ");
    step(IDD_LOCKED, 0, "close ", 1);
    for (auto mode : {mmGameMode::Checkpoint, mmGameMode::Blitz, mmGameMode::Circuit}) {
        MMSTATE.GameMode = mode;
        step(IDM_HOST_RACE, 1000, "create next ");
        assert(mgr.current == IDM_NET_ARENA && app.MenuNetArena->host_);
    }
    MMSTATE.GameMode = mmGameMode::CnR;
    step(IDM_HOST_RACE, 1000, "reset next ");
    assert(mgr.current == IDM_CNR && app.MenuCRSettings->host_ && MMSTATE.CRIsRobber);
    step(IDM_CNR, 100, "sub next ");
    step(IDM_CNR, 101, "create start ");
    app.MenuCRSettings->host_ = 0;
    step(IDM_CNR, 101, "start ");
    mgr.nav.state = 4; mgr.nav.button = 104; mgr.prev = IDM_CNR;
    step(IDM_VEHICLE, 0, "back ");
    assert(!mgr.nav.state && mgr.current == IDM_CNR);
    MMSTATE.GameMode = mmGameMode::Cruise;
    step(IDM_HOST_RACE, 1000, "main next ");
    app.MenuVehicle->locked = true;
    step(IDM_VEHICLE, 9999, "locked ");
    app.MenuVehicle->locked = false;
    step(IDM_VEHICLE, 9999, "start ");
    step(IDM_VEHICLE, 50, "switch ");
    step(IDM_NET_ARENA, 9999, "chat ready yes ");
    step(IDM_NET_ARENA, 9999, "chat ready no ");
    NETMGR.host = true;
    step(IDM_NET_ARENA, 9999, "chat seal signal players start done ");
    step(IDD_RETRIEVE, 100, "close open ");
    NETMGR.players = 2;
    NETMGR.desc = {5, 0x2000, 0x2600, 0};
    step(IDD_RETRIEVE, 0, "close create next roster ");
    assert(mgr.current == IDM_CNR && MMSTATE.CRTimeLimit == 2 && MMSTATE.CRGoldMass == 2);
    NETMGR.desc.dword8 = 0x3900;
    step(IDD_RETRIEVE, 0, "close create next roster ");
    assert(MMSTATE.CRScoreLimit == 1 && MMSTATE.CRGoldMass == 3);
    step(IDD_QUIT, 101, "close ");
    assert(!MMSTATE.Shutdown);
    step(IDD_QUIT, 100, "");
    assert(MMSTATE.Shutdown && MMSTATE.GameState == mmGameState::Menus);
}
"""


if __name__ == "__main__":
    unittest.main()
