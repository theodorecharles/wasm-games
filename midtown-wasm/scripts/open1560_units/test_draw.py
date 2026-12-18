"""Offline 32-bit checks for the original Open1560 primitive path."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import draw, projection, rotate, views
else:
    import draw
    import projection
    import rotate
    import views

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"
SCRATCH = TEST_ROOT / "draw"


class DrawTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            draw.generate("?DrawBegin@@ PROC PUBLIC")
        with self.assertRaises(ValueError):
            draw.PORTS["dyna7/gfx.h"][1]("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_primitives(self):
        assembly = (CODE / "game.asm").read_text()
        cpp = ('#undef arts_strtok\n#include "wasm_strings.h"\n' + draw.generate(assembly)
               + projection.generate(assembly) + rotate.generate(assembly))
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            run = Path(tmp) / "check"
            for directory in ("agi", "agirend"):
                (Path(tmp) / directory).mkdir()
                for header in (CODE / directory).glob("*.h"):
                    shutil.copyfile(header, Path(tmp) / directory / header.name)
            for path, (digest, patch) in {**draw.PORTS, **projection.PORTS, **views.PORTS}.items():
                data = (CODE / path).read_bytes()
                self.assertEqual(sha256(data).hexdigest(), digest)
                target = Path(tmp) / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(patch(data.decode()))
            # Access control is relaxed here only to inspect the private static
            # AddSurface results. No renderer, window or live pipeline is needed.
            subprocess.run(["c++", "-std=c++17", "-m32", "-fno-access-control", "-ffp-contract=off",
                            "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-include", "cstring",
                            "-include", str(CODE / "arts_pch.h"), "-I" + tmp, "-I" + str(PORT), "-I" + str(CODE),
                            "-I" + str(ROOT / "vendor/hedley"), "-I" + str(ROOT / "vendor/mem"),
                            "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                            "-x", "c++", "-", "-o", str(run)], cwd=tmp, env=dict(os.environ, TMPDIR=tmp),
                           input=cpp + CHECKS, text=True, check=True, timeout=25)
            subprocess.run([str(run)], cwd=tmp, check=True, timeout=5)
            for case, error in (("invalid", "AddSurface(0,2,3,0) invalid."), ("limit", "heap limit exceeded")):
                result = subprocess.run([str(run), case], cwd=tmp, timeout=5, capture_output=True, text=True)
                self.assertEqual(result.returncode, 1)
                self.assertIn(error, result.stderr)


CHECKS = r'''
#include "data7/quitf.cpp"
#include <cassert>
#include <cstdio>
#include <limits>

agiStats STATS {};
i32 NoClip {};
i32 agiSurfRenderer::SurfaceCount {}, agiSurfRenderer::VertexCount {};
void (*Printer)(i32, const char*, std::va_list) =
    [](i32, const char* format, std::va_list args) { std::vfprintf(stderr, format, args); };


agiRendState agiCurState {};
agiCardState agiCurCardState {};

// Capture the exact calls and winding emitted by the generated helpers.
struct Calls
{
    i32 count {};
    i32 shapes[8][4] {};
    void Quad(i32 a, i32 b, i32 c, i32 d)
    {
        assert(count < 8);
        i32* row = shapes[count++];
        row[0] = a;
        row[1] = b;
        row[2] = c;
        row[3] = d;
    }
    void Triangle(i32 a, i32 b, i32 c) { Quad(a, b, c, 0); }
    void Line(i32 a, i32 b) { Quad(a, b, 0, 0); }
    void check(i32 index, i32 a, i32 b, i32 c, i32 d)
    {
        assert(index < count);
        const auto& row = shapes[index];
        assert(row[0] == a && row[1] == b && row[2] == c && row[3] == d);
    }
};

template<class Def> struct Slots
{
    Def* value;
    Def** GetDef(i32 index)
    {
        assert(index == 1);
        return &value;
    }
};

void testRaster()
{
    assert(twiddle == 3 && aa_expansion == -1);
    Calls calls;
    agiPatch p {};
    p.texture = p.material = 1;
    p.options = 0xC2;
    agiSurface tri {&p, 1, 2, 3, 0, 0};
    agiSurface quad {&p, 4, 5, 6, 7, 0};
    agiSurface line {nullptr, 8, 9, 0, 0, 0};
    agiSurface card {nullptr, 10, 0, 0, 0, 0};
    drawSurface(calls, tri, polygonState(tri));
    drawSurface(calls, quad, polygonState(quad));
    drawSurface(calls, line, polygonState(line));
    drawSurface(calls, card, polygonState(card));
    calls.check(0, 1, 2, 3, 0);
    calls.check(1, 3, 2, 1, 0);
    calls.check(2, 4, 5, 6, 7);
    calls.check(3, 7, 6, 5, 4);
    calls.check(4, 8, 9, 0, 0);
    calls.check(5, 10, 13, 12, 11);
    p.options |= 16;
    drawSurface(calls, tri, polygonState(tri));
    assert(calls.count == 7);

    alignas(agiTexDef) unsigned char texture[sizeof(agiTexDef)];
    alignas(agiMtlDef) unsigned char material[sizeof(agiMtlDef)];
    Slots<agiTexDef> textures {reinterpret_cast<agiTexDef*>(texture)};
    Slots<agiMtlDef> materials {reinterpret_cast<agiMtlDef*>(material)};
    agiCurState.SetDrawMode(agiDrawTextured);
    applySurface(tri, polygonState(tri), textures, materials);
    assert(agiCurState.GetMtl() == materials.value && agiCurState.GetTexture() == textures.value);
    assert(agiCurState.GetZEnable() && !agiCurState.GetZWrite() && agiCurState.GetAlphaEnable());
    assert(agiCurState.GetBlendSet() == agiBlendSet::SrcAlpha_One);
    agiCurState.SetDrawMode(agiDrawDepth);
    applySurface(tri, polygonState(tri), textures, materials);
    assert(!agiCurState.GetMtl() && !agiCurState.GetTexture());
    assert(!agiCurState.GetZEnable() && !agiCurState.GetZWrite() && agiCurState.GetAlphaEnable());
    agiCurState.SetDrawMode(agiDrawSolid);
    agiCurCardState.flag31 = 1;
    card.patch = textures.value;
    applySurface(card, polygonState(card), textures, materials);
    assert(agiCurState.GetTexture() == textures.value && agiCurState.GetZWrite() && !agiCurState.GetZEnable());
    agiCurState.SetZFunc(agiCmpFunc::Always);
    applySurface(card, polygonState(card), textures, materials);
    assert(!agiCurState.GetZWrite());

    Edges edges;
    edges.insert(3, 1, 5);
    edges.insert(1, 3, 6);
    edges.insert(2, 1, 7);
    assert(edges.count == 2 && edges.entries[1].shared && !edges.entries[2].shared);
    assert(edges.entries[1].start == 3 && edges.entries[1].texture == 5);
    edges.clear(3, 1);
    edges.clear(2, 1);
    assert(!edgeIndex[1][3] && !edgeIndex[1][2]);
    using P = agiProjVtx;
    P::Vtx[1].Screen = {2, 3, 0, 1, 0x12345678};
    P::Vtx[2].Screen = {6, 3, 0, 1, 0xAB345678};
    calls.count = 0;
    agiCurState.Setbyte30(1);
    smoothEdge(calls, 3, 1, 2);
    calls.check(0, 1, 2, 0, 0);
    assert(P::Vtx[1].Screen.color == 0xA0345678 && P::Vtx[2].Screen.color == 0xA0345678);
    agiCurState.Setbyte30(2);
    smoothEdge(calls, 3, 1, 2);
    calls.check(1, 1, 2, 5, 4);
    calls.check(2, 4, 5, 2, 1);
    assert(P::Vtx[4].Screen.x == 2 && P::Vtx[5].Screen.x == 6);
    assert(std::fabs(P::Vtx[4].Screen.y - 2) < 0.000001f && P::Vtx[5].Screen.y == P::Vtx[4].Screen.y);
    assert(P::Vtx[1].Screen.y == 3 && P::Vtx[2].Screen.y == 3);
}

int main(int argc, char** argv)
{
    using P = agiProjVtx;
    using R = agiSurfRenderer;
    if (argc > 1)
    {
        if (!std::strcmp(argv[1], "invalid")) R::AddSurface(nullptr, 0, 2, 3, 0);
        R::SurfaceCount = surfaceLimit;
        R::AddSurface(nullptr, 1, 2, 3, 0);
        return 2;
    }
    testRaster();
    Vector4 fade {1, 0.5f, 0, 0.25f};
    DrawColor(fade);
    assert(vertexColor == 0x3FFF7F00 && lineEndColor == vertexColor);
    Vector3 rgb {0.5f, 0, 1};
    DrawColor(rgb);
    assert(vertexColor == 0xFF7F00FF && lineEndColor == vertexColor);
    assert(colorWord(-1) == u32(-255) && !colorWord(std::numeric_limits<f32>::quiet_NaN()));
    agiVtx input {};
    input.Screen.tu = 3;
    input.Screen.tv = 4;
    Vector3 normal {0, 0, 1};
    litVertex(input, {2, -3, -1}, &normal, vertexColor);
    agiLitVtx lit;
    std::memcpy(&lit, &input, sizeof(lit));
    assert(lit.normal == &normal && lit.specular == 0xFFFFFFFF && lit.color == vertexColor);
    assert(lit.x == 2 && lit.y == -3 && lit.z == -1 && lit.tu == 3 && lit.tv == 4);
    P::NoModelView = P::NeedsClip = 1;
    P::ProjX = P::ProjY = 1;
    clip_pz = 16;
    assert(projectVertex(1, input) == 9);
    assert(P::Vtx[1].Screen.color == vertexColor && P::Vtx[1].Screen.tu == 3);

    assert(clipColor(0xFFFFFFFF, 0, 0.5f) == 0x7F7F7F7E);
    assert(clipColor(0, 0xFFFFFFFF, 0.5f) == 0x7F7F7F7E);
    assert(clipColor(0x11223345, 0xFFFFFFFF, 1) == 0x11223344);
    for (int bit = 1; bit <= 32; bit *= 2)
    {
        auto& a = P::Vtx[1].Screen;
        auto& b = P::Vtx[2].Screen;
        a = {0, 0, 0, 1, 0xFFFFFFFF, 0x12345678, 1, 0};
        b = {0, 0, 0, 3, 0, 0, 0, 1};
        f32& axis = (bit & 3) ? a.x : (bit & 12) ? a.y : a.z;
        const f32 sign = (bit & 42) ? -1 : 1;
        axis = 4 * sign;
        P::SetOutcode(1);
        P::SetOutcode(2);
        assert(P::Adj[1].outcode == bit && P::Adj[2].outcode == 0);
        assert(clipEndpoint(1, 2));
        assert(axis == 2 * sign && a.w == 2 && a.tu == 0.5f && a.tv == 0.5f);
        assert(a.color == 0x7F7F7F7E && a.specular == 0x12345678 && !P::Adj[1].outcode);
    }
    assert(STATS.VertsClip == 6);
    NoClip = 1;
    P::Vtx[1].Screen = {-3, 2, 0, 1, 0x12345679};
    P::Vtx[2].Screen = {3, -2, 0, 1, 0};
    P::SetOutcode(1);
    P::SetOutcode(2);
    assert(clipEndpoint(1, 2) && clipEndpoint(2, 1));
    assert(P::Vtx[1].Screen.x == -1 && P::Vtx[2].Screen.x == 1);
    assert(P::Vtx[1].Screen.color == 0x12345679);
    P::Vtx[1].Screen = {3, 0, 0, 1};
    P::Vtx[2].Screen = {0, 3, 0, 1};
    P::SetOutcode(1);
    P::SetOutcode(2);
    assert(!clipEndpoint(1, 2));

    P::Vtx[1].Screen = {-0.5f, -0.5f, 0, 1};
    P::Vtx[2].Screen = {0.5f, -0.5f, 0, 1};
    P::Vtx[3].Screen = {0.5f, 0.5f, 0, 1};
    P::Vtx[4].Screen = {-0.5f, 0.5f, 0, 1};
    R::VertexCount = 5;
    for (int i = 1; i < 5; ++i) P::SetOutcode(i);
    assert(R::AddSurface(nullptr, 1, 2, 3, 4) == 1 && R::SurfaceCount == 1);
    assert(R::SurfaceHeap[0].d == 4 && !R::SurfaceHeap[0].flags && R::VertexCount == 5);
    P::Vtx[2].Screen.x = 1.5f;
    P::SetOutcode(2);
    assert(R::AddSurface(nullptr, 1, 2, 3, 4) == 2);
    assert(R::VertexCount == 9 && R::SurfaceCount == 4);
    auto* fan = R::SurfaceHeap + 1;
    assert(fan[0].a == 5 && fan[0].b == 6 && fan[0].c == 7 && fan[0].d == 0);
    assert(fan[1].a == 5 && fan[1].b == 7 && fan[1].c == 8 && fan[1].d == 0);
    assert(fan[2].a == 1 && fan[2].b == 3 && fan[2].c == 4 && fan[2].d == 0);
    assert(P::Vtx[6].Screen.x == 1 && P::Vtx[7].Screen.x == 1);
    for (int i = 5; i < 9; ++i) assert(!P::Adj[i].outcode);
    for (int i = 1; i <= 3; ++i) P::Adj[i].outcode = 32;
    assert(R::AddSurface(nullptr, 1, 2, 3, 0) == 0 && R::SurfaceCount == 4 && R::VertexCount == 9);
}
'''


if __name__ == "__main__":
    unittest.main()
