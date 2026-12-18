"""Synthetic contact-response checks against an independent impulse calculation."""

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
    from . import body_matrix, hud_init, joints
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import body_matrix
    import hud_init
    import joints
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "body_matrix"


class BodyMatrixTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "body matrix assembly"):
            body_matrix.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned Open1560 and C++")
    def test_host(self):
        asm = (CODE / "game.asm").read_text()
        unit = body_matrix.generate(asm)
        # Plain data containers avoid creating the game scene graph. The fixture
        # uses the production matrix math, body and joint response methods.
        math = math_source(asm)
        trial = "\n".join([
            PRELUDE, math[math.index("namespace {"):math.index("void Matrix44::Identity()")],
            method(joints.generate(asm), "void asInertialCS::CalcCMatrix("),
            method(hud_init.generate(asm), "Matrix34 Matrix34::Inverse()").replace("Warningf(", "report("),
            unit[unit.index("void CrossProdMatrix("):], CHECKS,
        ])
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            command = ["c++", "-std=c++17", "-m32", "-msse2", "-mfpmath=sse", "-ffp-contract=off",
                       "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-include",
                       "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"), "-I" + temp,
                       "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                       "-I" + str(ENGINE_ROOT / "vendor/mem")]
            opts = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=35)
            (stage / "matrix.cpp").write_text(unit)
            subprocess.run(command + ["-fsyntax-only", "matrix.cpp"], **opts)
            (stage / "fixture.cpp").write_text(trial)
            subprocess.run(command + ["-fsanitize=undefined", "-fno-sanitize-recover=all",
                                      "fixture.cpp", "-o", "test"], **opts)
            subprocess.run([str(stage / "test")], cwd=temp, check=True, timeout=5)


PRELUDE = r'''
#include "vector7/matrix34.h"
#include <algorithm>
#include <cassert>
#include <cmath>
static int warnings;
void report(const char*) { ++warnings; }
struct asInertialCS
{
    Matrix34 Matrix;
    Vector3 InvInertia;
    f32 InvMass;
    void CalcCMatrix(Matrix34&, const Vector3&) const;
};
struct Joint3Dof
{
    asInertialCS* ICS1;
    asInertialCS* ICS2;
    Vector3 Position;
    void GetCMatrix(const asInertialCS*, Matrix34&, const Vector3&);
    void GetCMatrix(const asInertialCS*, const asInertialCS*, Matrix34&, const Vector3&);
};
'''


CHECKS = r'''
// The reference applies a unit impulse to a lever, finds angular velocity in
// the body's axes, and reads the resulting motion at a different point.
struct V
{
    double x, y, z;
    V operator+(V v) const { return {x + v.x, y + v.y, z + v.z}; }
    V operator-(V v) const { return {x - v.x, y - v.y, z - v.z}; }
    V operator*(double k) const { return {x*k, y*k, z*k}; }
    V cross(V v) const { return {y*v.z-z*v.y, z*v.x-x*v.z, x*v.y-y*v.x}; }
    double dot(V v) const { return x*v.x + y*v.y + z*v.z; }
};
V read(Vector3 v) { return {v.x,v.y,v.z}; }
V impulse(const asInertialCS& b, V apply, V sample, V force)
{
    const V torque = apply.cross(force);
    const V x = read(b.Matrix.m0), y = read(b.Matrix.m1), z = read(b.Matrix.m2);
    const V spin = x * (torque.dot(x) * b.InvInertia.x) +
                   y * (torque.dot(y) * b.InvInertia.y) +
                   z * (torque.dot(z) * b.InvInertia.z);
    return force * b.InvMass + spin.cross(sample);
}
V solve(V x, V y, V z, V rhs)
{
    double a[3][4] {{x.x,y.x,z.x,rhs.x}, {x.y,y.y,z.y,rhs.y}, {x.z,y.z,z.z,rhs.z}};
    for (int c = 0; c < 3; ++c)
    {
        const double pivot = a[c][c];
        assert(pivot > 0);
        for (int j = c; j < 4; ++j) a[c][j] /= pivot;
        for (int i = 0; i < 3; ++i)
        {
            if (i == c) continue;
            const double multiplier = a[i][c];
            for (int j = c; j < 4; ++j) a[i][j] -= multiplier * a[c][j];
        }
    }
    return {a[0][3], a[1][3], a[2][3]};
}
void check(Joint3Dof& joint, Vector3 point, bool pair)
{
    const auto& a = *joint.ICS1;
    const auto& b = *joint.ICS2;
    const V pa = read(point - a.Matrix.m3), pb = read(point - b.Matrix.m3);
    const V ja = read(joint.Position - a.Matrix.m3), jb = read(joint.Position - b.Matrix.m3);
    Matrix34 result;
    result.m3 = {7,8,9};
    if (pair) joint.GetCMatrix(&a, &b, result, point);
    else joint.GetCMatrix(&a, result, point);
    assert(result.m3 == Vector3());
    const V axes[3] {{1,0,0}, {0,1,0}, {0,0,1}};
    const V rows[3] {read(result.m0),read(result.m1),read(result.m2)};
    V mobility[3];
    for (int k = 0; k < 3; ++k)
        mobility[k] = impulse(a,ja,ja,axes[k]) + impulse(b,jb,jb,axes[k]);
    for (V axis : axes)
    {
        V direct = impulse(a,pa,pa,axis);
        V change = impulse(a,pa,ja,axis);
        if (pair)
        {
            direct = direct + impulse(b,pb,pb,axis);
            change = change + impulse(b,pb,ja,axis);
        }
        V force = solve(mobility[0], mobility[1], mobility[2], change);
        V expected = direct - impulse(a,ja,pa,force);
        if (pair) expected = expected - impulse(b,ja,pb,force);
        for (int i = 0; i < 3; ++i)
        {
            const double value = expected.dot(axes[i]);
            assert(std::fabs(value - rows[i].dot(axis)) < 3e-5 * (1 + std::fabs(value)));
        }
    }
}

int main()
{
    Matrix34 cross = IDENTITY;
    CrossProdMatrix(&cross, {1,2,3});
    assert(cross.m0 == Vector3(0,-3,2) && cross.m1 == Vector3(3,0,-1));
    assert(cross.m2 == Vector3(-2,1,0) && cross.m3 == Vector3());
    asInertialCS a {IDENTITY, {0.25f,0.5f,0.75f}, 0.5f};
    asInertialCS b {IDENTITY, {0.8f,0.4f,0.2f}, 0.25f};
    Joint3Dof joint {&a, &b, {}};
    check(joint, {}, false);
    check(joint, {}, true);
    a.Matrix = {{0,1,0}, {-1,0,0}, {0,0,1}, {-1,0.25f,0.125f}};
    b.Matrix = {{0.6f,0,0.8f}, {0,1,0}, {-0.8f,0,0.6f}, {1.5f,-0.25f,0}};
    joint.Position = {0.25f,0.125f,-0.5f};
    for (int x = -3; x <= 3; ++x)
        for (int y = -3; y <= 3; ++y)
            for (int z = -3; z <= 3; ++z)
            {
                Vector3 point {x*0.5f,y*0.25f,z*0.5f};
                check(joint, point, false);
                check(joint, point, true);
            }
    assert(!warnings);
    a.InvMass = b.InvMass = 0;
    a.InvInertia = b.InvInertia = {};
    Matrix34 singular = IDENTITY;
    joint.GetCMatrix(&a, singular, {});
    assert(warnings == 1 && singular.m0 == Vector3() && singular.m1 == Vector3() && singular.m2 == Vector3());
}
'''


if __name__ == "__main__":
    unittest.main()
