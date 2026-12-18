"""Local Open1560 menu event handling. Window and network calls remain imports."""

from hashlib import sha256
import re


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 menu event assembly")
    labels = dict(re.findall(r"^(asc_6355[0-9A-F]{2}) db '([a-zA-Z %>]+)',0$", assembly, re.M))
    return re.sub(r"\$(asc_[0-9A-F]+)", lambda m: labels[m[1]], HEADERS + HELPERS + SYSTEM + APPLICATION)


HEADERS = r"""// Generated from the supplied Open1560 menu callbacks.
#include "eventq7/active.h"
#include "localize/localize.h"
#include "mmcityinfo/state.h"
#include "mmcityinfo/vehlist.h"
#include "mmgame/interface.h"
#include "mmgame/netobject.h"
#include "mmnetwork/network.h"
#include "mmui/cr_settings.h"
#include "mmui/netarena.h"
#include "mmwidget/manager.h"
#include "pcwindis/dxinit.h"
#include <cstddef>
#include <cstdio>
#include <cstring>

extern b32 JoinViaZone;
extern "C" i32 ARTS_STDCALL ShowWindow(HWND__*, i32);
extern "C" i32 ARTS_STDCALL SetForegroundWindow(HWND__*);

static_assert(offsetof(mmStatePack, NetworkStatus) == 0xc && offsetof(mmStatePack, NetworkID) == 0x10 &&
              offsetof(mmStatePack, GameMode) == 0x2c);
static_assert(offsetof(mmVehInfo, Description) == 0x2c && offsetof(mmVehInfo, Flags) == 0xcc);
"""


HELPERS = r"""
namespace {
constexpr i32 menuPlayerCount = sizeof(mmInterface::PlayerIDs) / sizeof(u32);
static_assert(menuPlayerCount == 8 && sizeof(void*) == 4);
static_assert(sizeof(NETSESSION_DESC) == 0x10 && sizeof(NETGAME_MSG) == 0x48);
static_assert(offsetof(NETGAME_MSG, MessageId) == 0 && offsetof(NETGAME_MSG, SenderId) == 4 &&
              offsetof(NETGAME_MSG, Score) == 0x3c && offsetof(NETGAME_MSG, LastUpdateIdx) == 0x40 &&
              offsetof(NETGAME_MSG, StringValue) == 0x44);

// Same player record as the roster refresh. Only the vehicle and starting
// grid slot are consumed here.
struct MenuPlayerData
{
    char vehicle[80];
    i32 color, gridSlot, team;
    char raceDir[80];
    i32 ready, host;
};
static_assert(sizeof(MenuPlayerData) == 0xb4 && offsetof(MenuPlayerData, gridSlot) == 0x54);

// NETSYS_MSG is opaque and the callback has no alignment guarantee.
// Read only the fields supplied for the selected event.
template <typename T>
T menuField(const void* data, usize offset)
{
    T value;
    std::memcpy(&value, static_cast<const u8*>(data) + offset, sizeof(value));
    return value;
}

template <usize N>
bool menuText(char (&result)[N], const char* source)
{
    if (!source)
        return false;
    std::snprintf(result, N, "%.*s", static_cast<i32>(N - 1), source);
    return true;
}

bool localSlotFollowsGap()
{
    // After a departure the old last slot can equal the remaining count.
    // A failed enumeration cannot reliably establish an empty slot.
    const i32 count = NETMGR.GetPlayers(nullptr);
    if (count < 0 || count > menuPlayerCount)
        return false;
    bool used[menuPlayerCount] {};
    for (i32 i = 0; i < count; ++i)
    {
        MenuPlayerData player {};
        if (!NETMGR.GetEnumPlayerData(i, &player, sizeof(player)) ||
            player.gridSlot < 0 || player.gridSlot > count)
            return false;
        if (player.gridSlot < count)
            used[player.gridSlot] = true;
    }
    i32 first = 0;
    while (first < count && used[first])
        ++first;
    return MMSTATE.NetworkID > first;
}

void leaveMenuSession(mmInterface& ui, bool destroy)
{
    if (!NETMGR.InLobby() && MMSTATE.NetworkStatus != 2)
    {
        if (destroy)
            NETMGR.DestroyPlayer();
        NETMGR.Disconnect();
        ui.Switch(IDM_NET_SELECT, 0);
    }
    else
    {
        NETMGR.Logout();
        JoinViaZone = true;
        MMSTATE.NetworkStatus = 0;
        ui.Switch(IDM_MAIN, 0);
        MenuMgr()->OpenDialog(IDD_QUIT);
    }
}
} // namespace
"""


SYSTEM = r"""
// game.asm 4934-5381, dispatch table sym_408418.
void mmInterface::MessageCallback(void*, void* data)
{
    if (!data)
        return;
    switch (menuField<u32>(data, 0))
    {
    case 0x2c:
    {
        const u32 id = menuField<u32>(data, 4);
        char name[sizeof(MMSTATE.NetName)];
        MenuPlayerData player {};
        if (!menuText(name, menuField<char*>(data, 0x14)) || !VehicleListPtr ||
            !NETMGR.GetPlayerData(id, &player, sizeof(player)))
            return;
        player.vehicle[sizeof(player.vehicle) - 1] = 0;
        auto* vehicle = VehicleListPtr->GetVehicleInfo(player.vehicle);
        if (!vehicle)
            return;
        char description[sizeof(vehicle->Description)];
        menuText(description, vehicle->Description);
        if (MenuMgr()->CurrentMenuSelected() != IDM_NET_ARENA && MMSTATE.GameMode == mmGameMode::CnR)
        {
            MenuCRSettings->AddPlayerRecord(name, (vehicle->Flags & VEH_INFO_FLAG_SIREN) ? 0 : 1, 0, description);
            return;
        }
        // The original formats the color into an unused temporary and
        // passes a space. Both roster and chat make their own copies.
        char line[sizeof(name) + 64];
        std::snprintf(line, sizeof(line), "$asc_635558", name, LOC_STR(MM_IDS_102));
        MenuNetArena->AddRosterName(LOC_TEXT(name), LOC_TEXT(description), LOC_TEXT("$asc_635560"), id);
        MenuNetArena->AddGameChatLine(line);
        return;
    }
    case 0x2d:
    {
        char name[sizeof(MMSTATE.NetName)];
        const bool named = menuText(name, menuField<char*>(data, 0x14));
        if (localSlotFollowsGap())
        {
            --MMSTATE.NetworkID;
            Warningf("$asc_635564", MMSTATE.NetworkID);
            ChangePlayerData();
        }
        if (named)
        {
            char line[sizeof(name) + 64];
            std::snprintf(line, sizeof(line), "$asc_63557C", name, LOC_STR(MM_IDS_103));
            MenuNetArena->AddGameChatLine(line);
        }
        if (MMSTATE.GameMode == mmGameMode::CnR)
            FillCRRoster();
        else
            RefreshPlayers();
        return;
    }
    case 0x2f:
        if (MMSTATE.GameMode != mmGameMode::Cruise && MMSTATE.GameMode != mmGameMode::CnR)
            MenuNetArena->AddGameChatLine(LOC_STR(MM_IDS_104));
        SendMsg(0x1fb);
        leaveMenuSession(*this, false);
        return;
    case 0x31:
        MenuNetArena->PostHostSettings();
        return;
    case 0x32:
        if (MMSTATE.GameMode != mmGameMode::Cruise && MMSTATE.GameMode != mmGameMode::CnR)
            RefreshPlayers();
        if (MMSTATE.GameMode == mmGameMode::CnR)
            RefreshCRPlayers();
        return;
    case 0x33:
        ShowWindow(hwndMain, 9);
        SetForegroundWindow(hwndMain);
        ActiveFlag &= ~2;
        MenuMgr()->CloseDialog();
        JoinViaZone = false;
        if (NETMGR.JoinLobbySession())
        {
            if (NETMGR.IsHost())
                LobbySwitch(IDM_HOST_RACE, 0);
            else
            {
                LobbySwitch(IDM_MAIN, 0);
                MenuMgr()->OpenDialog(IDD_RETRIEVE);
            }
            MMSTATE.NetworkStatus = 2;
        }
        return;
    }
}
"""


APPLICATION = r"""
// game.asm 5384-5583, dispatch table sym_408618.
void mmInterface::MessageCallback2(void*, void* data)
{
    if (!data)
        return;
    switch (menuField<i32>(data, offsetof(NETGAME_MSG, MessageId)))
    {
    case PlayerUpdate:
    {
        if (MenuMgr()->CurrentMenuSelected() != IDM_CNR || MMSTATE.GameMode != mmGameMode::CnR)
            return;
        const u32 id = menuField<u32>(data, offsetof(NETGAME_MSG, SenderId));
        if (id == NETMGR.LocalPlayerID())
            return;
        for (i32 i = 0; i < menuPlayerCount; ++i)
            if (PlayerIDs[i] == id)
            {
                MenuCRSettings->SetPlayerScore(i, menuField<u16>(data, offsetof(NETGAME_MSG, Score)));
                break;
            }
        return;
    }
    case Chat:
    {
        // StringValue begins a variable-length NUL-terminated tail. The
        // callback supplies no length. Cap the copy at SendChatMessage's
        // local buffer size and keep the sender separate from the format.
        const u32 id = menuField<u32>(data, offsetof(NETGAME_MSG, SenderId));
        char name[sizeof(MMSTATE.NetName)], message[100];
        if (!menuText(name, NETMGR.GetPlayerName(id)))
            return;
        menuText(message, static_cast<const char*>(data) + offsetof(NETGAME_MSG, StringValue));
        char line[sizeof(name) + sizeof(message) + 2];
        std::snprintf(line, sizeof(line), "$asc_635584", name, message);
        MenuNetArena->AddGameChatLine(line);
        return;
    }
    case 0x1f9:
    {
        NETSESSION_DESC session {};
        NETMGR.GetSessionData(&session);
        GetSessionData(session);
        MultiStartGame();
        return;
    }
    case 0x1fb:
    case BootPlayer:
    case 0x204:
        leaveMenuSession(*this, true);
        return;
    case 0x200:
        MenuMgr()->CloseDialog();
        FillCRRoster();
        return;
    case 0x202:
        MenuNetArena->SetReady(menuField<u32>(data, offsetof(NETGAME_MSG, SenderId)),
                               menuField<i32>(data, offsetof(NETGAME_MSG, LastUpdateIdx)));
        return;
    case 0x203:
        if (NETMGR.IsHost())
            LobbyStatus = 1;
        SendReadyStatus();
        Debugf("$asc_63558C", LobbyStatus);
        return;
    }
}
"""
