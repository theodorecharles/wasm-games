"""Offline round trips through the pinned Open1560 MiniParser and typed factories."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import field_types, road_info
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import field_types, road_info
    from test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "field_types"


class FieldTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "field type assembly"):
            field_types.generate("")
        with self.assertRaisesRegex(ValueError, "metadata declarations"):
            field_types.PORTS["data7/metatype.h"][1]("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned source and C++")
    def test_codecs(self):
        generated = field_types.generate((CODE / "game.asm").read_text())
        self.assertEqual(generated.count("template <> const MetaType* CreateMetaType_<"), 8)
        self.assertNotIn("CreateMetaType_<i16>", generated)
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            stage = Path(tmp)
            (stage / "data7").mkdir()
            for name, module in (("data7/metatype.h", field_types), ("data7/miniparser.cpp", road_info)):
                raw = (CODE / name).read_bytes()
                digest, transform = module.PORTS[name]
                self.assertEqual(digest, sha256(raw).hexdigest())
                (stage / name).write_text(transform(raw.decode()))
            shutil.copy(CODE / "data7/metadefine.h", stage / "data7")
            (stage / "types.cpp").write_text(generated)
            (stage / "checks.cpp").write_text(CHECKS)
            # Keep factories and calls in separate TUs. This also detects a
            # missing specialization declaration used by another engine class.
            command = [
                "c++", "-std=c++17", "-m32", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-I" + tmp, "-I" + str(CODE), "-I" + str(CODE / "data7"),
                "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                "-Dsprintf_s(dst,...)=snprintf(dst,sizeof(dst),__VA_ARGS__)",
                "-Dvsprintf_s(dst,...)=vsnprintf(dst,sizeof(dst),__VA_ARGS__)",
                "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                "types.cpp", "data7/miniparser.cpp", "checks.cpp", "-o", "fields",
            ]
            subprocess.run(command, cwd=tmp, env=dict(os.environ, TMPDIR=tmp), check=True, timeout=30)
            subprocess.run([str(stage / "fields")], cwd=tmp, check=True, timeout=5)


CHECKS = r"""
#include "data7/metadefine.h"
#include "data7/miniparser.h"
#include "vector7/vector2.h"
#include "vector7/vector4.h"
#include <cassert>
#include <cstdlib>
#include <limits>
#include <string>

char* arts_strdup(const char* value) { return ::strdup(value); }
void arts_free(void* value) { std::free(value); }
static i32 errors {};
void Errorf(const char*, ...) { ++errors; }

struct FieldStream final : MiniParser
{
    FieldStream() : MiniParser("field fixture") {}
    std::string bytes;
    usize index {};
    i32 RawGetCh() override { return index < bytes.size() ? u8(bytes[index++]) : -1; }
    void RawPutCh(i32 ch) override { bytes.push_back(char(ch)); }
};

template<class T>
void check(const T& expected, const std::string& token)
{
    MetaType* type = const_cast<MetaType*>(CreateMetaType<T>());
    assert(type == CreateMetaType_<T>() && type->SizeOf() == sizeof(T));
    assert(!type->New(-1));
    if (sizeof(T) > 1)
        assert(!type->New(std::numeric_limits<isize>::max()));
    auto* one = static_cast<T*>(type->New(0));
    auto* many = static_cast<T*>(type->New(4));
    assert(one && many);
    *one = expected;
    FieldStream saved;
    type->Save(&saved, one);
    assert(saved.bytes == token);
    FieldStream input;
    input.bytes = saved.bytes + " 42 ";
    type->Load(&input, &many[3]);
    assert(many[3] == expected);
    assert(input.IntVal() == 42 && input.GetErrorCount() == 0);
    type->Delete(one, 0);
    type->Delete(many, 4);
    type->Delete(nullptr, 0);
}
int main()
{
    check<Vector4>({1,-2,0.25f,3.5f}, "1 -2 0.25 3.5");
    check<Vector2>({-12.5f,42}, "-12.5 42");
    check<char>('A', "'A' ");
    check<char>(' ', "' ' ");
    check<char>(char(39), "''' ");
    check<char>(0, "0 ");
    check<i8>(-128, "-128 ");
    check<i8>(127, "127 ");
    check<u8>(255, "255 ");
    check<u16>(65535, "65535 ");
    check<u32>(0xFFFFFFFFu, "4294967295 ");
    check<i64>(std::numeric_limits<i64>::min(), "-9223372036854775808 ");
    check<i64>(std::numeric_limits<i64>::max(), "9223372036854775807 ");
    auto* type = const_cast<MetaType*>(CreateMetaType<Vector2>());
    FieldStream vector;
    Vector2 xy {1.234567f, 0.125f};
    type->Save(&vector, &xy);
    assert(vector.bytes == "1.235 0.125");
    assert(!errors);
    FieldStream malformed;
    malformed.bytes = "'a";
    malformed.NextToken();
    assert(errors == 1 && malformed.GetErrorCount() == 1 && malformed.NextToken() == 0);
}
"""

if __name__ == "__main__":
    unittest.main()
