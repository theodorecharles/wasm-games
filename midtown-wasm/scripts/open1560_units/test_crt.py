"""Run the ordered CRT route against the real standalone registry and codecs."""

from collections import Counter
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from open1560_units import crt, field_types, road_info, startup, vehicle_camera
    from open1560_units.test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from . import crt, field_types, road_info, startup, vehicle_camera
    from .test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class OrderedTests(unittest.TestCase):
    def test_invalid(self):
        with self.assertRaises(ValueError):
            crt.generate("")
        with self.assertRaises(ValueError):
            crt._header("")

    @unittest.skipUnless(ASM.is_file(), "requires supplied Open1560 source")
    def test_plan(self):
        assembly = ASM.read_text()
        plan = crt.plan(assembly)
        self.assertEqual([slot for slot, *_ in plan], list(range(1, 223)))
        self.assertEqual(Counter(kind for _, _, kind, _ in plan),
                         {"class": 118, "deferred": 36, "codec": 13, "literal": 33, "eager": 20, "no stores": 2})
        self.assertEqual({i: name for i, _, kind, name in plan if kind == "deferred"}, startup.CALLBACKS)
        self.assertEqual(len({name for _, _, kind, name in plan if kind == "class"}), 118)
        with self.assertRaises(ValueError):
            crt.plan(assembly.replace("___xc_z", "___xc_y"))

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires supplied engine and 32-bit compiler")
    def test_order_and_lifetime(self):
        assembly = ASM.read_text()
        classes, callbacks = [], []
        for i, _, kind, name in crt.plan(assembly):
            if kind == "class":
                classes.append(name)
            elif kind == "deferred":
                callbacks.append(f"void {name}() {{ observe({i}, {len(classes)}); }}")
        factories = []
        # Supply only registration records, never real gameplay objects.
        for name in reversed(classes):
            factories.append(f"""
static MetaClass reg{name} {{"{name}", 0, nullptr, nullptr, nullptr, &MetaClass::RootMetaClass}};
template<> MetaClass* GetMetaClass<{name}>() {{ return &reg{name}; }}
""")
        names = ", ".join('"' + name + '"' for name in classes)
        slots = ", ".join(map(str, sorted(startup.CALLBACKS)))
        short = vehicle_camera.generate(assembly)
        short = short[short.index("namespace {\nstruct SignedShortField"):short.index("BaseCamCS::BaseCamCS()")]
        cpp = (HOST + field_types.generate(assembly) + short + crt.generate(assembly) +
               "\n".join(factories) + CHECK.replace("@NAMES@", names).replace("@SLOTS@", slots) +
               "\n".join(callbacks))
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            (stage / "data7").mkdir()
            for path in ("metadefine.h", "metaclass.cpp", "metatype.cpp"):
                shutil.copy(CODE / "data7" / path, stage / "data7")
            for module, name in ((crt, "data7/metaclass.h"), (field_types, "data7/metatype.h"),
                                 (road_info, "data7/miniparser.cpp")):
                digest, transform = module.PORTS[name]
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                (stage / name).write_text(transform(raw.decode()))
            args = ["c++", "-std=c++17", "-m32", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                    "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                    "-I" + tmp, "-I" + str(CODE), "-I" + str(CODE / "data7"),
                    "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                    "-Dsprintf_s(dst,...)=snprintf(dst,sizeof(dst),__VA_ARGS__)",
                    "-Dvsprintf_s(dst,...)=vsnprintf(dst,sizeof(dst),__VA_ARGS__)",
                    "-Dstrcpy_s(dst,src)=strcpy(dst,src)", "-ffunction-sections", "-fdata-sections",
                    "-fsanitize=undefined", "-fno-sanitize-recover=all", "-Wl,--gc-sections",
                    "-x", "c++", "-", "-o", "crt"]
            subprocess.run(args, cwd=tmp, text=True, input=cpp, env=dict(os.environ, TMPDIR=tmp),
                           check=True, timeout=35)
            subprocess.run([str(stage / "crt")], cwd=tmp, check=True, timeout=5)


HOST = r"""
#include <cassert>
#include <cstdlib>
#include <string>
#undef ArAssert
#define ArAssert(condition, message) assert(condition)
char* arts_strdup(const char* value) { return ::strdup(value); }
void arts_free(void* value) { std::free(value); }
void Errorf(const char*, ...) { assert(false); }
#include "data7/metadeclare.h"
class Base;
template<> MetaClass* GetMetaClass<Base>();
#include "data7/metatype.cpp"
#include "data7/metaclass.cpp"
#include "data7/miniparser.cpp"
#include "vector7/vector3.cpp"
static MetaClass auxiliary {"Aux", 0, nullptr, nullptr, nullptr, &MetaClass::RootMetaClass};
"""

CHECK = r"""
static MetaClass second {"Aux2", 0, nullptr, nullptr, nullptr, &MetaClass::RootMetaClass};
[[noreturn]] void Quitf(const char*, ...) { throw 1; }

static const char* expected[] {@NAMES@};
static int position;
void observe(int order, int registered)
{
    static int slots[] {@SLOTS@};
    assert(position < 36 && slots[position++] == order);
    assert(MetaClass::NextSerial == 3 + registered);
    for (int j = 0; j < registered; ++j)
        assert(!strcmp(expected[j], MetaClass::ClassIndex[j + 3]->GetName()));
}

int main()
{
    auto& index = MetaClass::ClassIndex;
    assert(MetaClass::NextSerial == 121);
    assert(!strcmp(index[2]->GetName(), expected[117]));
    MetaClass* old = index[2];
    index[2] = index[3];
    try { GameStaticInit(); assert(false); }
    catch (int) { assert(position == 0 && MetaClass::NextSerial == 121); }
    index[2] = old;
    GameStaticInit();
    GameStaticInit();
    assert(position == 36 && MetaClass::NextSerial == 121);
    assert(index[0] == &MetaClass::RootMetaClass && index[1] == &auxiliary && index[2] == &second);
    MetaClass::FixupClasses();
    for (int j = 0; j < 118; ++j)
        assert(MetaClass::FindByName(expected[j]) == index[j + 3]);
    {
        MetaClass extra {"extra", 0, nullptr, nullptr, nullptr, &MetaClass::RootMetaClass};
        assert(MetaClass::NextSerial == 122 && index[121] == &extra);
    }
    assert(MetaClass::NextSerial == 121 && index[121] == nullptr);
}
"""


if __name__ == "__main__":
    unittest.main()
