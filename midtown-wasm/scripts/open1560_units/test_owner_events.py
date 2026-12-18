"""Open1560 owner event fixtures. Only in-memory records and a supplied callback table."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import owner_events, roster_lookup
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import owner_events, roster_lookup
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class OwnerEventTests(unittest.TestCase):
    def test_revision(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            owner_events.generate("")

    @unittest.skipUnless(ASM.is_file(), "requires supplied SDK")
    def test_owner_table(self):
        raw = (ENGINE_ROOT / "vendor/dx6/include/dplay.h").read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), "22482fe24b3440d8ed9bc6b237bab6cb5904f130357cc393f0ff00c5a3216f23")
        sdk = raw.decode("latin1")
        methods = sdk.split("#define INTERFACE IDirectPlay4", 1)[1].split("};", 1)[0]
        self.assertEqual(re.findall(r"STDMETHOD(?:_\(ULONG,|\()(\w+)\)", methods)[25], "Receive")
        self.assertRegex(methods, r"\(Receive\)\s+\(THIS_ LPDPID,LPDPID,DWORD,LPVOID,LPDWORD\)")
        lobby = (ENGINE_ROOT / "vendor/dx6/include/dplobby.h").read_bytes()
        self.assertEqual(sha256(lobby).hexdigest(), "df9c92a0bf7cb7a328d7351c2c066510a630ad942fa3d023fed731125418f1b8")
        table = lobby.decode("latin1").split("#define INTERFACE IDirectPlayLobby3", 1)[1].split("};", 1)[0]
        slots = re.findall(r"STDMETHOD(?:_\(ULONG,|\()(\w+)\)", table)
        self.assertEqual((slots[9], slots[18]), ("ReceiveLobbyMessage", "WaitForConnectionSettings"))
        self.assertRegex(table, r"\(ReceiveLobbyMessage\)\s+\(THIS_ DWORD, DWORD, LPDWORD, LPVOID, LPDWORD\)")
        self.assertRegex(table, r"\(WaitForConnectionSettings\)\s*\(THIS_ DWORD\)")
        for label, value in (("CREATEPLAYERORGROUP", 3), ("DESTROYPLAYERORGROUP", 5),
                             ("SESSIONLOST", 49), ("HOST", 257), ("SETPLAYERORGROUPDATA", 258),
                             ("SETSESSIONDESC", 260), ("CHAT", 265)):
            self.assertRegex(sdk, rf"#define DPSYS_{label}\s+0x{value:04X}\b")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires supplied headers and multilib")
    def test_dispatch(self):
        source = owner_events.generate(ASM.read_text())
        self.assertIn(roster_lookup.ABI, source)
        scratch = TEST_ROOT / "wave9-owner-events"
        scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as folder:
            work = Path(folder)
            stage_headers(work)
            header = work / "mmnetwork/network.h"
            raw = header.read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e")
            isolated = raw.decode().replace("#include <dplobby.h>", '#include "platform_types.h"')
            private = work / "network.private"
            private.write_text(isolated)
            private.replace(header)
            run = dict(cwd=folder, env=dict(os.environ, TMPDIR=folder), timeout=45, check=True, text=True)
            command = ["c++", "-std=c++17", "-m32", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                       "-D__wasm__", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                       "-I"+folder, "-I"+str(PORT), "-I"+str(ENGINE_ROOT / "vendor/hedley"),
                       "-I"+str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            subprocess.run(command + ["-c", "-o", "owner.o"], input=source, **run)
            if shutil.which("nm"):
                symbols = subprocess.run(["nm", "-C", "owner.o"], capture_output=True, **run).stdout
                self.assertEqual(symbols.count(" T asNetwork::"), 5)
                for method in ("Update", "HandleSysMessage", "HandleAppMessage", "WaitForLobbyConnection", "PollLobby"):
                    self.assertIn(" T asNetwork::" + method + "(", symbols)
            key = "private:\n    i32 state_;"
            self.assertEqual(isolated.count(key), 1)
            header.write_text(isolated.replace(key, "public:\n    i32 state_;"))
            subprocess.run(command + ["-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                      "-no-pie", "-o", "probe"], input=source + CHECKS, **run)
            subprocess.run(["./probe"], **run)


CHECKS = r"""
#include <cassert>
#include <cstdlib>
#include <string>

static u32 allocations, releases, errors, logs;
static bool failAllocation;
void* arts_malloc(std::size_t n) {
    if (failAllocation) return nullptr;
    ++allocations;
    return std::malloc(n);
}
void arts_free(void* ptr) { assert(ptr); ++releases; std::free(ptr); }
void Errorf(const char*, ...) { ++errors; }
void Debugf(const char*, ...) { ++logs; }
asNetwork::asNetwork() : dplay_(nullptr), dp_lobby_(nullptr), recv_buffer_(nullptr), recv_buffer_size_(0), is_host_(false) {}
asNetwork::~asNetwork() { if (recv_buffer_) arts_free(recv_buffer_); }

struct Input {
    u32 sender = 0;
    u32 size = 0;
    u32 status = 0;
    u32 calls = 0;
    bool overreport = false;
    u8 bytes[640] {};
    struct Ref { u32 dest, offset; } refs[2] {};
    int refCount = 0;
    void put(u32 pos, u32 value) { assert(pos <= sizeof(bytes)-4); std::memcpy(bytes+pos,&value,4); }
    void ptr(u32 dest, u32 offset) { assert(refCount<2); refs[refCount++] = {dest,offset}; }
    void start(u32 type, u32 n, u32 from = 0) { *this = {}; sender=from; size=n; put(0,type); }
};
static Input input;
static RosterMethods methods {};
static IDirectPlay4A provider {&methods};
static i32 ARTS_STDCALL readOne(IDirectPlay4A* obj, DPID* sender, DPID* to, u32 flags, void* dst, u32* length)
{
    assert(obj==&provider && flags==1 && sender && to && length);
    ++input.calls;
    *sender=input.sender;
    *to=19;
    if (input.status) {
        *length=input.size;
        return static_cast<i32>(input.status);
    }
    if (*length<input.size) {
        *length=input.size;
        return static_cast<i32>(0x8877001eU);
    }
    assert(input.size<=sizeof(input.bytes));
    if (input.size) std::memcpy(dst,input.bytes,input.size);
    for (int i=0;i<input.refCount;++i) {
        const auto ref=input.refs[i];
        assert(ref.dest+4<=input.size && ref.offset<=input.size);
        const auto address=reinterpret_cast<std::uintptr_t>(dst)+ref.offset;
        std::memcpy(static_cast<u8*>(dst)+ref.dest,&address,4);
    }
    *length=input.overreport ? *length+1 : input.size;
    return 0;
}

static u32 systemCalls, appCalls;
static SystemNotice notice {};
static std::string observed;
static u32 appId;
static asNetwork* current;
static bool nestedApp, nestedSys;
static void appSink(void* record)
{
    ++appCalls;
    assert(record!=current->recv_buffer_);
    auto* msg=static_cast<NETGAME_MSG*>(record);
    if(nestedApp) {
        nestedApp=false;
        input.start(0x203,500,23);
        assert(current->Update()==1);
        assert(msg->MessageId==Chat && msg->SenderId==41);
    }
    appId=msg->MessageId;
    if(appId==Chat) observed=msg->StringValue;
}
static void sysSink(void* record)
{
    ++systemCalls;
    auto event=*static_cast<SystemNotice*>(record);
    if(nestedSys) {
        nestedSys=false;
        input.start(0x202,600,27);
        assert(current->Update()==1);
    }
    if(event.kind==0x2c || event.kind==0x2d || event.kind==0x30)
        observed=static_cast<char*>(event.detail);
    if(event.kind==0x32) {
        assert(event.length>=0x54);
        u32 variant;
        std::memcpy(&variant,static_cast<u8*>(event.detail)+0x50,4);
        assert(variant==37);
    }
    event.detail=nullptr;
    notice=event;
}

static void exercise()
{
    asNetwork owner;
    current=&owner;
    owner.SetSysCallback([](void* p){sysSink(p);});
    owner.SetAppCallback([](void* p){appSink(p);});
    assert(!owner.Update());
    owner.dplay_=&provider;
    assert(!owner.Update());
    methods.Receive=readOne;
    owner.HandleAppMessage(nullptr);
    owner.HandleSysMessage(nullptr);
    owner.HandleAppMessage(&owner);
    owner.HandleSysMessage(reinterpret_cast<DPMSG_GENERIC*>(&owner));
    assert(!systemCalls && !appCalls);

    input.start(0x203,72,19);
    failAllocation=true;
    assert(!owner.Update() && !owner.recv_buffer_ && !allocations);
    failAllocation=false;
    input.calls=0;
    assert(owner.Update()==1 && appCalls==1 && input.calls==2 && appId==0x203 && allocations==1);
    assert(owner.recv_buffer_size_==72 && !systemCalls && !owner.IsHost());
    owner.HandleAppMessage(owner.recv_buffer_);
    assert(appCalls==1);
    input.start(Chat,76,9);
    input.put(4,41);
    std::memcpy(input.bytes+68,"hello",6);
    nestedApp=true;
    assert(owner.Update()==1 && appCalls==3 && observed=="hello");
    assert(owner.recv_buffer_size_==500 && allocations==3 && releases==2);

    auto rejected=[&]() {
        const u32 app=appCalls,sys=systemCalls;
        owner.Update();
        assert(appCalls==app && systemCalls==sys);
    };
    for(u32 n=0;n<72;++n) {
        input.start(0x202,n,5);
        rejected();
    }
    input.start(Chat,72,9);
    std::memset(input.bytes+68,'x',4);
    rejected(); // older terminator in the same allocation is outside this record
    input.start(Chat,72,9);
    assert(owner.Update()==1 && observed.empty());
    input.start(Chat,191,9);
    std::memset(input.bytes+68,'a',122);
    assert(owner.Update()==1 && observed.size()==122);
    input.start(0x202,72,100);
    input.overreport=true;
    rejected();
    input.start(0x101,4,100);
    rejected();
    assert(!owner.IsHost());

    auto named=[](bool create) {
        const u32 head=create?48:52;
        input.start(create?3:5,head+6);
        input.put(8,82);
        input.put(create?24:28,16);
        input.ptr(create?32:36,head);
        std::memcpy(input.bytes+head,"Racer",6);
    };
    for(bool created : {true,false}) {
        named(created);
        nestedSys=created;
        assert(owner.Update()==1 && observed=="Racer");
        assert(notice.kind==u32(created?0x2c:0x2d) && notice.player==82 && notice.length==5);
        const u32 head=created?48:52;
        named(created); input.refs[0].offset=0; rejected();
        named(created); input.refs[0].offset=head+6; rejected();
        named(created); input.bytes[head+5]='x';rejected();
        named(created); input.put(created?24:28,0); rejected();
        named(created); input.refCount=0;input.put(created?32:36,0xffffffffU); rejected();
        named(created); input.refCount=0;input.put(created?32:36,0); rejected();
        named(created); input.refCount=0;input.size=head-1;rejected();
    }
    input.start(10,4);
    assert(owner.Update()==1 && notice.kind==0x33);
    input.start(0x31,4);
    rejected();
    input.start(0x700,4);
    rejected();
    input.start(0x101,4);
    assert(owner.Update()==1 && notice.kind==0x2f && owner.IsHost());

    input.start(0x102,20+0x54);
    input.put(8,11); input.ptr(12,20);input.put(16,0x54);
    input.put(20+0x50,37);
    assert(owner.Update()==1 && notice.kind==0x32 && notice.player==11 && notice.length==0x54);
    input.put(16,0x53);rejected();
    input.put(16,0x55);rejected();
    input.put(16,0xffffffffU);rejected();
    input.put(16,0x54); input.refs[0].offset=8; rejected();
    input.start(0x104,84);input.put(4,80);input.put(68,0xf0000000U);
    assert(owner.Update()==1 && notice.kind==0x2e && notice.value==float(0xf0000000U));
    input.size=83;rejected();
    input.size=84;input.put(4,0);rejected();

    input.start(0x109,44);
    input.put(8,26);input.ptr(20,25); input.put(25,12);input.ptr(33,37);
    std::memcpy(input.bytes+37,"Users!",7);
    assert(owner.Update()==1 && notice.kind==0x30 && notice.length==12 && notice.player==26 && observed=="Users!");
    input.bytes[43]='!';rejected();
    input.bytes[43]=0;input.refs[1].offset=0;rejected();
    input.refs[1].offset=37; input.put(25,0);rejected();
    input.put(25,12);input.refs[0].offset=43;rejected();
    input.refs[0].offset=0;rejected();

    for(u32 code : {0x80004005U,0x88770082U,0x80070057U,0x88770096U,0x887700beU}) {
        input.start(0,4);input.status=code;
        assert(owner.Update()==0 && input.calls==1);
    }
    assert(errors==4);
    const u32 previous=allocations;
    input.start(0,0xffffffffU);input.status=0x8877001eU;
    assert(!owner.Update() && allocations==previous);
    input.start(0,10);input.status=0x8877001eU;
    assert(!owner.Update() && allocations==previous);
    input.start(0,620);input.status=0x8877001eU;
    assert(!owner.Update() && input.calls==2 && allocations==previous+1);
    assert(allocations==releases+1);
}
static LobbyMethods lobbyMethods {};
static IDirectPlayLobby3A lobby {&lobbyMethods};
static u32 waitFlags=99, waitError;
static i32 ARTS_STDCALL waiting(IDirectPlayLobby3A* host, u32 flags)
{
    assert(host==&lobby);
    waitFlags=flags;
    return static_cast<i32>(waitError);
}
static i32 ARTS_STDCALL readLobby(IDirectPlayLobby3A* host, u32 options, u32 app,
                                  u32* flags, void* data, u32* bytes)
{
    assert(host==&lobby && options==0 && app==0 && *flags==0);
    DPID sender=0,receiver=0;
    const auto status=readOne(&provider,&sender,&receiver,1,data,bytes);
    *flags=input.sender;
    return status;
}
static void lobbyExercise()
{
    asNetwork owner;
    current=&owner;
    owner.SetSysCallback([](void* p){sysSink(p);});
    owner.SetAppCallback([](void* p){appSink(p);});
    owner.WaitForLobbyConnection(1);
    assert(waitFlags==99 && !owner.PollLobby());
    owner.dp_lobby_=&lobby;
    assert(!owner.PollLobby());
    lobbyMethods.ReceiveLobbyMessage=readLobby;
    lobbyMethods.WaitForConnectionSettings=waiting;
    const auto startErrors=errors, systems=systemCalls, apps=appCalls;
    owner.WaitForLobbyConnection(-1);
    assert(waitFlags==0);
    owner.WaitForLobbyConnection(0);
    assert(waitFlags==1 && errors==startErrors);
    waitError=0x88770078;
    owner.WaitForLobbyConnection(1);
    waitError=0x887700fa;
    owner.WaitForLobbyConnection(0);
    assert(errors==startErrors+2);

    input.start(10,4,0);
    assert(owner.PollLobby()==1 && input.calls==2 && systemCalls==systems);
    input.start(10,4,1);
    assert(owner.PollLobby()==1 && notice.kind==0x33 && systemCalls==systems+1);
    owner.HandleSysMessage(owner.recv_buffer_);
    assert(systemCalls==systems+1);
    input.status=0x887703fc;
    assert(owner.PollLobby()==0 && errors==startErrors+3);
    input.status=0x887700be;
    assert(owner.PollLobby()==0 && systemCalls==systems+1);
    input.start(0x101,3,1);
    assert(!owner.PollLobby() && !owner.IsHost());
    input.start(3,54,1);
    input.put(8,82);
    input.put(24,16);
    input.ptr(32,48);
    std::memcpy(input.bytes+48,"Racer",6);
    failAllocation=true;
    assert(!owner.PollLobby() && owner.recv_buffer_size_==4);
    failAllocation=false;
    owner.dplay_=&provider;
    nestedSys=true;
    assert(owner.PollLobby()==1 && notice.kind==0x2c && observed=="Racer");
    assert(owner.recv_buffer_size_==600 && appCalls==apps+1 && systemCalls==systems+2);
    input.start(0x101,4,1);
    input.overreport=true;
    assert(!owner.PollLobby() && !owner.IsHost());
    input.start(0x101,4,3);
    assert(owner.PollLobby() && owner.IsHost());
}
int main()
{
    exercise();
    lobbyExercise();
    assert(allocations==releases);
}
"""

if __name__ == "__main__":
    unittest.main()
