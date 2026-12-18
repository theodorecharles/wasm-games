"""Local 32-bit menu dispatch checks against synthetic actions and supplied headers."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import join_menu
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import join_menu
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class JoinMenuTests(unittest.TestCase):
    def test_revision_guard(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            join_menu.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires supplied Open1560 headers and C++")
    def test_owner_declarations(self):
        source = join_menu.generate(ASM.read_text())
        for name, digest in {
            "mmgame/interface.h": "66e349632e2497acace59ef8d997c528b869a9a9c1525986e81e631dd83422fe",
            "mmcityinfo/state.h": "0e83469d7d1ba0da9cc8a9166eb853937ebf752bcbaee9acc7f66c2b283b8d5a",
            "mmui/cr_settings.h": "a2b5a1c0627eab79ba660161e1502296e5b48bce29325f70e54b23a078f7bae3",
            "mmui/netarena.h": "c39d9dca924fff0659935111dec006878e95e69da0a064841a1d8afc3a912955",
            "mmui/vehicle.h": "2b75760c98a4897a51810163c393194c4cce1f0b1a4b6aa4599287c617f4a4e1",
            "mmwidget/menu.h": "a30dd7a1577bd6feaeb818f695096e1523a987f80d9878f5d4e35c91f7026274",
            "mmwidget/manager.h": "20e0b4253cb36e6dd842323c86e540eb753b4eb069a9d23afc688d18f5e0de9a",
        }.items():
            self.assertEqual(sha256((CODE / name).read_bytes()).hexdigest(), digest, name)
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="join-menu-") as scratch:
            work = Path(scratch)
            stage_headers(work)
            # Use the same standalone type declarations as the host menu fixture.
            header = Path("mmnetwork/network.h")
            raw = (CODE / header).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e")
            private = work / "network.private"
            private.write_text(raw.decode().replace("#include <dplobby.h>", '#include "platform_types.h"'))
            private.replace(work / header)
            (work / "join_menu.cpp").write_text(source + LAYOUT)
            run = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), check=True, timeout=40)
            subprocess.run([
                "c++", "-std=c++17", "-m32", "-Wno-invalid-offsetof",
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-I" + scratch, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                "-I" + str(ENGINE_ROOT / "vendor/mem"), "-c", "join_menu.cpp"], **run)
            if shutil.which("nm"):
                imports = subprocess.run(["nm", "-uC", "join_menu.o"], capture_output=True, text=True, **run).stdout
                for name in ("Vehicle::SetSubMenu(", "NetArena::SetHost(", "CRSettings::SetHost(",
                             "mmInterface::Switch(", "mmInterface::FillCRRoster(", "MenuManager::Disable(",
                             "mmInterface::ChangePlayerData()", "mmInterface::BeDone()"):
                    self.assertIn(name, imports)
                self.assertNotIn("asNetwork::", imports)

    @unittest.skipUnless(shutil.which("c++"), "requires C++ with 32-bit support")
    def test_dispatch(self):
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="join-menu-") as scratch:
            run = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), check=True, timeout=40)
            subprocess.run(["c++", "-std=c++17", "-m32", "-Wall", "-Wextra", "-Werror", "-x", "c++",
                            "-", "-o", "checks"], input=PRELUDE + join_menu.METHODS + CASES, text=True, **run)
            subprocess.run([str(Path(scratch) / "checks")], **run)


LAYOUT = r"""
static_assert(offsetof(mmStatePack, NetworkStatus) == 0x0c);
static_assert(offsetof(mmStatePack, GameMode) == 0x2c);
// The standalone node and player structures differ in size from retail.
// Check the menu pointer and score blocks relative to their first fields.
static_assert(offsetof(mmInterface, MenuVehicle) - offsetof(mmInterface, MenuMain) == 0x10);
static_assert(offsetof(mmInterface, MenuNetArena) - offsetof(mmInterface, MenuMain) == 0x34);
static_assert(offsetof(mmInterface, MenuCRSettings) - offsetof(mmInterface, MenuMain) == 0x38);
static_assert(offsetof(mmInterface, field_35788) - offsetof(mmInterface, CheckpointScore) == 0x18);
static_assert(IDM_VEHICLE == 8 && IDM_NET_ARENA == 12 && IDM_CNR == 13);
static_assert(int(mmGameMode::Cruise) == 0 && int(mmGameMode::Checkpoint) == 1 && int(mmGameMode::CnR) == 2);
static_assert(int(mmGameMode::Circuit) == 3 && int(mmGameMode::Blitz) == 4);
"""

PRELUDE = r"""
#include <cassert>
#include <string>
enum class mmGameMode : int { Cruise, Checkpoint, CnR, Circuit, Blitz, Edit };
enum { IDM_VEHICLE = 8, IDM_NET_ARENA = 12, IDM_CNR = 13 };
struct { mmGameMode GameMode; int NetworkStatus; } MMSTATE;
std::string calls;

struct Vehicle {
    void SetSubMenu(int id) {
        assert(id == 0 && MMSTATE.NetworkStatus == 1);
        calls += "submenu ";
    }
};
struct NetArena {
    void SetHost(int host) { assert(host == 0); calls += "arena "; }
};
struct CRSettings {
    void SetHost(int host) { assert(host == 0); calls += "team "; }
};
struct Callback { bool active = false; };
struct {
    Callback sys, app;
    void SetSysCallback(Callback cb) { sys = cb; calls += "sys "; }
    void SetAppCallback(Callback cb) { app = cb; calls += "app "; }
} NETMGR;
struct MenuManager {
    void Disable(int id) {
        assert(id == -1 && !NETMGR.sys.active && !NETMGR.app.active);
        calls += "disable ";
    }
} manager;
MenuManager* MenuMgr() { return &manager; }
struct mmInterface {
    Vehicle* MenuVehicle;
    NetArena* MenuNetArena;
    CRSettings* MenuCRSettings;
    int field_35788 = 0;
    int initialStatus = 0;
    void Switch(int id, int remember) {
        assert(remember == 1);
        calls += "switch" + std::to_string(id) + " ";
    }
    void FillCRRoster() { calls += "roster "; }
    void ChangePlayerData() {
        assert(NETMGR.sys.active && NETMGR.app.active);
        assert(MMSTATE.NetworkStatus == initialStatus && field_35788 == 0);
        calls += "commit ";
    }
    void BeDone() {
        assert(field_35788 == 0x24);
        assert(MMSTATE.NetworkStatus == (initialStatus ? initialStatus : 1));
        calls += "done ";
    }
    void JoinGame();
    void MultiStartGame();
};
"""

CASES = r"""
int main()
{
    Vehicle vehicle;
    NetArena arena;
    CRSettings team;
    mmInterface menu{&vehicle, &arena, &team};
    auto check = [&](mmGameMode mode, const char* expected) {
        calls.clear();
        MMSTATE = {mode, 7};
        menu.JoinGame();
        assert(calls == expected && MMSTATE.GameMode == mode);
        assert(MMSTATE.NetworkStatus == (mode == mmGameMode::Cruise ? 1 : 7));
    };
    check(mmGameMode::Cruise, "submenu switch8 ");
    for (auto mode : {mmGameMode::Checkpoint, mmGameMode::Circuit, mmGameMode::Blitz})
        check(mode, "switch12 arena ");
    check(mmGameMode::CnR, "switch13 roster team ");
    check(mmGameMode::Edit, "");
    check(static_cast<mmGameMode>(-1), "");
    check(static_cast<mmGameMode>(1000), "");
    for (int status : {0, 1, 7, -1}) {
        calls.clear();
        NETMGR.sys.active = NETMGR.app.active = true;
        menu.initialStatus = MMSTATE.NetworkStatus = status;
        menu.field_35788 = 0;
        menu.MultiStartGame();
        assert(calls == "commit sys app disable done ");
    }
}
"""


if __name__ == "__main__":
    unittest.main()
