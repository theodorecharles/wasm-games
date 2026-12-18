"""Open1560 DirectPlay lifecycle, compiled against the supplied DX6 ABI.

The Windows host loads the provider on the owner's -dplay opt-in. Without
a native COM host there is no service, and initialization fails explicitly.
"""

from hashlib import sha256
import re

if __package__:
    from . import owner_events, roster_lookup
else:
    import owner_events, roster_lookup


def abi():
    return roster_lookup.ABI + owner_events.LOBBY_ABI + WINDOWS


def network(source):
    if sha256(source.encode()).hexdigest() != "ed6f378756a4bf77cf5431620e21b9f7e186724a9d4d25c4fc4f7c53916bc48c":
        raise ValueError("Unexpected owner DirectPlay implementation")
    # Keep the original application id, -dplay switch, library loader and
    # typed DirectPlay factory. Roster lifetime and data methods are in
    # roster_lookup. The original build's early Windows loader registration
    # is unnecessary until one of the original initialization paths is used.
    start = source.index("static GUID MM_GUID")
    end = source.index("b32 asNetwork::Initialize(")
    cleanup = source[source.index("void asNetwork::Deallocate()"):source.index("void asNetwork::DestroyPlayer()")]
    loader = source[start:end].replace("WINAPI", "ARTS_STDCALL")
    check = "    if (!Orig_DirectPlayCreate)"
    if loader.count(check) != 1:
        raise ValueError("Unexpected DirectPlay load gate")
    loader = loader.replace(check, HOST_CHECK + check)
    loader = loader.replace("LoadLibraryA(", "runtime->loadLibrary(")
    loader = loader.replace("GetProcAddress(", "runtime->findProcedure(")
    return source[:start] + abi() + loader + LIFETIME + cleanup


def generate(assembly):
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected provider source")
    for name, n in (("SetProtocol@asNetwork@@QAEHHPAUNETCOMMPACK@@@Z", 277),
                    ("QueryModems@asNetwork@@QAEHXZ", 130),
                    ("EnumModemAddress@@YGHABU_GUID@@KPBXPAX@Z", 45)):
        symbol = re.escape("?" + name)
        match = re.search(rf"^{symbol} PROC PUBLIC\n(.*?)^{symbol} ENDP$", assembly, re.M | re.S)
        if not match or len(match[1].splitlines()) != n:
            raise ValueError("Unexpected provider procedure " + name)
    return '#include "mmnetwork/network.h"\n' + abi() + CONFIGURATION


WINDOWS = r"""
#include "memory/stub.h"
#include "data7/printer.h"

struct IUnknown;
struct IDirectPlay;
using LPDIRECTPLAY = IDirectPlay*;
using LPGUID = GUID*;
using HRESULT = i32;
using HMODULE = void*;
using HostProc = i32 (ARTS_STDCALL*)();
static constexpr i32 ERROR_INVALID_FUNCTION = 1;
static constexpr u32 bufferTooSmall = 0x8877001e;

extern "C" {
    HMODULE ARTS_STDCALL LoadLibraryA(const char*);
    HostProc ARTS_STDCALL GetProcAddress(HMODULE, const char*);
    HRESULT ARTS_STDCALL CoInitialize(void*);
    void ARTS_STDCALL CoUninitialize();
    HRESULT ARTS_STDCALL CoCreateInstance(const GUID&, IUnknown*, u32, const GUID&, void**);
}
HRESULT ARTS_STDCALL netDirectPlayCreate(LPGUID, LPDIRECTPLAY*, IUnknown*);

// vendor/dx6/include/dplay.h and dplobby.h, 32-bit ANSI interfaces.
inline constexpr GUID IID_IDirectPlay4A {0xab1c531, 0x4745, 0x11d1, {0xa7, 0xa1, 0x0, 0x0, 0xf8, 0x3, 0xab, 0xfc}};
inline constexpr GUID CLSID_DirectPlay {0xd1eb6d20, 0x8923, 0x11d0, {0x9d, 0x97, 0x0, 0xa0, 0xc9, 0xa, 0x43, 0xcb}};
inline constexpr GUID DPSPGUID_IPX {0x685bc400, 0x9d2c, 0x11cf, {0xa9, 0xcd, 0x0, 0xaa, 0x0, 0x68, 0x86, 0xe3}};
inline constexpr GUID DPSPGUID_TCPIP {0x36E95EE0, 0x8577, 0x11cf, {0x96, 0xc, 0x0, 0x80, 0xc7, 0x53, 0x4e, 0x82}};
inline constexpr GUID DPSPGUID_SERIAL {0xf1d6860, 0x88d9, 0x11cf, {0x9c, 0x4e, 0x0, 0xa0, 0xc9, 0x5, 0x42, 0x5e}};
inline constexpr GUID DPSPGUID_MODEM {0x44eaa760, 0xcb68, 0x11cf, {0x9c, 0x4e, 0x0, 0xa0, 0xc9, 0x5, 0x42, 0x5e}};
inline constexpr GUID IID_IDirectPlayLobby3A {0x2db72491, 0x652c, 0x11d1, {0xa7, 0xa8, 0x0, 0x0, 0xf8, 0x3, 0xab, 0xfc}};
inline constexpr GUID CLSID_DirectPlayLobby {0x2fe8f810, 0xb2a5, 0x11d0, {0xa7, 0x87, 0x0, 0x0, 0xf8, 0x3, 0xab, 0xfc}};
inline constexpr GUID DPAID_ServiceProvider {0x7d916c0, 0xe0af, 0x11cf, {0x9c, 0x4e, 0x0, 0xa0, 0xc9, 0x5, 0x42, 0x5e}};
inline constexpr GUID DPAID_Phone {0x78ec89a0, 0xe0af, 0x11cf, {0x9c, 0x4e, 0x0, 0xa0, 0xc9, 0x5, 0x42, 0x5e}};
inline constexpr GUID DPAID_Modem {0xf6dcc200, 0xa2fe, 0x11d0, {0x9c, 0x4f, 0x0, 0xa0, 0xc9, 0x5, 0x42, 0x5e}};
inline constexpr GUID DPAID_INet {0xc4a54da0, 0xe0af, 0x11cf, {0x9c, 0x4e, 0x0, 0xa0, 0xc9, 0x5, 0x42, 0x5e}};
inline constexpr GUID DPAID_ComPort {0xf2f0ce00, 0xe0af, 0x11cf, {0x9c, 0x4e, 0x0, 0xa0, 0xc9, 0x5, 0x42, 0x5e}};

struct LegacyMethods
{
    i32 (ARTS_STDCALL* QueryInterface)(IDirectPlay*, const GUID&, void**);
    void* addRef;
    u32 (ARTS_STDCALL* Release)(IDirectPlay*);
};
struct IDirectPlay { const LegacyMethods* methods; };
static_assert(offsetof(LegacyMethods, Release) == 8);

namespace {
// Keep the native system imports at the host boundary. These are neither
// browser APIs nor portable game services. Only Win32 has this provider.
struct DirectPlayRuntime
{
    decltype(&LoadLibraryA) loadLibrary;
    decltype(&GetProcAddress) findProcedure;
    decltype(&CoInitialize) initialize;
    decltype(&CoUninitialize) uninitialize;
    decltype(&CoCreateInstance) create;
};

inline const DirectPlayRuntime* directPlayRuntime()
{
#if defined(_WIN32) && !defined(__EMSCRIPTEN__)
    static constexpr DirectPlayRuntime host {
        &LoadLibraryA, &GetProcAddress, &CoInitialize, &CoUninitialize, &CoCreateInstance
    };
    return &host;
#else
    return nullptr;
#endif
}

constexpr HRESULT providerUnavailable = static_cast<HRESULT>(0x80040154u); // REGDB_E_CLASSNOTREG
inline HRESULT beginProviderUse()
{
    const auto* runtime = directPlayRuntime();
    return runtime ? runtime->initialize(nullptr) : providerUnavailable;
}

inline void endProviderUse()
{
    if (const auto* runtime = directPlayRuntime())
        runtime->uninitialize();
    else
        Errorf("DirectPlay teardown requested without a Windows provider");
}

template<class T>
HRESULT makeProvider(const GUID& cls, const GUID& id, T*& out)
{
    const auto* runtime = directPlayRuntime();
    if (!runtime)
        return providerUnavailable;
    void* value = nullptr;
    const HRESULT error = runtime->create(cls, nullptr, 1, id, &value);
    if (error || !value)
        return error ? error : ERROR_INVALID_FUNCTION;
    out = static_cast<T*>(value);
    return 0;
}

template<class T>
void releaseProvider(T*& active)
{
    if (T* old = active)
    {
        active = nullptr;
        old->methods->Release(old);
    }
}
}
"""


HOST_CHECK = r"""    const auto* runtime = directPlayRuntime();
    if (!runtime)
    {
        Errorf("DirectPlay requires a Windows host with the DirectPlay provider installed.");
        return false;
    }

"""


LIFETIME = r"""
// Original mmnetwork/network.cpp. Balance COM initialization on every
// failure and final release, including a lobby-only startup.
i32 asNetwork::CreateInterface()
{
    if (dplay_)
        return 0;
    if (!LoadDirectPlay())
    {
        Errorf("Failed to load DirectPlay");
        return ERROR_INVALID_FUNCTION;
    }
    const HRESULT status = beginProviderUse();
    if (status < 0)
        return status;
    const HRESULT result = makeProvider(CLSID_DirectPlay, IID_IDirectPlay4A, dplay_);
    if (result)
        endProviderUse();
    return result;
}

b32 asNetwork::Initialize(i32 max_players, b32 secure, i32 game_version)
{
    Displayf("Initializing network");
    if (dplay_)
        return true;
    if (CreateInterface())
    {
        in_session_ = false;
        return false;
    }
    app_guid_ = &MM_GUID;
    game_version_ = static_cast<f32>(game_version);
    max_players_ = max_players;
    secure_ = secure;
    return true;
}

b32 asNetwork::InitializeLobby(i32 max_players, b32 secure)
{
    Displayf("Initializing lobby");
    if (!LoadDirectPlay())
    {
        Errorf("Failed to load DirectPlay");
        return false;
    }
    if (!dp_lobby_)
    {
        if (beginProviderUse() < 0)
            return false;
        if (makeProvider(CLSID_DirectPlayLobby, IID_IDirectPlayLobby3A, dp_lobby_))
        {
            endProviderUse();
            in_lobby_ = false;
            return false;
        }
    }
    max_players_ = max_players;
    secure_ = secure;
    Debugf("Lobby interface created or already created.");
    return true;
}

void asNetwork::Disconnect()
{
    if (dp_connection_)
    {
        arts_free(dp_connection_);
        dp_connection_ = nullptr;
    }
    if (dplay_)
    {
        releaseProvider(dplay_);
        endProviderUse();
    }
    // These IDs belong exclusively to the released provider. They must
    // never be submitted to DestroyPlayer on a newly created interface.
    player_id_ = 0;
    is_host_ = false;
    in_lobby_ = false;
    in_session_ = false;
    CreateInterface();
}

void asNetwork::Logout()
{
    Deallocate();
    recv_buffer_size_ = 0;
    if (dp_lobby_)
    {
        releaseProvider(dp_lobby_);
        endProviderUse();
    }
    if (dplay_)
    {
        if (player_id_)
            dplay_->methods->DestroyPlayer(dplay_, player_id_);
        dplay_->methods->Close(dplay_);
        releaseProvider(dplay_);
        endProviderUse();
    }
    player_id_ = 0;
    in_session_ = false;
    in_lobby_ = false;
    is_host_ = false;
    sys_message_cb_ = nullptr;
    app_message_cb_ = nullptr;
    caps_ = 0;
}

// The existing owner lobby supplies one self-contained DPLCONNECTION,
// including its description and any player row. Retain all provider flags.
// Only commit the new objects after the real provider accepts ConnectEx.
b32 asNetwork::JoinLobbySession()
{
    Debugf("asNetwork::JoinLobbySession()");
    in_lobby_ = false;
    auto* api = dp_lobby_ ? dp_lobby_->methods : nullptr;
    if (!api || !api->GetConnectionSettings || !api->SetConnectionSettings || !api->ConnectEx)
        return false;
    u32 needed = 0;
    if (u32(api->GetConnectionSettings(dp_lobby_, 0, nullptr, &needed)) != bufferTooSmall ||
        needed < 40 + 80 || needed > 1024 * 1024)
        return false;
    std::unique_ptr<u8, decltype(&arts_free)> raw(static_cast<u8*>(arts_malloc(needed)), &arts_free);
    u32 length = needed;
    if (!raw || api->GetConnectionSettings(dp_lobby_, 0, raw.get(), &length) ||
        length > needed || length < 40 + 80)
        return false;

    auto contains = [&](const void* value, u32 count) {
        const auto start = reinterpret_cast<std::uintptr_t>(raw.get());
        const auto address = reinterpret_cast<std::uintptr_t>(value);
        return address >= start + 40 && count <= length && address - start <= length - count;
    };
    u32 size, action;
    u8* descriptor;
    const u8* profile;
    std::memcpy(&size, raw.get(), 4);
    std::memcpy(&action, raw.get() + 4, 4);
    std::memcpy(&descriptor, raw.get() + 8, 4);
    std::memcpy(&profile, raw.get() + 12, 4);
    if (size != 40 || !contains(descriptor, 80) || (profile && !contains(profile, 16)))
        return false;
    if (profile)
    {
        for (int offset : {8, 12})
        {
            const char* text;
            std::memcpy(&text, profile + offset, 4);
            if (text && (!contains(text, 1) ||
                         !std::memchr(text, 0, length - (reinterpret_cast<std::uintptr_t>(text) -
                                                      reinterpret_cast<std::uintptr_t>(raw.get())))))
                return false;
        }
    }
    std::memcpy(&size, descriptor, 4);
    if (size != 80)
        return false;
    descriptor[4] |= 0x44; // DPSESSION_MIGRATEHOST | DPSESSION_KEEPALIVE
    const u32 seats = 8;
    std::memcpy(descriptor + 0x28, &seats, 4);
    auto* settings = reinterpret_cast<DPLCONNECTION*>(raw.get());
    if (auto error = api->SetConnectionSettings(dp_lobby_, 0, 0, settings))
    {
        Errorf("Couldn't set lobby connection: %08X", error);
        return false;
    }
    if (beginProviderUse() < 0)
        return false;
    void* provider = nullptr;
    if (auto error = api->ConnectEx(dp_lobby_, 0, IID_IDirectPlay4A, &provider, nullptr); error || !provider)
    {
        endProviderUse();
        Errorf("asNetwork::JoinLobbySession: Couldn't join lobby: %08X", error);
        return false;
    }
    if (dplay_)
    {
        releaseProvider(dplay_);
        endProviderUse();
    }
    if (dp_connection_)
        arts_free(dp_connection_);
    dp_connection_ = reinterpret_cast<DPLCONNECTION*>(raw.release());
    dplay_ = static_cast<IDirectPlay4A*>(provider);
    player_id_ = 0;
    max_players_ = seats;
    is_host_ = (action & 2) != 0;
    in_lobby_ = true;
    in_session_ = true;
    Debugf("asNetwork::JoinLobbySession successful.");
    return true;
}
"""


CONFIGURATION = r"""
extern i32 sym_6A8980; // provider_caps.cpp
namespace {
char modemNames[5][128]; // game.asm 506320
template<class T> struct LocalInterface
{
    T* value {};
    ~LocalInterface() { releaseProvider(value); }
};

bool boundedLength(const char* text, usize capacity, u32& length)
{
    const char* end = static_cast<const char*>(std::memchr(text, 0, capacity));
    if (!end)
        return false;
    length = static_cast<u32>(end - text);
    return true;
}
}

// game.asm 175161. Keep complete names only, up to the five supplied slots.
i32 ARTS_STDCALL EnumModemAddress(const GUID& type, ulong bytes, const void* data, void*)
{
    if (!data || std::memcmp(&type, &DPAID_Modem, sizeof(GUID)))
        return 1;
    const char* next = static_cast<const char*>(data);
    while (bytes && *next && sym_6A8980 >= 0 && sym_6A8980 < 5)
    {
        u32 length;
        if (!boundedLength(next, bytes, length))
            break;
        if (length < sizeof(modemNames[0]))
            std::memcpy(modemNames[sym_6A8980++], next, length + 1);
        next += length + 1;
        bytes -= length + 1;
    }
    return 1;
}

// game.asm 175027. The installed provider is the sole source of labels.
i32 asNetwork::QueryModems()
{
    sym_6A8980 = 0;
    GUID kind = DPSPGUID_MODEM;
    LocalInterface<IDirectPlay> initial;
    if (netDirectPlayCreate(&kind, &initial.value, nullptr) || !initial.value)
        return 0;
    void* result = nullptr;
    if (initial.value->methods->QueryInterface(initial.value, IID_IDirectPlay4A, &result) || !result)
        return 0;
    LocalInterface<IDirectPlay4A> provider {static_cast<IDirectPlay4A*>(result)};
    auto* dp = provider.value;
    u32 capacity = 0;
    if (u32(dp->methods->GetPlayerAddress(dp, 0, nullptr, &capacity)) != bufferTooSmall ||
        !capacity || capacity > 1024 * 1024)
        return 0;
    std::unique_ptr<u8[]> address(new (std::nothrow) u8[capacity]);
    u32 length = capacity;
    if (!address || dp->methods->GetPlayerAddress(dp, 0, address.get(), &length) ||
        !length || length > capacity || beginProviderUse() < 0)
        return 0;
    IDirectPlayLobby3A* lobby = nullptr;
    auto status = makeProvider(CLSID_DirectPlayLobby, IID_IDirectPlayLobby3A, lobby);
    if (!status)
    {
        status = lobby->methods->EnumAddress(lobby, EnumModemAddress, address.get(), length, nullptr);
        releaseProvider(lobby);
    }
    endProviderUse();
    if (status)
        sym_6A8980 = 0;
    return status == 0;
}

// game.asm 172470, same four original service providers. The owner builds
// the opaque address and returns the actual InitializeConnection result.
i32 asNetwork::SetProtocol(i32 index, NETCOMMPACK* options)
{
    auto* dp = dplay_;
    if (!dp || !dp->methods || !dp->methods->InitializeConnection || index < 0 || index > 3 ||
        (index != 0 && !options))
        return 0;
    constexpr GUID services[] {DPSPGUID_IPX, DPSPGUID_TCPIP, DPSPGUID_MODEM, DPSPGUID_SERIAL};
    const char* labels[] {"IPX", "TCP/IP", "Modem", "Serial"};
    LobbyElement elements[3] {{DPAID_ServiceProvider, sizeof(GUID), &services[index]}};
    u32 count = 1, length = 0, serial[5] {};
    if (index == 1)
    {
        if (!boundedLength(options->char18, sizeof(options->char18), length))
            return 0;
        elements[count++] = {DPAID_INet, length + 1, options->char18};
    }
    if (index == 2)
    {
        const auto row = options->dword14;
        if (row < 0 || row >= 5 || row >= sym_6A8980 ||
            !boundedLength(options->char40, sizeof(options->char40), length))
            return 0;
        elements[count++] = {DPAID_Modem, u32(std::strlen(modemNames[row])), modemNames[row]};
        elements[count++] = {DPAID_Phone, length, options->char40};
    }
    if (index == 3)
    {
        if (options->dword0 < 0)
            return 0;
        serial[0] = u32(options->dword0) + 1;
        serial[1] = options->dword4;
        serial[2] = options->dword8;
        serial[3] = options->dwordC;
        serial[4] = options->dword10;
        elements[count++] = {DPAID_ComPort, sizeof(serial), serial};
    }
    LocalInterface<IDirectPlayLobby3A> lobby;
    if (makeProvider(CLSID_DirectPlayLobby, IID_IDirectPlayLobby3A, lobby.value))
        return 0;
    auto compound = lobby.value->methods->CreateCompoundAddress;
    u32 capacity = 0;
    if (u32(compound(lobby.value, elements, count, nullptr, &capacity)) != bufferTooSmall ||
        !capacity || capacity > 1024 * 1024)
        return 0;
    std::unique_ptr<u8[]> address(new (std::nothrow) u8[capacity]);
    length = capacity;
    if (!address || compound(lobby.value, elements, count, address.get(), &length) ||
        !length || length > capacity || dplay_ != dp)
        return 0;
    if (dp->methods->InitializeConnection(dp, address.get(), 0))
    {
        Warningf("DPLAY: InitializeConnection failed.");
        return 0;
    }
    Debugf("DPLAY: Initializing using %s", labels[index]);
    return 1;
}
"""
