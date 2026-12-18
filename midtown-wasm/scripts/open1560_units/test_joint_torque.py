"""Synthetic hitch fixtures using the supplied vector, matrix and impulse code."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from . import cells, effects, joint_torque, joints, views
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import cells, effects, joint_torque, joints, views
    from test_paths import ENGINE_ROOT, TEST_ROOT

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import math_source

CODE = ENGINE_ROOT / "code/midtown"


def _method(text, name):
    start = text.index(name)
    return text[start:text.index("\n}", start) + 2] + "\n"


class HitchTests(unittest.TestCase):
    def test_assembly_guard(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            joint_torque.generate("missing")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "needs pinned game and compiler")
    def test_joint_response(self):
        assembly = (CODE / "game.asm").read_text()
        source = joint_torque.generate(assembly)[len(joint_torque.HEADERS):]
        owner = (CODE / "mmphysics/joint3dof.h").read_text()
        decls = []
        for name in ("DoJointTorque", "DoJointLimits"):
            start = owner.index(f"void {name}(")
            decls.append(owner[start:owner.index(";", start) + 1])
        cpp = SAMPLE.replace("@DECLS@", "\n".join(decls))
        math = math_source(assembly)
        cpp += math[math.index("namespace {"):math.index("void Matrix44::Identity()")]
        cpp += _method((CODE / "vector7/vector3.cpp").read_text(), "void Vector3::Dot(")
        roots = cells.generate(assembly)
        for method in ("double cellDot(", "f32 sqrtf_faster(", "f32 Vector3::Mag("):
            cpp += _method(roots, method)
        cpp += _method(views.generate(assembly), "f32 Vector3::InvMag(")
        cpp += _method(effects.generate(assembly), "void Vector3::Scale(")
        cpp += _method(joints.FORCES, "void asInertialCS::ApplyTorque(")
        cpp += _method(joints.FORCES, "void asInertialCS::ApplyAngImpulse(")
        cpp += source + CHECKS
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            executable = Path(tmp) / "hitch"
            command = ["c++", "-std=c++17", "-m32", "-msse2", "-ffp-contract=off",
                       "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-include", "cstring",
                       "-include", str(CODE / "arts_pch.h"), "-I" + str(CODE),
                       "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                       "-fsanitize=undefined", "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", str(executable)]
            subprocess.run(command, cwd=tmp, check=True, env=dict(os.environ, TMPDIR=tmp),
                           text=True, input=cpp, timeout=30)
            subprocess.run([str(executable)], cwd=tmp, check=True, timeout=5)


SAMPLE = r"""
#include "vector7/matrix34.h"
#include <cassert>
#include <cmath>

static constexpr int MathSpeed=0;
f32 invsqrtf_fast(f32 value){return 1.0f/std::sqrt(value);}
f32 flt_719110=static_cast<f32>(2.0*std::sqrt(12.73239517211914));
struct Clock { f32 inv_seconds_=4; f32 GetUpdateDelta(){return 0.25f;} } clock_;
auto Sim(){return &clock_;}
struct asInertialCS {
    Matrix34 Matrix{IDENTITY};
    Vector3 AngularVelocity{}, AngularTorque{}, AngularImpulse{}, InvInertia{1,1,0.5f};
    f32 InvMass=0.5f;
    void ApplyTorque(const Vector3&);
    void ApplyAngImpulse(const Vector3&);
};
struct Joint3Dof {
    asInertialCS* ICS1;
    asInertialCS* ICS2;
    Vector3 Position{}, Offset1{1,0,0}, Offset2{2,0,0};
    Vector3 FrictionLean{}, FrictionRoll{};
    f32 LeanLimit2=1, RollLimit3=1;
    @DECLS@
};
"""


CHECKS = r"""
bool near(f32 a,f32 b){return std::abs(a-b)<0.00005f;}
void check(const Vector3& value, f32 x, f32 y, f32 z){
    assert(near(value.x,x)&&near(value.y,y)&&near(value.z,z));
}
int main(){
    asInertialCS a,b;
    b.InvMass=0.25f;
    Joint3Dof joint{&a,&b};
    Matrix34 identity{IDENTITY}, zero{};
    f32 lean, speed, roll=55.0f, spin;
    Vector3 axis{}, force{};
    auto torque = [&](const Matrix34& second,const Matrix34& inverse) {
        a.AngularTorque=b.AngularTorque={0,0,0};
        joint.DoJointTorque(identity,identity,second,inverse,lean,speed,axis,roll,spin);
        check(a.AngularTorque+b.AngularTorque,0,0,0);
    };
    torque(identity,identity);
    assert(!lean && !speed && !spin && roll==55);
    check(axis,1,0,0);
    check(b.AngularTorque,0,0,0);
    joint.FrictionLean={0,1,0};
    b.AngularVelocity={0.75f,0.75f,1};
    torque(identity,identity);
    assert(speed==-0.75f && spin==-1 && roll==55);
    check(b.AngularTorque,0,0,0);
    b.AngularVelocity={3,4,1};
    torque(identity,identity);
    check(b.AngularTorque,-9.6f,-12.8f,0);
    joint.FrictionLean={0,0,1};
    torque(identity,identity);
    check(b.AngularTorque,-4.8f*flt_719110,-6.4f*flt_719110,0);
    joint.FrictionLean={1,0,0};
    b.AngularVelocity={0,0,0};
    Matrix34 tilted{IDENTITY};
    tilted.m2={0,1,0};
    tilted.m1={0,0,-1};
    torque(tilted,identity);
    assert(near(lean,1.57079633f));
    check(axis,1,0,0);
    check(b.AngularTorque,32.0f,0,0);
    joint.FrictionLean={0,0,0};
    joint.FrictionRoll={1,0,0};
    Matrix34 quarter{IDENTITY};
    quarter.m0={0,1,0};
    quarter.m1={-1,0,0};
    torque(identity,quarter);
    assert(near(roll,1.57079633f));
    check(b.AngularTorque,0,0,20);
    joint.FrictionRoll={0,1,1};
    b.AngularVelocity={0,0,2};
    torque(identity,identity);
    assert(!roll && spin==-2);
    check(b.AngularTorque,0,0,-10-2*flt_719110);
    b.AngularVelocity={0,0,-2};
    torque(identity,identity);
    check(b.AngularTorque,0,0,10+2*flt_719110);
    joint.FrictionRoll={0,1,0};
    b.AngularVelocity={0,0,1e-6f};
    torque(identity,identity);
    check(b.AngularTorque,0,0,0);
    // A perfectly inverted hinge and a centered pivot must remain finite.
    joint.Offset1=joint.Offset2={0,0,0};
    joint.FrictionLean={1,1,1};
    tilted.m2={0,0,-1};
    torque(tilted,identity);
    assert(near(lean,3.14159265f));
    check(b.AngularTorque,0,0,0);

    const Vector3 x{1,0,0}, y{0,1,0};
    auto limits = [&](f32 l, f32 r, const Matrix34& cross) {
        joint.DoJointLimits(l,x,r,y,force,identity,identity,identity,cross,zero);
    };
    limits(2,-3,zero);
    check(a.AngularImpulse,-2,3,0);
    check(b.AngularImpulse,2,-3,0);
    check(force,0,0,0);
    // Reinforcing motion contributes, opposing motion does not.
    a.AngularImpulse={1,2,0};
    b.AngularImpulse={};
    a.AngularTorque={4,0,0};
    limits(2,-3,zero);
    check(b.AngularImpulse,4,-3,0);
    a.AngularImpulse={-1,-2,0};
    b.AngularImpulse={};
    a.AngularTorque={};
    limits(2,-3,zero);
    check(b.AngularImpulse,2,-5,0);
    a.AngularImpulse=b.AngularImpulse={};
    Matrix34 cross{};
    cross.m0={0,-1,0};
    cross.m1={1,0,0};
    limits(3,0,cross);
    check(b.AngularImpulse,2,0,0);
    check(force,0,-8,0);
    a.AngularImpulse=b.AngularImpulse={};
    joint.Position=b.Matrix.m3=x;
    force={0,0,4};
    joint.RollLimit3=0;
    limits(0,-3,zero);
    check(b.AngularImpulse,0,-2,0);
    check(force,0,0,4);
    a.AngularImpulse=b.AngularImpulse={};
    joint.DoJointLimits(3,x,-2,y,force,zero,zero,zero,zero,zero);
    check(b.AngularImpulse,0,0,0);
    check(force,0,0,4);
}
"""


if __name__ == "__main__":
    unittest.main()
