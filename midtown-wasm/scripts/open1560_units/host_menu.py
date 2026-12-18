"""Host race selector and team car choice from the supplied Open1560 source."""

from hashlib import sha256
import re


SOURCES = ("mmui/racehost.cpp",)


def _host_fields(source):
    marker = "    u8 gapF90[0x8];"
    if source.count(marker) != 1:
        raise ValueError("Unexpected HostRaceMenu layout")
    return source.replace(marker, "    UIBMButton* continue_button_;\n    i32 continue_value_;")


PORTS = {
    "mmui/racehost.h": ("f85ce512812bff20ace75ef79840b60ce6b8f81b742f022741ce7a64bb96fdee", _host_fields),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 host race assembly")
    labels = dict(re.findall(r"^(asc_(?:640C(?:74|84)|6357(?:C4|CC|D8))) db '([A-Za-z0-9_ ]+)',0$", assembly, re.M))
    return re.sub(r"\$(asc_[0-9A-F]+)", lambda match: labels[match[1]], CPP)


CPP = r"""
#include <cstring>
#include "mmcityinfo/state.h"
#include "mmcityinfo/vehlist.h"
#include "mmgame/interface.h"
#include "mmnetwork/network.h"
#include "mmui/racehost.h"
#include "mmui/vehicle.h"

// game.asm:202937-203000
HostRaceMenu::HostRaceMenu(i32 id) : RaceMenuBase(id)
{
    AssignName(LOC_TEXT("$asc_640C74"));
    continue_button_ = AddBMButton(1000, "$asc_640C84", field_60, field_64, 5,
        nullptr, &continue_value_, -1, 0, nullptr);
    Init(1);
    blitz_mask_ = -1;
    checkpoint_mask_ = -1;
    circuit_mask_ = -1;
    progress_mask_ = -1;
}

// game.asm:9138-9282
void mmInterface::RequestProverb()
{
    if (MMSTATE.CRGameClass != mmCRGameClass::CopsRobbers)
    {
        PlayerResolveCars();
        VehicleListPtr->GetVehicleInfo("$asc_6357C4")->IsLocked = 0;
        if (MMSTATE.CRGameClass == mmCRGameClass::RobberTeams && NETMGR.InSession())
            ChangePlayerData();
        return;
    }

    arts_strcpy(MMSTATE.CarName, MMSTATE.CRIsRobber == 1 ? "$asc_6357CC" : "$asc_6357D8");
    const i32 count = VehicleListPtr->NumVehicles;
    for (i32 i = 0; i < count; ++i)
    {
        const bool other = std::strcmp(VehicleListPtr->GetVehicleInfo(i)->BaseName, MMSTATE.CarName) != 0;
        VehicleListPtr->GetVehicleInfo(i)->IsLocked = other;
    }
    MenuVehicle->AllSetCar(MMSTATE.CarName, 0);
    if (NETMGR.InSession())
        ChangePlayerData();
}
"""
