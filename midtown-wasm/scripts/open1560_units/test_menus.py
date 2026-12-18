"""Offline contracts for the supplied Open1560 menu and save-path code."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import menus
else:
    import menus

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "menus"


class GuardTests(unittest.TestCase):
    def test_reject_incomplete_source(self):
        with self.assertRaises(ValueError):
            menus.generate("?Reset@mmInterface@@UAEXXZ PROC PUBLIC")
        for _, patch in menus.PORTS.values():
            with self.assertRaises(ValueError):
                patch("")


@unittest.skipUnless((CODE / "game.asm").is_file(), "requires the pinned Open1560 source")
class MenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asm = (CODE / "game.asm").read_text()
        cls.cpp = menus.generate(cls.asm)

    def test_sources(self):
        for path, (digest, patch) in menus.PORTS.items():
            source = (CODE / path).read_bytes()
            self.assertEqual(hashlib.sha256(source).hexdigest(), digest)
            result = patch(source.decode())
            self.assertNotEqual(result, source.decode())
            with self.assertRaises(ValueError):
                patch(result)
        for path in menus.SOURCES:
            self.assertTrue((CODE / path).is_file())
        self.assertNotIn("$asc_", self.cpp)
        self.assertNotIn("mmInterface::mmInterface(", self.cpp)
        self.assertNotIn("mmTextNode::Init(", self.cpp)
        self.assertIn("mmTextNode::Init(", (CODE / "mmeffects/mmtext.cpp").read_text())

    def test_loader_and_menu_ids(self):
        def routine(symbol):
            return self.asm.split(symbol + " PROC PUBLIC\n", 1)[1].split(symbol + " ENDP", 1)[0]

        loader = routine("??0mmLoader@@QAE@XZ")
        fonts = re.findall(r"push ([0-9A-F]+h)\n    call \?AngelReadString", loader)
        self.assertEqual([int(s[:-1], 16) for s in fonts],
                         list(map(int, re.findall(r"LOC_STRING\(MM_IDS_(\d+)\)", self.cpp))))
        for label in re.findall(r"push offset (asc_\w+)\n    call \?GetBitmap", loader):
            literal = re.search(rf"^{label} db '([^']+)'", self.asm, re.M)[1]
            self.assertIn(f'GetBitmap("{literal}"', self.cpp)
        show = routine("?ShowMain@mmInterface@@QAEXH@Z")
        ids = dict(re.findall(r"^\s*(ID[DM]_\w+) = (\d+),", (CODE / "mmwidget/menu.h").read_text(), re.M))
        actual = sorted(int(ids[name]) for name in re.findall(r"MenuMgr\(\)->Switch\((\w+)\)", self.cpp))
        expected = sorted(int(s[:-1], 16) if s.endswith("h") else int(s)
                          for s in re.findall(r"push (\w+)\n    call \?Switch@MenuManager", show))
        self.assertEqual(actual, expected)
        self.assertEqual(len(expected), 4)
        self.assertEqual(self.cpp.count("mmText::DeleteFont("),
                         routine("??1MenuManager@@UAE@XZ").count("call ?DeleteFont@mmText")
                         + routine("??1mmLoader@@UAE@XZ").count("call ?DeleteFont@mmText"))

    def test_record_array_and_widget_dispatch(self):
        dtor = self.asm.split("??1mmMiscData@@UAE@XZ PROC PUBLIC\n", 1)[1].split(
            "??1mmMiscData@@UAE@XZ ENDP", 1)[0]
        groups = re.findall(r"push 3Ch\n    lea \w+, \[esi\+(\w+)h\]\n    push 108h", dtor)
        self.assertEqual([int(offset, 16) for offset in groups],
                         [0x88 + i * 60 * 0x108 for i in reversed(range(6))])
        self.assertIn("mmRecord records_[6][60]", menus.PORTS["mmcityinfo/miscdata.h"][1](
            (CODE / "mmcityinfo/miscdata.h").read_text()))
        widget = self.asm.split("??_7uiWidget@@6B@ dd offset ", 1)[1].splitlines()
        for offset, method in ((0x44, "TurnOn"), (0x48, "TurnOff"), (0x58, "Switch")):
            self.assertIn(f"?{method}@uiWidget@@", widget[offset // 4])
        self.assertIn("previous_->TurnOn();", self.cpp)
        self.assertIn("previous_->TurnOff();", self.cpp)
        self.assertIn("GetActiveWidget()->Switch(true);", self.cpp)

    @unittest.skipUnless(shutil.which("c++"), "requires a native C++ compiler")
    def test_original_save_names(self):
        source = '#include "data7/str.h"\n#include "localize/localize.h"\n' + menus.SAVE_NAME + TEST_NAMES
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            exe = Path(tmp) / "names"
            subprocess.run(["c++", "-std=c++17", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                            "-include", "cstring", "-include", "string", "-include", "string_view",
                            "-include", str(CODE / "arts_pch.h"), "-I" + str(CODE),
                            "-I" + str(ROOT / "vendor/hedley"), "-I" + str(ROOT / "vendor/mem"),
                            "-x", "c++", "-", "-o", str(exe)], input=source, text=True,
                           env=dict(os.environ, TMPDIR=tmp), cwd=tmp, check=True, timeout=20)
            subprocess.run([str(exe)], cwd=tmp, check=True, timeout=5)


TEST_NAMES = r"""
#include <cassert>

int main()
{
    string output;
    auto check = [&](const char* name, i32 index, const char* expected) {
        output.SaveName(name, index, "a|b", ".x|.y");
        assert(std::strcmp(output.get(), expected) == 0);
    };
    check("z", 0, "a/z.x");
    check("z", 1, "a/z.0001.x");
    check("z.x", 9999, "a/z.9999.x");
    check("z.y", 10000, "a/z.y");
    check("z.Y", -1, "a/z.Y.x");
    check("d\\f\\z.old", 2, "d\\f/z.0002.old.x");
    check("d/f.z.x", 0, "a/d/f.z.x");
    check(".x", 9, "a/.0009.x");
    check("", 0, "a/.x");
    const std::string long_name(300, 'a');
    check(long_name.c_str(), 88, ("a/" + long_name + ".0088.x").c_str());
    check("a", 0, "a/a.x");
    output.SaveName("z", 0, "a|b", "|.x");
    assert(!std::strcmp(output.get(), "a/z"));
    string split("a||c|");
    assert(split.NumSubStrings() == 4);
    assert(!std::strcmp(split.SubString(3).get(), "c"));
    for (i32 index : {-1, 0, 2, 4, 5})
        assert(*split.SubString(index).get() == '\0');
    string names;
    std::string expected;
    for (int item = 0; item < 127; ++item)
    {
        if (item)
        {
            names += '|';
            expected += '|';
        }
        names += "vehicle";
        expected += "vehicle";
        assert(!std::strcmp(names.get(), expected.c_str()));
    }
    assert(names.NumSubStrings() == 127);
    names += '\0';
    assert(!std::strcmp(names.get(), expected.c_str()));
    string kept(static_cast<string&&>(names));
    names += 'x';
    assert(!std::strcmp(kept.get(), expected.c_str()) && !std::strcmp(names.get(), "x"));
}
"""

if __name__ == "__main__":
    unittest.main()
