"""Open1560 menu transitions after a join or multiplayer start request."""

from hashlib import sha256
import re


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 join menu assembly")
    for name, length in (("JoinGame", 50), ("MultiStartGame", 42)):
        symbol = f"?{name}@mmInterface@@AAEXXZ"
        proc = re.search(rf"^({re.escape(symbol)}) PROC PUBLIC\n(.*?)^\1 ENDP$", assembly, re.M | re.S)
        if not proc or len(proc[2].splitlines()) != length:
            raise ValueError("Unexpected join menu procedure " + symbol)
    return HEADERS + METHODS


HEADERS = r"""
#include "mmcityinfo/state.h"
#include "mmgame/interface.h"
#include "mmnetwork/network.h"
#include "mmui/cr_settings.h"
#include "mmui/netarena.h"
#include "mmui/vehicle.h"
#include "mmwidget/manager.h"
"""


METHODS = r"""
// game.asm 7798-7849. The caller has already completed the join.
void mmInterface::JoinGame()
{
    switch (MMSTATE.GameMode)
    {
        case mmGameMode::Cruise:
            MMSTATE.NetworkStatus = 1;
            MenuVehicle->SetSubMenu(0);
            Switch(IDM_VEHICLE, 1);
            break;

        case mmGameMode::Checkpoint:
        case mmGameMode::Circuit:
        case mmGameMode::Blitz:
            Switch(IDM_NET_ARENA, 1);
            MenuNetArena->SetHost(0);
            break;

        case mmGameMode::CnR:
            Switch(IDM_CNR, 1);
            FillCRRoster();
            MenuCRSettings->SetHost(0);
            break;

        default:
            break;
    }
}

// game.asm 12370-12413. Clear both menu callbacks after committing player data.
void mmInterface::MultiStartGame()
{
    ChangePlayerData();
    NETMGR.SetSysCallback({});
    NETMGR.SetAppCallback({});
    MenuMgr()->Disable(-1);
    field_35788 = 0x24;
    if (!MMSTATE.NetworkStatus)
        MMSTATE.NetworkStatus = 1;
    BeDone();
}
"""
