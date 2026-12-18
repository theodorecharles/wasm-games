"""Offline 32-bit local dialog tests with synthetic options and widget observations."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import connection_dialogs, interface, menus
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, section, stage_headers
else:
    import connection_dialogs, interface, menus
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers

CODE = ENGINE_ROOT / "code/midtown"


class ConnectionDialogTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            connection_dialogs.generate("")
        for _, transform in connection_dialogs.PORTS.values():
            with self.assertRaisesRegex(ValueError, "layout"):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires owner source and C++")
    def test_connection_dialogs(self):
        source = connection_dialogs.generate((CODE / "game.asm").read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="connection-dialogs-") as scratch:
            work = Path(scratch)
            stage_headers(work)
            declarations = []
            ports = dict(connection_dialogs.PORTS)
            for name in ("mmwidget/manager.h", "mmwidget/textdrop.h"):
                ports[name] = interface.PORTS[name]
            # Mirror stage_engine.py's platform declaration substitution.
            ports["mmnetwork/network.h"] = (
                "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e",
                lambda s: s.replace("#include <dplobby.h>", '#include "platform_types.h"'))
            ports["mmui/dlg_tcpip.h"] = (
                "ef288517755291c7329143fbdb75f200cd63a0e4ee5d2fe7ab1d2929272a43c1", lambda s: s)
            for name, (digest, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                body = transform(raw.decode())
                private = work / (name + ".private")
                with private.open("x") as stream:
                    stream.write(body)
                private.replace(work / name)
                if name.startswith("mmui/dlg_"):
                    declarations.append(section(body, "class Dialog_", "check_size("))
            run = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), check=True, timeout=30)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off"]
            headers = [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-Wno-invalid-offsetof",
                "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-I" + scratch, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                "-I" + str(ENGINE_ROOT / "vendor/mem")]
            (work / "dialogs.cpp").write_text(source + LAYOUT)
            subprocess.run(compiler + headers + ["-c", "dialogs.cpp"], **run)
            if shutil.which("nm"):
                imports = subprocess.run(["nm", "-uC", "dialogs.o"], text=True, stdout=subprocess.PIPE, **run).stdout
                self.assertNotIn("Dialog_TCPIP::", imports)
                self.assertNotIn("Dialog_Serial::", imports)
                self.assertNotIn("NetSelectMenu::", imports)
                self.assertNotIn("asNetwork::", imports)
            record = section((work / "mmnetwork/network.h").read_text(), "struct NETCOMMPACK", "class asNetwork")
            strings = section((CODE / "data7/str.h").read_text(), "class string", "check_size(")
            strings += "\n".join(method(menus.SAVE_NAME, key) for key in (
                "void string::Init(", "void string::operator=(", "void string::operator+=(const char*"))
            body = source[source.index("Dialog_Serial::Dialog_Serial("):]
            probe = "\n".join((TYPES, strings, record, WIDGETS, *declarations, body, CHECKS))
            (work / "checks.cpp").write_text(probe)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "checks.cpp", "-o", "checks"], **run)
            subprocess.run([str(work / "checks")], **run)


LAYOUT = r"""
static_assert(sizeof(Dialog_Serial) == sizeof(PUMenuBase) + 0x88);
static_assert(sizeof(Dialog_TCPIP) == sizeof(PUMenuBase) + 0x2c);
static_assert(offsetof(Dialog_Serial, port_) - offsetof(Dialog_Serial, field_C0) == 0x04);
static_assert(offsetof(Dialog_Serial, parity_) - offsetof(Dialog_Serial, field_C0) == 0x08);
static_assert(offsetof(Dialog_Serial, baud_) - offsetof(Dialog_Serial, field_C0) == 0x0c);
static_assert(offsetof(Dialog_Serial, flow_) - offsetof(Dialog_Serial, field_C0) == 0x10);
static_assert(offsetof(Dialog_Serial, stop_bits_) - offsetof(Dialog_Serial, field_C0) == 0x14);
static_assert(offsetof(Dialog_Serial, names_) - offsetof(Dialog_Serial, field_C0) == 0x18);
static_assert(offsetof(Dialog_Serial, pack_) - offsetof(Dialog_Serial, field_C0) == 0x20);
static_assert(sizeof(NETCOMMPACK) == 0x68 && sizeof(Dialog_TCPIP::gapC0) == 0x2c);
"""

TYPES = r"""
#include <cassert>
#include <cstring>
#include <cmath>
#include <functional>
#include <string>
using i32 = int;
using u32 = unsigned;
using u8 = unsigned char;
using f32 = float;
struct LocString;
#define ARTS_IMPORT
#define ARTS_EXPORT
#define LOC_TEXT(x) labelFor(x)
constexpr const char* operator""_xconst(const char* label, std::size_t) { return label; }
"""

WIDGETS = r"""
struct LocString { const char* Text; };
LocString* labelFor(const char* value) {
    static LocString result;
    result.Text = value;
    return &result;
}
std::string option(unsigned i) {
    return std::string(24, 'a' + i % 26) + std::to_string(i);
}
unsigned nextId = 341;
LocString* AngelReadString(unsigned i) {
    static std::string name;
    static LocString result;
    assert(i == nextId++ && i <= 364);
    name = option(i);
    result.Text = name.c_str();
    return &result;
}
struct Manager { int field_C8 = 37; } manager;
Manager* MenuMgr() { return &manager; }

bool near(float a, float b) { return std::fabs(a - b) < 1e-6f; }
using Callback = std::function<void()>;
struct Row {
    std::string label, options;
    int* slot{};
    float top{}, height{};
    Callback changed;
    float GetScreenHeight() const { return height; }
};
struct PUMenuBase {
    std::string title;
    float menu_height_;
    int state = -1, titles{}, buttons{}, count{};
    Row rows[5];
    char* input{};
    Callback submit;
    PUMenuBase(int id, float x, float y, float w, float h, char* bg) : menu_height_(h) {
        assert(id == 9 && x == .25f && y == .5f && w == .75f && !bg);
    }
    virtual ~PUMenuBase() = default;
    virtual void PreSetup() = 0;
    void AssignName(LocString* name) { title = name->Text; }
    void SetBstate(int i) { assert(buttons == 2); state = i; }
    float CreateTitle() { assert(!title.empty() && !count); ++titles; return .75f; }
    Row* AddTextDropdown(int id, LocString* name, int* index, float x, float y, float w, float h,
                         string items, int lines, int mode, int font, Callback cb, char* icon) {
        assert(titles == 1 && count < 5 && id == -1 && index && cb && !icon);
        assert(near(x,.1f) && near(w,.8f) && near(h,.075f) && lines == 15 && !mode && font == 24);
        rows[count] = {name->Text, items.get(), index, y, count ? .5f : .0625f, cb};
        return &rows[count++];
    }
    void AddTextField(int id, LocString* name, char* text, float x, float y, float w, float h,
                      int a, int b, int c, int d, int e, Callback cb) {
        assert(!input && id == 100 && std::string(name->Text) == "TCP/IP Address" && !*text);
        assert(near(x,.05f) && near(y,.1f) && near(w,.9f) && near(h,.1f));
        assert(a == 15 && b == 1 && c == 23 && d == 37 && !e && cb);
        input = text;
        submit = cb;
    }
    void AddBMButton(int id, const char* name, float x, float y, int kind, Callback cb,
                     int* slot, int action, int sound, Callback focus = nullptr) {
        assert(buttons < 2 && (input || count == 5) && kind == 4);
        assert(!cb && !slot && action == -1 && !sound && !focus);
        assert(id == (buttons ? 101 : 102) && std::string(name) == (buttons ? "dlg_done" : "dlg_cancel"));
        assert(near(y, input ? .6f : .8f));
        assert(near(x, input ? (buttons ? .3f : .05f) : (buttons ? .6f : .1f)));
        ++buttons;
    }
};
"""

CHECKS = r"""
int main() {
    Dialog_Serial s(9, .25f, .5f, .75f, .5f, nullptr);
    assert(s.title == "Setup Serial Communications" && s.state == 0 && s.titles == 1);
    assert(s.count == 5 && nextId == 365 && !s.input);
    const char* names[] = {"PORT", "BAUD RATE", "STOP BITS", "FLOW CONTROL", "PARITY"};
    int* slots[] = {&s.port_, &s.baud_, &s.stop_bits_, &s.flow_, &s.parity_};
    unsigned sizes[] = {4, 8, 3, 5, 4};
    unsigned id = 341;
    int choices[] = {2, 4, 1, 3, 2};
    auto* out = &s.pack_;
    out->dword14 = 75;
    out->char18[39] = 'X';
    out->char40[0] = 'Y';
    for (int i = 0; i < 5; ++i) {
        auto& row = s.rows[i];
        std::string expected;
        for (unsigned j = 0; j < sizes[i]; ++j) {
            if (j) expected += '|';
            expected += option(id++);
        }
        assert(row.label == names[i] && row.slot == slots[i] && row.options == expected);
        assert(std::fabs(row.top - (.1f + .125f * i)) < .00001f);
        *row.slot = choices[i];
        out->dword0 = -1;
        row.changed();
        assert(out->dword0 == 2);
    }
    assert(out->dword4 == 57600 && out->dword8 == 1 && out->dwordC == 2 && out->dword10 == 3);
    s.field_C0 = 17;
    s.PreSetup();
    assert(!s.field_C0 && s.baud_ == 4 && s.port_ == 2 && s.flow_ == 3);
    const int table[] = {9600, 9600, 14400, 38400, 56000, 57600, 115200, 128000, 256000, 9600};
    for (int i = -1; i <= 8; ++i) {
        s.baud_ = i;
        out->dword4 = 0;
        assert(s.GetCommPack() == out && out->dword4 == table[i+1]);
    }
    assert(out->dword14 == 75 && out->char18[39] == 'X' && out->char40[0] == 'Y');

    Dialog_TCPIP t(9, .25f, .5f, .75f, .5f, nullptr);
    assert(t.title == "Enter an Address" && !t.titles && !t.count && t.state == 0);
    assert(t.input == reinterpret_cast<char*>(t.gapC0));
    std::memset(t.gapC0, 91, sizeof(t.gapC0));
    auto check = [&t](int expected) {
        int submitted;
        std::memcpy(&submitted, t.gapC0 + 0x28, sizeof(submitted));
        assert(submitted == expected);
        for (int i = 0; i < 40; ++i) assert(t.gapC0[i] == 91);
    };
    t.PreSetup();
    check(0);
    t.submit();
    check(1);
    t.submit();
    check(1);
    t.PreSetup();
    check(0);
}
"""
