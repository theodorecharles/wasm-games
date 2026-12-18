"""Roster, lobby exit and game notices on an existing DirectPlay4A interface.

Only the caller's existing provider can enumerate players or answer a query.
This unit contains no backend, connection setup or transport implementation.
"""
from hashlib import sha256
import re


PROCEDURES = {
    "GetSessionsSynch@asNetwork@@QAEHH@Z": 71,
    "GetProtocols@asNetwork@@QAEXXZ": 15,
    "SetProtocol@asNetwork@@QAEHH@Z": 39,
    "EnumConnectionsCallback@@YGHPBU_GUID@@PAXKPBUDPNAME@@K1@Z": 37,
    "SetPlayerData@asNetwork@@QAEXKPAXH@Z": 58,
    "Send@asNetwork@@QAEXKPAXKH@Z": 86,
    "GetSessionsAsynch@asNetwork@@QAEXXZ": 34,
    "StopSessionsAsynch@asNetwork@@QAEXXZ": 54,
    "CloseSession@asNetwork@@QAEXXZ": 26,
    "GetPlayers@asNetwork@@QAEHPAU_GUID@@@Z": 19,
    "EnumPlayersCallback@@YGHKKPBUDPNAME@@KPAX@Z": 27,
    "GetEnumPlayer@asNetwork@@QAEPADH@Z": 20,
    "GetPlayerID@asNetwork@@QAEKH@Z": 21,
    "GetEnumPlayerData@asNetwork@@QAEHHPAXH@Z": 76,
    "GetPlayerData@asNetwork@@QAEHKPAXH@Z": 72,
    "GetNumPlayers@asNetwork@@QAEHXZ": 94,
    "GetSessionData@asNetwork@@QAEXPAUNETSESSION_DESC@@@Z": 80,
    "SealSession@asNetwork@@QAEXXZ": 111,
    "UnSealSession@asNetwork@@QAEXXZ": 111,
    "GetPlayerName@asNetwork@@QAEPADK@Z": 86,
    "GetPlayerName@asNetwork@@QAEHKPAD@Z": 105,
}


def generate(assembly):
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected roster source")
    for name, count in PROCEDURES.items():
        sym = re.escape("?" + name)
        proc = re.search(rf"^{sym} PROC PUBLIC\n(.*?)^{sym} ENDP$", assembly, re.M | re.S)
        if not proc or len(proc[1].splitlines()) != count:
            raise ValueError("Unexpected roster method " + name)
    return '#include "mmnetwork/network.h"\n#include "data7/printer.h"\n' + METHODS


METHODS = r"""
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <memory>
#include <new>

// Entries used in game.asm 172879-173462, 173774-173801, 174064-174766
// and the supplied mmnetwork/network.cpp.
// Offsets and argument lists follow the supplied DX6 IDirectPlay4 interface.
struct DPNAME
{
    u32 size;
    u32 flags;
    char* shortName;
    char* longName;
};

struct RosterMethods
{
    void* beforeRelease[2];
    u32 (ARTS_STDCALL *Release)(IDirectPlay4A*);
    void* beforeClose;
    i32 (ARTS_STDCALL *Close)(IDirectPlay4A*);
    void* beforeCreatePlayer;
    i32 (ARTS_STDCALL *CreatePlayer)(IDirectPlay4A*, DPID*, DPNAME*, void*, void*, u32, u32);
    void* beforeDestroy[2];
    i32 (ARTS_STDCALL *DestroyPlayer)(IDirectPlay4A*, DPID);
    void* beforeEnumeration[2];
    i32 (ARTS_STDCALL *EnumPlayers)(IDirectPlay4A*, _GUID*, decltype(&EnumPlayersCallback), void*, u32);
    i32 (ARTS_STDCALL *EnumSessions)(IDirectPlay4A*, DPSESSIONDESC2*, u32,
        decltype(&EnumSessionCallback), void*, u32);
    void* beforeAddress[4];
    i32 (ARTS_STDCALL *GetPlayerAddress)(IDirectPlay4A*, DPID, void*, u32*);
    void* beforeData;
    i32 (ARTS_STDCALL *GetPlayerData)(IDirectPlay4A*, ulong, void*, u32*, u32);
    i32 (ARTS_STDCALL *GetPlayerName)(IDirectPlay4A*, ulong, void*, u32*);
    i32 (ARTS_STDCALL *GetSessionDesc)(IDirectPlay4A*, void*, u32*);
    void* beforeReceive[2];
    i32 (ARTS_STDCALL *Receive)(IDirectPlay4A*, DPID*, DPID*, u32, void*, u32*);
    i32 (ARTS_STDCALL *Send)(IDirectPlay4A*, DPID, DPID, u32, void*, u32);
    void* beforeSetPlayer[2];
    i32 (ARTS_STDCALL *SetPlayerData)(IDirectPlay4A*, DPID, void*, u32, u32);
    void* beforeSetSession;
    i32 (ARTS_STDCALL *SetSessionDesc)(IDirectPlay4A*, DPSESSIONDESC2*, u32);
    void* beforeConnections[3];
    i32 (ARTS_STDCALL *EnumConnections)(IDirectPlay4A*, const GUID*,
        decltype(&EnumConnectionsCallback), void*, u32);
    void* beforeInit[2];
    i32 (ARTS_STDCALL *InitializeConnection)(IDirectPlay4A*, void*, u32);
};

struct IDirectPlay4A
{
    const RosterMethods* methods;
};

static_assert(sizeof(DPNAME) == 16 && offsetof(DPNAME, shortName) == 8);
static_assert(offsetof(RosterMethods, Release) == 8);
static_assert(offsetof(RosterMethods, Close) == 0x10);
static_assert(offsetof(RosterMethods, CreatePlayer) == 0x18);
static_assert(offsetof(RosterMethods, DestroyPlayer) == 0x24);
static_assert(offsetof(RosterMethods, EnumPlayers) == 0x30);
static_assert(offsetof(RosterMethods, EnumSessions) == 0x34);
static_assert(offsetof(RosterMethods, GetPlayerAddress) == 0x48);
static_assert(offsetof(RosterMethods, GetPlayerData) == 0x50);
static_assert(offsetof(RosterMethods, GetPlayerName) == 0x54);
static_assert(offsetof(RosterMethods, GetSessionDesc) == 0x58);
static_assert(offsetof(RosterMethods, Receive) == 0x64);
static_assert(offsetof(RosterMethods, Send) == 0x68);
static_assert(offsetof(RosterMethods, SetPlayerData) == 0x74);
static_assert(offsetof(RosterMethods, SetSessionDesc) == 0x7C);
static_assert(offsetof(RosterMethods, EnumConnections) == 0x8C);
static_assert(offsetof(RosterMethods, InitializeConnection) == 0x98);
static_assert(sizeof(NETSESSION_DESC) == 16);
"""

ABI = METHODS

METHODS += r"""
void mm1ClearSessionRows();

namespace {
constexpr u32 BufferTooSmall = 0x8877001E;
constexpr i32 MaxRows = 10; // sym_6A8648, sym_6A8698
constexpr u32 SessionHeaderSize = 0x50;

// Original 174223-174316. Only the size and application GUID are set.
i32 sessionRequest(IDirectPlay4A* dp, const GUID& app, u32 flags)
{
    alignas(4) u8 desc[SessionHeaderSize] {};
    static_assert(sizeof(app) == 16);
    std::memcpy(desc, &SessionHeaderSize, 4);
    std::memcpy(desc + 0x18, &app, sizeof(app));
    return dp->methods->EnumSessions(dp, reinterpret_cast<DPSESSIONDESC2*>(desc), 0,
        EnumSessionCallback, nullptr, flags);
}

struct PlayerRows
{
    i32 count {};
    ulong ids[MaxRows] {};
    char names[MaxRows][64] {};

    bool valid(i32 i) const { return i >= 0 && i < count; }
};

PlayerRows players;

struct ProtocolRows
{
    static constexpr i32 capacity = 5; // sym_6A89B0 contains 320 bytes
    i32 count {};
    std::unique_ptr<u8[]> records[capacity];
    char names[capacity][64] {};
};

ProtocolRows& protocols()
{
    static ProtocolRows rows;
    return rows;
}

void copyShortName(char* out, const char* text)
{
    u32 n = 0;
    while (n < 63 && text[n])
        ++n;
    std::memmove(out, text, n);
    out[n] = 0;
}

// Request one variable-size record and reject partial or stale results.
template <typename Query>
std::unique_ptr<u8[]> readRecord(Query query, u32 minimum, u32& length)
{
    if (u32(query(nullptr, &length)) != BufferTooSmall || length < minimum)
        return {};
    const u32 size = length;
    std::unique_ptr<u8[]> record(new (std::nothrow) u8[size]);
    if (!record || query(record.get(), &length) != 0 || length < minimum || length > size)
        return {};
    return record;
}

std::unique_ptr<u8[]> sessionInfo(IDirectPlay4A* dp, u32 initial)
{
    return readRecord([dp](void* out, u32* size){
        return dp->methods->GetSessionDesc(dp, out, size);
    }, SessionHeaderSize, initial);
}
}

i32 ARTS_STDCALL EnumPlayersCallback(ulong id, ulong, const DPNAME* data, ulong, void*)
{
    if (players.count >= MaxRows)
        return 0;
    if (!data || data->size < sizeof(*data) || !data->shortName)
        return 1;
    players.ids[players.count] = id;
    copyShortName(players.names[players.count], data->shortName);
    return ++players.count < MaxRows;
}

i32 asNetwork::GetPlayers(_GUID* session)
{
    players.count = 0;
    if (dplay_ && dplay_->methods->EnumPlayers(dplay_, session, EnumPlayersCallback, nullptr, 0) != 0)
        players.count = 0;
    return players.count;
}

char* asNetwork::GetEnumPlayer(i32 row)
{
    return dplay_ && players.valid(row) ? players.names[row] : nullptr;
}

ulong asNetwork::GetPlayerID(i32 row)
{
    return dplay_ && players.valid(row) ? players.ids[row] : 0;
}

i32 asNetwork::GetEnumPlayerData(i32 row, void* out, i32 size)
{
    return players.valid(row) && GetPlayerData(players.ids[row], out, size);
}

i32 asNetwork::GetPlayerData(ulong id, void* out, i32 size)
{
    if (!dplay_ || !out || size <= 0)
        return 0;
    // The original oversized retry wrote to an unreturned allocation. A
    // failed fetch must leave the caller's previous game data intact.
    u32 received = size;
    std::unique_ptr<u8[]> record(new (std::nothrow) u8[size]);
    if (!record || dplay_->methods->GetPlayerData(dplay_, id, record.get(), &received, 0) != 0
        || received != u32(size))
        return 0;
    std::memcpy(out, record.get(), received);
    return 1;
}

char* asNetwork::GetPlayerName(ulong id)
{
    if (!dplay_)
        return nullptr;
    u32 length = 0;
    auto record = readRecord([this, id](void* out, u32* size){
        return dplay_->methods->GetPlayerName(dplay_, id, out, size);
    }, sizeof(DPNAME), length);
    if (!record)
        return nullptr;
    DPNAME name;
    std::memcpy(&name, record.get(), sizeof(name));
    const auto offset = reinterpret_cast<std::uintptr_t>(name.shortName)
        - reinterpret_cast<std::uintptr_t>(record.get());
    if (name.size < sizeof(name) || offset < sizeof(name) || offset >= length
        || !std::memchr(name.shortName, 0, length - offset))
        return nullptr;
    // Keep a complete round of roster lookups valid without leaking the
    // variable-sized provider allocation to UI callers.
    static char names[MaxRows][64];
    static i32 next;
    char* result = names[next];
    next = (next + 1) % MaxRows;
    copyShortName(result, name.shortName);
    return result;
}

i32 asNetwork::GetPlayerName(ulong id, char* out)
{
    if (!out)
        return 0;
    const char* name = GetPlayerName(id);
    if (!name)
        return 0;
    copyShortName(out, name);
    return 1;
}

i32 asNetwork::GetNumPlayers()
{
    if (!dplay_)
        return 0;
    auto record = sessionInfo(dplay_, SessionHeaderSize);
    if (!record)
        return -1;
    i32 count;
    std::memcpy(&count, record.get() + 0x2C, sizeof(count));
    return count;
}

void asNetwork::GetSessionData(NETSESSION_DESC* result)
{
    if (!result || !dplay_)
        return;
    if (auto record = sessionInfo(dplay_, 0))
        std::memcpy(result, record.get() + 0x40, sizeof(*result));
}

namespace {
// The host updates its race selection or the in-race admissions flags.
// Preserve the entire provider record, including any variable-length tail.
// Recheck ownership after each provider call and release on every exit.
template<class Modify>
bool updateRaceInfo(IDirectPlay4A* const& active, const bool& host, bool probe, Modify modify)
{
    auto* provider = active;
    if (!host || !provider || !provider->methods ||
        !provider->methods->GetSessionDesc || !provider->methods->SetSessionDesc)
        return false;

    alignas(4) u8 small[SessionHeaderSize] {};
    u32 capacity = sizeof(small), length = capacity;
    u8* record = probe ? nullptr : small;
    auto read = [&] {
        return u32(provider->methods->GetSessionDesc(provider, record, &length));
    };
    u32 result = read();
    std::unique_ptr<u8[]> allocated;
    if (result == BufferTooSmall && provider == active && host)
    {
        if (length < SessionHeaderSize || length > 1024 * 1024)
            return false;
        capacity = length;
        allocated.reset(new (std::nothrow) u8[capacity]);
        record = allocated.get();
        if (!record)
            return false;
        result = read();
    }
    if (result)
    {
        Errorf("DPLAY: GetSessionDesc %08X", result);
        return false;
    }
    if (!record || length < SessionHeaderSize || length > capacity ||
        provider != active || !host)
        return false;
    u32 size;
    std::memcpy(&size, record, sizeof(size));
    if (size != SessionHeaderSize)
        return false;
    modify(record);
    result = provider->methods->SetSessionDesc(provider, reinterpret_cast<DPSESSIONDESC2*>(record), 0);
    if (result)
        Errorf("DPLAY: SetSessionDesc %08X", result);
    return result == 0;
}

// DPSESSION_NEWPLAYERSDISABLED | DPSESSION_JOINDISABLED.
constexpr u8 raceInProgress = 0x21;
}

// mmnetwork/network.cpp, SetSessionData. The four dwUser fields are the
// game's race configuration. The optional name is owned by the caller.
void asNetwork::SetSessionData(NETSESSION_DESC* desc, char* name)
{
    if (desc && updateRaceInfo(dplay_, is_host_, false, [&](u8* record) {
            std::memcpy(record + 0x40, desc, sizeof(*desc));
            if (name)
                std::memcpy(record + 0x30, &name, sizeof(name));
        }))
        Debugf("asNetwork::Sealing play session...");
}

// game.asm 173834 and 173949. Both are host-only and preserve all
// unrelated provider flags and settings between races.
void asNetwork::SealSession()
{
    if (updateRaceInfo(dplay_, is_host_, true, [](u8* record) { record[4] |= raceInProgress; }))
        Debugf("asNetwork::Sealing play session...");
}

void asNetwork::UnSealSession()
{
    if (updateRaceInfo(dplay_, is_host_, true, [](u8* record) { record[4] &= ~raceInProgress; }))
        Debugf("asNetwork::UnSealing play session...");
}

void asNetwork::GetSessionsAsynch()
{
    mm1ClearSessionRows();
    if (dplay_ && app_guid_)
        sessionRequest(dplay_, *app_guid_, 0xD1);
}

i32 asNetwork::GetSessionsSynch(i32 showStatus)
{
    mm1ClearSessionRows();
    if (!dplay_ || !app_guid_)
        return 0;
    const u32 result = sessionRequest(dplay_, *app_guid_, showStatus ? 0x81 : 1);
    if (result == 0)
        return 1;
    if (result == 0x8877015E && showStatus)
        return 2;
    Errorf("DPLAY: EnumSessionsSynch failed!");
    return 0;
}

void asNetwork::StopSessionsAsynch()
{
    if (!dplay_ || !app_guid_)
        return;
    if (sessionRequest(dplay_, *app_guid_, 0x20))
        Warningf("DPLAY: StopSessionsAsynch failed!");
    else
        Debugf("DPLAY:  StopSessionsAsynch done.");
}

void asNetwork::CloseSession()
{
    if (dplay_ && dplay_->methods->Close(dplay_) == 0)
    {
        Debugf("Closing session...");
        in_session_ = false;
    }
    else
        Warningf("DPLAY: Close failed.");
}

// mmnetwork/network.cpp 285-295. Ownership of the provider is unchanged.
void asNetwork::DestroyPlayer()
{
    if (dplay_)
    {
        if (dplay_->methods->DestroyPlayer(dplay_, player_id_) == 0)
            Warningf("DPLAY: DestroyPlayer.");
        player_id_ = 0;
        is_host_ = false;
    }
}

// The game supplies the payload. Provider admission and delivery stay with
// the native interface. Never retry errors or substitute a different target.
void asNetwork::SetPlayerData(ulong id, void* data, i32 size)
{
    if (!dplay_ || size < 0 || (size && !data))
        return;
    const u32 status = dplay_->methods->SetPlayerData(dplay_, id, data, u32(size), 0);
    switch (status)
    {
    case 0x88770078: Errorf("DPLAY::SetPlayerData -- DPERR_INVALIDFLAGS"); break;
    case 0x88770082: Errorf("DPLAY::SetPlayerData -- DPERR_INVALIDOBJECT"); break;
    case 0x88770096: Errorf("DPLAY::SetPlayerData -- DPERR_INVALIDPLAYER"); break;
    case 0x8877000A: Errorf("DPLAY::SetPlayerData -- DPERR_ACCESSDENIED"); break;
    case 0x80070057: Errorf("DPLAY::SetPlayerData -- DPERR_INVALIDPARAMS"); break;
    }
}

// game.asm 172451-172466, 172751-172790 and 174891-174928. The native
// provider owns the callback inputs. Retain a copy until the next refresh.
i32 ARTS_STDCALL EnumConnectionsCallback(const _GUID*, void* data, ulong length,
    const DPNAME* name, ulong, void*)
{
    auto& rows = protocols();
    if (!data || !length || !name || name->size < sizeof(*name) || !name->shortName ||
        rows.count >= rows.capacity)
        return 0;
    auto& record = rows.records[rows.count];
    record.reset(new (std::nothrow) u8[length]);
    if (!record)
        return 0;
    std::memcpy(record.get(), data, length);
    copyShortName(rows.names[rows.count], name->shortName);
    return ++rows.count < rows.capacity;
}

void asNetwork::GetProtocols()
{
    auto& rows = protocols();
    rows = ProtocolRows {};
    if (dplay_ && dplay_->methods->EnumConnections(dplay_, app_guid_, EnumConnectionsCallback, nullptr, 1))
        rows = ProtocolRows {};
}

i32 asNetwork::SetProtocol(i32 index)
{
    auto& rows = protocols();
    if (!dplay_ || index < 0 || index >= rows.count)
        return 0;
    if (dplay_->methods->InitializeConnection(dplay_, rows.records[index].get(), 0))
    {
        Warningf("DPLAY: InitializeConnection failed.");
        return 0;
    }
    Debugf("DPLAY: Initializing using %s", rows.names[index]);
    return 1;
}

void asNetwork::Send(ulong target, void* data, ulong size, i32 reliable)
{
    if (!dplay_ || (size && !data))
        return;
    const u32 status = dplay_->methods->Send(dplay_, player_id_, target, reliable ? 1 : 0, data, size);
    switch (status)
    {
    case 0x8877010E: Errorf("DPLAY:Send -- DPERR_BUSY"); break;
    case 0x80070057: Errorf("DPLAY:Send -- DPERR_INVALIDPARAMS"); break;
    case 0x88770096: Errorf("DPLAY:Send -- DPERR_INVALIDPLAYER"); break;
    case 0x88770816: Errorf("DPLAY:Send -- DPERR_NOTLOGGEDIN"); break;
    case 0x887700E6: Errorf("DPLAY:Send -- DPERR_SENDTOOBIG"); break;
    }
}
"""
