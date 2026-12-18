"""Offline synthetic checks for translated Open1560 view and lighting routines."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import math_source
from open1560_units import cells, draw, projection, rotate, views

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"
SCRATCH = TEST_ROOT / "views"


def method(source, name):
    start = source.index(name)
    return source[start:source.index("\n}", start) + 2] + "\n"


class ViewTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            views.generate("??0agiViewParameters@@QAE@XZ PROC PUBLIC")
        for _, transform in views.PORTS.values():
            with self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned sources and C++")
    def test_geometry_and_lighting(self):
        assembly = (CODE / "game.asm").read_text()
        # Exclude global cache registration from this probe. No asset manager
        # or pipeline is started. Unreferenced functions are linker-collected.
        cpp = "\n".join(line for line in views.generate(assembly).splitlines()
                        if not line.startswith("HashTable DLP"))
        cpp += "\n" + math_source(assembly) + rotate.generate(assembly) + projection.generate(assembly)
        vector = (CODE / "vector7/vector3.cpp").read_text()
        cpp += method(vector, "void Vector3::Dot(") + method(vector, "void Vector3::Dot3x3(")
        cpp += method((CODE / "agi/viewport.cpp").read_text(), "void agiViewParameters::SetWorld(")
        numeric = cells.generate(assembly)
        cpp += method(numeric, "double cellDot(") + method(numeric, "f32 sqrtf_faster(")
        cpp += method(numeric, "f32 Vector3::Mag()")
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as work:
            tmp = Path(work)
            for path, (digest, transform) in {**views.PORTS, **draw.PORTS, **projection.PORTS}.items():
                original = (CODE / path).read_bytes()
                self.assertEqual(sha256(original).hexdigest(), digest)
                target = tmp / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(transform(original.decode()))
            # zbrender.h includes surfrender.h by its relative name.
            shutil.copyfile(CODE / "agirend/zbrender.h", tmp / "agirend/zbrender.h")
            run = tmp / "check"
            subprocess.run(["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-ffunction-sections",
                            "-fdata-sections", "-Wl,--gc-sections", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                            "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                            "-I" + work, "-I" + str(CODE), "-I" + str(CODE / "agi"),
                            "-I" + str(ROOT / "vendor/hedley"), "-I" + str(ROOT / "vendor/mem"),
                            "-I" + str(PORT), "-x", "c++", "-", "-o", str(run)], cwd=work,
                           env=dict(os.environ, TMPDIR=work), text=True, check=True, timeout=25,
                           input='#undef arts_strtok\n#include "wasm_strings.h"\n' + cpp + CHECKS)
            subprocess.run([str(run)], cwd=work, check=True, timeout=5)


CHECKS = r'''
#include "agirend/lighter.cpp"
#include <cassert>
u32 agiViewParameters::ViewSerial {}, agiViewParameters::MtxSerial {};

int main()
{
    agiViewParameters v;
    assert(v.X == 0 && v.Y == 0 && v.Width == 1 && v.Height == 1);
    assert(v.ViewSerial == 1 && v.MtxSerial == 1 && !v.Orthographic);
    assert(v.Fov == 90 && v.Aspect == 1.25f && v.Near == 1 && v.Far == 1000);
    assert(std::fabs(v.ProjX - 0.8f) < 1e-6f && std::fabs(v.ProjY - 1.0f) < 1e-6f);
    v.Perspective(90, 2, 2, 10);
    assert(v.MtxSerial == 2 && v.ViewSerial == 1);
    assert(v.ProjZZ == -1.5f && v.ProjZW == -5.0f && v.DepthScale == 0.125f);
    assert(std::fabs(v.ProjRight - 4) < 1e-6f && std::fabs(v.ProjBottom - 2) < 1e-6f);
    v.LeftPlane = {-1, -1};
    v.RightPlane = {1, -1};
    v.TopPlane = {1, -1};
    v.BottomPlane = {-1, -1};
    Vector3 p {0, 0, -1};
    assert(v.SphereVisible(p, 1) && !v.SphereVisible(p, 0.99f));
    p.z = -11;
    assert(v.SphereVisible(p, 1) && !v.SphereVisible(p, 0.99f));
    for (int axis = 0; axis < 2; ++axis)
        for (f32 edge : {-5.0f, 5.0f})
        {
            p = {axis ? edge : 0, axis ? 0 : edge, -4};
            assert(v.SphereVisible(p, 1) && !v.SphereVisible(p, 0.99f));
        }
    p = {0, 0, -5};
    v.SetBill(p);
    assert(v.MtxSerial == 3 && v.World.m3 == p && v.ModelView.m3 == p);
    assert(v.World.m0 == Vector3(1, 0, 0) && v.World.m1 == Vector3(0, 1, 0));
    v.Camera.m3 = {0, 7, 0};
    v.SetBillY(v.World);
    assert(v.MtxSerial == 4 && v.World.m3 == p && v.World.m2 == Vector3(0, 0, 1));

    Vector3 points[] = {{-2, 0, 0}, {2, 0, 0}, {0, 1, 0}};
    Vector3 low, high, center;
    f32 radius;
    GetBoundInfo(3, points, &low, &high, &center, &radius);
    assert(low == Vector3(-2, 0, 0) && high == Vector3(2, 1, 0));
    assert(center == Vector3(0, 0, 0) && radius == 2);
    GetBoundInfo(0, nullptr, nullptr, &high, nullptr, &radius);
    assert(high == Vector3(0, 0, 0) && radius == 0);
    Vector3 corner {1, 1, 0};
    assert(IsQuadCoplanar(points[0], points[1], points[2], corner));
    corner.z = 1;
    assert(!IsQuadCoplanar(points[0], points[1], points[2], corner));
    assert(patchColor({0.5f, 1, 0, 1}, {1, 1, 1, 1}) == 0xff7fff00u);

    agiLightModelParameters model;
    assert(model.Enabled && !model.LocalViewer && !model.Monochromatic && !model.Changed);
    agiLightModelParameters copy;
    model.dword14 = 42;
    copy = model;
    assert(copy.Changed && copy.dword14 == 42 && std::fabs(copy.Ambient.x - 0.2f) < 1e-6f);
    agiLighter::Current = 2;
    agiLighter::BeginScene();
    assert(agiLighter::Current == 0 && agiLighter::SceneCurrent == 2);
    agiLighter::BeginScene();
    RGBLIGHTER.TransformAll(&v.World, &p, 0xffffffffu);
    assert(agiLighter::SceneActive == 0 && std::fabs(agiLighter::SceneAmbient.x - 0.2f) < 1e-6f);
    agiLighter::SceneAmbient = {1, 1, 1};
    assert(RGBLIGHTER.LightVertex(0xaf402010u, nullptr, nullptr) == 0xaf201008u);
    assert(MONOLIGHTER.LightVertex(0xaf402010u, nullptr, nullptr) == 0xaf080808u);
    assert(lightChannel(-1) == 0 && lightChannel(1.5f) == 255 && lightChannel(0.5f) == 128);

    auto& a = agiProjVtx::Vtx[1].Screen;
    auto& b = agiProjVtx::Vtx[3].Screen;
    a.x = a.y = -3; a.w = 1; a.tu = a.tv = 0;
    b.x = b.y = 1; b.w = 1; b.tu = b.tv = 1;
    agiProjVtx::Adj[1].outcode = 2 | 8;
    clipCardCorner(1, 3);
    assert(a.x == -1 && a.y == -1 && a.tu == 0.5f && a.tv == 0.5f);
    assert(agiProjVtx::Adj[1].outcode == 0);
}
'''


if __name__ == "__main__":
    unittest.main()
