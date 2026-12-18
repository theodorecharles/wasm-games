"""Open1560 session menu tests using a local call recorder and no provider."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import host_menu, interface, launcher, session_menu
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import host_menu, interface, launcher, session_menu
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")


class SessionMenu(unittest.TestCase):
    def test_guard(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            session_menu.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which(CXX), "requires original headers and multilib")
    def test_imports(self):
        assembly = ASM.read_text()
        source = session_menu.generate(assembly)
        self.assertNotIn("$asc_", source)
        self.assertEqual(set(re.findall(r"^i32 mmInterface::(\w+)\(", source, re.M)),
                         {"JoinSession", "CreateSession"})
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="session-menu-") as scratch:
            work = Path(scratch)
            stage_headers(work)
            headers = {
                **host_menu.PORTS,
                "mmui/netselect.h": launcher.PORTS["mmui/netselect.h"],
                "mmui/racebase.h": interface.PORTS["mmui/racebase.h"],
                "mmnetwork/network.h": (
                    "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e",
                    lambda s: s.replace("#include <dplobby.h>", '#include "platform_types.h"')),
            }
            for name, (digest, transform) in headers.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = work / "header.private"
                target.write_text(transform(raw.decode()))
                target.replace(work / name)
            flags = ["nice", "-n", "15", CXX, "-m32", "-std=c++17", "-Wno-invalid-offsetof",
                     "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                     "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                     "-I" + scratch, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                     "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            opts = dict(cwd=work, env=dict(os.environ, TMPDIR=scratch), text=True, check=True, timeout=45)
            subprocess.run(flags + ["-c", "-o", "menus.o"], input=source, **opts)
            if shutil.which("nm"):
                symbols = subprocess.run(["nm", "-C", "menus.o"], capture_output=True, **opts).stdout
                for method in session_menu.PROCEDURES:
                    self.assertIn(" T mmInterface::" + method.split("@")[0] + "(", symbols)
                original = "\n".join(re.search(rf"^\?{re.escape(name)} PROC PUBLIC\n(.*?)^\?{re.escape(name)} ENDP$",
                                                assembly, re.M | re.S)[1] for name in session_menu.PROCEDURES)
                self.assertEqual(set(re.findall(r" U asNetwork::(\w+)\(", symbols)),
                                 set(re.findall(r"call \?(\w+)@asNetwork@@", original)))
                for method in ("ShowWindow", "SetForegroundWindow", "mmInterface::CreatePlayer(",
                               "mmInterface::GetHostPlayerData(", "mmInterface::GetSessionData(",
                               "mmInterface::SetSessionData(", "mmInterface::Switch("):
                    self.assertIn(" U " + method, symbols)

    @unittest.skipUnless(ASM.is_file() and shutil.which(CXX), "requires original source and multilib")
    def test_in_memory_menu(self):
        source = session_menu.generate(ASM.read_text())
        code = source[len(session_menu.HEADERS):]
        record = re.search(r"struct NETSESSION_DESC\n\{[^}]+\};", (CODE / "mmnetwork/network.h").read_text())[0]
        modes = re.search(r"enum class mmGameMode : i32\n\{[^}]+\};", (CODE / "mmcityinfo/state.h").read_text())[0]
        ids = re.search(r"enum\n\{\n    IDM_MAIN[^}]+\};", (CODE / "mmwidget/menu.h").read_text())[0]
        program = "\n".join((TYPES, record, modes, ids, code[:code.index("static_assert")], RECORDER,
                             code[code.index("static_assert"):], CHECKS))
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="session-calls-") as scratch:
            opts = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), text=True, check=True, timeout=45)
            subprocess.run(["nice", "-n", "15", CXX, "-m32", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-x", "c++", "-", "-o", "menu"], input=program, **opts)
            subprocess.run([str(Path(scratch) / "menu")], **opts)


TYPES = r"""
#include <cassert>
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <string>
using i32 = int;
using u32 = unsigned;
"""


RECORDER = r"""
static std::string calls, message;
static void expect(const char* expected) { assert(calls == expected); calls.clear(); }
void Errorf(const char* text) { calls+="error "; message=text; }
void Errorf(const char* text, const char* city) {
    assert(!std::strcmp(text,"City %s not installed.")); calls+="error "; message=city;
}
void Warningf(const char* text, const char* city) {
    assert(!std::strcmp(text,"Setting city to %s")); calls+="warn "; message=city;
}

struct { mmGameMode GameMode=mmGameMode::Cruise; } MMSTATE;
char CityName[40] = "original";
struct City { char MapName[40]; };
struct CityListRecorder {
    City first {"mapA"}, second {"mapB"};
    bool changed=false;
    City* GetCurrentCity() { return changed ? &second : &first; }
    int GetCityID(char* key) { calls+="lookup "; return !std::strcmp(key,"dirB") ? 1 : -1; }
    void SetCurrentCity(char* key) { assert(!std::strcmp(key,"dirB")); calls+="city "; changed=true; }
} cities;
CityListRecorder* CityList() { return &cities; }

struct Selection {
    int protocol_=100;
    char net_name_[40]="100% player";
} selection;
struct Host {
    int max_players_=5;
    // An opaque address only. The fixture never dereferences it.
    char* session_name_=reinterpret_cast<char*>(this);
} hostMenu;
int hwndMain=56;
int ActiveFlag=0x21;
void ShowWindow(int wnd, int mode) {
    assert(wnd==56 && (mode==6 || mode==9) && ActiveFlag==0x21);
    calls+=mode==6 ? "minimize " : "restore ";
}
void SetForegroundWindow(int wnd) { assert(wnd==56); calls+="focus "; }
struct Events {
    void Update(int arg) {
        assert(!arg && ActiveFlag==0x23); calls+="event ";
        hostMenu.max_players_=7;
    }
} events;
struct eqEventHandler { static inline Events* SuperQ=&events; };

struct Recorder {
    int lock=0, version=5, result=1, capacity=-1;
    std::string title;
    int GetEnumSessionLock(int row) { assert(row==3); calls+="lock "; return lock; }
    int GetGameVersion(int row) { assert(row==3); calls+="version "; return version; }
    int JoinSession(int row, char* option) {
        assert(row==3 && !option); calls+="join "; return result;
    }
    void CloseSession() { calls+="close "; }
    void GetSessionData(NETSESSION_DESC* out) { calls+="read "; *out={5,21,31,41}; }
    int CreateSession(char* name, char* option, int players, NETSESSION_DESC* desc) {
        assert(ActiveFlag==0x21 && desc->GameVersion==5 && desc->dword4==7 &&
               desc->dword8==13 && desc->dwordC==23);
        assert(option==(selection.protocol_==103 || selection.protocol_==104 ? nullptr : hostMenu.session_name_));
        calls+="create "; title=name; capacity=players; return result;
    }
} NETMGR;

struct mmInterface {
    int NeedsRefresh=1, accepted=1;
    const char* hostCity=nullptr;
    Selection* MenuNetSelect=&selection;
    Host* MenuHostRace=&hostMenu;
    int JoinSession(int);
    int CreateSession();
    void SetSessionData(NETSESSION_DESC* out) { *out={5,7,13,23}; calls+="pack "; }
    void GetRaceString(int index, char* out) {
        assert(index>=1 && index<=5); std::snprintf(out,32,"mode%d",index); calls+="label ";
    }
    void GetSessionData(NETSESSION_DESC desc) {
        assert(desc.GameVersion==5 && desc.dword4==21 && desc.dword8==31 && desc.dwordC==41);
        calls+="unpack ";
    }
    int GetHostPlayerData(mmPlayerInfo& data) {
        calls+="host ";
        if (!hostCity) return 0;
        std::snprintf(data.raceDir,sizeof(data.raceDir),"%s",hostCity);
        return 1;
    }
    int CreatePlayer(int asHost) { assert(!asHost); calls+="player "; return accepted; }
    void Switch(int id, int remember) {
        assert(id==IDM_MAIN && !remember && NeedsRefresh==1); calls+="main ";
    }
} ui;
"""


CHECKS = r"""
int main()
{
    NETMGR.lock=1;
    NETMGR.version=4;
    assert(!ui.JoinSession(3));
    expect("lock error ");
    assert(message=="You don't have the host city installed.");
    NETMGR.lock=0;
    assert(!ui.JoinSession(3));
    expect("lock version error close ");
    assert(message=="Multiplayer versions do not match.");
    NETMGR.version=5;
    NETMGR.result=0;
    assert(!ui.JoinSession(3));
    expect("lock version join close ");
    NETMGR.result=2;
    assert(ui.JoinSession(3)==2);
    expect("lock version join ");
    assert(ui.NeedsRefresh==1);

    NETMGR.result=1;
    assert(ui.JoinSession(3)==1);
    expect("lock version join read unpack host player ");
    ui.hostCity="mapA";
    assert(ui.JoinSession(3)==1);
    expect("lock version join read unpack host player ");
    ui.hostCity="missing";
    assert(!ui.JoinSession(3));
    expect("lock version join read unpack host lookup error close ");
    assert(message=="missing" && !cities.changed && !std::strcmp(CityName,"original"));
    ui.hostCity="dirB";
    assert(ui.JoinSession(3)==1);
    expect("lock version join read unpack host lookup warn city player ");
    assert(message=="dirB" && cities.changed && !std::strcmp(CityName,"mapB"));
    ui.hostCity="mapB";
    ui.accepted=0;
    assert(!ui.JoinSession(3));
    expect("lock version join read unpack host player close main ");
    assert(ui.NeedsRefresh==0);

    const int expected[5]={4,3,5,2,1};
    for (int mode=0; mode<5; ++mode)
    {
        MMSTATE.GameMode=mmGameMode(mode);
        for (int protocol=100; protocol<=104; ++protocol)
        {
            selection.protocol_=protocol;
            for (int result : {0,1})
            {
                NETMGR.result=result;
                hostMenu.max_players_=5;
                assert(ui.CreateSession()==result);
                assert(NETMGR.title=="100% player: mode"+std::to_string(expected[mode])+"|mapB");
                assert(NETMGR.capacity==(protocol==104 ? 8 : 6));
                expect(protocol==104 ? "pack label minimize event create restore focus " : "pack label create ");
                assert(ActiveFlag==0x21);
            }
        }
    }
    MMSTATE.GameMode=mmGameMode::Edit;
    selection.protocol_=102;
    std::memset(selection.net_name_,'x',sizeof(selection.net_name_));
    std::memset(cities.second.MapName,'y',sizeof(cities.second.MapName));
    assert(ui.CreateSession()==1);
    expect("pack create ");
    assert(NETMGR.title==std::string(40,'x')+": |"+std::string(40,'y'));
}
"""
