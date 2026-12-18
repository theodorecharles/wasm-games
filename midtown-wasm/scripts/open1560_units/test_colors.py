"""Offline 32-bit tests with the pinned AGI declarations and original pixel readers."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

if __package__:
    from .colors import generate
else:
    from colors import generate

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

SOURCE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "colors"

# Supply only the scalar aliases, forward declarations and compiler macros
# needed by the real headers. No SDL, game launch or production PCH needed.
TYPES = """
#include <bit>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <cstring>
#define ARTS_IMPORT
#define ARTS_EXPORT
#define ARTS_FORCEINLINE inline
#define ARTS_RESTRICT __restrict
#define ARTS_HAS_BUILTIN(x) __has_builtin(x)
#define aconst const
#define check_size(type, size) static_assert(sizeof(type) == size)
using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
using i32 = int32_t;
using b32 = int32_t;
using f32 = float;
using f64 = double;
using usize = size_t;
namespace mem { using std::bit_cast; }
template<class T> class Rc;
template<class T> class RcOwner;
template<class T> class Owner;
class Vector3;
class Vector4;
class Stream;
"""

CHECKS = """
static void check(agiColorModel& model, u32 size, u32 packed, u32 mask, u32 average)
{
    assert(model.PixelSize == size);
    assert((model.GetMaskR() | model.GetMaskG() | model.GetMaskB() | model.GetMaskA()) == mask);
    const agiRgba color {0xe3, 0x91, 0x37, 0xa6};
    assert(model.GetColor(color) == packed && model.FindColor(color) == packed);
    assert(model.Filter(~0u, ~0u, ~0u, ~0u) == mask);
    assert(model.Filter(~0u, 0, ~0u, ~0u) == average);
    assert(model.Filter(packed, packed, packed, packed) == packed);
    alignas(4) u8 pixels[48];
    std::memset(pixels, 0x55, sizeof(pixels));
    agiSurfaceDesc desc {};
    desc.Surface = pixels;
    desc.Pitch = 16;
    model.SetPixel(&desc, 2, 1, packed);
    assert(model.GetPixel(&desc, 2, 1) == packed);
    for (unsigned i = 0; i < sizeof(pixels); ++i)
        if (i < 16 + 2 * size || i >= 16 + 3 * size) assert(pixels[i] == 0x55);
    desc.Surface = pixels + 32;
    desc.Pitch = -16;
    model.SetPixel(&desc, 1, 1, 0xabcdef12u);
    assert(model.GetPixel(&desc, 1, 1) == (size == 2 ? 0xef12u : 0xabcdef12u));
}

int main()
{
    check(ColorModelRGB555, 2, 0x7246, 0x7fff, 0x5ef7);
    check(ColorModelRGB555_Rev, 2, 0x1a5c, 0x7fff, 0x5ef7);
    check(ColorModelRGB565, 2, 0xe486, 0xffff, 0xbdf7);
    check(ColorModelRGB565_Rev, 2, 0x349c, 0xffff, 0xbdf7);
    check(ColorModelRGB888, 4, 0xe39137, 0xffffff, 0xbfbfbf);
    check(ColorModelRGB888_Rev, 4, 0x3791e3, 0xffffff, 0xbfbfbf);
    check(ColorModelRGBA5551, 2, 0xf246, 0xffff, 0x5ef7);
    check(ColorModelRGBA4444, 2, 0xae93, 0xffff, 0xbbbb);
    check(ColorModelARGB, 4, 0xa6e39137, ~0u, 0xbfbfbfbf);
    check(ColorModelABGR, 4, 0xa63791e3, ~0u, 0xbfbfbfbf);
    assert(ColorModelRGBA5551.GetColor({0, 0, 0, 127}) == 0);
    assert(ColorModelRGBA5551.GetColor({0, 0, 0, 128}) == 0x8000);

    agiColorModel8 indexed(&agiPal);
    assert(indexed.PixelSize == 1 && indexed.BitCountR == 8 && indexed.BitCountG == 0);
    assert(indexed.BitCountB == 8 && !indexed.BitCountA);
    assert(indexed.ShiftR == 8 && indexed.ShiftG == 8 && indexed.ShiftB == 16 && !indexed.ShiftA);
    assert(agiPal.ColorCount == 1 && agiPal.ChangeCount == 1 && agiPal.Colors[0] == 0);
    assert(indexed.GetColor({0, 0, 0, 0}) == 1 && agiPal.Colors[1] == 0xff000000);
    assert(indexed.GetColor({0, 0, 0, 255}) == 1 && agiPal.ChangeCount == 2);
    assert(indexed.FindColor({0, 0, 0, 255}) == 0);
    assert(indexed.GetColor({8, 32, 12, 0}) == 2 && agiPal.Colors[2] == 0xff0c2008);
    assert(indexed.GetColor({4, 16, 6, 7}) == 3);
    assert(indexed.Filter(0, 1, 2, 2) == 3 && agiPal.ColorCount == 4);
    assert(indexed.FindColor({6, 24, 9, 255}) == 2); // first of two equal distances
    agiPal.Kill();
    assert(agiPal.ChangeCount == 5 && agiPal.ColorCount == 1);
    assert(agiPal.field_400 == 1 && agiPal.field_404 == 1);
    for (u32 value : agiPal.Colors) assert(value == 0);
    for (u32 i = 1; i < 256; ++i)
        assert(indexed.GetColor({static_cast<u8>(i), 0, 0, 255}) == i);
    assert(indexed.GetColor({99, 3, 1, 12}) == 99);
    assert(agiPal.ColorCount == 256 && agiPal.ChangeCount == 260);
}
"""


class Colors(unittest.TestCase):
    def test_source_guard(self):
        with self.assertRaises(ValueError):
            generate("not the pinned color routines")

    def test_models(self):
        body = generate((SOURCE / "game.asm").read_text())
        readers = ""
        for filename, method in (("cmodel8.cpp", "agiColorModel8"), ("cmodelx.cpp", "agiColorModelARGB")):
            text = (SOURCE / "agi" / filename).read_text()
            readers += text[text.index("u32 " + method + "::GetPixel"):] + "\n"
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as folder:
            exe = Path(folder) / "colors"
            subprocess.run(["c++", "-m32", "-std=c++20", "-Wall", "-Wextra", "-I", SOURCE,
                            "-x", "c++", "-", "-o", exe], check=True,
                           env=dict(os.environ, TMPDIR=folder), input=TYPES + body + readers + CHECKS,
                           text=True, timeout=30)
            subprocess.run([exe], timeout=5, check=True, cwd=folder)


if __name__ == "__main__":
    unittest.main()
