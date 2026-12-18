"""Dispatch Open1560 events from the owner's DirectPlay4A and Lobby3A providers."""

from hashlib import sha256
import re

if __package__:
    from . import roster_lookup
else:
    import roster_lookup


PROCEDURES = {
    "WaitForLobbyConnection@asNetwork@@QAEXH@Z": 40,
    "PollLobby@asNetwork@@QAEHXZ": 78,
    "Update@asNetwork@@QAEHXZ": 120,
    "HandleAppMessage@asNetwork@@QAEXPAX@Z": 8,
    "HandleSysMessage@asNetwork@@QAEXPAUDPMSG_GENERIC@@@Z": 139,
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected owner event assembly")
    for name, length in PROCEDURES.items():
        symbol = re.escape("?" + name)
        proc = re.search(rf"^{symbol} PROC PUBLIC\n(.*?)^{symbol} ENDP$", assembly, re.M | re.S)
        if not proc or len(proc[1].splitlines()) != length:
            raise ValueError("Unexpected owner event procedure " + name)
    labels = dict(re.findall(r"^(asc_63D[1EF][0-9A-F]{2}) db '([^'\n]*)',0$", assembly, re.M))
    return HEADERS + roster_lookup.ABI + re.sub(r"\$(asc_[0-9A-F]+)", lambda m: labels[m[1]], EVENTS)


HEADERS = r"""
#include "mmnetwork/network.h"
#include "mmgame/netobject.h"
#include "memory/stub.h"
#include "data7/printer.h"
"""


LOBBY_ABI = r"""
// The supplied dx6/include/dplobby.h defines both entries with DWORD
// arguments. The live provider belongs to the host, just like IDirectPlay4A.
struct LobbyElement { GUID type; u32 size; const void* value; };
static_assert(sizeof(LobbyElement) == 24);
struct LobbyMethods
{
    void* beforeRelease[2];
    u32 (ARTS_STDCALL* Release)(IDirectPlayLobby3A*);
    void* beforeEnumeration[2];
    i32 (ARTS_STDCALL* EnumAddress)(IDirectPlayLobby3A*, decltype(&EnumModemAddress), const void*, u32, void*);
    void* beforeSettings[2];
    i32 (ARTS_STDCALL* GetConnectionSettings)(IDirectPlayLobby3A*, u32, void*, u32*);
    i32 (ARTS_STDCALL* ReceiveLobbyMessage)(IDirectPlayLobby3A*, u32, u32, u32*, void*, u32*);
    void* beforeSet[2];
    i32 (ARTS_STDCALL* SetConnectionSettings)(IDirectPlayLobby3A*, u32, u32, DPLCONNECTION*);
    void* beforeCompound;
    i32 (ARTS_STDCALL* CreateCompoundAddress)(IDirectPlayLobby3A*, const LobbyElement*, u32, void*, u32*);
    i32 (ARTS_STDCALL* ConnectEx)(IDirectPlayLobby3A*, u32, const GUID&, void**, void*);
    void* beforeWait[2];
    i32 (ARTS_STDCALL* WaitForConnectionSettings)(IDirectPlayLobby3A*, u32);
};
struct IDirectPlayLobby3A { const LobbyMethods* methods; };
static_assert(offsetof(LobbyMethods, Release) == 0x08);
static_assert(offsetof(LobbyMethods, EnumAddress) == 0x14);
static_assert(offsetof(LobbyMethods, GetConnectionSettings) == 0x20);
static_assert(offsetof(LobbyMethods, ReceiveLobbyMessage) == 0x24);
static_assert(offsetof(LobbyMethods, SetConnectionSettings) == 0x30);
static_assert(offsetof(LobbyMethods, CreateCompoundAddress) == 0x38);
static_assert(offsetof(LobbyMethods, ConnectEx) == 0x3c);
static_assert(offsetof(LobbyMethods, WaitForConnectionSettings) == 0x48);
"""

EVENTS = LOBBY_ABI + r"""
namespace {
// The public handlers lack a size argument. Only the synchronous receiver
// knows the valid extent, which can be shorter than the reusable buffer.
struct ReceivedEvent
{
    const asNetwork* owner;
    const void* start;
    u32 length;
    bool system;
};
thread_local ReceivedEvent currentEvent {};

u32 consumeLength(const asNetwork* owner, const void* data, bool system)
{
    if (!data || currentEvent.owner != owner || currentEvent.start != data || currentEvent.system != system)
        return 0;
    const auto bytes = currentEvent.length;
    currentEvent = {}; // callbacks may disconnect or recursively receive
    return bytes;
}

// Layout consumed by menu_events.py, peer_events.py and the mode handlers.
struct SystemNotice
{
    u32 kind, player, reserved;
    float value;
    u32 length;
    void* detail;
};
static_assert(sizeof(SystemNotice) == 24 && offsetof(SystemNotice, value) == 12 &&
              offsetof(SystemNotice, length) == 16 && offsetof(SystemNotice, detail) == 20);
static_assert(sizeof(NETGAME_MSG) == 72 && offsetof(NETGAME_MSG, StringValue) == 68);
static_assert(sizeof(std::uintptr_t) == sizeof(u32));

struct LocalRecord
{
    const u8* data;
    u32 bytes;

    // The supplied Win32 structures contain pointers into the received
    // record. Read unaligned fields as bytes. No foreign pointer is followed.
    u32 word(u32 offset) const
    {
        u32 value;
        std::memcpy(&value, data + offset, sizeof(value));
        return value;
    }

    bool range(u32 address, u32 minimum, u32 count, u32& offset) const
    {
        const auto base = reinterpret_cast<std::uintptr_t>(data);
        if (address < base)
            return false;
        offset = address - base;
        return offset >= minimum && offset <= bytes && count <= bytes - offset;
    }

    bool text(u32 address, u32 minimum, SystemNotice& event) const
    {
        u32 offset;
        if (!range(address, minimum, 1, offset))
            return false;
        const auto* start = data + offset;
        const auto* end = static_cast<const u8*>(std::memchr(start, 0, bytes - offset));
        if (!end)
            return false;
        event.length = static_cast<u32>(end - start);
        event.detail = const_cast<u8*>(start);
        return true;
    }
};

constexpr u32 receiveLimit = 1024 * 1024; // Bound a provider's allocation request.
// Both APIs share the same allocation. Only the completed read supplies
// the record extent. A second resize request waits for the next poll.
template<class Provider, class Receive>
bool readEvent(Provider* const& selected, DPMSG_GENERIC*& storage, i32& size, u32& received, Receive receive)
{
    auto* provider = selected;
    auto* buffer = storage;
    if (buffer && (size <= 0 || u32(size) > receiveLimit))
        return false;
    u32 capacity = buffer ? u32(size) : 0;
    received = capacity;
    u32 status = receive(buffer, &received);
    if (selected != provider || storage != buffer)
        return false;
    if (status == 0x8877001e) // DPERR_BUFFERTOOSMALL
    {
        if (received <= capacity || received > receiveLimit)
            return false;
        auto* replacement = static_cast<DPMSG_GENERIC*>(arts_malloc(received));
        if (!replacement)
            return false;
        if (buffer)
            arts_free(buffer);
        storage = buffer = replacement;
        capacity = received;
        size = static_cast<i32>(capacity);
        status = receive(buffer, &received);
        if (selected != provider || storage != buffer)
            return false;
    }
    return status == 0 && buffer && received >= sizeof(u32) && received <= capacity;
}
}

// game.asm 172343. The owner requests a wait with zero flags or cancels
// an outstanding request with DPLWAIT_CANCEL.
void asNetwork::WaitForLobbyConnection(i32 wait)
{
    auto* provider = dp_lobby_;
    if (!provider || !provider->methods || !provider->methods->WaitForConnectionSettings)
        return;
    switch (u32(provider->methods->WaitForConnectionSettings(provider, wait ? 0 : 1)))
    {
    case 0x88770078: Errorf("$asc_63D13C"); break;
    case 0x887700fa: Errorf("$asc_63D178"); break;
    }
}

// game.asm 174319. Preserve the supplied system flag dispatch, and never
// reuse the flags or payload from an earlier poll on a provider failure.
i32 asNetwork::PollLobby()
{
    auto* provider = dp_lobby_;
    if (!provider || !provider->methods || !provider->methods->ReceiveLobbyMessage)
        return 0;
    u32 flags = 0, received = 0;
    auto receive = [&](void* data, u32* length) {
        flags = 0;
        const u32 status = provider->methods->ReceiveLobbyMessage(provider, 0, 0, &flags, data, length);
        if (status == 0x887703fc)
            Errorf("$asc_63DE34");
        return status;
    };
    if (!readEvent(dp_lobby_, recv_buffer_, recv_buffer_size_, received, receive))
        return 0;
    if (flags & 1) // DPLMSG_SYSTEM
    {
        currentEvent = {this, recv_buffer_, received, true};
        HandleSysMessage(recv_buffer_);
    }
    return 1;
}

// game.asm 174401-174522. Each update consumes at most one record. The
// menu and frame loops control how often Update is called.
i32 asNetwork::Update()
{
    auto* provider = dplay_;
    if (!provider || !provider->methods || !provider->methods->Receive)
        return 0;
    DPID from = 0, to = 0;
    u32 received = 0;
    auto receive = [&](void* data, u32* length) {
        const u32 status = provider->methods->Receive(provider, &from, &to, 1, data, length);
        switch (status)
        {
        case 0x80004005: Errorf("$asc_63DE64"); break;
        case 0x88770082: Errorf("$asc_63DE7C"); break;
        case 0x80070057: Errorf("$asc_63DE94"); break;
        case 0x88770096: Errorf("$asc_63DEAC"); break;
        }
        return status;
    };
    if (!readEvent(dplay_, recv_buffer_, recv_buffer_size_, received, receive))
        return 0;
    auto* buffer = recv_buffer_;
    currentEvent = {this, buffer, received, from == 0};
    if (from == 0)
        HandleSysMessage(buffer);
    else
        HandleAppMessage(buffer);
    return 1;
}

// game.asm 174525-174534. The outgoing code and mmNetObject::SetLocalData
// always supply the entire NETGAME_MSG. Chat appends a variable-length tail.
void asNetwork::HandleAppMessage(void* data)
{
    const u32 size = consumeLength(this, data, false);
    if (size < sizeof(NETGAME_MSG))
        return;
    i32 kind;
    std::memcpy(&kind, data, sizeof(kind));
    constexpr auto start = offsetof(NETGAME_MSG, StringValue);
    if (kind == Chat && !std::memchr(static_cast<u8*>(data) + start, 0, size - start))
        return;

    // Callbacks can re-enter Update or release the receive buffer.
    std::unique_ptr<u8[]> local(new (std::nothrow) u8[size]);
    if (!local)
        return;
    std::memcpy(local.get(), data, size);
    app_message_cb_.Call(local.get());
}

// game.asm 174537-174677, jump tables byte_48AD50 and sym_48AD38.
void asNetwork::HandleSysMessage(DPMSG_GENERIC* message)
{
    const u32 size = consumeLength(this, message, true);
    if (size < sizeof(u32))
        return;
    const LocalRecord record {reinterpret_cast<const u8*>(message), size};
    SystemNotice event {};
    u32 copyBytes = 0;
    switch (record.word(0))
    {
    case 3: // DPMSG_CREATEPLAYERORGROUP
    case 5: // DPMSG_DESTROYPLAYERORGROUP
    {
        const bool created = record.word(0) == 3;
        const u32 header = created ? 48 : 52;
        const u32 name = created ? 24 : 28;
        if (size < header || record.word(name) != sizeof(DPNAME) ||
            !record.text(record.word(name + 8), header, event))
            return;
        event.kind = created ? 0x2c : 0x2d;
        event.player = record.word(8);
        copyBytes = event.length + 1;
        break;
    }
    case 10:
        Debugf("$asc_63DF64");
        event.kind = 0x33;
        break;
    case 0x31:
        // No event code is initialized on the original session-lost path.
        Debugf("$asc_63DF34");
        return;
    case 0x101:
        Debugf("$asc_63DF1C");
        event.kind = 0x2f;
        is_host_ = true;
        break;
    case 0x102: // DPMSG_SETPLAYERORGROUPDATA
    {
        // PeerPlayerRow reads through the variant at 0x50.
        u32 offset;
        if (size < 20 || record.word(16) < 0x54 ||
            !record.range(record.word(12), 20, record.word(16), offset))
            return;
        event.kind = 0x32;
        event.player = record.word(8);
        event.length = copyBytes = record.word(16);
        event.detail = const_cast<u8*>(record.data + offset);
        break;
    }
    case 0x104: // DPMSG_SETSESSIONDESC, session user value
        if (size < 0x54 || record.word(4) != 0x50)
            return;
        event.kind = 0x2e;
        event.value = static_cast<float>(record.word(0x44));
        break;
    case 0x109: // DPMSG_CHAT, then the nested DPCHAT structure
    {
        u32 offset;
        if (size < 24 || !record.range(record.word(20), 24, 12, offset) ||
            record.word(offset) != 12 || !record.text(record.word(offset + 8), offset + 12, event))
            return;
        Debugf("$asc_63DF54");
        event.kind = 0x30;
        event.player = record.word(8);
        copyBytes = event.length + 1;
        event.length = record.word(offset);
        break;
    }
    default:
        return;
    }
    std::unique_ptr<u8[]> local;
    if (copyBytes)
    {
        local.reset(new (std::nothrow) u8[copyBytes]);
        if (!local)
            return;
        std::memcpy(local.get(), event.detail, copyBytes);
        event.detail = local.get();
        if (event.kind == 0x2c || event.kind == 0x2d)
            Debugf(event.kind == 0x2c ? "$asc_63DEC4" : "$asc_63DEF0", static_cast<char*>(event.detail),
                   static_cast<i32>(event.player));
    }
    sys_message_cb_.Call(&event);
}
"""
