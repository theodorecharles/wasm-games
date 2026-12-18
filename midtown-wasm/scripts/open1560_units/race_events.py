"""Open1560 Cops and Robbers callbacks for locally dispatched race events."""

from hashlib import sha256


_ASSEMBLY = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != _ASSEMBLY:
        raise ValueError("Expected pinned Open1560 game.asm for race events")
    return _HEADERS + _CALLBACKS


_HEADERS = r"""// Translated from supplied GPL-3.0 Open1560 game.asm.
#include "localize/localize.h"
#include "mmaudio/mmvoicecommentary.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include "mmgame/multicr.h"
#include "mmgame/player.h"
#include "mmgame/popup.h"
#include "mmgame/wpobject.h"
#include "mmgame/wphud.h"
#include "mmnetwork/network.h"
#include "mmui/pu_roster.h"
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <cstring>

static_assert(sizeof(NETGAME_MSG) == 0x48 && offsetof(NETGAME_MSG, Throttle) == 0x0C);
static_assert(offsetof(NETGAME_MSG, Rotation) == 0x10 && offsetof(NETGAME_MSG, Flags) == 0x3E);
static_assert(offsetof(NETGAME_MSG, LastUpdateIdx) == 0x40);
static_assert(sizeof(mmMultiCR::field_1EEC4) == 8 * sizeof(i32));
"""


_CALLBACKS = r"""
namespace
{
i32 ActiveCRPlayer(const mmMultiCR& game, u32 playerId)
{
    for (i32 i = 0; i < 8; ++i)
        if (game.NetObjects[i].Active && game.NetObjects[i].PlayerID == playerId)
            return i;
    return -1;
}

// Same local player data layout as mmMultiCR::InitNetworkPlayers.
bool SetCRTeam(mmMultiCR& game, i32 index, const u8* data)
{
    i32 team;
    std::memcpy(&team, data + 0x58, sizeof(team));
    team = team == 1;
    std::memcpy(game.field_1EEC4 + 2 * index, &team, sizeof(team));
    return team == 1;
}

void CRVoice(mmMultiCR& game, i32 index, i16 cue)
{
    if (!game.VoiceCommentary)
        return;
    i32 team;
    std::memcpy(&team, game.field_1EEC4 + 2 * index, sizeof(team));
    game.VoiceCommentary->PlayCR(cue, static_cast<i16>(team));
}

void CRMessage(mmMultiCR& game, i32 index, const char* suffix)
{
    const char* name = game.NetObjects[index].GetNodeName();
    char message[256];
    std::snprintf(message, sizeof(message), "%s %s", name ? name : "", suffix ? suffix : "");
    game.Player->Hud.SetMessage(LOC_TEXT(message), 5.0f, false);
}

bool CRPositionValid(const Vector3& pos)
{
    return std::isfinite(pos.x) && std::isfinite(pos.y) && std::isfinite(pos.z);
}
}

// game.asm 30482-30703. NETSYS_MSG is opaque. The dispatcher provides
// two u32 fields and, for a profile change, a borrowed pointer at 0x14.
void mmMultiCR::SystemMessage(NETSYS_MSG* event)
{
    if (!event)
        return;
    u32 header[2];
    std::memcpy(header, event, sizeof(header));
    if (header[0] != 0x2D && header[0] != 0x32)
        return;
    const i32 index = ActiveCRPlayer(*this, header[1]);
    if (index < 0)
        return;
    if (header[0] == 0x32)
    {
        const u8* profile;
        std::memcpy(&profile, reinterpret_cast<const u8*>(event) + 0x14, sizeof(profile));
        if (profile)
            SetCRTeam(*this, index, profile);
        return;
    }

    auto& object = NetObjects[index];
    if (GoldCarrier && GoldCarrier == object.Car)
    {
        auto* car = GoldCarrier;
        if (NETMGR.IsHost() && GameState != 1)
            DropGold(field_1EEB0->Position, 0);
        else
        {
            GoldCarrier = nullptr;
            field_1EEB0->Initialized = false;
            field_1EEB0->Activate();
        }
        FondleCarMass(car, -static_cast<f32>(MMSTATE.CRGoldMass));
        Player->Hud.CrHud->DeactivateRosterGold();
    }
    if (GameState != 1)
    {
        if (object.IsEnabled)
        {
            Player->Hud.PlayNetAlert();
            CRMessage(*this, index, field_1E584.get());
        }
        Popup->Roster->RemoveName(object.PlayerID);
        Player->Hud.RemovePlayer(object.PlayerID);
    }
    if (Cars[index] && Cars[index]->Model.ChainId != -1 && CullCity())
        CullCity()->ObjectsChain.Unparent(&Cars[index]->Model);
    object.Deactivate();
    object.Clear();
    DeactivateMapNetObject(index);
    if (GameState == 1 && field_1E58C > 0)
        --field_1E58C;
}

// game.asm 30706-31455. The C&R game mode reuses fields of the engine
// event for a waypoint index (Throttle), gold position (Rotation) and
// event-specific integer (LastUpdateIdx).
void mmMultiCR::GameMessage(NETGAME_MSG* event)
{
    if (!event || !Player)
        return;
    auto& hud = Player->Hud;
    auto validIndex = [&](u32 n) {
        return GoldPositions && NumGoldPositions > 0 && n < static_cast<u32>(NumGoldPositions);
    };
    switch (event->MessageId)
    {
        case 0x1FB:
            hud.PlayNetAlert();
            hud.SetMessage(LOC_STRING(MM_IDS_150), 5.0f, false);
            GameStateWait = 5.0f;
            GameState = 5;
            break;
        case 0x1FC:
            Popup->DisablePU(0);
            field_1EEF0 = 1;
            Reset();
            break;
        case 0x204:
            hud.SetMessage(event->LastUpdateIdx == 1 ? LOC_STRING(MM_IDS_148) : LOC_STRING(MM_IDS_149),
                           3.0f, false);
            GameStateWait = 3.0f;
            GameState = 9;
            break;
        case 0x258: // Opponent delivered the gold.
        case 0x259: // Opponent dropped the gold.
        {
            const bool delivered = event->MessageId == 0x258;
            if (delivered ? !validIndex(event->Throttle) : !CRPositionValid(event->Rotation))
                return;
            const i32 index = ActiveCRPlayer(*this, static_cast<u32>(event->SenderId));
            if (index < 0)
                return;
            auto* car = NetObjects[index].Car;
            if (!car || (GoldCarrier && GoldCarrier != car))
                return;
            hud.PlayNetAlert();
            if (delivered)
                car->ClearDamage();
            // A repeated notification must not subtract the load twice.
            if (GoldCarrier == car)
                FondleCarMass(car, -static_cast<f32>(MMSTATE.CRGoldMass));
            OppIcons[index].Place = OPP_ICON_BLANK;
            hud.CrHud->DeactivateRosterGold();
            if (delivered)
            {
                CRMessage(*this, index, LOC_STR(MM_IDS_155));
                GoldIndex = event->Throttle;
                ResetPositions(GoldIndex);
                CRVoice(*this, index, 2);
            }
            else
            {
                CRMessage(*this, index, LOC_STR(MM_IDS_154));
                OppIcons[index].Enabled = true;
                CRVoice(*this, index, 1);
                GoldCarrier = nullptr;
                field_1EEB0->Position = event->Rotation;
                field_1EEB0->Move();
                field_1EEB0->Initialized = false;
            }
            break;
        }
        case 0x25A: // Pickup acknowledgement.
        case 0x25E: // Host adjudicates a pickup request.
        {
            const bool request = event->MessageId == 0x25E;
            if (GoldCarrier || (request && !NETMGR.IsHost()))
                return;
            // A request supplies only SenderId. Do not interpret its unused
            // LastUpdateIdx as an additional acknowledgement.
            const u32 id = request ? static_cast<u32>(event->SenderId) : event->LastUpdateIdx;
            if (!request && id == NETMGR.LocalPlayerID())
            {
                hud.SetMessage(LOC_STRING(MM_IDS_152), 5.0f, false);
                StealGold(&Player->Car);
                hud.CrHud->DeactivateRosterGold();
                if (VoiceCommentary)
                    VoiceCommentary->PlayCR(0, MMSTATE.CRIsRobber);
                field_1EEB0->Deactivate();
                hud.ActivateGold();
                Player->EnableRegen(false);
                hud.Arrow.SetInterest(MMSTATE.CRIsRobber ? &field_1EEA8->Position : &field_1EEAC->Position);
                Score(25);
                field_1EEE4 |= 0x200;
                return;
            }
            const i32 index = ActiveCRPlayer(*this, id);
            if (index < 0 || !Cars[index])
                return;
            if (request)
                SendGoldAck(id);
            CRMessage(*this, index, request ? LOC_STR(MM_IDS_151) : LOC_STR(MM_IDS_153));
            OppStealGold(index);
            CRVoice(*this, index, 0);
            break;
        }
        case 0x25C: // Add the arriving player to the score display.
        {
            const u32 id = static_cast<u32>(event->SenderId);
            const i32 index = ActiveCRPlayer(*this, id);
            if (index < 0)
                return;
            u8 data[0xB4] {};
            if (NETMGR.GetPlayerData(id, data, sizeof(data)))
            {
                const bool robber = SetCRTeam(*this, index, data);
                auto& icon = OppIcons[index];
                if (MMSTATE.CRGameClass != mmCRGameClass::FreeForAll)
                    icon.Color = robber ? 0xFFEF0000u : 0xFF0000EFu;
                icon.Enabled = true;
                auto& object = NetObjects[index];
                char empty[] = "";
                const char* name = object.GetNodeName();
                hud.AddPlayer(name ? const_cast<char*>(name) : empty, object.PlayerID,
                              object.Score, mem::bit_cast<i32>(icon.Color));
            }
            if (!NETMGR.IsHost())
                return;
            i32 count = 1;
            for (auto& object : NetObjects)
                if (object.Active && object.PlayerID != NETMGR.LocalPlayerID())
                    ++count;
            if (count == 2 && !TwoPlayers)
            {
                if (GoldCarrier == &Player->Car)
                {
                    DropGold(Player->Car.GetICS()->Matrix.m3, 1);
                    FondleCarMass(&Player->Car, -static_cast<f32>(MMSTATE.CRGoldMass));
                    hud.Arrow.SetInterest(&field_1EEB0->Position);
                    Player->EnableRegen(true);
                }
                GoldIndex = GetRandomIndex();
                ResetPositions(GoldIndex);
                TwoPlayers = 1;
                Player->Score = 0;
            }
            SendGameState(id);
            break;
        }
        case 0x25D: // Initial state.
        {
            if (GameState != 0 || !validIndex(event->Throttle))
                return;
            const bool carried = (event->Flags & 0x200) != 0;
            if (!carried && !CRPositionValid(event->Rotation))
                return;
            GoldIndex = event->Throttle;
            ResetPositions(GoldIndex);
            if (carried)
            {
                const i32 index = ActiveCRPlayer(*this, event->LastUpdateIdx);
                if (index >= 0 && Cars[index])
                    OppStealGold(index);
            }
            else
            {
                field_1EEB0->Position = event->Rotation;
                field_1EEB0->Move();
            }
            SendMsg(0x1FA);
            GameState = 1;
            break;
        }
        case 0x260:
            DisplayTimeWarning(static_cast<i32>(event->LastUpdateIdx));
            break;
        case 0x261:
            if (!validIndex(event->LastUpdateIdx))
                return;
            // ResetPositions clears the carrier. Unload its vehicle first,
            // including on a rematch started while someone holds the gold.
            if (GoldCarrier)
            {
                FondleCarMass(GoldCarrier, -static_cast<f32>(MMSTATE.CRGoldMass));
                if (GoldCarrier == &Player->Car)
                {
                    field_1EEE4 &= ~0x200;
                    hud.DeactivateGold();
                    Player->EnableRegen(true);
                    field_1EEB0->Activate();
                }
                else
                {
                    hud.CrHud->DeactivateRosterGold();
                    for (i32 i = 0; i < 8; ++i)
                        if (Cars[i] == GoldCarrier)
                            OppIcons[i].Place = OPP_ICON_BLANK;
                }
            }
            GoldIndex = static_cast<i32>(event->LastUpdateIdx);
            ResetPositions(GoldIndex);
            field_1EEF0 = 1;
            Reset();
            break;
    }
}
"""
