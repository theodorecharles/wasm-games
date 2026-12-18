"""Local Open1560 multiplayer event dispatch. All transport and audio remain imported."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 peer callback assembly")
    return _SOURCE


_SOURCE = r'''// Generated from pinned GPL-3.0 Open1560 mmGameMulti events.
#include "midtown.h"
#include "localize/localize.h"
#include "mmaudio/manager.h"
#include "mmaudio/mmvoicecommentary.h"
#include "mmcar/car.h"
#include "mmcityinfo/state.h"
#include "mmgame/gamemulti.h"
#include "mmgame/player.h"
#include "mmgame/popup.h"
#include "mmnetwork/network.h"
#include "mmui/pu_roster.h"
#include <cstddef>
#include <cstdio>
#include <cstring>

static_assert(sizeof(void*) == 4 && offsetof(mmStatePack, GameState) == 0x114);
static_assert(offsetof(NETGAME_MSG, StringValue) == 0x44);
static_assert(sizeof(mmGameMulti::NetObjects) == 8 * sizeof(mmNetObject));

namespace {
// NETSYS_MSG is opaque. Read only the fields used by each event kind.
// The pointer at byte 20 refers to either a name or a changed player row.
struct PeerPlayerRow
{
    char vehicle[0x50];
    i32 variant;
    u8 other[0x60];
};
static_assert(sizeof(PeerPlayerRow) == 0xb4 && offsetof(PeerPlayerRow, variant) == 0x50);

i32 peerSlot(mmGameMulti& game, ulong sender)
{
    for (i32 i = 0; i < 8; ++i)
        if (game.NetObjects[i].Active && game.NetObjects[i].PlayerID == sender)
            return i;
    return -1;
}
}

// game.asm 53646-53866.
void mmGameMulti::SystemMessageCB(void*, void* data)
{
    if (!data)
        return;
    auto* event = static_cast<NETSYS_MSG*>(data);
    u32 kind;
    std::memcpy(&kind, data, sizeof(kind));
    if (kind == 0x2f)
    {
        Player->Hud.SetMessage(AngelReadString(61), 5, false);
        SendMsg(0x1fb);
        MMSTATE.GameState = mmGameState::Menus;
        return;
    }
    if (kind != 0x2c && kind != 0x32)
    {
        SystemMessage(event);
        return;
    }

    const auto* bytes = static_cast<const u8*>(data);
    u32 sender;
    std::memcpy(&sender, bytes + 4, sizeof(sender));
    const i32 slot = peerSlot(*this, sender);
    if (kind == 0x32)
    {
        if (slot < 0)
            return;
        const void* details;
        std::memcpy(&details, bytes + 0x14, sizeof(details));
        auto* name = NETMGR.GetPlayerName(sender);
        if (name && details && Cars[slot])
        {
            PeerPlayerRow row {};
            std::memcpy(&row, details, offsetof(PeerPlayerRow, other));
            row.vehicle[sizeof(row.vehicle) - 1] = 0;
            if (row.vehicle[0])
                NetObjects[slot].ReInit(Cars[slot], row.vehicle, row.variant, sender, name);
        }
        SystemMessage(event);
        return;
    }

    if (slot >= 0)
        return;
    for (i32 i = 0; i < 8; ++i)
    {
        auto& object = NetObjects[i];
        if (object.Active)
            continue;
        char* name;
        std::memcpy(&name, bytes + 0x14, sizeof(name));
        if (!name || !Cars[i])
            return;
        PeerPlayerRow row {};
        NETMGR.GetPlayerData(sender, &row, sizeof(row));
        row.vehicle[sizeof(row.vehicle) - 1] = 0;
        if (!row.vehicle[0])
            return;
        object.ReInit(Cars[i], row.vehicle, row.variant, sender, name);
        Popup->Roster->AddName(name, sender, 0);
        Vector3 position;
        f32 rotation;
        RespawnXYZ(position, rotation);
        object.Deactivate();
        object.SetActive(true);
        object.Car->Sim.SetResetPos(position);
        object.Car->Reset();
        return;
    }
}

// game.asm 53869-54238. Unhandled IDs belong to the selected race mode.
void mmGameMulti::GameMessageCB(void*, void* data)
{
    auto* event = static_cast<NETGAME_MSG*>(data);
    if (!event)
        return;
    const ulong sender = u32(event->SenderId);
    switch (event->MessageId)
    {
        case PlayerUpdate:
        case 0x205:
        {
            if (sender == NETMGR.LocalPlayerID())
                return;
            const i32 slot = peerSlot(*this, sender);
            if (slot < 0)
                return;
            if (event->MessageId == 0x205)
            {
                Cars[slot]->Reset();
                Debugf("received remote car reset message.");
                return;
            }
            auto& object = NetObjects[slot];
            object.PositionUpdate(event);
            if (object.Time > 0 && !NETMGR.IsHost())
                Time = object.Time;
            if (!OppIcons[slot].Enabled)
                ActivateMapNetObject(slot);
            return;
        }
        case Chat:
        {
            char name[128] {};
            NETMGR.GetPlayerName(sender, name);
            name[sizeof(name) - 1] = 0;
            // StringValue starts a variable-length NUL-terminated tail.
            // The callback has no length argument. Cap the local HUD copy.
            const auto* text = static_cast<const char*>(data) + offsetof(NETGAME_MSG, StringValue);
            char message[256];
            i32 length = 0;
            while (length < i32(sizeof(message)) - 1 && text[length])
            {
                message[length] = text[length];
                ++length;
            }
            message[length] = 0;
            if (ParseChatMessage(message, length))
            {
                char formatted[256];
                const i32 remaining = i32(sizeof(formatted) - 3 - std::strlen(name));
                std::snprintf(formatted, sizeof(formatted), "%s: %.*s", name, remaining, message);
                Player->Hud.PlayNetAlert();
                Player->Hud.PostChatMessage(formatted);
            }
            return;
        }
        case 0x1fa:
        {
            char name[128] {};
            if (!NETMGR.GetPlayerName(sender, name))
            {
                Errorf("GetPlayerName failed?");
                return;
            }
            name[sizeof(name) - 1] = 0;
            Player->Hud.PlayNetAlert();
            Player->Hud.SetMessage(LOC_TEXT(name), 5, false);
            Player->Hud.SetMessage2(AngelReadString(62));
            const i32 slot = peerSlot(*this, sender);
            if (slot < 0)
                return;
            auto& object = NetObjects[slot];
            if (!object.IsEnabled)
                object.IsEnabled = true;
            object.Activate();
            RegisterMapNetObjects(MMSTATE.GameMode == mmGameMode::Cruise || MMSTATE.GameMode == mmGameMode::CnR);
            return;
        }
        case 0x1fd:
        {
            const i32 slot = peerSlot(*this, sender);
            if (slot >= 0)
                NetObjects[slot].Car->ClearDamage();
            return;
        }
        case BootPlayer:
            if (NoKicking == 1)
            {
                char reply[] = "Cheating bastard!";
                SendToChatMessage(reply, sender);
                return;
            }
            Player->Hud.SetMessage(AngelReadString(63), 5, false);
            MMSTATE.GameState = mmGameState::Menus;
            return;
        default:
            GameMessage(event);
    }
}

// game.asm 55349-55399. A /wav command consumes the line even if no
// commentary object exists. Ordinary text still reaches PostChatMessage.
i32 mmGameMulti::ParseChatMessage(char* message, i32 length)
{
    if (!message || length <= 4 || std::strncmp(message, "/wav", 4) != 0)
        return 1;
    if (length > 5 && message[5])
    {
        auto* manager = AudMgr();
        if (auto* voice = manager ? manager->GetVoiceCommentaryPtr() : nullptr)
            voice->Play(message + 5);
    }
    return 0;
}
'''

