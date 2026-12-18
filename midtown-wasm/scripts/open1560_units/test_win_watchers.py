"""Compile Windows workers against declarations only. Never run or link them."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import launcher, win_watchers
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import launcher
    import win_watchers
    from test_paths import ENGINE_ROOT, TEST_ROOT


SOURCE = ENGINE_ROOT / "code/midtown"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")
ROOT = TEST_ROOT / "win-watchers"
NAMES = ("HelpWatcher", "CalibrateWatcher", "ZoneWatcher")


class RevisionTests(unittest.TestCase):
    def test_wrong_revision(self):
        with self.assertRaises(ValueError):
            win_watchers.generate("?ZoneWatcher@@YGKPAX@Z PROC PUBLIC")


@unittest.skipUnless((SOURCE / "game.asm").is_file(), "requires the supplied Open1560 sources")
class WatcherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assembly = (SOURCE / "game.asm").read_text()
        cls.cpp = win_watchers.generate(cls.assembly)

    def test_owner_callbacks(self):
        self.assertNotIn("$asc_", self.cpp)
        for name, original, slot in zip(NAMES, ("mmwidget/manager.cpp", "mmui/control.cpp", "mmgame/interface.cpp"),
                                        ("sym_705990", "sym_7058B4", "sym_6A6EC0")):
            signature = f"ulong ARTS_STDCALL {name}(void*"
            self.assertIn(signature, (SOURCE / original).read_text())
            self.assertIn(signature, launcher.HOST_UI + launcher.UPDATE)
            body = self.cpp.split(signature)[1].split("\n}")[0]
            self.assertIn("watcher.run(command, " + slot, body)
            self.assertEqual("ShellExecuteA" in body, name != "ZoneWatcher")
            owner = self.assembly.split(f"?{name}@@YGKPAX@Z PROC PUBLIC")[1].split(" ENDP")[0]
            self.assertIn(f"mov dword ptr [{slot}], 0", owner)
            self.assertIn("push 1F4h\n    call dword ptr [__imp__Sleep@4]", owner)
            self.assertEqual("__imp__SetForegroundWindow@4" in owner, name == "ZoneWatcher")
            self.assertEqual("__imp__ShellExecuteA@24" in owner, name != "ZoneWatcher")
            for label in re.findall(r"offset (asc_\w+)", owner):
                literal = self.assembly.split(label + " db '")[1].split("',0\n")[0].replace("',5Ch,'", "\\\\")
                self.assertIn('"' + literal + '"', body)
        self.assertIn("AngelReadString(MM_IDS_105)", body)
        self.assertIn("push 69h", owner)
        self.assertIn("#define MM_IDS_105 105\n", (SOURCE / "localize/string_ids.h").read_text())
        pref = self.cpp.split("bool IsModemDialin()", 1)[1].split("\n}", 1)[0]
        self.assertIn("HKEY_CURRENT_USER", pref)
        self.assertIn("KEY_QUERY_VALUE", pref)
        self.assertIn('"EnableAutodial"', pref)
        self.assertNotIn("RegSet", pref)

    def compile(self, tmp, source, *flags):
        subprocess.run([CXX, "-m32", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", tmp,
                        "-I", str(SOURCE), "-x", "c++", "-", *flags], cwd=tmp, check=True,
                       input=source, text=True, timeout=20, env={**os.environ, "TMPDIR": tmp})

    @unittest.skipUnless(shutil.which(CXX) and shutil.which("nm"), "requires 32-bit host C++ and nm")
    def test_native_imports_and_web_exclusion(self):
        ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            path = Path(tmp)
            (path / "Windows.h").write_text(WIN_DECLARATIONS)
            (path / "shellapi.h").write_text(SHELL_DECLARATION)
            (path / "guiddef.h").write_text("struct GUID { unsigned char bytes[16]; };\n")
            for flags in ([], ["-D__EMSCRIPTEN__", "-D_WIN32"], ["-D_WIN32"]):
                self.compile(tmp, TYPES + self.cpp, *flags, "-c", "-o", "watch.o")
                symbols = subprocess.check_output(["nm", "-C", "watch.o"], cwd=tmp, text=True, timeout=5)
                if flags != ["-D_WIN32"]:
                    self.assertEqual(symbols.strip(), "")
                    continue
                for name in NAMES:
                    self.assertIn(" T " + name + "(void*)", symbols)
                self.assertIn(" T IsModemDialin()", symbols)
                for name in ("CloseHandle", "CreateProcessA", "GetStartupInfoA", "WaitForSingleObject",
                             "ShellExecuteA", "RegOpenKeyExA", "RegQueryValueExA", "RegCloseKey",
                             "Sleep", "ShowWindow", "SetForegroundWindow", "AngelReadString",
                             "sym_705990", "sym_7058B4", "sym_6A6EC0", "hwndMain"):
                    self.assertIn(" U " + name, symbols)

    @unittest.skipUnless(shutil.which(CXX), "requires 32-bit host C++")
    def test_bounded_formatting_only(self):
        # Only this side-effect-free function is compiled into an executable.
        function = self.cpp.split("bool ZoneCommand(")[1].split("\n}")[0]
        code = "#include <cstdio>\nbool ZoneCommand(" + function + "\n}\n" + FORMAT_CASES
        ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            self.compile(tmp, code, "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-o", "format")
            subprocess.run([str(Path(tmp) / "format")], cwd=tmp, timeout=5, check=True)


TYPES = r"""
using ulong = unsigned long;
using i32 = int;
using u32 = unsigned;
using u16 = unsigned short;
using b32 = bool;
using f32 = float;
#define CONCAT(a, b) a ## b
#define ARTS_CONCAT(a, b) CONCAT(a, b)
#define ARTS_EXPORT
#define ARTS_STDCALL __attribute__((stdcall))
#define check_size(T, N)
void Displayf(const char*, ...);
void Errorf(const char*, ...);
static_assert(sizeof(void*) == 4);
"""

WIN_DECLARATIONS = r"""
struct HWND__;
using HANDLE = void*;
using HWND = HWND__*;
using HKEY = struct HKEY__*;
using DWORD = unsigned long;
using BYTE = unsigned char;
struct STARTUPINFOA { BYTE data[68]; };
struct PROCESS_INFORMATION { HANDLE hProcess, hThread; DWORD processId, threadId; };
extern HKEY HKEY_CLASSES_ROOT, HKEY_CURRENT_USER;
constexpr DWORD REG_DWORD = 4;
enum { FALSE = 0, ERROR_SUCCESS = 0, REG_SZ = 1, KEY_QUERY_VALUE = 1, SW_SHOWNORMAL = 1, SW_RESTORE = 9 };
constexpr DWORD INFINITE = ~0ul, WAIT_FAILED = ~0ul;
extern "C" {
void ARTS_STDCALL GetStartupInfoA(STARTUPINFOA*);
void ARTS_STDCALL Sleep(DWORD);
int ARTS_STDCALL CreateProcessA(const char*, char*, void*, void*, int, DWORD, void*, const char*,
                                STARTUPINFOA*, PROCESS_INFORMATION*);
int ARTS_STDCALL CloseHandle(HANDLE);
DWORD ARTS_STDCALL WaitForSingleObject(HANDLE, DWORD);
DWORD ARTS_STDCALL GetLastError();
int ARTS_STDCALL ShowWindow(HWND, int);
int ARTS_STDCALL SetForegroundWindow(HWND);
void* ARTS_STDCALL InterlockedExchangePointer(void* volatile*, void*);
void* ARTS_STDCALL InterlockedCompareExchangePointer(void* volatile*, void*, void*);
long ARTS_STDCALL RegOpenKeyExA(HKEY, const char*, DWORD, DWORD, HKEY*);
long ARTS_STDCALL RegQueryValueExA(HKEY, const char*, DWORD*, DWORD*, BYTE*, DWORD*);
long ARTS_STDCALL RegCloseKey(HKEY);
}
"""

SHELL_DECLARATION = r"""
extern "C" HANDLE ARTS_STDCALL ShellExecuteA(HWND, const char*, const char*, const char*, const char*, int);
"""

FORMAT_CASES = r"""
#include <cassert>
#include <cstring>
int main()
{
    char command[256];
    assert(ZoneCommand(command, "\"handler name\" %1", "destination"));
    assert(!std::strcmp(command, "\"handler name\" %1 destination"));
    char handler[129], destination[128];
    std::memset(handler, 'a', 128);
    handler[128] = '\0';
    std::memset(destination, 'b', 127);
    destination[126] = '\0';
    assert(ZoneCommand(command, handler, destination));
    assert(std::strlen(command) == 255 && command[128] == ' ');
    destination[126] = 'c';
    destination[127] = '\0';
    assert(!ZoneCommand(command, handler, destination) && !command[0]);
    assert(!ZoneCommand(command, nullptr, destination) && !command[0]);
    assert(!ZoneCommand(command, handler, nullptr) && !command[0]);
    assert(!ZoneCommand(command, "", destination) && !command[0]);
    assert(!ZoneCommand(command, handler, "") && !command[0]);
}
"""


if __name__ == "__main__":
    unittest.main()
