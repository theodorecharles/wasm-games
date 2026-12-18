"""Synthetic trailer-step integration of Open1560 joint dynamics and rotation."""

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
if __package__:
    from . import body_matrix, cells, effects, hud_init, joint_torque, joint_update, joints, lamp, rotate, solver, views
    from .test_joints import SAMPLE, declarations
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, section, stage_headers
else:
    import body_matrix, cells, effects, hud_init, joint_torque, joint_update, joints, lamp, rotate, solver, views
    from test_joints import SAMPLE, declarations
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "joint_update"


class JointUpdateTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "joint update assembly"):
            joint_update.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned Open1560 and C++")
    def test_host(self):
        asm = (CODE / "game.asm").read_text()
        unit = joint_update.generate(asm)
        vectors = (CODE / "vector7/vector3.cpp").read_text()
        roots = cells.generate(asm)
        rotations = effects.generate(asm)
        matrices = body_matrix.generate(asm)
        sample = SAMPLE
        # Use real rotation and constraint methods in the dynamics fixture.
        sample = sample.replace(section(sample, "static int rotations;", "struct Clock"), "")
        sample = sample.replace(section(sample, "    int matrixCalls", "    @Joint3Dof@"), "")
        sample = sample.replace("@MATH@", section(math_source(asm), "namespace {", "void Matrix44::Identity()"))
        source = "\n".join([joints.generate(asm)[len(joints.HEADERS):],
                            matrices[matrices.index("void CrossProdMatrix("):],
                            joint_torque.generate(asm)[len(joint_torque.HEADERS):],
                            unit[unit.index("Vector3 Veldiscrepancy"):]])
        for cls in ("asAero", "asInertialCS", "Joint3Dof"):
            sample = sample.replace(f"@{cls}@", declarations(source, cls))
        trial = "\n".join([
            sample, '#include <algorithm>', rotate.generate(asm),
            method(vectors, "void Vector3::Dot("), method(vectors, "void Vector3::Dot3x3("),
            method(roots, "double cellDot("), method(roots, "f32 sqrtf_faster("), method(roots, "f32 Vector3::Mag("),
            method(views.generate(asm), "f32 Vector3::InvMag()"),
            method(rotations, "void Matrix34::Rotate("), method(rotations, "void Vector3::Scale("),
            method(solver.generate(asm), "Vector3 Matrix34::RotateNoTrans("),
            'f32 flt_719110 = f32(2.0 * std::sqrt(12.73239517211914));',
            'void unexpected(const char*) { assert(false); }',
            method(hud_init.generate(asm), "Matrix34 Matrix34::Inverse()").replace("Warningf(", "unexpected("),
            source, CHECKS,
        ])
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            name = "arts7/sim.h"
            pin, patch = lamp.PORTS[name]
            raw = (CODE / name).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), pin)
            path = stage / name
            self.assertTrue(path.is_symlink())
            private = path.with_suffix(".private")
            private.write_text(patch(raw.decode()))
            private.replace(path)
            command = ["c++", "-std=c++17", "-m32", "-msse2", "-mfpmath=sse", "-ffp-contract=off",
                       "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-include",
                       "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"), "-I" + temp,
                       "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                       "-I" + str(ENGINE_ROOT / "vendor/mem")]
            opts = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=35)
            (stage / "update.cpp").write_text(unit)
            subprocess.run(command + ["-fsyntax-only", "update.cpp"], **opts)
            (stage / "fixture.cpp").write_text(trial)
            subprocess.run(command + ["-fsanitize=undefined", "-fno-sanitize-recover=all",
                                      "fixture.cpp", "-o", "test"], **opts)
            subprocess.run([str(stage / "test")], cwd=temp, check=True, timeout=5)


CHECKS = r'''
void check(const Vector3& v, const Vector3& expected)
{
    assert((v - expected).Mag2() < 1e-8f);
}

int main()
{
    asInertialCS a, b;
    Joint3Dof hitch;
    hitch.InitJoint3Dof(&a, {}, &b, {});
    Veldiscrepancy = {5,6,7};
    a.LinearForce = {0,0,8};
    b.LinearPush = {1,0,0};
    hitch.Update();
    check(a.LinearVelocity, {0,0,0.5f});
    check(b.LinearVelocity, a.LinearVelocity);
    check(hitch.Position, {1,0,0.125f});
    check(a.Matrix.m3, hitch.Position);
    check(b.Matrix.m3, hitch.Position);
    check(discrepancy, {});
    check(Veldiscrepancy, {5,6,7});
    assert(hitch.ticks == 1 && a.ticks == 1 && b.ticks == 1);
    assert(a.LinearForce == Vector3() && b.LinearForce == Vector3());

    // A velocity mismatch is corrected by 33% during a single step.
    a = {};
    b = {};
    hitch.InitJoint3Dof(&a, {}, &b, {});
    b.LinearVelocity = {2,0,0};
    b.LinearMomentum = {4,0,0};
    hitch.Update();
    check(a.LinearVelocity, {0.33f,0,0});
    check(b.LinearVelocity, {1.67f,0,0});
    check(discrepancy, {0.335f,0,0});
    check(hitch.Position, {0.0825f,0,0});
    check(a.Matrix.m3, b.Matrix.m3);

    // A break occurs only above the threshold. The breaking step still
    // applies the constraint, following steps tick only the joint node.
    a = {};
    b = {};
    hitch.InitJoint3Dof(&a, {}, &b, {});
    hitch.ForceLimit = 4;
    a.LinearImpulse = {2,0,0};
    hitch.Update();
    assert(!(hitch.JointFlags & JOINT_FLAG_BROKEN));
    check(a.LinearVelocity, {0.5f,0,0});
    check(b.LinearVelocity, a.LinearVelocity);
    a.LinearImpulse = {3,0,0};
    hitch.Update();
    assert((hitch.JointFlags & JOINT_FLAG_BROKEN) && !a.Constraints && !b.Constraints);
    check(a.LinearVelocity, {1.25f,0,0});
    check(b.LinearVelocity, a.LinearVelocity);
    const auto ticks = hitch.ticks;
    hitch.Update();
    assert(hitch.ticks == ticks + 1 && a.ticks == 2 && b.ticks == 2);
    hitch.UnbreakJoint();

    // Torque generated by a lateral force at a nonzero hitch radius.
    a = {};
    b = {};
    hitch.Init();
    hitch.InitJoint3Dof(&a, {1,0,0}, &b, {-1,0,0});
    a.World = a.Matrix;
    b.World = b.Matrix;
    b.LinearForce = {0,12,0};
    hitch.Update();
    check(a.AngularMomentum, {0,0,1});
    check(b.AngularMomentum, {0,0,1});
    check(a.LinearMomentum, {0,1,0});
    check(b.LinearMomentum, {0,2,0});
    check(hitch.Offset1 ^ a.Matrix, hitch.Offset2 ^ b.Matrix);

    // Lean past the stop, using the original torque and limit solvers.
    a = {};
    b = {};
    hitch.Init();
    b.Matrix.RotateAbs({1,0,0}, -0.5f);
    hitch.InitJoint3Dof(&a, {}, &b, {});
    hitch.SetLeanLimit(0.25f,0);
    hitch.Update();
    check(a.AngularMomentum, {-0.375f,0,0});
    check(b.AngularMomentum, {0.375f,0,0});
    check(hitch.Offset1 ^ a.Matrix, hitch.Offset2 ^ b.Matrix);

    // Exercise both rotation integration paths and the near-stationary case.
    for (f32 turn : {0.001f, 0.25f, 1.25f, -1.25f})
    {
        Vector3 force {1,0,1};
        rotateJointForce(force, {0,0,turn});
        const f32 scale = std::fabs(turn) < 1 ? 1 - turn * turn / 24 : 2 * std::sin(turn/2) / turn;
        if (std::fabs(turn) < 0.002f) check(force, {1,0,1});
        else check(force, {scale * std::cos(turn/2),scale * std::sin(turn/2),scale});
    }
}
'''


if __name__ == "__main__":
    unittest.main()
