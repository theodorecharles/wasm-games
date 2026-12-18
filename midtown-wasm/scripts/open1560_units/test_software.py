"""Small synthetic checks using only local Open1560 headers and generated code."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from .software import PORTS, generate
else:
    from software import PORTS, generate

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "software"


class SoftwareTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            generate("?swInit@@YAXXZ PROC PUBLIC")
        for path, (digest, patch) in PORTS.items():
            with self.assertRaises(ValueError):
                patch("")
            if (CODE / path).is_file():
                source = (CODE / path).read_bytes()
                self.assertEqual(hashlib.sha256(source).hexdigest(), digest)
                self.assertNotEqual(patch(source.decode()), source.decode())

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_software(self):
        cpp = generate((CODE / "game.asm").read_text())
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            run = Path(tmp) / "test"
            for path, (_, patch) in PORTS.items():
                target = Path(tmp) / path
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_text(patch((CODE / path).read_text()))
            subprocess.run(["c++", "-std=c++17", "-ffp-contract=off", "-DARTS_STANDALONE",
                            "-DARTS_TARGET_BUILD=1560", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                            "-I" + tmp, "-I" + str(CODE / "agisw"), "-I" + str(CODE), "-I" + str(ROOT / "vendor/hedley"), "-I" + str(ROOT / "vendor/mem"),
                            "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-x", "c++", "-", "-o", str(run)],
                           cwd=tmp, env=dict(os.environ, TMPDIR=tmp), input=cpp + CHECKS, text=True, check=True, timeout=25)
            subprocess.run([str(run)], cwd=tmp, check=True, timeout=5)


CHECKS = r"""
#include <cassert>
i32 swIsInterlaced {};
u32 swActualScreenStride {}, swScreenStride {};
void* swScreen {};
i32 swFbWidth {}, swFbHeight {}, swRedMask {}, swBytesPerPixel {}, debugTri {};
u16* swDepthBuffer {};
agiRendState agiCurState {};
#include "agisw/swrend.cpp"
#include "agisw/swrsys.cpp"
#include "agisw/swtexdef.cpp"

static void checkScan()
{
    u16 screen[8][10] {};
    swFbWidth = swFbHeight = 8;
    swBytesPerPixel = 2;
    swActualScreenStride = sizeof(screen[0]);
    swScreen = screen;
    swRedMask = 0xF800;
    swSetInterlace(0);
    swInit();
    assert(swDepthBuffer && swPixelSizeShift == 1 && swFindColor == swFindColor565);
    assert(agiCurState.GetSoftwareRendering());
    agiScreenVtx a {1, 1, 0.25f, 1}, b {6, 1, 0.50f, 1}, c {1, 6, 0.75f, 1};
    swProject(0, a);
    swProject(1, b);
    swProject(2, c);
    agiCurState.SetCullMode(agiCullMode::CW);
    assert(!swVisible(3));
    agiCurState.SetCullMode(agiCullMode::CCW);
    assert(swVisible(3) && swArea == 25);
    swSurface& surface = swSurfaces[0];
    swActive = &surface;
    swSurfaceCount = 1;
    surface.setup = __setupNone;
    surface.span = __spanLinear;
    surface.emit = __emitSolid;
    surface.color = 0xFFE0FFE0;
    swAddEdge(0, 1);
    swAddEdge(1, 2);
    swAddEdge(2, 0);
    assert(surface.counts[0] == 1 && surface.counts[1] == 1);
    swScanSurfaces();
    assert(swEdgeCount == 0 && swSurfaceCount == 0 && debugTri == 1);
    for (i32 y = 0; y < 8; ++y)
        for (i32 x = 0; x < 10; ++x)
            assert(screen[y][x] == ((x >= 1 && y >= 1 && x + y < 7) ? 0xFFE0 : 0));
    agiScreenVtx clipped[6] {};
    assert(swPolygonCorner(clipped, 6) == 5);
    clipped[2].z = 0.75f;
    assert(swPolygonCorner(clipped, 6) == 3);
    clipped[2].z = 0;
    clipped[0].z = 1;
    assert(swPolygonCorner(clipped, 6) == 0);
    swPlane plane(a, b, c);
    plane.fixed(0, 1, 0, 65536.0 * 5, surface.value.u, surface.dx.u, surface.dy.u);
    assert(surface.value.u == 32767 && surface.dx.u == 65535 && surface.dy.u == 0);
    plane.fixed(0, 0, 1, 65536.0 * 5, surface.value.v, surface.dx.v, surface.dy.v);
    assert(surface.value.v == 32767 && surface.dx.v == 0 && surface.dy.v == 65535);
    assert(swMeanColor(0xFF040404, 0xFFFF0000, 0xFF00FF00, 0xFF0000FF) == 0xFF404040);
    swRedMask = 0;
    swInit();
    assert(swFindColor == swFindColor555 && swRedMask == 0x7C00);
    swKill();
    assert(!swDepthBuffer && !agiCurState.GetSoftwareRendering());
}

static void checkTextures()
{
    alignas(8) u16 line[48] {};
    u16 depths[48] {};
    u8 texture[256*256] {};
    u16 lut[256] {};
    u8 pattern[8] {1, 0, 0, 0, 1, 0, 0, 0};
    texture[0] = 0;
    texture[1] = 1;
    texture[2] = 2;
    texture[3] = 3;
    lut[0] = 0xF000;
    lut[1] = 0x2020;
    lut[2] = 0x3030;
    lut[3] = 0x4040;
    swr_src = texture;
    swCurrentLut = lut;
    swStippleTest = pattern;
    swr_color = 0xFFFF;
    swClampAdd = swClampAdd565;
    swr_texmask = 1;
    swr_texshift = 1;
    swr_du = 65536;
    swr_dv = 0;
    swr_dz = 0;
    swr_z = 64 << 11;
    const auto prepare = [&]() {
        std::fill_n(line, 48, 0x0);
        std::fill_n(depths, 48, 0xFFFF);
        swr_zb = depths;
        swr_dest = line;
        swr_u = 0;
        swr_v = 0;
    };
    prepare();
    depths[0] = 32;
    swCurrentEmitterSet.emitters[3 * 8](4);
    assert(depths[0] == 32 && depths[1] == 64 && depths[2] == 64);
    assert(line[0] == 0 && line[1] == lut[1] && line[2] == lut[0] && line[3] == lut[1]);
    assert(swr_zb == depths + 4 && swr_dest == line + 4 && swr_u == 4 * 65536);
    prepare();
    swCurrentEmitterSet.emitters[(3 | 8) * 8](4);
    assert(depths[0] == 65535 && depths[1] == 64 && !line[0] && line[1] == lut[1]);
    prepare();
    swCurrentEmitterSet.emitters[(3 | 16) * 8](4);
    assert(depths[0] == 64 && depths[1] == 64 && !line[0]);
    prepare();
    swr_v = 65536;
    swr_u = -65536;
    swCurrentEmitterSet.emitters[(128 | 256) * 8](4);
    assert(line[0] == lut[2] && line[1] == lut[2] && line[2] == lut[3] && line[3] == lut[3]);
    prepare();
    swCurrentEmitterSet.emitters[4 * 8](4);
    assert(line[0] == lut[0] && !line[1] && line[2] == lut[0] && !line[3]);
    prepare();
    swSurface surface {};
    surface.emit = swCurrentEmitterSet.emitters[2 * 8];
    surface.value.z = 32 << 11;
    surface.dx.z = swr_dz = 1 << 11;
    surface.value.w = 1;
    surface.dx.u = swr_du;
    __spanPerspXYZwrite(&surface, 33);
    assert(swr_dest == line + 33 && swr_zb == depths);
    for (int i = 0; i < 33; ++i)
        assert(line[i] == lut[i & 1] && depths[i] == 32 + i);
    assert(line[33] == 0 && depths[33] == 65535);
    // Three pixels with changing z, signed coordinates, and parabolic
    // derivatives exercise every original table slot on bounded buffers.
    swr_ddu = 1024;
    swr_ddv = 512;
    for (u32 i = 0; i < 4096; ++i)
    {
        prepare();
        swr_u = -65536;
        swr_v = 65536;
        swr_texshift = 1 + i % 8;
        swr_texmask = (1 << swr_texshift) - 1;
        swCurrentEmitterSet.emitters[i](3);
        assert(swr_dest == line + 3 && swr_zb == depths + ((i & 8) ? 3 : 0));
        assert(!line[3] && depths[3] == 65535);
    }
}


int main()
{
    agiConeCounts[0] = 2;
    agiConeCounts[1] = 32;
    agiBeginCones();
    assert(!agiConeCounts[0] && !agiConeCounts[1]);
    checkScan();
    checkTextures();
    for (u32 i = 0; i < 256; ++i)
    {
        const u32 c = i * 0x010101;
        const u32 p555 = (i >> 3) * 0x421;
        const u32 p565 = (i >> 3) * 0x801 + (i >> 2) * 32;
        assert(swFindColor555(c) == p555 * 0x10001);
        assert(swFindColor565(c) == p565 * 0x10001);
    }
    assert(swFindColor555(0xFFFF0000) == 0x7C007C00);
    assert(swFindColor565(0xFF00FF00) == 0x07E007E0);
    assert(swFindColor565(0xFF0000FF) == 0x001F001F);
    assert(swClampAddColor565(0x404080) == 0x73DF);
    assert(swClampAddColor555(0x808080) == 0x7BDF);
    swr_color = 0xFFFF;
    assert(swClampAdd555(0x7C00, 0x0800) == 0x7C00);
    assert(swClampAdd565(0x07E0, 0x0040) == 0x07E0);
    assert(swClampAdd565(0x001F, 0x0001) == 0x001F);
    u16 pixels[10][12] {};
    swScreen = pixels;
    swActualScreenStride = sizeof(pixels[0]);
    for (i32 interlace = 0; interlace <= 1; ++interlace)
    {
        swSetInterlace(interlace);
        assert(swScreenStride == (sizeof(pixels[0]) << interlace));
        assert(swYBias == (interlace ? 24576.0f : 12288.0f));
        for (i32 y = 0; y < 10; ++y)
        for (i32 x = 0; x < 10; ++x)
        {
            std::memset(pixels, 0, sizeof(pixels));
            swLineInt(4, 4, x, y, 0xABCDEF);
            assert(pixels[4][4] == 0xCDEF);
            assert(pixels[(y >> interlace) << interlace][x] == 0xCDEF);
            i32 count = 0;
            for (i32 j = 0; j < 10; ++j)
            for (i32 i = 0; i < 12; ++i)
                if (pixels[j][i])
                {
                    ++count;
                    assert(i < 10 && (!interlace || !(j & 1)));
                }
            assert(count == 1 + std::max(std::abs(x - 4), std::abs((y >> interlace) - (4 >> interlace))));
        }
    }
}
"""

if __name__ == "__main__":
    unittest.main()
