"""Roster ABI checks using only synthetic display records and call counters."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import roster_lookup
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import roster_lookup
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class RosterLookup(unittest.TestCase):
    def test_source_pin(self):
        with self.assertRaises(ValueError):
            roster_lookup.generate("")

    @unittest.skipUnless(ASM.is_file(), "requires supplied DX6 declarations")
    def test_offsets(self):
        sdk = (ENGINE_ROOT / "vendor/dx6/include/dplay.h").read_bytes()
        self.assertEqual(sha256(sdk).hexdigest(), "22482fe24b3440d8ed9bc6b237bab6cb5904f130357cc393f0ff00c5a3216f23")
        table = sdk.decode("latin1").split("#define INTERFACE IDirectPlay4", 1)[1].split("};", 1)[0]
        calls = re.findall(r"STDMETHOD(?:_\(ULONG,|\()(\w+)\)", table)
        self.assertEqual((calls[2], calls[25]), ("Release", "Receive"))
        self.assertRegex(table, r"\(Receive\)\s+\(THIS_ LPDPID,LPDPID,DWORD,LPVOID,LPDWORD\)")
        self.assertEqual((calls[4], calls[9]), ("Close", "DestroyPlayer"))
        self.assertEqual(calls[13], "EnumSessions")
        self.assertEqual((calls[26], calls[29]), ("Send", "SetPlayerData"))
        self.assertEqual((calls[6], calls[31]), ("CreatePlayer", "SetSessionDesc"))
        self.assertRegex(table, r"\(SetSessionDesc\)\s+\(THIS_ LPDPSESSIONDESC2,DWORD\)")
        self.assertEqual((calls[35], calls[38]), ("EnumConnections", "InitializeConnection"))
        self.assertEqual(sha256((CODE / "mmnetwork/network.cpp").read_bytes()).hexdigest(),
                         "ed6f378756a4bf77cf5431620e21b9f7e186724a9d4d25c4fc4f7c53916bc48c")
        self.assertEqual([calls[i] for i in [12, 20, 21, 22]],
                         ["EnumPlayers", "GetPlayerData", "GetPlayerName", "GetSessionDesc"])
        self.assertRegex(table, r"\(EnumPlayers\)\s+\(THIS_ LPGUID,LPDPENUMPLAYERSCALLBACK2,LPVOID,DWORD\)")
        self.assertRegex(table, r"\(GetPlayerData\)\s+\(THIS_ DPID,LPVOID,LPDWORD,DWORD\)")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires supplied headers and multilib")
    def test_menu_records(self):
        source = roster_lookup.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as temp:
            work = Path(temp)
            stage_headers(work)
            header = work / "mmnetwork/network.h"
            raw = header.read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e")
            header.unlink()
            staged = raw.decode().replace("#include <dplobby.h>", '#include "platform_types.h"')
            header.write_text(staged)
            run = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, text=True, timeout=35)
            command = ["c++", "-std=c++17", "-m32", "-x", "c++", "-", "-DARTS_STANDALONE",
                       "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-include", "cstring",
                       "-include", str(CODE / "arts_pch.h"), "-I" + temp, "-I" + str(PORT),
                       "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem")]
            subprocess.run(command + ["-c", "-o", "roster.o"], input=source, **run)
            symbols = subprocess.run(["nm", "-C", "roster.o"], stdout=subprocess.PIPE, **run).stdout
            self.assertEqual(symbols.count(" T asNetwork::"), 21)
            self.assertIn(" T EnumPlayersCallback(", symbols)
            header.write_text(staged.replace("private:\n    i32 state_;", "public:\n    i32 state_;"))
            subprocess.run(command + ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-o", "probe"],
                           input=source + CHECKS, **run)
            subprocess.run(["./probe"], **run)


CHECKS = r"""
#include <cassert>
asNetwork::asNetwork() : dplay_(nullptr), app_guid_(nullptr) {}
asNetwork::~asNetwork() = default;

static i32 mode, rows, enumerated, sampleCalls;
static i32 warnings, debugMessages, removals, closeCalls;
static i32 errors, changes, messages;
void Errorf(const char*, ...) { ++errors; }
void Warningf(const char*, ...) { ++warnings; }
void Debugf(const char*, ...) { ++debugMessages; }
static _GUID session {};
static int requests, resets;
void mm1ClearSessionRows() { ++resets; }
i32 ARTS_STDCALL EnumSessionCallback(const DPSESSIONDESC2*, ulong*, ulong, void*) { std::abort(); }
static i32 ARTS_STDCALL sessions(IDirectPlay4A*, DPSESSIONDESC2* desc, u32 timeout,
    decltype(&EnumSessionCallback) callback, void* context, u32 flags)
{
    assert(!timeout && !context && callback == EnumSessionCallback);
    const u32 expected[] = {0xD1u, 0x20u, 0x20u, 1, 0x81u, 1, 0x81u};
    assert(requests < 7 && flags == expected[requests]);
    u8 checked[80] {};
    checked[0] = 80;
    std::memcpy(checked + 24, &session, sizeof(session));
    assert(std::memcmp(checked, desc, sizeof(checked)) == 0);
    assert(resets == (requests < 3 ? 2 : requests));
    ++requests;
    return mode;
}
constexpr ulong first = 0x8000000aUL;
static u32 picked;
static i32 ARTS_STDCALL providerList(IDirectPlay4A*, const GUID* id, decltype(&EnumConnectionsCallback) cb,
    void* context, u32 flags)
{
    assert(id == &session && flags == 1 && !context);
    char label[] = "local fixture";
    DPNAME row {sizeof(row), 0, label, nullptr};
    for (u32 i = 0; i < 5; ++i) {
        u32 sample = first + i;
        assert(cb(nullptr, &sample, sizeof(sample), &row, 0, nullptr) == (i < 4));
    }
    return mode;
}
static i32 ARTS_STDCALL choose(IDirectPlay4A*, void* data, u32 flags)
{
    assert(!flags);
    std::memcpy(&picked, data, sizeof(picked));
    return mode;
}
static u32 field = 0x314159;
static i32 ARTS_STDCALL change(IDirectPlay4A*, DPID id, void* data, u32 count, u32 flags)
{
    assert(id == first && !flags && data == &field && count == 4);
    ++changes;
    return mode;
}
static i32 ARTS_STDCALL notice(IDirectPlay4A*, DPID id, DPID target, u32 flags, void* data, u32 count)
{
    assert(id == first && target == (messages ? first + 1 : 0));
    assert(flags == (messages ? 1u : 0u) && data == &field && count == 4);
    ++messages;
    return mode;
}
static i32 ARTS_STDCALL destroy(IDirectPlay4A*, DPID id)
{
    assert(id == first);
    ++removals;
    return mode;
}
static i32 ARTS_STDCALL finish(IDirectPlay4A*)
{
    ++closeCalls;
    return mode;
}
static i32 ARTS_STDCALL names(IDirectPlay4A*, _GUID* key, decltype(&EnumPlayersCallback) callback,
                               void* context, u32 flags)
{
    assert(key == &session && !flags && !context);
    assert(callback(0, 0, nullptr, 0, context));
    char name[128];
    std::memset(name, 'X', 127); name[127] = 0;
    DPNAME row {sizeof(row), 0, name, nullptr};
    for (i32 i = 0; i < rows; ++i) {
        name[0] = char('A' + i);
        ++enumerated;
        if (!callback(first + i, 0, &row, 0, context))
            break;
    }
    return mode == 1 ? -1 : 0;
}
static i32 ARTS_STDCALL game(IDirectPlay4A*, ulong id, void* data, u32* size, u32 flags)
{
    ++sampleCalls;
    assert(*size == 4 && !flags);
    std::memcpy(data, &id, 4);
    if (mode == 2) { *size = 100; return i32(BufferTooSmall); }
    if (mode == 3) *size = 2;
    return 0;
}
static i32 ARTS_STDCALL display(IDirectPlay4A*, ulong id, void* data, u32* size)
{
    if (!data) { assert(!*size); *size = 24; return i32(BufferTooSmall); }
    assert(*size == 24);
    char* shortName = static_cast<char*>(data) + 16;
    std::memcpy(shortName, "Test123", 8);
    shortName[0] = 'A' + (id - first);
    DPNAME row {16, 0, shortName, nullptr};
    if (mode == 4) row.shortName = shortName + 8;
    if (mode == 5) shortName[7] = 'x';
    if (mode == 6) *size = 15;
    std::memcpy(data, &row, 16);
    return mode == 7 ? -1 : 0;
}
static i32 ARTS_STDCALL info(IDirectPlay4A*, void* data, u32* size)
{
    if (!data) { assert(*size == 0 || *size == 80); *size = 84; return i32(BufferTooSmall); }
    assert(*size == 84);
    const u32 count = 4;
    u32 settings[] {5, 99, 13, 77};
    std::memcpy(static_cast<u8*>(data) + 44, &count, 4);
    std::memcpy(static_cast<u8*>(data) + 64, settings, 16);
    if (mode == 8) *size = 79;
    if (mode == 9) *size = 85;
    return mode == 10 ? -1 : 0;
}
namespace {
u8 raceRecord[160], applied[160];
u32 raceLength, reads, writes, failure;
asNetwork* active;
i32 ARTS_STDCALL readRace(IDirectPlay4A*, void* output, u32* bytes)
{
    ++reads;
    if (failure==1)
        return -1;
    if (!output || *bytes<raceLength)
    {
        *bytes=raceLength;
        return static_cast<i32>(0x8877001e);
    }
    if (failure==2)
        return -1;
    if (failure==3)
        active->is_host_=false;
    if (failure==4)
        active->dplay_=nullptr;
    assert(raceLength<=sizeof(raceRecord));
    std::memcpy(output,raceRecord,raceLength);
    *bytes=raceLength+(failure==5);
    return 0;
}
i32 ARTS_STDCALL applyRace(IDirectPlay4A*, DPSESSIONDESC2* desc, u32 flags)
{
    assert(!flags && active->is_host_ && active->dplay_);
    ++writes;
    if (failure==6)
        return -1;
    std::memcpy(applied,desc,raceLength);
    return 0;
}
void raceUpdates()
{
    RosterMethods table {};
    table.GetSessionDesc=readRace;
    table.SetSessionDesc=applyRace;
    IDirectPlay4A provider {&table};
    asNetwork net;
    net.dplay_=&provider;
    active=&net;
    NETSESSION_DESC choice {5, 0x1478, 0x21, 0x404};
    char title[]="Short Circuit";
    char* text=title;
    net.is_host_=false;
    net.SetSessionData(&choice,title); net.SealSession(); net.UnSealSession();
    assert(!reads && !writes);
    net.is_host_=true;
    net.SetSessionData(nullptr,nullptr);
    assert(!reads);
    for (u32 n : {80u,81u,159u,160u})
    {
        raceLength=n;
        for (u32 i=0;i<n;++i) raceRecord[i]=u8(83*i);
        std::memset(raceRecord,0,4); raceRecord[0]=80;
        raceRecord[4]=0xd6;
        const u32 initial=reads;
        net.SetSessionData(&choice,nullptr);
        assert(reads-initial==(n==80?1u:2u));
        std::memcpy(raceRecord+64,&choice,sizeof(choice));
        assert(!std::memcmp(applied,raceRecord,n));
        net.SetSessionData(&choice,text);
        std::memcpy(raceRecord+48,&text,sizeof(text));
        assert(!std::memcmp(applied,raceRecord,n));
        net.SealSession();
        raceRecord[4]|=0x21;
        assert(!std::memcmp(applied,raceRecord,n));
        net.UnSealSession();
        raceRecord[4]&=0xde;
        assert(!std::memcmp(applied,raceRecord,n));
    }
    assert(writes==16);
    for (failure=1;failure<6;++failure)
    {
        net.is_host_=true; net.dplay_=&provider;
        net.SealSession();
        assert(writes==16);
    }
    failure=0;
    raceRecord[0]=79; net.UnSealSession();
    raceRecord[0]=80; raceLength=79; net.SealSession();
    raceLength=0xffffffffu; net.SetSessionData(&choice,text);
    assert(writes==16);
    raceLength=80; failure=6;
    const auto before=debugMessages;
    net.UnSealSession();
    assert(writes==17 && debugMessages==before);
}
}

int main()
{
    asNetwork net;
    NETSESSION_DESC desc {};
    u32 value = 42;
    assert(!net.GetNumPlayers() && !net.GetPlayers(nullptr));
    assert(!net.GetPlayerName(first) && !net.GetPlayerData(first, &value, sizeof(value)) && value == 42);
    net.GetSessionData(&desc);
    assert(desc.GameVersion == 0);
    RosterMethods calls {};
    calls.Close = finish;
    calls.EnumSessions = sessions;
    calls.DestroyPlayer = destroy;
    calls.Send = notice;
    calls.SetPlayerData = change;
    calls.EnumConnections = providerList;
    calls.InitializeConnection = choose;
    calls.EnumPlayers = names;
    calls.GetPlayerData = game;
    calls.GetPlayerName = display;
    calls.GetSessionDesc = info;
    IDirectPlay4A owner {&calls};
    net.dplay_ = &owner;
    rows = 11;
    assert(net.GetPlayers(&session) == 10 && enumerated == 10);
    for (i32 i = 0; i < 10; ++i) {
        assert(net.GetPlayerID(i) == first + i);
        assert(*net.GetEnumPlayer(i) == 'A' + i && std::strlen(net.GetEnumPlayer(i)) == 63);
        assert(net.GetEnumPlayerData(i, &value, sizeof(value)) && value == first + i);
    }
    rows = 2;
    assert(net.GetPlayers(&session) == 2);
    for (int i : {-1, 2, 10}) {
        assert(!net.GetEnumPlayer(i) && !net.GetPlayerID(i));
        assert(!net.GetEnumPlayerData(i, &value, sizeof(value)));
    }
    assert(sampleCalls == 10);
    mode = 1;
    assert(net.GetPlayers(&session) == 0 && !net.GetEnumPlayer(0));
    value = 998;
    for (mode = 2; mode <= 3; ++mode)
        assert(!net.GetPlayerData(first, &value, sizeof(value)) && value == 998);
    char name[64] = "before";
    for (mode = 4; mode <= 7; ++mode)
        assert(!net.GetPlayerName(first, name) && !std::strcmp(name, "before"));
    for (mode = 8; mode <= 10; ++mode) {
        assert(net.GetNumPlayers() == -1);
        net.GetSessionData(&desc);
        assert(desc.GameVersion == 0);
    }
    mode = 0;
    for (int i = 0; i < 128; ++i) {
        const char* p = net.GetPlayerName(first);
        assert(net.GetPlayerName(first + 1, name) && !std::strcmp(name, "Best123"));
        assert(!std::strcmp(p, "Aest123"));
        assert(net.GetNumPlayers() == 4);
        net.GetSessionData(&desc);
        assert(desc.GameVersion == 5 && desc.dword4 == 99 && desc.dword8 == 13 && desc.dwordC == 77);
    }
    net.is_host_ = net.in_session_ = true;
    net.player_id_ = first;
    net.Send(0, nullptr, 4, 1);
    net.SetPlayerData(first, &field, -1);
    assert(!messages && !changes);
    net.Send(0, &field, 4, 0);
    net.SetPlayerData(first, &field, 4);
    assert(messages == 1 && changes == 1 && !errors);
    for (auto code : {0x8877010Eu,0x80070057u,0x88770096u,0x88770816u,0x887700E6u}) {
        mode = i32(code);
        net.Send(first + 1, &field, 4, -1);
    }
    for (auto code : {0x88770078u,0x88770082u,0x88770096u,0x8877000Au,0x80070057u}) {
        mode = i32(code);
        net.SetPlayerData(first, &field, 4);
    }
    assert(messages == 6 && changes == 6 && errors == 10 && field == 0x314159);
    mode = 0;
    net.DestroyPlayer();
    assert(!net.is_host_ && !net.player_id_ && removals == 1 && net.in_session_);
    mode = -1;
    net.CloseSession();
    assert(net.in_session_ && warnings == 2 && closeCalls == 1);
    mode = 0;
    net.CloseSession();
    assert(!net.in_session_ && debugMessages == 1 && closeCalls == 2 && net.dplay_ == &owner);
    net.GetSessionsAsynch();
    net.StopSessionsAsynch();
    assert(!requests && resets == 1);
    session.Data1 = 0xA0B1C2D3;
    session.Data4[7] = 0xFF;
    net.app_guid_ = &session;
    net.GetSessionsAsynch();
    net.StopSessionsAsynch();
    assert(requests == 2 && debugMessages == 2);
    mode = -1;
    net.StopSessionsAsynch();
    assert(requests == 3 && warnings == 3);
    mode = 0;
    assert(net.GetSessionsSynch(0) == 1);
    mode = i32(0x8877015E);
    assert(net.GetSessionsSynch(1) == 2 && !net.GetSessionsSynch(0));
    mode = -1;
    assert(!net.GetSessionsSynch(1) && errors == 12 && requests == 7);
    for (int n = 0; n < 32; ++n) {
        mode = 0;
        net.GetProtocols();
        assert(!net.SetProtocol(-1) && !net.SetProtocol(5));
        for (int i = 0; i < 5; ++i)
            assert(net.SetProtocol(i) && picked == first + i);
        mode = -1;
        assert(!net.SetProtocol(3));
        net.GetProtocols();
        mode = 0;
        assert(!net.SetProtocol(0));
    }
    raceUpdates();
}
"""


if __name__ == "__main__":
    unittest.main()
