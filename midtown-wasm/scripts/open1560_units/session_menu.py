"""Open1560 race selection, join results and menu error transitions.

The existing provider owns both operations and any input it requires.
This module supplies no provider, transport or dialog implementation.
"""

from hashlib import sha256
import re

if __package__:
    from . import session_create
else:
    import session_create


PROCEDURES = {"JoinSession@mmInterface@@AAEHH@Z": 200, "CreateSession@mmInterface@@AAEHXZ": 152}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 session menu assembly")
    for name, count in PROCEDURES.items():
        symbol = re.escape("?" + name)
        proc = re.search(rf"^{symbol} PROC PUBLIC\n(.*?)^{symbol} ENDP$", assembly, re.M | re.S)
        if not proc or len(proc[1].splitlines()) != count:
            raise ValueError("Unexpected session menu procedure " + name)
    labels = dict(re.findall(r"^(asc_635(?:968|990|9B4|9C8|A28)) db '([^'\n]*(?:',27h,'[^'\n]*)?)',0$",
                             assembly, re.M))
    # Keep a single definition of the forward-declared player row across
    # the two translation units that call GetHostPlayerData.
    row = re.search(r"^struct mmPlayerInfo\n\{[^}]*\};", session_create.METHODS, re.M)
    if not row or len(labels) != 5:
        raise ValueError("Unexpected session menu data")
    return HEADERS + row[0] + re.sub(r"\$(asc_635\w{3})", lambda m: labels[m[1]].replace("',27h,'", "'"), METHODS)


HEADERS = r"""
#include "eventq7/active.h"
#include "eventq7/event.h"
#include "midtown.h"
#include "mmcityinfo/citylist.h"
#include "mmcityinfo/state.h"
#include "mmgame/interface.h"
#include "mmnetwork/network.h"
#include "mmui/netselect.h"
#include "mmui/racehost.h"
#include "pcwindis/dxinit.h"
#include <cstddef>
#include <cstdio>
#include <cstring>

extern "C" i32 ARTS_STDCALL ShowWindow(HWND__*, i32);
extern "C" i32 ARTS_STDCALL SetForegroundWindow(HWND__*);

static_assert(offsetof(NetSelectMenu, protocol_) - offsetof(NetSelectMenu, net_name_) == 0x11c - 0x90);
static_assert(offsetof(RaceMenuBase, session_name_) - offsetof(RaceMenuBase, max_players_) == 0xc8 - 0xa4);
static_assert(offsetof(mmCityInfo, MapName) == 0x2c && sizeof(NETSESSION_DESC) == 0x10);

"""


METHODS = r"""
static_assert(sizeof(mmPlayerInfo) == 0xb4 && offsetof(mmPlayerInfo, raceDir) == 0x5c);

// game.asm 11996-12197. The listed city and version are checked in order.
// A provider prompt returns directly to the existing menu callback.
i32 mmInterface::JoinSession(i32 row)
{
    if (NETMGR.GetEnumSessionLock(row) == 1)
    {
        Errorf("$asc_635968");
        return 0;
    }
    if (NETMGR.GetGameVersion(row) != 5)
    {
        Errorf("$asc_635990");
        NETMGR.CloseSession();
        return 0;
    }
    const i32 result = NETMGR.JoinSession(row, nullptr);
    if (!result)
    {
        NETMGR.CloseSession();
        return 0;
    }
    if (result == 2)
        return result;

    NETSESSION_DESC settings {};
    NETMGR.GetSessionData(&settings);
    GetSessionData(settings);
    mmPlayerInfo host {};
    if (GetHostPlayerData(host))
    {
        host.raceDir[sizeof(host.raceDir) - 1] = 0;
        const auto& map = CityList()->GetCurrentCity()->MapName;
        if (std::strncmp(host.raceDir, map, sizeof(map)) != 0)
        {
            if (CityList()->GetCityID(host.raceDir) == -1)
            {
                Errorf("$asc_6359C8", host.raceDir);
                NETMGR.CloseSession();
                return 0;
            }
            Warningf("$asc_6359B4", host.raceDir);
            CityList()->SetCurrentCity(host.raceDir);
            std::snprintf(CityName, sizeof(CityName), "%.*s", i32(sizeof(CityName) - 1),
                          CityList()->GetCurrentCity()->MapName);
        }
    }
    if (CreatePlayer(0))
        return 1;
    NETMGR.CloseSession();
    Switch(IDM_MAIN, 0);
    NeedsRefresh = 0;
    return 0;
}

// game.asm 13156-13309, jump table sym_40DDAC. The localized race
// labels are one-based and have a different order from mmGameMode.
i32 mmInterface::CreateSession()
{
    NETSESSION_DESC settings {};
    SetSessionData(&settings);
    static constexpr i32 labels[] = {4, 3, 5, 2, 1};
    const u32 mode = u32(MMSTATE.GameMode);
    char race[64] {};
    if (mode < sizeof(labels) / sizeof(*labels))
        GetRaceString(labels[mode], race);

    char player[sizeof(MenuNetSelect->net_name_) + 1] {};
    std::memcpy(player, MenuNetSelect->net_name_, sizeof(player) - 1);
    const auto& mapName = CityList()->GetCurrentCity()->MapName;
    char map[sizeof(mapName) + 1] {};
    std::memcpy(map, mapName, sizeof(map) - 1);
    char title[256];
    std::snprintf(title, sizeof(title), "$asc_635A28", player, race, map);

    const i32 protocol = MenuNetSelect->protocol_;
    const bool modem = protocol == 104;
    if (modem)
    {
        ShowWindow(hwndMain, 6);
        ActiveFlag |= 2;
        eqEventHandler::SuperQ->Update(0);
        ActiveFlag &= ~2;
    }
    const i32 capacity = i32(u32(MenuHostRace->max_players_) + 1u);
    const i32 result = NETMGR.CreateSession(title,
        protocol == 103 || modem ? nullptr : MenuHostRace->session_name_, capacity, &settings);
    if (modem)
    {
        ShowWindow(hwndMain, 9);
        SetForegroundWindow(hwndMain);
    }
    return result;
}
"""
