"""Offline clip-space, viewport and lighting checks for the Open1560 projection unit."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from .projection import PORTS, generate
else:
    from projection import PORTS, generate

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "projection"


class ProjectionTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaisesRegex(ValueError, "projection source"):
            generate("?Project@agiProjVtx@@SAHHPAUagiLitVtx@@@Z PROC PUBLIC")
        for _, patch in PORTS.values():
            with self.assertRaisesRegex(ValueError, "projection declaration"):
                patch("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_projection(self):
        cpp = generate((CODE / "game.asm").read_text())
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            for path, (digest, patch) in PORTS.items():
                source = (CODE / path).read_bytes()
                self.assertEqual(sha256(source).hexdigest(), digest)
                header = Path(tmp) / path
                header.parent.mkdir(exist_ok=True, parents=True)
                header.write_text(patch(source.decode()))
            run = Path(tmp) / "test"
            subprocess.run(["c++", "-std=c++17", "-ffp-contract=off", "-DARTS_STANDALONE",
                            "-DARTS_TARGET_BUILD=1560", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                            "-I" + tmp, "-I" + str(CODE), "-I" + str(ROOT / "vendor/hedley"),
                            "-I" + str(ROOT / "vendor/mem"), "-x", "c++", "-", "-o", str(run)], cwd=tmp,
                           env=dict(os.environ, TMPDIR=tmp), input=cpp + CHECKS, text=True, check=True, timeout=25)
            subprocess.run([str(run)], cwd=tmp, check=True, timeout=5)


CHECKS = r'''
#include <cassert>
using P = agiProjVtx;
agiStats STATS {};
agiRendState agiCurState {};
agiPipeline* agiPipeline::CurrentPipe {};
agiViewport* agiViewport::Active {};
agiLightModel* agiLighter::LMODEL {};

// Synthetic right-angle camera and asymmetric projection. Supply the viewport
// parameters directly, without creating a window or graphics device.
agiViewParameters::agiViewParameters()
    : X(0), Y(0), Width(1), Height(1), ProjX(2), ProjY(3), ProjZZ(-1), ProjZW(-2),
      ProjXZ(0.25f), ProjYZ(-0.125f), Camera(IDENTITY), World(IDENTITY),
      ModelView({0, 1, 0}, {-1, 0, 0}, {0, 0, 1}, {4, -2, -1}), Orthographic(false)
{}

agiViewParameters params;
agiLighter::agiLighter() = default;
int transforms = 0, lights = 0;
void agiLighter::TransformAll(Matrix34* world, Vector3* eye, u32 mask)
{
    assert(world == &params.World && eye == &params.Camera.m3 && mask == 0xc10u);
    ++transforms;
}
struct ProbeLight final : agiLighter
{
    u32 LightVertex(u32 color, agiLitVtx* vertex, Vector3* normal) override
    {
        assert(vertex->normal == normal && color == 0x12345678u);
        const auto& v = P::Vtx[1].Screen;
        assert(v.x == 2 && v.y == 1 && v.z == -4);
        ++lights;
        return 0x80706050u;
    }
};

int main()
{
    static_assert(P::MaxVertices == 26984 && P::ClipScratch == 16);
    const int last = P::MaxVertices - 1, scratch = last + P::ClipScratch;
    Vector3 normal {0, 0, 1};
    agiLitVtx in {3, 2, -3, &normal, 0x12345678u, 0x11223344u, 0.125f, 0.875f};
    ProbeLight light;
    agiCurState.SetDrawMode(agiDrawTextured);
    agiCurState.SetZFunc(agiCmpFunc::LessEqual);
    initProjection(params, 800, 600, 1, &light, 0xc10u);
    assert(!P::LIGHTER && !transforms && P::NeedsClip && clip_pz == 16);
    assert(P::M2.m3 == params.ModelView.m3 && P::M.m3 == Vector3(7.75f, -5.875f, 1));
    assert(P::Project(last, &in) == 0);
    auto& v = P::Vtx[last].Screen;
    assert(v.x == 3 && v.y == 3.5f && v.z == 2 && v.w == 4 && v.color == in.color);
    assert(v.tu == in.tu && v.tv == in.tv && v.specular == 0);
    P::ToScreen(last);
    assert(v.x == 700 && v.y == 37.5f && v.z == 0.75f && v.w == 0.25f);
    assert(v.specular == 0x3f000000u && v.color == in.color);
    assert(STATS.VertsXfrm == 1 && STATS.VertsLit == 0 && STATS.VertsOut == 1);

    // A light model is only tested for presence by Init. The probe verifies
    // both callbacks, including the pre-projection coordinates at LightVertex.
    agiLighter::LMODEL = reinterpret_cast<agiLightModel*>(&light);
    initProjection(params, 800, 600, 1, &light, 0xc10u);
    assert(P::LIGHTER == &light && transforms == 1);
    assert(!P::Project(1, &in) && lights == 1 && STATS.VertsLit == 1);
    const auto& lit = P::Vtx[1].Screen;
    assert(lit.x == 3 && lit.y == 3.5f && lit.z == 2 && lit.w == 4 && lit.color == 0x80706050u);
    in.normal = nullptr;
    assert(!P::Project(1, &in) && lights == 1 && lit.color == in.color);
    in.normal = &normal;
    P::NoModelView = 1;
    assert(P::Project(last, &in) == 5 && v.x == 6 && v.y == 6 && v.z == 1 && v.w == 3 && lights == 1);
    P::ToScreen(last);
    assert(v.x == 800 && v.y == 0);

    agiCurState.SetDrawMode(agiDrawDepth);
    agiCurState.SetZFunc(agiCmpFunc::Always);
    params.Orthographic = true;
    initProjection(params, 800, 600, 0, &light, 0xc10u);
    assert(!P::LIGHTER && !clip_pz && transforms == 1);
    v.specular = 0x11223344u;
    assert(P::Project(last, &in) == 0 && v.w == 1 && v.z == 1 && v.color == 0xff202020u);
    P::ToScreen(last);
    assert(v.x == 2800 && v.y == -1500 && v.z == 1 && v.specular == 0x11223344u);
    agiCurState.SetDrawMode(agiDrawColored);
    for (u32 color : {0u, 0x12345600u})
    {
        agiCurState.SetSpecular(color);
        initProjection(params, 800, 600, 0, &light, 0xc10u);
        assert(!P::Project(last, &in) && v.color == (color ? color : 1));
    }

    agiCurState.SetDrawMode(agiDrawWireframe);
    params.X = 0.25f; params.Y = 0.125f; params.Width = params.Height = 0.5f;
    initProjection(params, 801, 603, 0, &light, 0xc10u);
    assert(P::ScreenWidth == 801 && P::ScreenHeight == 603);
    assert(P::HalfWidth == 198 && P::HalfHeight == -148.5f);
    assert(P::OffsX == 401.25f && P::OffsY == 377.875f);
    assert(!P::Project(last, &in) && v.color == in.color);

    auto& s = P::Vtx[scratch].Screen;
    s.w = 1;
    const int before = STATS.VertsOut;
    for (int farMask : {0, 16})
    for (int x = -2; x <= 2; ++x)
    for (int y = -2; y <= 2; ++y)
    for (int z = -2; z <= 2; ++z)
    {
        clip_pz = farMask;
        s.x = x; s.y = y; s.z = z;
        P::SetOutcode(scratch);
        const int bits = (x == 2) + (x == -2)*2 + (y == 2)*4 + (y == -2)*8 + (z == 2)*farMask + (z == -2)*32;
        assert(P::Adj[scratch].outcode == bits);
    }
    assert(STATS.VertsOut == before + 250);
    s.w = -1;
    s.x = s.y = s.z = 0;
    P::SetOutcode(scratch);
    assert(P::Adj[scratch].outcode == 42 && P::Adj[last].outcode == 0);

    P::Orthographic = 0;
    s.w = 0;
    P::ToScreen(scratch);
    assert(std::isinf(s.w) && s.x == P::OffsX - P::HalfWidth && s.y == P::OffsY - P::HalfHeight);
    assert(s.z == 0 && s.specular == 0xff000000u);
}
'''


if __name__ == "__main__":
    unittest.main()
