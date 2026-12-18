"""Low-memory 32-bit Open1560 checks using artificial pedestrian inputs only."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import animation_mesh, mesh_cache, pedestrian, rotate, skeleton, startup, views
    from .test_cells import math_source
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import animation_mesh, mesh_cache, pedestrian, rotate, skeleton, startup, views
    from test_cells import math_source
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "pedestrian"


class PedestrianTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            pedestrian.generate("")
        for path, (_, transform) in pedestrian.PORTS.items():
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "layout"):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_pedestrian(self):
        assembly = (CODE / "game.asm").read_bytes().decode("utf-8")
        source = pedestrian.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            ports = {**pedestrian.PORTS, **{name: startup.PORTS[name] for name in
                     ["mmai/aiPedestrian.h", "mmai/aiPath.h", "mmai/aiMap.h", "mmai/arraylist.h"]}}
            ports.update(skeleton.PORTS)
            ports["agiworld/getmodel.h"] = mesh_cache.PORTS["agiworld/getmodel.h"]
            ports["agiworld/meshmodel.h"] = animation_mesh.PORTS["agiworld/meshmodel.h"]
            for name, (digest, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = stage / name
                private = target.with_suffix(".private")
                with private.open("x") as fp:
                    fp.write(transform(raw.decode("utf-8")))
                private.replace(target)
            options = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=45)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + temp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem")]
            (stage / "pedestrian.cpp").write_text(source)
            subprocess.run(compiler + ["-fsyntax-only", "pedestrian.cpp"], **options)


            test = "\n".join((
                '#include "mmcity/anim.h"\n#include "vector7/matrix34.h"\n#include <cassert>\n#include <cstdlib>',
                math_source(assembly),
                rotate.generate(assembly),
                method(views.generate(assembly), "f32 Vector3::InvMag()"),
                method((CODE / "vector7/vector3.cpp").read_text(), "void Vector3::Dot3x3("),
                method(source, "i32 lightPhase("),
                method(source, "Matrix34 lightTransform("),
                method(source, "i32 mmAnimation::LookupSequence("),
                '#define Quitf(...) std::abort()',
                method(source, "void setPedSequence("),
                method(source, "void mmAnimInstState::Update("),
                '#include <algorithm>\n#include <cmath>',
                method((CODE / "vector7/vector3.cpp").read_text(), "void Vector3::Dot("),
                method(source, "i32 pedestrianLod("),
                method(source, "void shadowCorners("),
                source[source.index("struct SequenceRow"):source.index("namespace {\nvoid computePedestrianBounds(")].rsplit("}", 1)[0],
                '#include "mmai/aiPedestrian.h"',
                source[source.index("namespace {\nagiMeshSet* pedestrianShadow;"):source.index("void aiPedestrian::Reset()")],
                source[source.index("enum PedSequence {"):source.index("i32 pedestrianLod(")],
                CHECKS,
            ))
            (stage / "fixture.cpp").write_text(test)
            subprocess.run(compiler + ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                                       "fixture.cpp", "-o", "checks"], **options)
            subprocess.run([str(stage / "checks")], cwd=temp, check=True, timeout=4)


CHECKS = r"""
i32 mmAnimInstState::FrameDelta {};
Vector3 XAXIS {1,0,0}, YAXIS {0,1,0};

int main()
{
    aiPedestrian person;
    auto wordAt = [&](i32 offset) {
        i16 word;
        std::memcpy(&word, reinterpret_cast<const u8*>(&person) + offset, sizeof(word));
        return word;
    };
    auto floatAt = [&](i32 offset) {
        f32 scalar;
        std::memcpy(&scalar, reinterpret_cast<const u8*>(&person) + offset, sizeof(scalar));
        return scalar;
    };
    assert(wordAt(0xe) == -1 && floatAt(0x2c) == 0 && floatAt(0x30) == 1);
    assert(floatAt(0x34) == 0 && floatAt(0x38) == 100000);
    assert(pedMotion::pedestrianBasis[0][0] == 2 && pedMotion::pedestrianBasis[1][0] == -3);
    assert(pedMotion::pedestrianBasis[2][2] == 1 && pedMotion::pedestrianBasis[3][0] == 1);
    MathSpeed = 0;
    f32 elapsed = 0;
    assert(lightPhase(elapsed,10,3,2) == 3 && elapsed == 6);
    assert(lightPhase(elapsed,10,1,1) == 2 && elapsed == 7);
    assert(lightPhase(elapsed,10,3,1) == 2 && elapsed == 10);
    assert(lightPhase(elapsed,10,.1f,1) == 1 && elapsed == 0);
    auto matrix = lightTransform({2,3,5}, {2,8,6}, {1,2,3});
    assert(matrix.m0 == Vector3(0,0,1) && matrix.m2 == Vector3(-1,0,0));
    assert(matrix.m3 == Vector3(-1,5,6));

    assert(pedestrianLod(29, 1, 0) == 3 && pedestrianLod(30, 1, 0) == 1);
    assert(pedestrianLod(21, 2, 2) == 1 && pedestrianLod(21, 2, 3) == 3);
    Vector3 bounds[6], corners[4];
    const Vector3 vertices[] = {{-1,12,-2}, {1,15,2}, {0,99,0}};
    Matrix34 transforms[] = {IDENTITY, IDENTITY};
    transforms[1].m3 = {4, 1, 8};
    const u8 groups[] {2,1};
    poseBounds(bounds, vertices, transforms, groups, 2);
    shadowCorners(corners, bounds[0], bounds[1]);
    assert(corners[0] == Vector3(-1,0,-2) && corners[1] == Vector3(-1,0,8));
    assert(corners[2] == Vector3(4,0,8) && corners[3] == Vector3(4,0,-2));
    for (i32 i = 2; i < 6; ++i) bounds[i] = bounds[i - 2];
    Vector3 roots[] = {{1,4,2}, {3,8,7}, {5,6,10}};
    Vector3* frames[] = {&roots[0], &roots[1], &roots[2]};
    SequenceRow row;
    char input[] = "walk,take,1,8,0,0,0,0,hold\r\n";
    assert(parseSequence(input, row));
    assert(row.first == 0 && row.last == 7 && !std::strcmp(row.next, "hold"));
    assert(!std::strcmp(row.clip, "take") && !std::strcmp(row.name, "walk"));
    mmAnimationSequence sequence;
    prepareSequence(sequence, frames, bounds, 3, row.first, row.last);
    assert(sequence.Offset == 0 && sequence.Limit == 3 && sequence.Step == 1);
    assert(std::abs(sequence.SpeedZ * .09999f + 8) < .0001f);
    assert(std::abs(sequence.SpeedX * .09999f + 4) < .0001f);
    assert(roots[0] == Vector3(0,4,0) && roots[1] == Vector3(0,8,1) && roots[2] == Vector3(0,6,0));
    assert(bounds[0].x == -2 && bounds[2].z == -8 && bounds[5].z == -2);
    prepareSequence(sequence, frames, bounds, 3, 2, 0);
    assert(sequence.Offset == 2 && sequence.Limit == -1 && sequence.Step == -1);
    prepareSequence(sequence, frames, bounds, 3, 1, 1);
    assert(sequence.Offset == 1 && sequence.Limit == 1 && sequence.Step == 0);
    assert(sequence.SpeedZ == 0 && sequence.SpeedX == 0 && roots[1] == Vector3(0,8,0));
    char one[] = "hold,take,2,2,0,0,0,0\n";
    assert(parseSequence(one, row) && !row.next);
    char bad[] = "walk,take,0,3,0,0,0,0", shortRow[] = "walk,take,1,2";
    assert(!parseSequence(bad, row) && !parseSequence(shortRow, row));

    mmAnimation named;
    mmAnimationSequence names[6] {};
    char clips[][16] {"WALK_STAND", "STAND", "WALK", "BACKUP_WALK", "STAND_WALK", "BACKUP"};
    for (i32 i = 0; i < 6; ++i) names[i].Name = clips[i];
    named.Count = 6;
    named.Sequences = names;
    lookupPedSequences(named);
    assert(pedMotion::sequenceIds[Walk] == 2 && pedMotion::sequenceIds[Stand] == 1);
    assert(pedMotion::walkStates == 63);

    mmAnimation anim;
    mmAnimationSequence sequences[3] {};
    anim.Count = 3;
    anim.Sequences = sequences;
    char name[] = "walk", reverse[] = "walkBack", stop[] = "hold", missing[] = "Walk";
    sequences[0].Name = name;
    sequences[1].Name = reverse;
    sequences[2].Name = stop;
    assert(anim.LookupSequence(stop) == 2 && anim.LookupSequence(missing) == -1);
    sequences[0].Limit = 5;
    sequences[0].Step = 1;
    sequences[0].Next = 1;
    sequences[1].Limit = -3;
    sequences[1].Step = -1;
    sequences[1].Next = 2;
    sequences[2].Next = 0;
    mmAnimInstState state;
    state.Anim = &anim;
    setPedSequence(state, 0);
    state.FrameDelta = 2;
    state.Update();
    assert(state.CurrentSequence == 0 && state.Frame == 2);
    state.FrameDelta = 3;
    state.Update();
    assert(state.CurrentSequence == 1 && state.Frame == 0);
    state.FrameDelta = 2;
    state.Update();
    assert(state.CurrentSequence == 1 && state.Frame == -2);
    state.Update();
    assert(state.CurrentSequence == 2 && state.Frame == 0);
    state.FrameDelta = 0;
    state.Update();
    assert(state.CurrentSequence == 2 && state.Frame == 0);
    state.FrameDelta = 1;
    state.Update();
    assert(state.CurrentSequence == 0 && state.NextSequence == 1 && state.Frame == 0);
}
"""


if __name__ == "__main__":
    unittest.main()
