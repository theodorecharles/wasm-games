"""Offline 32-bit checks for the host race selection screen."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import host_menu, interface, selection
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import host_menu, interface, selection
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"


class HostMenuTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            host_menu.generate("")
        for _, patch in host_menu.PORTS.values():
            with self.assertRaisesRegex(ValueError, "layout"):
                patch("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires supplied headers and C++")
    def test_construction(self):
        body = host_menu.generate((CODE / "game.asm").read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="host-menu-") as scratch:
            work = Path(scratch)
            stage_headers(work)
            ports = {**host_menu.PORTS, "mmui/racebase.h": interface.PORTS["mmui/racebase.h"]}
            for name in ("mmui/vehicle.h", "mmui/vselect.h"):
                ports[name] = selection.PORTS[name]
            ports["mmnetwork/network.h"] = (
                "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e",
                lambda s: s.replace("#include <dplobby.h>", '#include "platform_types.h"'))
            for name, (digest, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = work / name
                private = target.with_suffix(".private")
                with private.open("x") as stream:
                    stream.write(transform(raw.decode()))
                private.replace(target)
            run = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), check=True, timeout=45)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off"]
            (work / "host.cpp").write_text('#undef arts_strtok\n#include "wasm_strings.h"\n' + body + LAYOUT)
            for source in host_menu.SOURCES:
                shutil.copyfile(CODE / source, work / source)
            subprocess.run(compiler + [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-Wno-invalid-offsetof",
                "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-I" + scratch, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                "-I" + str(ENGINE_ROOT / "vendor/mem"), "-c", "host.cpp", *host_menu.SOURCES], **run)
            if shutil.which("nm"):
                imports = subprocess.run(["nm", "-uC", "host.o"], capture_output=True, text=True, **run).stdout
                for name in ("mmInterface::ChangePlayerData(", "mmInterface::PlayerResolveCars(",
                             "VehicleSelectBase::AllSetCar(", "mmVehList::GetVehicleInfo("):
                    self.assertIn(name, imports)
            constructor = body[body.index("// game.asm:202937"):body.index("// game.asm:9138")]
            (work / "checks.cpp").write_text(PRELUDE + constructor + CHECKS)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "checks.cpp", "-o", "checks"], **run)
            subprocess.run([str(work / "checks")], **run)


    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires supplied source and C++")
    def test_team_vehicle_selection(self):
        def owner_file(relative, expected):
            raw = (CODE / relative).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), expected)
            return raw.decode()

        def method(text, declaration):
            start = text.index(declaration)
            return text[start:text.index("\n}", start) + 2] + "\n"

        asm = (CODE / "game.asm").read_text()
        source = host_menu.generate(asm)
        callback = method(source, "void mmInterface::RequestProverb()")
        original = asm.split("?RequestProverb@mmInterface@@AAEXXZ PROC PUBLIC", 1)[1].split(
            "?RequestProverb@mmInterface@@AAEXXZ ENDP", 1)[0]
        for name in ("PlayerResolveCars", "AllSetCar", "ChangePlayerData"):
            self.assertEqual(callback.count(name + "("), original.count("call ?" + name + "@"))
        vehicles = owner_file("mmcityinfo/vehlist.cpp", "cad21ae80cc94497f524c6da9a44ee9aa8a88185dca36edc02c0fd8c85f39578")
        info = owner_file("mmcityinfo/vehinfo.h", "89961b88ce37e0188e6bab3f931e79e9b0975c00e89ce363ae625600820dc802")
        ui = owner_file("mmgame/interface.cpp", "68d85d20be16ad8c4ae0508d8cab3b5f5702880d6c150392cdfc512930fecb3a")
        program = info[info.index("#define VEH_INFO_UNLOCK_BLITZ"):info.index("class mmVehInfo")]
        program += CARS
        program += method(vehicles, "i32 mmVehList::GetVehicleID(")
        program += method(vehicles, "mmVehInfo* mmVehList::GetVehicleInfo(const char*")
        program += method(vehicles, "mmVehInfo* mmVehList::GetVehicleInfo(i32")
        program += method(ui, "void mmInterface::PlayerResolveCars()")
        program += method(selection.generate(asm), "void VehicleSelectBase::AllSetCar(")
        program += callback + CAR_CHECKS
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="host-cars-") as scratch:
            run = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), check=True, timeout=45)
            subprocess.run(["c++", "-std=c++17", "-m32", "-Werror", "-Wall", "-Wextra",
                            "-I" + str(PORT), "-x", "c++", "-", "-o", "cars"], input=program, text=True, **run)
            subprocess.run([str(Path(scratch) / "cars")], **run)


LAYOUT = r"""
static_assert(offsetof(mmVehInfo, BaseName) == 4 && offsetof(mmVehInfo, IsLocked) == 0xe0);
static_assert(offsetof(mmStatePack, CarName) == 0x6c);
static_assert(offsetof(mmStatePack, CRIsRobber) - offsetof(mmStatePack, CRGameClass) == 0x228 - 0x220);
static_assert(static_cast<i32>(mmCRGameClass::CopsRobbers) == 1 && static_cast<i32>(mmCRGameClass::RobberTeams) == 2);
// Standalone UIMenu is smaller. Compare against its authored 0x90 boundary.
static_assert(offsetof(HostRaceMenu, progress_mask_) - sizeof(UIMenu) == 0xb8 - 0x90);
static_assert(offsetof(HostRaceMenu, blitz_mask_) - sizeof(UIMenu) == 0xbc - 0x90);
static_assert(offsetof(HostRaceMenu, checkpoint_mask_) - sizeof(UIMenu) == 0xc0 - 0x90);
static_assert(offsetof(HostRaceMenu, circuit_mask_) - sizeof(UIMenu) == 0xc4 - 0x90);
static_assert(offsetof(HostRaceMenu, continue_button_) - sizeof(UIMenu) == 0xf90 - 0x90);
static_assert(offsetof(HostRaceMenu, continue_value_) - sizeof(UIMenu) == 0xf94 - 0x90);
"""

PRELUDE = r"""
#include <cassert>
#include <cstring>
using i32 = int;
#define LOC_TEXT(text) text
struct UIBMButton { i32* value; };
struct RaceMenuBase
{
    i32 menu_id;
    int stage = 0;
    i32 progress_mask_ = 31, blitz_mask_ = 32, checkpoint_mask_ = 33, circuit_mask_ = 34;
    float field_60 = 0.25f, field_64 = 0.75f;
    UIBMButton button{};
    explicit RaceMenuBase(i32 id) : menu_id(id) {}
    void AssignName(const char* label)
    {
        assert(stage++ == 0 && !std::strcmp(label, "Host Race Menu"));
    }
    UIBMButton* AddBMButton(i32 id, const char* name, float x, float y, i32 type, void* cb,
                            i32* value, i32 selection, i32 flags, void* cb2)
    {
        assert(stage++ == 1 && id == 1000 && !std::strcmp(name, "host_cont"));
        assert(x == field_60 && y == field_64 && type == 5);
        assert(!cb && !cb2 && value && selection == -1 && !flags);
        button.value = value;
        *value = 39;
        return &button;
    }
    void Init(i32 host)
    {
        assert(stage++ == 2 && host == 1);
        assert(progress_mask_ == 31 && blitz_mask_ == 32 && checkpoint_mask_ == 33 && circuit_mask_ == 34);
    }
};
struct HostRaceMenu final : RaceMenuBase
{
    explicit HostRaceMenu(i32 id);
    UIBMButton* continue_button_;
    i32 continue_value_;
};
"""

CHECKS = r"""
int main()
{
    HostRaceMenu menu(47), other(22);
    assert(menu.menu_id == 47 && other.menu_id == 22 && menu.stage == 3);
    assert(menu.continue_button_ == &menu.button && menu.button.value == &menu.continue_value_);
    assert(menu.continue_value_ == 39);
    *menu.button.value = 42;
    assert(menu.continue_value_ == 42 && other.continue_value_ == 39);
    assert(menu.progress_mask_ == -1 && menu.blitz_mask_ == -1);
    assert(menu.checkpoint_mask_ == -1 && menu.circuit_mask_ == -1);
}
"""


CARS = r"""
#include <cassert>
#include <cstring>
using i32 = int;
using u32 = unsigned;
#define aconst const
#include "wasm_strings.h"
#define Errorf(...) assert(false)
enum class mmCRGameClass { FreeForAll, CopsRobbers, RobberTeams };
struct
{
    mmCRGameClass CRGameClass;
    i32 CRIsRobber, CurrentCar;
    char CarName[80];
} MMSTATE;
struct mmVehInfo
{
    const char* BaseName;
    int UnlockFlags, UnlockScore, IsLocked;
};
struct mmVehList
{
    mmVehInfo* Vehicles[4];
    i32 NumVehicles;
    mmVehInfo* DefaultVehicle;
    i32 GetVehicleID(const char*);
    mmVehInfo* GetVehicleInfo(const char*);
    mmVehInfo* GetVehicleInfo(i32);
} *VehicleListPtr;
mmVehList* VehList() { return VehicleListPtr; }
struct mmCityInfo { i32 BlitzCount, CircuitCount, CheckpointCount; } city{4,6,8};
mmCityInfo* DefaultCityInfo() { return &city; }
constexpr bool AllCars = false;
struct
{
    i32 passed, score, Difficulty;
    int GetBlitzPassed() { return passed; }
    int GetCircuitPassed() { return 0; }
    int GetCheckpointPassed() { return 0; }
    int GetTotalPassed() { return passed; }
    int GetTotalScore() { return score; }
} MMCURRPLAYER;
struct VehicleSelectBase
{
    int picked_car_ = -1, colors_[4] = {4, 5, 6, 7};
    int picks = 0, fills = 0;
    void SetPick(i32 id, i32 speak)
    {
        assert(id >= 0 && id < 4 && !speak && !VehicleListPtr->GetVehicleInfo(id)->IsLocked);
        MMSTATE.CurrentCar = id;
        ++picks;
    }
    void FillStats() { ++fills; }
    void AllSetCar(char*, i32);
};
struct
{
    bool active = false;
    bool InSession() const { return active; }
} NETMGR;
struct mmInterface
{
    VehicleSelectBase* MenuVehicle;
    int updates = 0;
    void RequestProverb();
    void PlayerResolveCars();
    void ChangePlayerData()
    {
        assert(NETMGR.active && MMSTATE.CRGameClass != mmCRGameClass::FreeForAll);
        assert(MenuVehicle->picks == MenuVehicle->fills);
        if (MMSTATE.CRGameClass == mmCRGameClass::CopsRobbers)
            assert(!std::strcmp(MMSTATE.CarName, VehicleListPtr->GetVehicleInfo(MMSTATE.CurrentCar)->BaseName));
        else
            assert(!VehicleListPtr->GetVehicleInfo("vpcop")->IsLocked);
        ++updates;
    }
};
"""

CAR_CHECKS = r"""
int main()
{
    mmVehInfo cop{"vpcop", VEH_INFO_UNLOCK_COMPLETE, 0, 1};
    mmVehInfo robber{"vpmustang99", VEH_INFO_UNLOCK_BLITZ, 0, 1};
    mmVehInfo paid{"vptest", 0, 20, 0}, variant{"VPCOP", 0, 0, 0};
    mmVehList cars{{&cop, &robber, &paid, &variant}, 4, &variant};
    VehicleListPtr = &cars;
    VehicleSelectBase picker;
    mmInterface ui{&picker};
    MMSTATE.CRGameClass = mmCRGameClass::CopsRobbers;
    MMSTATE.CRIsRobber = 1;
    ui.RequestProverb();
    assert(!std::strcmp(MMSTATE.CarName, robber.BaseName) && MMSTATE.CurrentCar == 1);
    assert(cop.IsLocked && !robber.IsLocked && paid.IsLocked && variant.IsLocked);
    assert(!picker.colors_[1] && picker.colors_[0] == 4 && picker.picks == 1 && !ui.updates);
    MMSTATE.CRIsRobber = 0;
    NETMGR.active = true;
    ui.RequestProverb();
    assert(!std::strcmp(MMSTATE.CarName, cop.BaseName) && !MMSTATE.CurrentCar);
    assert(!cop.IsLocked && robber.IsLocked && paid.IsLocked && variant.IsLocked);
    assert(!picker.colors_[0] && picker.picks == 2 && ui.updates == 1);
    MMSTATE.CRIsRobber = 2;
    picker.colors_[0] = 3;
    ui.RequestProverb();
    assert(!picker.colors_[0] && picker.picks == 2 && ui.updates == 2);
    MMSTATE.CRGameClass = mmCRGameClass::FreeForAll;
    picker.colors_[0] = 6;
    ui.RequestProverb();
    assert(!cop.IsLocked && robber.IsLocked && paid.IsLocked && !variant.IsLocked);
    assert(picker.colors_[0] == 6 && picker.picks == 2 && ui.updates == 2);
    MMSTATE.CRGameClass = mmCRGameClass::RobberTeams;
    MMCURRPLAYER.passed = 2;
    MMCURRPLAYER.score = 20;
    ui.RequestProverb();
    assert(!cop.IsLocked && !robber.IsLocked && !paid.IsLocked && !variant.IsLocked);
    assert(picker.picks == 2 && ui.updates == 3);
    NETMGR.active = false;
    MMCURRPLAYER.passed = 1;
    MMCURRPLAYER.score = 19;
    ui.RequestProverb();
    assert(!cop.IsLocked && robber.IsLocked && paid.IsLocked && ui.updates == 3);
    cars.NumVehicles = 0;
    MMSTATE.CRGameClass = mmCRGameClass::CopsRobbers;
    MMSTATE.CRIsRobber = 1;
    ui.RequestProverb();
    assert(!std::strcmp(MMSTATE.CarName, robber.BaseName) && picker.picks == 2 && ui.updates == 3);
}
"""


if __name__ == "__main__":
    unittest.main()
