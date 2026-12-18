"""Local menu and race callbacks for Open1560's existing asNetwork interface.

The generated code retains the original transport import. A local recorder
in the tests checks the message layout without establishing a connection.
"""
from hashlib import sha256
import re


PROCEDURES = {
    "SendChatMessage@mmInterface": 64, "SendMsg@mmInterface": 22,
    "SendReadyStatus@mmInterface": 18, "SendReadyReq@mmInterface": 16,
    "SendChatMessage@mmGameMulti": 79, "SendToChatMessage@mmGameMulti": 80,
    "SendMsg@mmGameMulti": 17, "SendBootMsg@mmGameMulti": 17, "BootPlayerCB@mmGameMulti": 22,
    "SendGameState@mmMultiCR": 62, "SendGoldDrop@mmMultiCR": 22, "SendGoldAck@mmMultiCR": 23,
    "SendGoldDeliver@mmMultiCR": 21, "SendLimitReached@mmMultiCR": 18, "SendTimeWarning@mmMultiCR": 18,
}


def generate(assembly):
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected game callbacks")
    for name, count in PROCEDURES.items():
        symbol = "?" + name + "@@"
        begin = assembly.index(symbol)
        # Other procedures may reference the function before its definition.
        proc = re.search(rf"^({re.escape(symbol)}\S+) PROC PUBLIC\n(.*?)^\1 ENDP$", assembly[begin:], re.M | re.S)
        if not proc or len(proc[2].splitlines()) != count:
            raise ValueError("Unexpected callback " + name)
    return HEADERS + METHODS


HEADERS = r"""
#include <cfloat>
#include "mmgame/interface.h"
#include "mmgame/multicr.h"
#include "mmgame/player.h"
#include "mmgame/popup.h"
#include "mmgame/wpobject.h"
#include "mmnetwork/network.h"
#include "mmui/netarena.h"
#include "mmui/pu_roster.h"
#include <cstring>
#include <cstddef>
#include <memory>
#include <new>
"""

METHODS = r"""
namespace
{
static_assert(sizeof(NETGAME_MSG) == 0x48 && sizeof(ulong) == 4);
static_assert(offsetof(NETGAME_MSG, SenderId) == 4 && offsetof(NETGAME_MSG, Throttle) == 12);
static_assert(offsetof(NETGAME_MSG, Rotation) == 16 && offsetof(NETGAME_MSG, Score) == 60);
static_assert(offsetof(NETGAME_MSG, Flags) == 62 && offsetof(NETGAME_MSG, LastUpdateIdx) == 64);
static_assert(offsetof(NETGAME_MSG, StringValue) == 68);

struct GameNotice
{
    // The native callbacks write selected fields in a 72-byte local record.
    // Zero unused bytes, including padding and unused vector fields.
    alignas(NETGAME_MSG) u8 bytes[sizeof(NETGAME_MSG)] {};

    explicit GameNotice(i32 type)
    {
        const u32 id = NETMGR.LocalPlayerID();
        std::memcpy(bytes, &type, sizeof(type));
        std::memcpy(bytes + offsetof(NETGAME_MSG, SenderId), &id, sizeof(id));
    }
    void position(const Vector3& p)
    {
        const f32 xyz[] {p.x, p.y, p.z};
        std::memcpy(bytes + offsetof(NETGAME_MSG, Rotation), xyz, sizeof(xyz));
    }
    void value(u32 n) { std::memcpy(bytes + offsetof(NETGAME_MSG, LastUpdateIdx), &n, sizeof(n)); }
    void gold(i32 index) { bytes[offsetof(NETGAME_MSG, Throttle)] = static_cast<u8>(index); }
    void send(ulong destination = 0) { NETMGR.Send(destination, bytes, sizeof(bytes), 1); }
};

void announce(i32 type, u32 value)
{
    GameNotice notice(type);
    notice.value(value);
    notice.send();
}

i32 submitLine(const char* line, ulong destination)
{
    if (!line)
        return -1;
    const usize count = std::strlen(line);
    if (count > 0x7fffffffU - sizeof(NETGAME_MSG))
        return -1;
    const usize size = sizeof(NETGAME_MSG) + count;
    std::unique_ptr<u8[]> bytes(new (std::nothrow) u8[size]);
    if (!bytes)
        return -1;
    const GameNotice notice(Chat);
    std::memcpy(bytes.get(), notice.bytes, sizeof(notice.bytes));
    std::memcpy(bytes.get() + offsetof(NETGAME_MSG, StringValue), line, count + 1);
    // Preserve the original three trailing padding bytes after the terminator.
    std::memset(bytes.get() + size - 3, 0, 3);
    NETMGR.Send(destination, bytes.get(), size, 0);
    return static_cast<i32>(count);
}
}

// game.asm 13715-13849. The menu edit control admits 60 bytes.
void mmInterface::SendChatMessage(void*)
{
    char input[100] {};
    if (MenuNetArena && MenuNetArena->RetrieveChatLine(input))
        submitLine(input, 0);
}

void mmInterface::SendMsg(i32 id)
{
    if (NETMGR.IsHost())
        GameNotice(id).send();
}

void mmInterface::SendReadyReq() { GameNotice(0x203).send(); }
void mmInterface::SendReadyStatus() { announce(0x202, static_cast<u32>(LobbyStatus)); }

// game.asm 55402-55567, 55655-55680, 55714-55754.
void mmGameMulti::SendChatMessage(char* text) { SendToChatMessage(text, 0); }

void mmGameMulti::SendToChatMessage(char* text, ulong destination)
{
    const i32 length = submitLine(text, destination);
    if (length >= 0 && ParseChatMessage(text, length) && Player)
        Player->Hud.PostChatMessage(text);
}

void mmGameMulti::SendMsg(i32 id) { GameNotice(id).send(); }

void mmGameMulti::SendBootMsg(ulong selected)
{
    if (NETMGR.IsHost() && selected && selected != NETMGR.LocalPlayerID())
        GameNotice(BootPlayer).send(selected);
}

void mmGameMulti::BootPlayerCB(void*, void* data)
{
    const auto selected = reinterpret_cast<ulong>(data);
    if (NETMGR.IsHost() && selected && selected != NETMGR.LocalPlayerID())
    {
        SendBootMsg(selected);
        if (Popup && Popup->Roster)
            Popup->Roster->ClearAction();
    }
}

// game.asm 31641-31827.
void mmMultiCR::SendGameState(ulong destination)
{
    if (!field_1EEB0)
        return;
    GameNotice state(0x25d);
    state.gold(GoldIndex);
    state.position(field_1EEB0->Position);
    if (GoldCarrier)
    {
        u32 carrier = 0;
        if (Player && GoldCarrier == &Player->Car)
            carrier = NETMGR.LocalPlayerID();
        else
            for (const auto& peer : NetObjects)
                if (peer.Car == GoldCarrier)
                    carrier = peer.PlayerID;
        if (!carrier)
            return;
        const u16 flags = 0x200;
        std::memcpy(state.bytes + offsetof(NETGAME_MSG, Flags), &flags, sizeof(flags));
        state.value(carrier);
    }
    state.send(destination);
}

void mmMultiCR::SendGoldDrop(Vector3 point)
{
    GameNotice drop(0x259);
    drop.position(point);
    drop.send();
}

void mmMultiCR::SendGoldAck(ulong owner)
{
    if (NETMGR.IsHost())
        announce(0x25a, owner);
}

void mmMultiCR::SendGoldDeliver()
{
    if (!Player)
        return;
    GameNotice score(0x258);
    score.gold(GoldIndex);
    const auto points = static_cast<u16>(Player->Score);
    std::memcpy(score.bytes + offsetof(NETGAME_MSG, Score), &points, sizeof(points));
    score.send();
}

void mmMultiCR::SendLimitReached(i32 value) { announce(0x204, static_cast<u32>(value)); }
void mmMultiCR::SendTimeWarning(i32 value) { announce(0x260, static_cast<u32>(value)); }
"""
