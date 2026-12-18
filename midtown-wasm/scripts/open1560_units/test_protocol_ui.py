"""Compile the menu methods on the 32-bit target ABI and exercise local event recorders."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import connection_dialogs, connection_fields, interface, launcher, protocol_ui
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import connection_dialogs, connection_fields, interface, launcher, protocol_ui
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")


class ProtocolUI(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            protocol_ui.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which(CXX), "requires original headers and 32-bit C++")
    def test_original_imports(self):
        assembly = ASM.read_text()
        source = protocol_ui.generate(assembly)
        self.assertNotIn("$asc_", source)
        self.assertEqual(set(re.findall(r"^(?:void|i32) mmInterface::(\w+)\(", source, re.M)),
                         set(protocol_ui._PROCEDURES))
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="protocol-", dir=TEST_ROOT) as tmp:
            work = Path(tmp)
            stage_headers(work)
            headers = {
                "mmui/netselect.h": launcher.PORTS["mmui/netselect.h"],
                "mmui/dlg_serial.h": connection_dialogs.PORTS["mmui/dlg_serial.h"],
                "mmwidget/manager.h": interface.PORTS["mmwidget/manager.h"],
                "mmnetwork/network.h": (
                    "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e",
                    lambda s: s.replace("#include <dplobby.h>", '#include "platform_types.h"')
                    .replace("    bool InSession() const", "    DPID LocalPlayerID() const { return player_id_; }\n"
                             "    bool InSession() const")
                    .replace("b32 in_session_;", "i32 in_session_;").replace("b32 in_lobby_;", "i32 in_lobby_;")),
            }
            for name, (digest, transform) in headers.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = work / name
                target.unlink()
                target.write_text(transform(raw.decode()))
            flags = [CXX, "-m32", "-std=c++17", "-Wno-invalid-offsetof",
                     "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                     "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                     "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                     "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            opts = dict(cwd=work, env=dict(os.environ, TMPDIR=tmp), check=True, text=True, timeout=30)
            # Object base sizes can differ in standalone builds. Require the original
            # displacement from the protocol field to the menu's shared record.
            source += """
static_assert(offsetof(NetSelectMenu, gap20C) - offsetof(NetSelectMenu, protocol_) == 0x20C - 0x11C);
"""
            subprocess.run(flags + ["-c", "-o", "controller.o"], input=source, **opts)
            if shutil.which("nm"):
                symbols = subprocess.run(["nm", "-C", "-u", "controller.o"], stdout=subprocess.PIPE, **opts).stdout
                original = "\n".join(re.search(rf"^\?{name}@mmInterface@@.*? ENDP$", assembly,
                                              re.M | re.S)[0] for name in protocol_ui._PROCEDURES)
                self.assertEqual(set(re.findall(r"asNetwork::(\w+)\(", symbols)),
                                 set(re.findall(r"call \?(\w+)@asNetwork@@", original)))
                for label in ("ShowWindow", "SetForegroundWindow", "mmInterface::MessageCallback(",
                              "mmInterface::MessageCallback2(", "mmInterface::JoinSession(",
                              "mmInterface::JoinGame(", "NetSelectMenu::BuildComs(", "Dialog_Serial::GetCommPack("):
                    self.assertIn(label, symbols)

    @unittest.skipUnless(ASM.is_file() and shutil.which(CXX), "requires original declarations and 32-bit C++")
    def test_in_memory_callbacks(self):
        assembly = ASM.read_text()
        source = protocol_ui.generate(assembly)
        enum = re.search(r"enum\n\{\n    IDM_MAIN[^}]+\};", (CODE / "mmwidget/menu.h").read_text())[0]
        pack = re.search(r"struct NETCOMMPACK\n\{[^}]+\};", (CODE / "mmnetwork/network.h").read_text())[0]
        fields = connection_fields.generate(assembly)
        copier = fields[fields.index("namespace {"):fields.index("// game.asm 204890")]
        builder = fields[fields.index("void NetSelectMenu::BuildComs()"):fields.index("void NetSelectMenu::SetComs()")]
        program = "\n".join((TYPES, enum, pack, RECORDERS, copier, builder,
                             source[len(protocol_ui.HEADERS):], CHECKS))
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="protocol-", dir=TEST_ROOT) as tmp:
            opts = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), check=True, text=True, timeout=30)
            subprocess.run([CXX, "-m32", "-std=c++17", "-O1", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", "fixture"],
                           input=program, **opts)
            subprocess.run([str(Path(tmp) / "fixture")], **opts)


TYPES = r"""
#include <cassert>
#include <cstddef>
#include <cstring>
#include <functional>
#include <new>
#include <string>
#include <type_traits>
using i32 = int;
using u8 = unsigned char;
"""


RECORDERS = r"""
static std::string calls, message;
void record(const char* value) { calls += value; calls += ' '; }
void expect(const char* expected) { assert(calls == expected); calls.clear(); }
void Warningf(const char* value) { record("warn"); message = value; }
void Errorf(const char* value) { record("error"); message = value; }

struct NetSelectMenu {
    i32 protocol_ = 0, session = -1;
    char initial_text_[40] {}, other_text_[40] {};
    u8 gap130[20] {}, gap20C[104] {};
    int flags[5] {};
    void BuildComs();
    NETCOMMPACK* GetCommPack();
    int GetSessionID() { record("session"); return session; }
    void SetIPXButton(int n) { record("ipx"); flags[0]=n; }
    void SetTCPNetButton(int n) { record("tcp"); flags[1]=n; }
    void SetTCPLocalButton(int n) { record("local"); flags[2]=n; }
    void SetModemButton(int n) { record("modem"); flags[3]=n; }
    void SetSerialButton(int n) { record("serial"); flags[4]=n; }
} selectMenu;
struct {
    NETCOMMPACK data {};
    NETCOMMPACK* GetCommPack() { record("serial-pack"); return &data; }
} serialMenu;
i32 ActiveFlag = 9;
struct {
    bool ready = false, reselect = false;
    i32 caps = 0, result = 0, sync = 0, count = 0;
    std::function<void(void*)> system, app;
    bool Initialize(int a, int b, int c) { record("init"); assert(a==8 && !b && c==5); return ready; }
    void SetSysCallback(std::function<void(void*)> f) { record("sys"); system = f; }
    void SetAppCallback(std::function<void(void*)> f) { record("app"); app = f; }
    int GetNetworkCaps() { record("caps"); return caps; }
    void GetProtocols() { record("protocols"); }
    void DestroyPlayer() { record("destroy"); }
    void Disconnect() { record("disconnect"); }
    void StopSessionsAsynch() { record("stop"); }
    void GetSessionsAsynch() {
        record("list");
        if (reselect) selectMenu.protocol_ = 102;
    }
    int GetSessionsSynch(int arg) { assert(!arg && ActiveFlag==9); record("sync"); return sync; }
    int GetNumSessions() { record("count"); return count; }
    int SetProtocol(int id) {
        assert(id == 0 || id == 2);
        record(id ? "modem-id" : "ipx-id");
        return result;
    }
    int SetProtocol(int id, NETCOMMPACK* pack) {
        if (id == 3) { record("serial-id"); assert(pack == &serialMenu.data); }
        else {
            record("tcp-id");
            assert(id == 1 && static_cast<void*>(pack) == selectMenu.gap20C);
            assert(pack->char18[0] == (selectMenu.protocol_ == 101 ? 0 : 'a'));
        }
        return result;
    }
} NETMGR;
struct Menus {
    Menus* GetCurrentMenu() { record("current"); return this; }
    void ClearAction() { record("clear"); }
    void OpenDialog(int id) { record("dialog"); assert(id==25); }
} menus;
Menus* MenuMgr() { return &menus; }
int hwndMain = 4;
struct eqEventHandler {
    static eqEventHandler* SuperQ;
    void Update(int n) { assert(n==0 && ActiveFlag == 11); record("update"); }
} queue;
eqEventHandler* eqEventHandler::SuperQ = &queue;
void ShowWindow(int h, int op) {
    assert(h==4 && (op==6 || op==9) && ActiveFlag==9);
    record(op==6 ? "min" : "restore");
}
void SetForegroundWindow(int h) { assert(h==4); record("focus"); }
struct mmInterface {
    NetSelectMenu* MenuNetSelect = &selectMenu;
    decltype(serialMenu)* DlgSerial = &serialMenu;
    i32 NeedsRefresh = 19, result = 0, session = -1, switched = -1;
    void* sys = nullptr;
    void* app = nullptr;
    void MessageCallback(void* a, void* b) { assert(!a); sys = b; }
    void MessageCallback2(void* a, void* b) { assert(!a); app = b; }
    void ClearSessions() { record("rows"); assert(!NeedsRefresh); }
    void Switch(int id, int arg) { assert(!arg && !NeedsRefresh); record("switch"); switched=id; }
    int JoinSession(int row) { session = row; record("join"); return result; }
    void JoinGame() { record("game"); }
    void InitNetwork();
    void InitProtocols();
    void SetProtocol();
    int SetProtocol2();
    void NetJoinCB();
    void JoinLAN();
    int JoinSerial();
    int JoinModem();
};
"""


CHECKS = r"""
int main() {
    mmInterface ui;
    ui.InitNetwork();
    expect("warn init warn ipx tcp local modem serial ");
    assert(!NETMGR.system && !NETMGR.app);
    for (int flag : selectMenu.flags) assert(!flag);
    NETMGR.ready = true;
    selectMenu.flags[4] = 9;
    for (int mask=0; mask<8; ++mask) {
        NETMGR.caps = mask;
        ui.InitNetwork();
        expect("warn init sys app caps ipx tcp local modem ");
        const int* f=selectMenu.flags;
        assert(f[0]==(mask&1) && f[1]==(mask&2) && f[2]==(mask&2) && f[3]==(mask&4) && f[4]==9);
    }
    NETMGR.system(&ui); NETMGR.app(&menus);
    assert(ui.sys==&ui && ui.app==&menus);
    ui.InitProtocols();
    expect("protocols "); assert(!ui.NeedsRefresh);
    auto& id = selectMenu.protocol_;
    std::strcpy(selectMenu.initial_text_,"address");
    std::strcpy(selectMenu.other_text_,"field");
    std::memset(selectMenu.gap20C,0x5a,sizeof(selectMenu.gap20C));
    int fields[] = {9,8,3,7,6};
    std::memcpy(selectMenu.gap130,fields,sizeof(fields));
    id=101;
    auto* first = selectMenu.GetCommPack();
    assert(first->dword0==9 && first->dword4==56000 && first->dword8==6 && first->dwordC==8);
    assert(first->dword10==7 && first->dword14==0x5a5a5a5a);
    assert(first->char18[0]==0 && first->char18[1]=='d' && first->char18[39]=='Z');
    assert(!std::strcmp(first->char40,"field") && first->char40[39]=='Z');
    id=102;
    auto* second=selectMenu.GetCommPack();
    assert(first==second && !std::strcmp(second->char18,"address"));

    NETMGR.result=0;
    for (int button : {0,100,101,102,103,104,108}) {
        id=button; ui.NeedsRefresh=7;
        ui.SetProtocol();
        const char* reset="disconnect stop current clear rows ";
        if (button==100) expect("disconnect stop current clear rows ipx-id list ");
        else if (button==101 || button==102) expect("disconnect stop current clear rows tcp-id list ");
        else expect(reset);
        assert(ui.NeedsRefresh==(button>=100 && button<=102));
    }
    NETMGR.reselect=true;
    id=100; ui.SetProtocol();
    expect("disconnect stop current clear rows ipx-id list tcp-id list ");
    NETMGR.reselect=false;
    NETMGR.result=7;
    ui.NeedsRefresh=19;
    id=100; assert(!ui.SetProtocol2() && ui.NeedsRefresh==19); expect("");
    id=103; assert(ui.SetProtocol2()==7 && ui.NeedsRefresh==19); expect("serial-pack serial-id ");
    id=104; assert(ui.SetProtocol2()==7 && ui.NeedsRefresh==7); expect("modem-id ");

    for (int button : {100,101,102}) {
        id=button; selectMenu.session=-1;
        ui.NetJoinCB(); expect("session ");
        selectMenu.session=3;
        ui.result=1; ui.NetJoinCB(); expect("session session join game "); assert(ui.session==3);
        ui.result=2; ui.NetJoinCB(); expect("session session join dialog ");
        ui.result=0; ui.NetJoinCB(); expect("session session join error destroy disconnect protocols ");
        assert(message=="Couldn't connect." && ui.NeedsRefresh==0);
    }
    id=108; ui.NetJoinCB(); expect("");
    for (int button : {103,104}) {
        id=button;
        std::string prefix = button==103 ? "serial-pack serial-id sync " :
                                         "modem-id min update sync restore focus current clear ";
        for (int stage=0; stage<=3; ++stage) {
            NETMGR.sync=stage>=1; NETMGR.count=stage>=2; ui.result=stage>=3 ? 2 : 0;
            ui.NeedsRefresh=11; ui.switched=-1;
            int status = button==103 ? ui.JoinSerial() : ui.JoinModem();
            assert(status==(stage==3) && ActiveFlag==9);
            std::string expected=prefix;
            if (stage>=1) expected+="count ";
            if (stage>=2) expected+="join ";
            if (stage==3) {
                expected+="game ";
                assert(ui.switched==-1 && ui.session==0 && ui.NeedsRefresh==11);
            } else {
                expected+="warn destroy disconnect protocols switch ";
                assert(ui.switched==(button==103 ? IDM_MAIN : IDM_NET_SELECT));
            }
            expect(expected.c_str());
        }
        ui.NetJoinCB();
        expect((prefix+"count join game ").c_str());
    }
}
"""
