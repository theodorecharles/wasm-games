"""Verify Open1560 profile file layouts against the source and in-memory streams."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import menus, profile
else:
    import menus
    import profile

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_profile_write import BUFFER_OUTPUT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_profile_write import BUFFER_OUTPUT

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "profile"


class GuardTests(unittest.TestCase):
    def test_source_guard(self):
        with self.assertRaises(ValueError):
            profile.generate("?LoadBinary@mmPlayerConfig@@QAEHPAD@Z")


@unittest.skipUnless((CODE / "game.asm").is_file(), "requires pinned Open1560 source")
class ProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asm = (CODE / "game.asm").read_text()
        cls.cpp = profile.generate(cls.asm)

    def test_layout(self):
        for label in ("64308C", "6430A0", "6430B8", "6430D0"):
            self.assertIn("asc_" + label + " db '%s',5Ch,'%s.cfg',0", self.asm)
        for label in ("6433E0", "6433F4", "64340C"):
            self.assertIn("asc_" + label + " db '%s',5Ch,'%s.dir',0", self.asm)
        self.assertIn("call ?GetNumPlayers@mmPlayerDirectory@@QAEHXZ\n    cmp eax, 12h", self.asm)
        self.assertEqual(len(re.findall(r"io\(ctrl\.\w+\)", self.cpp)), 13)
        self.assertNotIn("void mmPlayerConfig::GetAudio(", self.cpp)
        self.assertNotIn("void mmPlayerConfig::SetAudio(", self.cpp)
        self.assertNotIn("mmPlayerConfig::~", self.cpp)

    def test_original_text_field_order(self):
        labels = dict(re.findall(r"^(asc_643\w+) db '([\w.]+)',0$", self.asm, re.M))
        for name, total in (("mmPlayerConfig", 34), ("mmPlayerDirectory", 3)):
            symbol = f"?DeclareFields@{name}@@SAXXZ"
            body = self.asm.split(symbol + " PROC PUBLIC", 1)[1].split(symbol + " ENDP", 1)[0]
            expected = [labels[key] for key in re.findall(r"push offset (asc_643\w+)", body)]
            cpp = self.cpp.split(f"void {name}::DeclareFields()", 1)[1].split("\n}", 1)[0]
            fields = re.findall(r'DeclareNamedTypedField\("([^"]+)"', cpp)
            self.assertEqual(len(fields), total)
            self.assertEqual(fields, expected)

    @unittest.skipUnless(shutil.which("c++"), "requires native C++ with 32-bit support")
    def test_binary_formats(self):
        # Exercise the actual generated binary methods with synthetic records.
        # Preserve the supplied field declarations; the fixture has no engine
        # object lifecycle, audio, or live device dependencies.
        cfg = (CODE / "mmcityinfo/playercfg.h").read_text()
        cfg = cfg[cfg.index("struct mmAudioCFG"):cfg.index("class mmPlayerConfig final")]
        directory = (CODE / "mmcityinfo/playerdir.h").read_text()
        directory = directory[directory.index("class mmPlayerDirectory final"):directory.index("check_size(")]
        directory = directory.replace(" override", "")
        cpp = self.cpp

        def extract(start, end):
            return cpp[cpp.index(start):cpp.index(end, cpp.index(start))]

        cxx = (FIXTURE + BUFFER_OUTPUT + cfg + CONFIG + directory +
               extract("namespace {\nconstexpr i32 configVersion", "char* mmPlayerData::GetFileName") +
               extract("char* mmPlayerData::GetFileName", "mmPlayerConfig::mmPlayerConfig()") +
               extract("namespace {\ntemplate<class Transfer>", "i32 mmPlayerConfig::Load(") +
               extract("i32 mmPlayerConfig::LoadBinary(", "namespace {\n// PlayerCreate") +
               extract("namespace {\n// PlayerCreate", "i32 mmPlayerDirectory::Save(") +
               extract("i32 mmPlayerDirectory::LoadBinary(", "// Profile reflection") +
               "mmPlayerDirectory::~mmPlayerDirectory()" +
               menus.DESTRUCTION.split("mmPlayerDirectory::~mmPlayerDirectory()", 1)[1].split("WArray::~", 1)[0] +
               TESTS)
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            exe = Path(tmp) / "profile"
            subprocess.run(["c++", "-std=c++17", "-m32", "-I" + str(CODE), "-Wall", "-Wextra", "-pedantic",
                            "-x", "c++", "-", "-o", str(exe)], input=cxx, cwd=tmp, text=True,
                           env=dict(os.environ, TMPDIR=tmp), check=True, timeout=20)
            subprocess.run([str(exe)], cwd=tmp, check=True, timeout=5)


FIXTURE = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <string>
#include <vector>
#define ARTS_IMPORT
#define ARTS_EXPORT
#define check_size(T, size)
#define ArAssert(value, msg) assert(value)
#define ARTS_STANDALONE
#define ARTS_FORCEINLINE inline
#include "core/pointer.h"
using i32 = int32_t;
using u32 = uint32_t;
using i8 = int8_t;
using u8 = uint8_t;
using f32 = float;
using usize = size_t;
using isize = ptrdiff_t;
using b32 = bool;
class MetaClass;
char* arts_strdup(const char* str) { return strdup(str); }
void arts_free(char* ptr) { std::free(ptr); }

std::string lastPath;
std::vector<u8> disk;
bool failFlush;
struct Stream
{
    usize at = 0;
    isize Read(void* ptr, isize n)
    {
        if (usize(n) > disk.size() - at) return 0;
        std::memcpy(ptr, disk.data() + at, n);
        at += n;
        return n;
    }
    isize Write(const void* src, isize n)
    {
        const auto* p = static_cast<const u8*>(src);
        disk.insert(disk.end(), p, p + n);
        return n;
    }
    isize Flush() { return disk.size() - int(failFlush); }
};
Ptr<Stream> arts_fopen(const char* path, const char* mode)
{
    lastPath = path;
    if (*mode == 'w') disk.clear();
    return std::make_unique<Stream>();
}
struct mmInfoBase { char FilePath[128] {}; i32 Type = 1234; };
struct mmIODev
{
    i32 IoType, Device, Component;
    uint64_t IoidBits, State;
    i32 ReadBinary(Stream*);
    i32 WriteBinary(Stream*);
};
"""


CONFIG = r"""
mmCtrlCFG::~mmCtrlCFG() = default;
struct mmPlayerData
{
    char FileName[40] {};
    i32 Progress {};
    char* GetFileName();
    i32 GetCheckpointProgress(i32);
};
struct mmPlayerConfig : mmInfoBase
{
    i32 MyVersion = 18;
    mmGfxCFG Graphics {};
    mmAudioCFG Audio {};
    mmCtrlCFG Controls {};
    mmViewCFG ViewSettings {};
    i32 LoadBinary(char*);
    i32 SaveBinary(char*);
};
"""


TESTS = r"""
int main()
{
    mmPlayerData player;
    player.Progress = static_cast<i32>(0x80000001u);
    assert(player.GetFileName() == player.FileName);
    for (i32 index : {-1, 0, 31, 32})
        assert(player.GetCheckpointProgress(index) == 1);
    assert(!player.GetCheckpointProgress(1) && !player.GetCheckpointProgress(30));
    char name[] = "player0";
    mmPlayerConfig a, b;
    a.Controls.InputType = 4;
    a.Controls.PhysicsRealism = 0.75f;
    a.Controls.AutoReverseEnabled = 0x1234;
    a.Controls.DiscreteSteeringDelta = 2.25f;
    a.Graphics.Tex = 42;
    a.Controls.IODev[164].Component = 77;
    a.Controls.IODev[0].IoType = 19;
    a.ViewSettings.byte9 = 64;
    b.Controls.IODev[0].State = 333;
    assert(a.SaveBinary(name) && lastPath == "player0.cfg");
    assert(disk.size() == 2127 && disk[4] == 18 && disk[28] == 1 && disk[32] == 0);
    assert(disk[33] == 42 && disk[85] == 4 && disk[97] == 0x34 && disk[137] == 19);
    assert(disk[2113] == 77 && disk.back() == 64);
    assert(b.LoadBinary(name));
    assert(b.Controls.PhysicsRealism == 0.75f && b.Controls.DiscreteSteeringDelta == 2.25f);
    assert(b.Controls.IODev[164].Component == 77 && b.Controls.IODev[0].State == 333);
    auto original = disk;
    assert(b.SaveBinary(name) && disk == original);
    b.Graphics.Tex = 62;
    for (usize cut = 0; cut < original.size(); ++cut)
    {
        disk.assign(original.begin(), original.begin() + cut);
        assert(!b.LoadBinary(name) && b.Graphics.Tex == 62);
    }
    disk = original;
    disk[28] = 201;
    assert(!b.LoadBinary(name));
    disk = original;
    disk[4] = 17;
    assert(b.LoadBinary(name) && b.MyVersion == 17);
    failFlush = true;
    assert(!a.SaveBinary(name));
    failFlush = false;

    mmPlayerDirectory dir, restored;
    char first[] = "A", second[] = "B", third[] = "C", dirName[] = "drivers";
    assert(!dir.GetLastPlayer() && dir.GetNumPlayers() == 0);
    assert(dir.AddPlayer(first) && dir.AddPlayer(second) && !dir.AddPlayer(first));
    assert(!std::strcmp(dir.GetFileName(second), "player1"));
    dir.SetLastPlayer(first);
    assert(dir.RemovePlayer(first) && !std::strcmp(dir.GetLastPlayer(), second));
    assert(dir.AddPlayer(third) && !std::strcmp(dir.GetFileName(third), "player0"));
    dir.SetLastPlayer(second);
    std::strcpy(dir.FilePath, "profiles");
    assert(dir.SaveBinary(dirName) && lastPath == "profiles\\drivers.dir");
    assert(disk.size() == 248 && disk[0] == 4 && disk[4] == 2 && disk[8] == 'B' && disk[168] == 'B');
    const auto saved = disk;
    assert(restored.Load(dirName) && restored.GetNumPlayers() == 2);
    assert(!std::strcmp(restored.GetLastPlayer(), second));
    assert(!restored.GetPlayer(-1) && !restored.GetFileName(2));
    assert(restored.SaveBinary(dirName) && disk == saved);
    for (usize cut = 0; cut < saved.size(); ++cut)
    {
        disk.assign(saved.begin(), saved.begin() + cut);
        assert(!restored.LoadBinary(dirName) && restored.GetNumPlayers() == 2);
    }
    disk = saved;
    std::memset(disk.data() + 8, 65, 40);
    assert(!restored.LoadBinary(dirName));
    disk = saved;
    disk[4] = 19;
    assert(!restored.LoadBinary(dirName));
}
"""


if __name__ == "__main__":
    unittest.main()
