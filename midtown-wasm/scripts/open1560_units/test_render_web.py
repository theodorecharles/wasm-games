"""Host-only checks for the pinned city renderer. No display or assets."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import render_web, rotate, views
else:
    import render_web, rotate, views

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"
SCRATCH = TEST_ROOT / "render_web"


def section(source, begin, end):
    i = source.index(begin)
    return source[i:source.index(end, i)]


def method(source, begin):
    i = source.index(begin)
    return source[i:source.index("\n}", i) + 2]


def stage_headers(stage):
    ports = {**render_web.PORTS, "agi/pipeline.h": views.PORTS["agi/pipeline.h"]}
    # The callback and settings includes use the same compatibility changes as stage_engine.
    ports["data7/callback.h"] = (
        "d1c028ce6e6301853f010b477084fc8f9778abd5050da6ae284c1f158aabd18f",
        lambda s: s.replace("#else\n#    error This optimisation might not be valid",
                            "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))
    ports["pcwindis/setupdata.h"] = (
        "6248e41cca304e4dc5f9c781fc8f744281f059da395c6bf0ce181ae6b4964646",
        lambda s: s.replace("#include <guiddef.h>", '#include "platform_types.h"'))
    for path in CODE.rglob("*.h"):
        name = path.relative_to(CODE).as_posix()
        target = stage / name
        target.parent.mkdir(exist_ok=True, parents=True)
        if name in ports:
            digest, transform = ports[name]
            raw = path.read_bytes()
            if sha256(raw).hexdigest() != digest:
                raise ValueError(f"Unexpected render fixture header {name}")
            target.write_text(transform(raw.decode("utf-8")))
        else:
            target.symlink_to(path)


class RenderWebTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            render_web.generate("")
        for name, (_, transform) in render_web.PORTS.items():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "layout"):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_geometry(self):
        assembly = (CODE / "game.asm").read_bytes().decode("utf-8")
        source = render_web.generate(assembly)
        viewport = views.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            options = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=25)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + temp, "-I" + str(PORT), "-I" + str(ROOT / "vendor/hedley"),
                        "-I" + str(ROOT / "vendor/mem")]
            (stage / "web.cpp").write_text(source)
            subprocess.run(compiler + ["-fsyntax-only", "web.cpp", str(CODE / "mmeffects/ptx.cpp")], **options)
            # Isolate numeric functions. Host assertions retain the engine's input checks.
            test = "\n".join((
                source[:source.index("void asRenderWeb::SetMirrorPos")],
                '#include <cassert>\n#undef ArAssert\n#define ArAssert(condition,message) assert(condition)',
                'u32 agiViewParameters::MtxSerial {}, agiViewParameters::ViewSerial {};',
                method(viewport, "agiViewParameters::agiViewParameters()"),
                method(viewport, "void agiViewParameters::Perspective("),
                rotate.generate(assembly),
                method(viewport, "f32 Vector3::InvMag()"),
                section(source, "namespace {\nstruct VisibleInstance", "void mmInstChain::Draw("),
                section(source, "namespace {\nMatrix34 localWorld", "void ARTS_FASTCALL agiMeshSet::InitMtx"),
                section(source, "f32 MinCardSize", "void agiMeshSet::InitCards("),
                CHECKS,
            ))
            (stage / "fixture.cpp").write_text(test)
            subprocess.run(compiler + ["fixture.cpp", "-o", "fixture"], **options)
            subprocess.run([str(stage / "fixture")], cwd=temp, check=True, timeout=5)


CHECKS = r"""
int main()
{
    const auto border = mirrorPixels(.125f, .75f, .5f, .125f, 1920, 1080);
    assert(border.x == 240 && border.y == 135 && border.width == 960 && border.height == 135);
    std::vector<VisibleInstance> list;
    sortByDepth(list);
    for (float depth : {0.f, 90.f, 40.f, -2.f, 90.f})
        list.push_back({nullptr, depth});
    sortByDepth(list);
    assert(list[0].depth == 90 && list[1].depth == 90 && list[2].depth == 40);
    assert(list[3].depth == 0 && list[4].depth == -2);
    i32 triangles = 10;
    agiTexSorter::TotalTris = 200;
    countTriangles(triangles, 30);
    assert(triangles == 180);

    agiViewParameters view;
    view.ModelView.m3 = {3, -2, 6};
    view.ProjX = 2;
    view.ProjY = 4;
    view.ProjXZ = 0.5f;
    view.ProjYZ = -0.25f;
    const auto projection = projectMesh(view);
    assert(projection.m0 == Vector3(2, 0, 0) && projection.m1 == Vector3(0, 4, 0));
    assert(projection.m2 == Vector3(.5f, -.25f, -1) && projection.m3 == Vector3(9, -9.5f, -6));
    assert(cameraDepth(view.ModelView, {7, 8, -2}) == 8);
    Matrix34 basis {{5, 0, 0}, {0, 0, 4}, {0, -2, 0}, {3, 4, 5}};
    MathSpeed = 0;
    basis.Normalize();
    assert(basis.m0 == Vector3(1, 0, 0) && basis.m1 == Vector3(0, 0, 1));
    assert(basis.m2 == Vector3(0, -1, 0) && basis.m3 == Vector3(3, 4, 5));
    assert(localDirection(basis, basis.m3) == Vector3(3, 5, -4));

    static_assert(!std::is_copy_constructible_v<agiMeshCardInfo>);
    static_assert(!std::is_move_constructible_v<agiMeshCardInfo>);
    agiMeshCardVertex vertices[4] {{-1, -1, 0, 0}, {1, -1, 1, 0}, {1, 1, 1, 1}, {-1, 1, 0, 1}};
    for (i32 i = 0; i < 8; ++i)
    {
        agiMeshCardInfo card;
        for (i32 count : {3, 4, 3})
        {
            card.Init(count, vertices, 4, 2, 4);
            assert(CurrentMeshCard.Rotations == nullptr && CurrentMeshCard.Frames == nullptr);
            assert(card.VertCount == count && card.PointCount == 4);
            assert(card.Rotations[0] == Vector2(-1, -1));
            assert(std::abs(card.Rotations[4].x - 1) < 1e-6f && std::abs(card.Rotations[4].y + 1) < 1e-6f);
            assert(card.Frames[0] == Vector2(0, 0) && card.Frames[2] == Vector2(.5f, .25f));
            assert(card.Frames[28] == Vector2(.5f, .75f) && card.Frames[30] == Vector2(1, 1));
            CurrentMeshCard.Rotations = card.Rotations;
            CurrentMeshCard.Frames = card.Frames;
        }
    }
    assert(CurrentMeshCard.Rotations == nullptr && CurrentMeshCard.Frames == nullptr);
}
"""


if __name__ == "__main__":
    unittest.main()

