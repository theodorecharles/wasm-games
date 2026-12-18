"""Offline 32-bit checks of the local selection fields and callback ordering."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import connection_fields, launcher, menus, select_menu, test_select_menu
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import connection_fields, launcher, menus, select_menu, test_select_menu
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")


def section(text, start, end):
    i = text.index(start)
    return text[i:text.index(end, i)]


class ConnectionFields(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            connection_fields.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which(CXX), "requires supplied headers and 32-bit C++")
    def test_local_selection(self):
        asm = ASM.read_text()
        body = connection_fields.generate(asm)
        methods = re.findall(r"^void NetSelectMenu::(\w+)\(", body, re.M)
        self.assertEqual(methods, ["SetPhoneNumber", "SetIPAddress", "BuildAllTheModemWidgets",
                                   "IPAddressCallback", "BuildComs", "SetComs"])
        for name in methods:
            self.assertRegex(asm, r"(?m)^\?" + name + r"@NetSelectMenu@@\S+ PROC PUBLIC$")
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="local-fields-") as scratch:
            work = Path(scratch)
            stage_headers(work)
            name = "mmui/netselect.h"
            digest, transform = launcher.PORTS[name]
            raw = (CODE / name).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), digest)
            header = transform(raw.decode())
            private = work / "mmui/netselect.private"
            with private.open("x") as stream:
                stream.write(header)
            private.replace(work / name)
            run = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), check=True, timeout=45, text=True)
            compiler = ["nice", "-n", "15", CXX, "-std=c++17", "-m32", "-ffp-contract=off"]
            subprocess.run(compiler + [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-Wno-invalid-offsetof",
                "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-I" + scratch, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                "-I" + str(ENGINE_ROOT / "vendor/mem"), "-c", "-x", "c++", "-", "-o", "fields.o"],
                input=body + LAYOUT, **run)
            if shutil.which("nm"):
                imports = subprocess.run(["nm", "-uC", "fields.o"], capture_output=True, **run).stdout
                self.assertIn("string::Init(", imports)
                self.assertIn("string::operator=(", imports)
                for undefined in ("NetSelectMenu::", "asNetwork::", "NETMGR"):
                    self.assertNotIn(undefined, imports)

            # Use the same local UI harness as the full selector test, including
            # its real constructor. No renderer or external service is started.
            menu = select_menu.generate(asm)
            menu = menu[:menu.index('#include "eventq7/event.h"')]
            menu = menu.replace("NETMGR.GetNetworkCaps()", "readFixtureFlags()")
            self.assertNotIn("NETMGR", menu)
            original = (CODE / "mmui/netselect.cpp").read_text()
            original = original[original.index("void NetSelectMenu::AddWidgetToList"):]
            header = header[header.index("struct NETCOMMPACK;"):]
            fixture = test_select_menu.HOST
            strings = section((CODE / "data7/str.h").read_text(), "class string", "check_size(")
            strings += section(menus.SAVE_NAME, "void string::Init(", "void string::operator+=(char")
            fixture = fixture.replace(section(fixture, "struct string {", "struct Callback {"), strings)
            fixture = fixture.replace("names->capacity==150", "names->get()[0]")
            fixture = fixture.replace("!values.data->empty()", "values.get()[0]")
            source = re.sub(r"^#include.*$", "", menu + body, flags=re.M)
            code = "\n".join((fixture, header, original, source, CHECKS))
            subprocess.run(compiler + [
                "-msse2", "-mfpmath=sse", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                "-x", "c++", "-", "-o", "fields"], input=code, **run)
            subprocess.run([str(work / "fields")], **run)


LAYOUT = r"""
static_assert(offsetof(NetSelectMenu, initial_text_) - sizeof(UIMenu) == 0xb8 - 0x90);
static_assert(offsetof(NetSelectMenu, on_protocol_) - sizeof(UIMenu) == 0xe0 - 0x90);
static_assert(offsetof(NetSelectMenu, modem_options_) - sizeof(UIMenu) == 0x128 - 0x90);
static_assert(offsetof(NetSelectMenu, gap130) - sizeof(UIMenu) == 0x130 - 0x90);
static_assert(offsetof(NetSelectMenu, other_text_) - sizeof(UIMenu) == 0x14c - 0x90);
static_assert(offsetof(NetSelectMenu, modem_index_) - sizeof(UIMenu) == 0x180 - 0x90);
static_assert(offsetof(NetSelectMenu, gap20C) - sizeof(UIMenu) == 0x20c - 0x90);
"""

CHECKS = r"""
int main()
{
    NetSelectMenu menu(22);
    assert(!inspect.lookup && !menu.modem_index_ && !menu.other_text_[0]);
    assert(!std::strcmp(menu.modem_options_.get(), "Modem1|Modem2|Modem3|Modem4"));

    char first[] = "one %s", second[] = "two %d";
    menu.SetIPAddress(first);
    menu.SetPhoneNumber(second);
    menu.SetIPAddress(menu.initial_text_);
    menu.SetPhoneNumber(menu.other_text_);
    assert(!std::strcmp(menu.initial_text_, first) && !std::strcmp(menu.other_text_, second));
    constexpr int values[] = {9600, 14400, 38400, 56000, 57600, 115200, 128000, 256000};
    int notifications = 0;
    menu.on_protocol_ = [&] {
        assert(!std::strcmp(reinterpret_cast<char*>(menu.gap20C + 0x18), first));
        assert(!std::strcmp(reinterpret_cast<char*>(menu.gap20C + 0x40), second));
        ++notifications;
    };
    for (int index = -1; index <= 8; ++index) {
        const int valid = index < 0 || index >= 8 ? 0 : index;
        const int input[] = {17, 19, index, 23, 29};
        std::memcpy(menu.gap130, input, sizeof(input));
        std::memset(menu.gap20C, 0xa5, sizeof(menu.gap20C));
        menu.IPAddressCallback();
        assert(notifications == index + 2);
        const int saved[] = {17, values[valid], 29, 19, 23};
        assert(!std::memcmp(menu.gap20C, saved, sizeof(saved)));
        for (int i = 0x14; i < 0x18; ++i) assert(menu.gap20C[i] == 0xa5);
        assert(menu.gap20C[0x3f] == 0xa5 && menu.gap20C[0x67] == 0xa5);
        std::memset(menu.gap130, 0, sizeof(menu.gap130));
        menu.SetIPAddress(nullptr);
        menu.SetPhoneNumber(nullptr);
        assert(!menu.initial_text_[0] && !menu.other_text_[0]);
        menu.SetComs();
        const int restored[] = {17, 19, valid, 23, 29};
        assert(!std::memcmp(menu.gap130, restored, sizeof(restored)));
        assert(!std::strcmp(menu.initial_text_, first) && !std::strcmp(menu.other_text_, second));
        assert(notifications == index + 2);
    }

    const int unknown = 31337;
    std::memcpy(menu.gap20C + 4, &unknown, 4);
    menu.SetComs();
    int restored;
    std::memcpy(&restored, menu.gap130 + 8, 4);
    assert(restored == 0);
    menu.modem_index_ = 3;
    std::array<char, 320> options;
    options.fill('x');
    options.back() = 0;
    menu.BuildAllTheModemWidgets(0, 0, 0, 0, options.data());
    assert(!std::strcmp(menu.modem_options_.get(), options.data()) && !menu.modem_index_);
    assert(!std::strcmp(menu.other_text_, second));
    menu.SetPhoneNumber(options.data());
    menu.SetIPAddress(options.data());
    assert(std::strlen(menu.initial_text_) == 39 && std::strlen(menu.other_text_) == 39);
    menu.SetIPAddress(menu.initial_text_ + 3);
    assert(std::strlen(menu.initial_text_) == 36);
    std::memset(menu.gap20C + 0x18, 'a', 40);
    std::memset(menu.gap20C + 0x40, 'b', 40);
    menu.SetComs();
    assert(std::string(menu.initial_text_) == std::string(39, 'a'));
    assert(std::string(menu.other_text_) == std::string(39, 'b'));
    assert(!inspect.lookup && notifications == 10);
}
"""
if __name__ == "__main__":
    unittest.main()
