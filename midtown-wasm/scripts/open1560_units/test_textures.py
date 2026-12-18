"""Exercise the generated row and DDS arithmetic without media or decoder substitutes."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import textures
else:
    import textures

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

SOURCE = ENGINE_ROOT / "code/midtown"
JPEG_SYSROOT = Path(os.environ.get("MM1_JPEG_SYSROOT",
    Path.home() / "Development/wasm-games/idtech4-wasm/.work/emscripten-cache-6.0.6/sysroot"))
SCRATCH = TEST_ROOT / "textures"

CHECKS = r'''
#include <cassert>
#include <array>

int main()
{
    i32 start = 0, count = 0;
    assert(ddsRegion(8, 8, 8, 3, 0, 192, start, count) && start == 128 && count == 64);
    // The descriptor already names level two. Skip 16x16 and 8x8.
    assert(ddsRegion(4, 4, 16, 3, 2, 810, start, count) && start == 768 && count == 42);
    assert(!ddsRegion(4, 4, 16, 3, 2, 799, start, count));
    assert(!ddsRegion(4, 4, 16, 3, -1, 810, start, count));
    assert(!ddsRegion(4, 4, 16, 3, 32, 810, start, count));
    assert(!ddsRegion(0xffffffff, 0xffffffff, 32, 3, 0, 2147483647, start, count));
    assert(!ddsRegion(2, 2, 0, 0, 0, 200, start, count));
    assert(!ddsRegion(2, 2, 8, 0, 0, -1, start, count));
    // 8x8 indexed storage with one skipped 16x16 level. Count=5 uploads
    // 64 + 16 + 4 bytes. A valid first level alone is insufficient.
    assert(!ddsRegion(8, 8, 8, 5, 1, 128 + 256 + 64, start, count));
    assert(!ddsRegion(8, 8, 8, 5, 1, 128 + 256 + 83, start, count));
    assert(ddsRegion(8, 8, 8, 5, 1, 128 + 256 + 84, start, count));
    assert(start == 384 && count == 84);
    // Non-power-of-two input has the same rounded-down software mip size.
    assert(ddsRegion(9, 8, 8, 5, 0, 128 + 84, start, count));
    assert(!ddsRegion(9, 8, 8, 5, 0, 128 + 83, start, count));
    // Seven 256x256 software levels, including the last 4x4 read.
    assert(ddsRegion(256, 256, 8, 9, 0, 128 + 87376, start, count));
    assert(!ddsRegion(256, 256, 8, 9, 0, 128 + 87375, start, count));

    std::array<u8, 96 * 8> font {};
    font[('A' - 32) * 8] = 0x81;
    font[('A' - 32) * 8 + 7] = 0x40;
    for (u32 bytes : {1u, 2u})
    {
        std::array<u8, 8 * 10 * 2 + 2> pixels;
        pixels.fill(0x5a);
        annotate(pixels.data() + 1, 10, 8, 8 * bytes, "AAA", font.data());
        for (u32 i = 0; i < 80 * bytes; ++i)
        {
            const u32 pos = i / bytes;
            const bool set = pos == 0 || pos == 7 || pos == 8 || pos == 71 || pos == 79;
            assert(pixels[i + 1] == (set ? 255 : 0));
        }
        assert(pixels[0] == 0x5a && pixels[80 * bytes + 1] == 0x5a);
    }

    // Synthetic RGB scanlines. Check bottom-up storage and the two fixed
    // point paths independently of any mmdjpeg implementation.
    const u8 rgb[2][6] = {{255,0,0, 0,255,0}, {0,0,255, 255,255,255}};
    u8 temp[12] {};
    u16 dest[10] {};
    int row = 0;
    auto read = [&](u8* out) {
        assert(row < 2);
        std::memcpy(out, rgb[row++], 6);
        return true;
    };
    assert(rescaleRows(2, 2, 2, 2, reinterpret_cast<u8*>(dest), temp, read));
    assert(row == 2 && dest[0] == 0x001f && dest[1] == 0xffff);
    assert(dest[2] == 0xf800 && dest[3] == 0x07e0 && dest[4] == 0);
    row = 0;
    assert(rescaleRows(2, 2, 3, 3, reinterpret_cast<u8*>(dest), temp, read));
    assert(row == 2 && dest[0] == 0x001f && dest[2] == 0xffff);
    assert(dest[4] == 0x7bef && dest[6] == 0xf800 && dest[8] == 0x07e0 && dest[9] == 0);
    assert(jpegStep(3, 2) == 65535 && jpegStep(2, 3) == 16383);
    assert(!rescaleRows(2, 2, 3, 3, reinterpret_cast<u8*>(dest), temp, [](u8*) { return false; }));
}
'''


class TextureUnit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assembly = (SOURCE / "game.asm").read_text()

    def test_source_guards(self):
        cpp = textures.generate(self.assembly)
        for signature in ("agiTexSheet::Kill()", "agiPipeline::GetTexLut(", "agiSurfaceDesc::Load(",
                          "agiSurfaceDesc::Reload(", "void RescaleJpeg("):
            self.assertEqual(cpp.count(signature), 1)
        for before, after in (("cmp dword ptr [ebp+0Ch], 20534444h", "cmp dword ptr [ebp+0Ch], 0"),
                              ("?TEXSHEET@@3VagiTexSheet@@A db 12", "?TEXSHEET@@3VagiTexSheet@@A db 8"),
                              ("asc_65713C db '%s/%s.jpg'", "asc_65713C db '%s/%s.jpeg'")):
            with self.assertRaises(ValueError):
                textures.generate(self.assembly.replace(before, after))

    @unittest.skipUnless((JPEG_SYSROOT / "include/jpeglib.h").is_file() and shutil.which("clang++"),
                         "Optional matching WASM JPEG SDK and clang++ required")
    def test_public_ijg_interface(self):
        # Use the same public WASM header and real decoder code, with no
        # replacement codec or source files. The coordinator owns linkage.
        source = """#include <algorithm>
#include <cstdio>
#include <cstring>
#include <type_traits>
#include <setjmp.h>
#include <jpeglib.h>
#include "core/primitives.h"
#include "core/pointer.h"
""" + textures._PIXELS + textures._SURFACES.split("bool readJpeg(", 1)[0]
        subprocess.run(["clang++", "-std=c++17", "-x", "c++", "-fsyntax-only",
                        "--target=wasm32-unknown-emscripten", f"--sysroot={JPEG_SYSROOT}",
                        "-nostdinc++", "-isystem", JPEG_SYSROOT / "include/c++/v1",
                        "-isystem", JPEG_SYSROOT / "include", "-DARTS_STANDALONE",
                        "-DARTS_FORCEINLINE=inline", "-DMM1_HAVE_JPEG", "-I", SOURCE, "-"],
                       text=True, input=source, check=True)

    def test_generated_math(self):
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as folder:
            code = Path(folder) / "check.cpp"
            binary = Path(folder) / "check"
            code.write_text('#include <algorithm>\n#include <cstring>\n#include "core/primitives.h"\n'
                            + textures._PIXELS + CHECKS)
            subprocess.run(["g++", "-std=c++17", "-m32", "-DARTS_STANDALONE", "-DARTS_FORCEINLINE=inline", "-I", SOURCE, "-Wall",
                            "-Wextra", "-Werror", code, "-o", binary], check=True)
            subprocess.run([binary], check=True)


if __name__ == "__main__":
    unittest.main()
