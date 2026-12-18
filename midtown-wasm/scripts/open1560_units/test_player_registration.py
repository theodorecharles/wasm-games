"""Isolated 32-bit checks of the supplied registration call and borrowed record layout."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import player_registration, roster_lookup
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import player_registration, roster_lookup
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class PlayerRegistrationTests(unittest.TestCase):
    def test_revision(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            player_registration.generate("")

    @unittest.skipUnless(ASM.is_file(), "requires supplied DX6 declarations")
    def test_dx6_layout(self):
        raw = (ENGINE_ROOT / "vendor/dx6/include/dplay.h").read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), "22482fe24b3440d8ed9bc6b237bab6cb5904f130357cc393f0ff00c5a3216f23")
        sdk = raw.decode("latin1")
        methods = sdk.split("#define INTERFACE IDirectPlay4", 1)[1].split("};", 1)[0]
        names = re.findall(r"STDMETHOD(?:_\(ULONG,|\()(\w+)\)", methods)
        self.assertEqual(names[6], "CreatePlayer")
        self.assertRegex(methods, r"\(CreatePlayer\)\s+\(THIS_ LPDPID,LPDPNAME,HANDLE,LPVOID,DWORD,DWORD\)")
        record = sdk.split("} DPLCONNECTION,", 1)[0].rsplit("typedef struct", 1)[1]
        fields = re.findall(r"^\s*(\w+)\s+(\w+);", record, re.M)
        self.assertEqual(fields[3], ("LPDPNAME", "lpPlayerName"))
        self.assertEqual([kind for kind, _ in fields], [
            "DWORD", "DWORD", "LPDPSESSIONDESC2", "LPDPNAME", "GUID", "LPVOID", "DWORD"])

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires supplied headers and multilib")
    def test_player_registration(self):
        source = player_registration.generate(ASM.read_text())
        self.assertIn(roster_lookup.ABI, source)
        scratch = TEST_ROOT / "wave10-player-registration"
        scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            work = Path(directory)
            stage_headers(work)
            header = work / "mmnetwork/network.h"
            raw = header.read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e")
            isolated = raw.decode().replace("#include <dplobby.h>", '#include "platform_types.h"')
            temporary = work / "network.private"
            temporary.write_text(isolated)
            temporary.replace(header)
            run = dict(cwd=directory, env=dict(os.environ, TMPDIR=directory), timeout=35, check=True, text=True)
            command = ["c++", "-std=c++17", "-m32", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                       "-D__wasm__", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                       "-I"+directory, "-I"+str(PORT), "-I"+str(ENGINE_ROOT / "vendor/hedley"),
                       "-I"+str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            subprocess.run(command + ["-c", "-o", "registration.o"], input=source, **run)
            if shutil.which("nm"):
                symbols = subprocess.run(["nm", "-C", "registration.o"], capture_output=True, **run).stdout
                self.assertIn(" T asNetwork::CreatePlayer(char*, void*, int)", symbols)
                self.assertEqual(symbols.count(" T asNetwork::"), 1)
            marker = "private:\n    i32 state_;"
            self.assertEqual(isolated.count(marker), 1)
            header.write_text(isolated.replace(marker, "public:\n    i32 state_;"))
            subprocess.run(command + ["-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                      "-no-pie", "-o", "check"], input=source + CHECKS, **run)
            subprocess.run(["./check"], **run)


CHECKS = r"""
#include <cassert>
#include <cstdarg>
#include <cstdio>
#include <string>

static unsigned warnings, registrations, logs;
static std::string lastLog;
void Warningf(const char* text, ...) {
    assert(!std::strcmp(text,"DPLAY: CreatePlayer failed."));
    ++warnings;
}
void Debugf(const char* text, ...) {
    char result[128] {};
    va_list values;
    va_start(values,text);
    std::vsnprintf(result,sizeof(result),text,values);
    va_end(values);
    lastLog=result;
    ++logs;
}
asNetwork::asNetwork()
    : dplay_(nullptr), player_id_(12), dp_connection_(nullptr), in_session_(0), in_lobby_(0),
      secure_(0), is_host_(false) {}
asNetwork::~asNetwork() = default;

struct DPLCONNECTION {
    u32 size, flags;
    void* unused;
    DPNAME* playerName;
    u8 other[24];
};
static_assert(sizeof(DPLCONNECTION)==40 && offsetof(DPLCONNECTION,playerName)==12);

struct PlayerRow {
    char vehicle[80];
    i32 color, gridSlot, team;
    char raceDir[80];
    i32 ready, host;
};
static_assert(sizeof(PlayerRow)==0xb4);

static asNetwork* owner;
static char shortLabel[]="Example";
static char longLabel[]="Roster Example";
static DPNAME lobbyName {16,17,shortLabel,longLabel};
static DPLCONNECTION lobby {40,0,nullptr,&lobbyName,{}};
static PlayerRow row {"sample",2,3,4,"test",0,0};
static char local[]="Racer";
static DPNAME expected {};
static bool reject;
static bool empty;
static int result;

static i32 ARTS_STDCALL receiveRegistration(IDirectPlay4A* provider,DPID* id,DPNAME* name,
                                           void* event,void* bytes,u32 count,u32 flags) {
    ++registrations;
    assert(provider==owner->dplay_ && id==&owner->player_id_);
    assert(name && name!=&lobbyName && name->size==16 && name->flags==expected.flags);
    assert(name->shortName==expected.shortName && name->longName==expected.longName);
    assert(event==nullptr && flags==0);
    if(empty) assert(!bytes && !count);
    else {
        assert(bytes==&row && count==sizeof(row));
        const auto& supplied=*static_cast<PlayerRow*>(bytes);
        assert(supplied.gridSlot==3 && supplied.color==2 && supplied.team==4);
    }
    // Mutating this local descriptor must not alter the owner's source.
    name->shortName=nullptr;
    name->flags=0;
    *id=reject?999u:DPID(1200+registrations);
    return reject?result:0;
}

int main() {
    asNetwork net;
    owner=&net;
    RosterMethods table {};
    IDirectPlay4A supplied {nullptr};
    auto invalid=[&](void* record,i32 length) {
        const auto before=net.player_id_;
        const auto calls=registrations, logsBefore=logs, warned=warnings;
        assert(!net.CreatePlayer(local,record,length));
        assert(registrations==calls && net.player_id_==before && logs==logsBefore && warnings==warned+1);
    };
    invalid(&row, sizeof(row));
    net.dplay_=&supplied;
    invalid(&row, sizeof(row));
    supplied.methods=&table;
    invalid(&row, sizeof(row));
    table.CreatePlayer=receiveRegistration;
    invalid(nullptr, sizeof(row));
    invalid(&row,-1);

    auto send=[&](char* label) {
        const auto before=registrations, logged=logs, warned=warnings;
        const auto previous=net.player_id_;
        const auto priorLobby=net.in_lobby_, priorSession=net.in_session_;
        const auto priorMode=net.secure_;
        const bool priorHost=net.is_host_;
        auto* original=net.dp_connection_;
        int success=net.CreatePlayer(label,empty?nullptr:&row,empty?0:sizeof(row));
        assert(success==!reject && registrations==before+1 && net.player_id_==(reject?previous:1200u+registrations));
        assert(logs==logged+!reject && warnings==warned+reject);
        assert(net.dp_connection_==original && net.in_lobby_==priorLobby && net.in_session_==priorSession);
        assert(net.dplay_==&supplied && net.is_host_==priorHost && net.secure_==priorMode);
        assert(lobbyName.flags==17 && lobbyName.shortName==shortLabel && lobbyName.longName==longLabel);
    };
    expected={16,0,local,nullptr};
    send(local);
    assert(lastLog=="DPLAY: CreatePlayer Racer");
    empty=true;send(local);empty=false;
    for(int code : {-1,1}) {
        reject=true;result=code;send(local);reject=false;
    }
    for(int mode : {0,1,2}) {
        net.secure_=mode;
        for(bool host : {false,true}) {
            net.is_host_=host;
            expected.flags=host && mode==1 ? 0x100 : 0;
            send(local);
        }
    }
    net.in_lobby_=1;
    invalid(&row,sizeof(row));
    net.dp_connection_=&lobby;
    lobby.size=12;invalid(&row,sizeof(row));lobby.size=40;
    lobby.playerName=nullptr;invalid(&row,sizeof(row));lobby.playerName=&lobbyName;
    lobbyName.size=0;invalid(&row,sizeof(row));lobbyName.size=16;
    for(int mode : {0,1,2}) {
        net.secure_=mode;
        for(bool host : {false,true}) {
            net.is_host_=host;
            expected={16,u32(host && mode==1 ? 0x100 : 17),shortLabel,longLabel};
            send(nullptr);
            assert(lastLog=="DPLAY: CreatePlayer ");
            send(local);
        }
    }
    reject=true;
    result=-1;
    send(nullptr);
    assert(registrations==23 && logs==20 && warnings==12);
}
"""

if __name__ == "__main__":
    unittest.main()
