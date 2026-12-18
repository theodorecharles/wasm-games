"""Offline MM1 session-display checks using only local synthetic records."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import launcher, menus, roster_lookup, select_menu, session_display
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import launcher, menus, roster_lookup, select_menu, session_display
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")


def section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


class SessionDisplay(unittest.TestCase):
    def test_revision(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            session_display.generate("")

    @unittest.skipUnless(ASM.is_file(), "requires supplied Open1560 sources")
    def test_tables(self):
        asm = ASM.read_text()
        for marker in ("sym_635270 dd 040400000r", "flt_61A2B8 dd 040400000r",
                       "sym_6A8AF8 db 640 dup (?)", "sym_6A8670 dd 10 dup (?)",
                       "sym_6A8D78 dd 10 dup (?)", "sym_6A82D8 db 160 dup (?)",
                       "asc_63E0F8 db '%d: %s',0Ah"):
            self.assertIn(marker, asm)
        sdk = (ENGINE_ROOT / "vendor/dx6/include/dplay.h").read_bytes()
        self.assertEqual(sha256(sdk).hexdigest(), "22482fe24b3440d8ed9bc6b237bab6cb5904f130357cc393f0ff00c5a3216f23")
        record = sdk.decode("latin1").split("} DPSESSIONDESC2,", 1)[0].rsplit("typedef struct", 1)[1]
        for field in ("dwSize", "guidInstance", "lpszSessionNameA", "dwUser1"):
            self.assertIn(field, record)

    @unittest.skipUnless(ASM.is_file() and shutil.which(CXX), "requires supplied headers and 32-bit compiler")
    def test_rows(self):
        asm = ASM.read_text()
        source = session_display.generate(asm)
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="session-display-") as scratch:
            work = Path(scratch)
            stage_headers(work)
            for name, (digest, transform) in {
                "mmnetwork/network.h": (
                    "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e",
                    lambda s: s.replace("#include <dplobby.h>", '#include "platform_types.h"')),
                "mmui/netselect.h": launcher.PORTS["mmui/netselect.h"],
            }.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                temp = work / "header.private"
                temp.write_text(transform(raw.decode()))
                temp.replace(work / name)

            compiler = [
                "nice", "-n", "15", CXX, "-std=c++17", "-m32", "-msse2", "-mfpmath=sse",
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-Wno-invalid-offsetof",
                "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-I" + scratch, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            run = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), check=True, timeout=45, text=True)
            subprocess.run(compiler + ["-c", "-o", "sessions.o"], input=source, **run)
            if shutil.which("nm"):
                names = subprocess.run(["nm", "-C", "sessions.o"], capture_output=True, **run).stdout
                for defined in ("mm1ClearSessionRows()", "EnumSessionCallback(", "mmInterface::RefreshSessions()",
                                "mmInterface::ShowSessions()", "asNetwork::GetNumSessions()", "asNetwork::GetEnumSession(",
                                "asNetwork::GetGameVersion(", "asNetwork::GetEnumSessionLock(",
                                "asNetwork::SetEnumSessionLock("):
                    self.assertIn(" T " + defined, names)
                for external in ("asNetwork::GetSessionsAsynch()", "string::SubString(",
                                 "mmInterface::ClearSessions()", "NetSelectMenu::SetSession(", "mmCityList::GetCityInfo("):
                    self.assertIn(" U " + external, names)
            # Exercise the real pipe-delimited string methods, real five-row
            # cap and original ClearSessions, with a recording scroll control.
            string_code = section(menus.SAVE_NAME, "string string::SubString(", "i32 string::Contains(")
            string_code += section(menus.SAVE_NAME, "void string::Init(", "void string::operator+=(char")
            ui = section(select_menu.generate(asm), "UITextScroll* NetSelectMenu::GetSessions()",
                         "void NetSelectMenu::ClearProtocol()")
            code = "\n".join((HOST, string_code, ui, session_display.METHODS,
                              roster_lookup.generate(asm), CHECKS))
            subprocess.run(compiler + ["-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                      "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-o", "rows"],
                           input=code, **run)
            subprocess.run([str(work / "rows")], **run)


HOST = r"""
#include "data7/str.h"
#include "localize/localize.h"
#include "mmnetwork/network.h"
#include <cassert>
#include <cstddef>
#include <string>
#include <string_view>
#include <vector>

static std::vector<int> calls;
struct UITextScroll {
    std::string lines[5];
    void SetText(int i, LocString* text) {
        assert(0 <= i && i < 5 && text);
        calls.push_back(i);
        lines[i] = text->Text;
    }
};
struct NetSelectMenu {
    UITextScroll* sessions_;
    i32 session_id_;
    UITextScroll* GetSessions();
    i32 GetSessionID();
    void SetSession(char*, i32);
};
struct mmInterface {
    NetSelectMenu* MenuNetSelect;
    void ClearSessions();
    void ShowSessions();
    void RefreshSessions();
};
struct Simulation {
    float delta = 0;
    float GetUpdateDelta() const { return delta; }
};
static Simulation simulation;
static Simulation* ARTSPTR = &simulation;
static int cities, labels, requested, logs;
struct SyntheticCities {
    SyntheticCities* GetCityInfo(const char* name) {
        ++cities;
        return std::strcmp(name, "testcity") == 0 ? this : nullptr;
    }
};
static SyntheticCities* CityList() {
    static SyntheticCities catalog;
    return &catalog;
}
LocString* AngelReadString(u32 id) {
    assert(id == 113 || id == 114);
    ++labels;
    return LOC_TEXT(id == 113 ? "unknown city" : "different version");
}
void Debugf(const char* format, ...) {
    assert(!std::strcmp(format, "%d: %s\n"));
    ++logs;
}
"""

CHECKS = r"""
// Synthetic SDK records keep even the unused parts of the display ABI.
struct DPSESSIONDESC2 {
    u32 size = 0x50, flags = 0;
    GUID instance {}, application {};
    u32 maxPlayers = 0, currentPlayers = 0;
    const char* name {};
    u32 unused[3] {};
    i32 version = 5;
    u32 reserved[3] {};
};
static_assert(sizeof(DPSESSIONDESC2) == 0x50);
static_assert(offsetof(DPSESSIONDESC2, instance) == 0x08 && offsetof(DPSESSIONDESC2, name) == 0x30);
static_assert(offsetof(DPSESSIONDESC2, version) == 0x40);
static std::vector<DPSESSIONDESC2> rows;
static RosterMethods methods {};
static IDirectPlay4A provider {&methods};
static GUID app {};
asNetwork::asNetwork() : dplay_(this == &NETMGR ? &provider : nullptr), app_guid_(&app) {}
asNetwork::~asNetwork() = default;
asNetwork NETMGR;
// Keep the owner's enumeration request and row reset. Only the provider's
// typed callback slot is synthetic, and it never opens a connection.
static i32 ARTS_STDCALL enumerate(IDirectPlay4A* dp, DPSESSIONDESC2* desc, u32 timeout,
                                  decltype(&EnumSessionCallback) callback, void* context, u32 flags)
{
    assert(dp == &provider && callback == EnumSessionCallback && !timeout && !context && flags == 0xd1);
    assert(NETMGR.GetNumSessions() == 0);
    u8 expected[80] {80};
    std::memcpy(expected+0x18, &app, sizeof(app));
    assert(!std::memcmp(expected, desc, sizeof(expected)));
    calls.push_back(-1);
    ++requested;
    for (const auto& row : rows)
        if (!callback(&row, nullptr, 0, nullptr))
            break;
    return 0;
}
static DPSESSIONDESC2 record(const char* name, i32 version = 5)
{
    DPSESSIONDESC2 result;
    result.name = name;
    result.version = version;
    return result;
}
int main()
{
    methods.EnumSessions = enumerate;
    app.Data1 = 0x8432097u;
    asNetwork detached;
    UITextScroll scroll;
    NetSelectMenu menu {&scroll, 0};
    mmInterface ui {&menu};
    assert(!NETMGR.GetNumSessions());
    assert(!EnumSessionCallback(nullptr, nullptr, 0, nullptr));
    auto a = record("value|testcity");
    a.size = 4;
    assert(EnumSessionCallback(&a, nullptr, 0, nullptr));
    a = record(nullptr);
    assert(EnumSessionCallback(&a, nullptr, 0, nullptr));
    assert(!NETMGR.GetNumSessions());
    a = record("entry|testcity");
    assert(EnumSessionCallback(&a, nullptr, 0, nullptr));
    assert(NETMGR.GetNumSessions() == 1 && !detached.GetEnumSession(0));
    assert(NETMGR.GetGameVersion(0) == 5);
    detached.GetSessionsAsynch();
    assert(!NETMGR.GetNumSessions() && !requested);
    logs = 0;

    char first[] = "100%|testcity|tail";
    rows = {record(first),record("A|unknown",4),record("B|testcity",4),
            record("C"),record("D|testcity"),record("hidden|unknown")};
    ui.RefreshSessions(); // initialized at the threshold, even with zero delta
    assert(requested == 1 && logs == 6 && cities == 6 && labels == 4);
    assert((calls == std::vector<int>{-1,0,1,2,3,4,0,1,2,3,4}));
    assert(scroll.lines[0]=="100%" && scroll.lines[1]=="unknown city" && scroll.lines[2]=="different version");
    assert(scroll.lines[3]=="unknown city" && scroll.lines[4]=="D");
    assert(NETMGR.GetNumSessions() == 6 && NETMGR.GetEnumSessionLock(5) == 1);
    assert(!NETMGR.GetEnumSessionLock(0) && NETMGR.GetEnumSessionLock(1) && NETMGR.GetEnumSessionLock(2));
    assert(NETMGR.GetGameVersion(1) == 4);
    first[0] = 'x';
    assert(!std::strcmp(NETMGR.GetEnumSession(0), "100%|testcity|tail"));
    for (int bad : {-1,6,10,2147483647}) {
        NETMGR.SetEnumSessionLock(bad, 9);
        assert(!NETMGR.GetEnumSession(bad) && !NETMGR.GetGameVersion(bad) && !NETMGR.GetEnumSessionLock(bad));
    }
    NETMGR.SetEnumSessionLock(0, 9);
    assert(NETMGR.GetEnumSessionLock(0) == 9);

    rows = {record("one|testcity")};
    simulation.delta = 2.5f;
    ui.RefreshSessions();
    simulation.delta = 0.49999997f;
    ui.RefreshSessions();
    assert(requested == 1); // unrounded threshold not reached yet
    simulation.delta = 0;
    ui.RefreshSessions();
    assert(requested == 2 && NETMGR.GetNumSessions() == 1 && !NETMGR.GetEnumSessionLock(0));
    assert(scroll.lines[0] == "one" && !NETMGR.GetEnumSession(1));
    for (int i=1; i<5; ++i) assert(scroll.lines[i] == ".....");
    rows.clear();
    simulation.delta = 7;
    ui.RefreshSessions();
    assert(requested == 3 && NETMGR.GetNumSessions()==0);
    for (auto& line:scroll.lines) assert(line == ".....");
    simulation.delta = 2;
    ui.RefreshSessions();
    assert(requested == 3); // excess time is discarded
    simulation.delta = 1;
    ui.RefreshSessions();
    assert(requested == 4);

    char text[100];
    std::memset(text,'z',sizeof(text)); // no terminator in a malformed record
    rows.assign(12,record(text));
    rows[0].instance.Data1 = 0x87abc064u;
    rows[0].flags = 0x200u;
    logs = 0;
    ui.ShowSessions();
    assert(NETMGR.GetNumSessions()==10 && logs==10);
    assert(sessionRows[0].instance.Data1==0x87abc064u && sessionRows[0].flags==0x200u);
    assert(std::strlen(NETMGR.GetEnumSession(9))==63 && !NETMGR.GetEnumSession(10));
    assert(!EnumSessionCallback(&a, nullptr, 0, nullptr));
    return 0;
}
"""


if __name__ == "__main__":
    unittest.main()
