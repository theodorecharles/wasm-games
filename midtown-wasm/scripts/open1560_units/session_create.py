"""Open1560 local lobby roster and race menu state.

All provider operations stay external. Session creation and joining are
separate unported methods and are intentionally absent here.
"""

from hashlib import sha256
import re


PROCEDURES = {
    "CreatePlayer@mmInterface@@AAEHH@Z": 188,
    "GetHostPlayerData@mmInterface@@AAEHAAUmmPlayerInfo@@@Z": 48,
    "GetUniquePlayerName@mmInterface@@AAEXXZ": 91,
    "SetSessionData@mmInterface@@AAEXPAUNETSESSION_DESC@@@Z": 57,
    "LobbyCreate@mmInterface@@AAEXXZ": 292,
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 lobby roster assembly")
    for name, count in PROCEDURES.items():
        symbol = re.escape("?" + name)
        proc = re.search(rf"^{symbol} PROC PUBLIC\n(.*?)^{symbol} ENDP$", assembly, re.M | re.S)
        if not proc or len(proc[1].splitlines()) != count:
            raise ValueError("Unexpected lobby roster procedure " + name)
    if "flt_61A2C0 dd 0437F0000r" not in assembly or "asc_635A10 db '%s%d',0" not in assembly:
        raise ValueError("Unexpected lobby constants")
    labels = dict(re.findall(r"^(asc_635A(?:34|38|4C)) db '([a-zA-Z %\.]+)',0$", assembly, re.M))
    return re.sub(r"\$(asc_635A\w{2})", lambda match: labels[match[1]], HEADERS + METHODS)


HEADERS = r"""
#include "data7/str.h"
#include "localize/localize.h"
#include "midtown.h"
#include "mmcityinfo/citylist.h"
#include "mmcityinfo/playerdata.h"
#include "mmcityinfo/state.h"
#include "mmcityinfo/vehlist.h"
#include "mmgame/interface.h"
#include "mmnetwork/network.h"
#include "mmui/cr_settings.h"
#include "mmui/netarena.h"
#include "mmui/netselect.h"
#include <cstddef>

static_assert(offsetof(mmInterface, LobbyStatus) - offsetof(mmInterface, MenuNetSelect) == 0x44);
static_assert(sizeof(NetSelectMenu::net_name_) == 40);
static_assert(offsetof(mmPlayerData, NetName) == 0xb0 && offsetof(mmStatePack, CurrentColor) == 0xbc);
static_assert(offsetof(mmCityInfo, MapName) == 0x2c && offsetof(mmCityInfo, RaceDir) == 0x54);
static_assert(offsetof(mmVehInfo, Colors) == 0x7c && offsetof(mmStatePack, Difficulty) == 0x12c);
"""


METHODS = r"""
#include <cstdio>
#include <cstring>
#include <string>

// Same 0xb4-byte roster row as the arena refresh and menu event handlers.
struct mmPlayerInfo
{
    char vehicle[80];
    i32 color, gridSlot, team;
    char raceDir[80];
    i32 ready, host;
};
static_assert(sizeof(mmPlayerInfo) == 0xb4 && offsetof(mmPlayerInfo, gridSlot) == 0x54 &&
              offsetof(mmPlayerInfo, raceDir) == 0x5c && offsetof(mmPlayerInfo, host) == 0xb0);
static_assert(sizeof(NETSESSION_DESC) == 0x10);

namespace {
template <usize N, usize M>
void copyRosterText(char (&target)[N], const char (&source)[M])
{
    std::snprintf(target, N, "%.*s", static_cast<i32>(M < N ? M : N - 1), source);
}

// Original __ftol truncates a signed qword and keeps the low 32 bits.
i32 rosterInteger(double value)
{
    return value >= -0x1p63 && value < 0x1p63 ? i32(static_cast<i64>(value)) : 0;
}
}

// game.asm 12692-12741. Only publish a complete row flagged as the host.
i32 mmInterface::GetHostPlayerData(mmPlayerInfo& result)
{
    const i32 count = NETMGR.GetPlayers(nullptr);
    for (i32 i = 0; i < count; ++i)
    {
        mmPlayerInfo data {};
        if (NETMGR.GetEnumPlayerData(i, &data, sizeof(data)) && data.host)
        {
            result = data;
            return 1;
        }
    }
    return 0;
}

// game.asm 12744-12836. A prefix match counts, even if the other name
// continues. Each retry appends the cumulative count to the current name.
void mmInterface::GetUniquePlayerName()
{
    const i32 count = NETMGR.GetPlayers(nullptr);
    i32 suffix = 0;
    for (i32 pass = 0; pass <= count; ++pass)
    {
        char current[sizeof(MenuNetSelect->net_name_)];
        copyRosterText(current, MenuNetSelect->net_name_);
        const usize length = std::strlen(current);
        i32 matches = 0;
        for (i32 i = 0; i < count; ++i)
        {
            const char* other = NETMGR.GetEnumPlayer(i);
            if (other && std::strncmp(current, other, length) == 0)
                ++matches;
        }
        if (!matches)
            break;
        suffix += matches;
        const auto digits = std::to_string(suffix++);
        // The name edit control has a 12-byte limit (game.asm 204214).
        // Leave room for every digit without splitting a UTF-8 character.
        constexpr usize limit = 12;
        usize keep = limit - digits.size();
        if (length > keep)
        {
            while (keep && (u8(current[keep]) & 0xc0) == 0x80)
                --keep;
            current[keep] = 0;
        }
        auto next = std::string(current) + digits;
        MenuNetSelect->SetNetname(next.data());
    }
}

// game.asm 12500-12689. The original also formatted an unused color label.
// Only the numeric color index belongs in the player record.
i32 mmInterface::CreatePlayer(i32 host)
{
    mmPlayerInfo data {};
    copyRosterText(data.vehicle, MMSTATE.CarName);
    data.color = MMSTATE.CurrentColor;
    if (!MenuNetSelect->net_name_[0])
        MenuNetSelect->SetNetname(MMCURRPLAYER.NetName);
    GetUniquePlayerName();
    LobbyStatus = 0;
    if (host)
    {
        data.host = 1;
        copyRosterText(data.raceDir, CityList()->GetCurrentCity()->RaceDir);
    }
    else
        data.gridSlot = NETMGR.GetPlayers(nullptr);
    MMSTATE.NetworkID = data.gridSlot;
    copyRosterText(MMSTATE.NetName, MenuNetSelect->net_name_);
    if (!NETMGR.CreatePlayer(MenuNetSelect->net_name_, &data, sizeof(data)))
        return 0;
    RefreshPlayers();
    MMSTATE.NetworkStatus = 1;
    return 1;
}

// game.asm 13312-13370. Inverse of the menu's GetSessionData.
void mmInterface::SetSessionData(NETSESSION_DESC* data)
{
    data->GameVersion = 5;
    data->dword4 = (u32(MMSTATE.GameMode) << 12) | (u32(MMSTATE.EventId) << 8) |
                   (u32(MMSTATE.Weather) << 4) | u32(MMSTATE.TimeOfDay);
    SetCRStateData();
    data->dword8 = (u32(MMSTATE.Difficulty) << 2) | u32(MMSTATE.DisableDamage);
    if (MMSTATE.GameMode == mmGameMode::CnR)
        data->dword8 |= u32(MenuCRSettings->EncodeCRData()) << 8;
    else
        data->dword8 |= (u32(rosterInteger(MMSTATE.TimeLimit)) << 8) | (u32(MMSTATE.NumLaps) << 4);
    data->dwordC = rosterInteger(double(MMSTATE.PedDensity) * 255.0);
}

// game.asm 13419-13712. This path uses the map name, whereas the ordinary
// player path above uses the race directory. NetArena copies the display text.
void mmInterface::LobbyCreate()
{
    NETMGR.SetSysCallback([this](void* data) { MessageCallback(nullptr, data); });
    NETMGR.SetAppCallback([this](void* data) { MessageCallback2(nullptr, data); });
    MMSTATE.NetworkStatus = 2;
    MenuNetArena->ResetRoster();
    mmPlayerInfo data {};
    copyRosterText(data.vehicle, MMSTATE.CarName);
    // The original reads the color slot before assigning it. Use the
    // selected color, matching CreatePlayer and ChangePlayerData.
    data.color = MMSTATE.CurrentColor;
    auto* vehicle = VehicleListPtr->GetVehicleInfo(data.vehicle);
    if (!vehicle)
        return;
    const string colors(vehicle->Colors);
    const i32 color = data.color >= 0 && data.color < colors.NumSubStrings() ? data.color + 1 : 0;
    LobbyStatus = 0;
    if (NETMGR.IsHost())
    {
        NETSESSION_DESC desc {};
        SetSessionData(&desc);
        NETMGR.SetSessionData(&desc, nullptr);
        data.host = 1;
        copyRosterText(data.raceDir, CityList()->GetCurrentCity()->MapName);
    }

    mmPlayerInfo host {};
    if (GetHostPlayerData(host))
    {
        host.raceDir[sizeof(host.raceDir) - 1] = 0;
        if (std::strcmp(host.raceDir, CityList()->GetCurrentCity()->MapName) != 0)
        {
            if (CityList()->GetCityID(host.raceDir) == -1)
            {
                Errorf("$asc_635A4C", host.raceDir);
                NETMGR.CloseSession();
                return;
            }
            Warningf("$asc_635A38", host.raceDir);
            CityList()->SetCurrentCity(host.raceDir);
            copyRosterText(CityName, CityList()->GetCurrentCity()->MapName);
        }
    }
    data.gridSlot = NETMGR.GetNumPlayers();
    if (data.gridSlot < 0 || data.gridSlot >= 8 || !NETMGR.CreatePlayer(nullptr, &data, sizeof(data)))
        return;
    // The provider assigns the player ID during registration. Avoid
    // publishing an old ID or a phantom row after a rejected registration.
    MMSTATE.NetworkID = data.gridSlot;
    auto* name = LOC_TEXT(MenuNetSelect->net_name_);
    auto* description = LOC_TEXT(vehicle->Description);
    MenuNetArena->AddRosterName(name, description, LOC_TEXT("$asc_635A34"), NETMGR.LocalPlayerID());
    MenuNetArena->PostPlayerInfo(name, description, colors.SubString(color).get_loc());
    RefreshPlayers();
}
"""
