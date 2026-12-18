"""Synthetic dynamics checks using the staged engine's actual vector math."""

from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from . import joints, impact, solver
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import joints, impact, solver
    from test_paths import ENGINE_ROOT, TEST_ROOT

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import math_source

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


def declarations(source, cls):
    methods = []
    for result, name, args in re.findall(
            rf"^(?:(\w+) )?{cls}::(\w+)(\([^(){{}};]*\)(?: const)?)", source, re.M):
        methods.append(f"{result} {name}{args};")
    return "\n".join(methods)


class JointTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            joints.generate("bad")
        with self.assertRaises(ValueError):
            impact.generate("bad")
        for path, (digest, patch) in joints.PORTS.items():
            with self.assertRaises(ValueError):
                patch("bad")
            if CODE.exists():
                data = (CODE / path).read_bytes()
                self.assertEqual(sha256(data).hexdigest(), digest)
                with self.assertRaises(ValueError):
                    patch(patch(data.decode()))

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "needs engine headers and compiler")
    def test_integration(self):
        assembly = ASM.read_text()
        math = math_source(assembly)
        math = math[math.index("namespace {"):math.index("void Matrix44::Identity()")]
        vec = (CODE / "vector7/vector3.cpp").read_text()
        vec = vec[vec.index("void Vector3::Dot("):vec.index("struct Vector3Type")]
        source = joints.generate(assembly)
        probe = SAMPLE
        for cls in ("asAero", "asInertialCS", "Joint3Dof"):
            probe = probe.replace(f"@{cls}@", declarations(source, cls))
        probe = probe.replace("@MATH@", math + vec)
        cpp = (probe + source[len(joints.HEADERS):] + solver.generate(assembly) +
               CONTACT + impact.generate(assembly)[len(impact.HEADERS):] + CHECKS)
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            out = Path(tmp) / "probe"
            command = ["c++", "-std=c++17", "-m32", "-msse2", "-ffp-contract=off",
                       "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                       "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-include", "cstring",
                       "-include", str(CODE / "arts_pch.h"), "-I" + str(CODE),
                       "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                       "-fsanitize=undefined", "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", str(out)]
            subprocess.run(command, cwd=tmp, check=True, env=dict(os.environ, TMPDIR=tmp),
                           text=True, input=cpp, timeout=30)
            subprocess.run([str(out)], cwd=tmp, check=True, timeout=5)


SAMPLE = r"""
#include "vector7/matrix34.h"
#include <cassert>
#include <cmath>
#include <limits>
@MATH@
#define ICS_STATE_OFF 0
#define ICS_STATE_AWAKE 1
#define ICS_STATE_ASLEEP 2
#define JOINT_FLAG_BROKEN 1
#define JOINT_FLAG_LIMIT 2
Vector3 ORIGIN {};
static int rotations;
static Vector3 axis;
static f32 angle;
void Matrix34::Rotate(const Vector3& v, f32 a) { ++rotations; axis = v; angle = a; }
f32 invsqrtf_fast(f32 x) { return 1.0f / std::sqrt(x); }
struct Clock { f32 inv_seconds_ = 4.0f; f32 GetUpdateDelta() const { return 0.25f; } } timer;
Clock* Sim() { return &timer; }
struct asNode {
    int resets {}, ticks {};
    void Reset() { ++resets; }
    void Update() { ++ticks; }
};
using asLinearCS = asNode;
struct asInertialCS;
struct Joint3Dof : asNode {
    asInertialCS *ICS1 {}, *ICS2 {};
    Vector3 Offset1 {}, Offset2 {}, Position {}, FrictionLean {}, FrictionRoll {};
    Matrix34 Orientation1 {}, Orientation2 {};
    f32 ForceLimit, LeanLimit1, LeanLimit2, RollLimit1, RollLimit2, RollLimit3;
    i32 JointFlags;
    int matrixCalls {};
    void GetCMatrix(const asInertialCS*, Matrix34&, const Vector3&) { ++matrixCalls; }
    void GetCMatrix(const asInertialCS*, const asInertialCS*, Matrix34& m, const Vector3&) {
        ++matrixCalls;
        m.Identity();
    }
    @Joint3Dof@
};
struct asInertialCS : asLinearCS {
    Matrix34 Matrix {IDENTITY}, World {IDENTITY};
    Vector3 LinearForce {}, AngularTorque {}, LinearVelocity {}, AngularVelocity {};
    Vector3 LinearImpulse {}, AngularImpulse {}, LinearMomentum {}, AngularMomentum {};
    Vector3 LinearPush {}, FramePush {}, TurnForce {}, FrameVelocity {}, Gravity {};
    Vector3 Inertia {1,2,4}, InvInertia {1,0.5f,0.25f};
    i32 Constraints {}, NumImpulses {}, State {};
    f32 Counter {}, Time {1}, Vel2 {.1f}, AngVel2 {.1f}, ForceLimit2 {}, ImpulseLimit2 {};
    f32 Mass {2}, InvMass {0.5f}, MaxAngVelocity {4};
    f32 Friction {1};
    bool LimitAngVelocity {};
    Joint3Dof* Joint {};
    @asInertialCS@
};
struct asAero : asNode {
    asInertialCS* ICS;
    Vector3 CDamp, VelDamp, Vel2Damp, AngCDamp, AngVelDamp, AngVel2Damp;
    i32 Enabled;
    f32 Multiplier;
    @asAero@
};
"""


CONTACT = r"""
f32 Vector3::Mag() const { return std::sqrt(*this ^ *this); }
f32 Vector3::InvMag() const { return 1.0f / Mag(); }
struct mmPolygon { u8 MtlIndex {}; };
struct mmIntersection {
    Vector3 Normal {}, Position {};
    mmPolygon* HitPoly {};
    f32 field_78 {};
};
struct agiPhysParameters {
    f32 Friction {}, Elasticity {}, BumpWidth {}, SinkDepth {};
    Vector3 PtxColor {};
};
struct Library {
    agiPhysParameters item {};
    agiPhysParameters& operator[](i32 id) { assert(id == 1); return item; }
    int Count() { return 1; }
} agiPhysLib;
struct mmCullCity {
    bool water {};
    bool IsPolyWater(const mmPolygon*) { return water; }
    static mmCullCity* GetInstance() { static mmCullCity c; return &c; }
};
struct asBound {
    f32 field_28 {};
    asInertialCS* ICS {};
    void* Param {};
    void (*Callback)(void*, asBound*, mmIntersection*, Vector3*, f32, Vector3*) {};
    agiPhysParameters& GetPhysMtl(const mmPolygon&);
    i32 Impact(mmIntersection*, asBound*, i32, i32, i32);
};
"""

CHECKS = r"""
static void impactCases()
{
    asInertialCS a, b;
    asBound first {0, &a}, second {0, &b};
    mmPolygon poly;
    mmIntersection hit;
    hit.HitPoly = &poly;
    hit.Normal = {0, .5f, 0};
    hit.field_78 = .5f;
    auto& fallback = first.GetPhysMtl(poly);
    assert(fallback.Friction == 1 && fallback.PtxColor.z == 1);
    poly.MtlIndex = 8;
    assert(&first.GetPhysMtl(poly) == &fallback);
    poly.MtlIndex = 1;
    assert(&first.GetPhysMtl(poly) == &agiPhysLib.item);
    poly.MtlIndex = 0;
    int calls = 0;
    first.Param = &calls;
    first.Callback = [](void* p, asBound*, mmIntersection*, Vector3*, f32 mag, Vector3* impulse) {
        ++*static_cast<int*>(p);
        assert(std::fabs(impulse->Mag() - mag) < 1.0e-6f);
    };
    a.LinearVelocity = {0, 1, 0};
    first.Impact(&hit, nullptr, 0, 0, 0);
    assert(hit.Normal.y == 1 && !calls && !a.NumImpulses);
    a.LinearVelocity.y = -1;
    first.Impact(&hit, nullptr, 0, 0, 0);
    assert(a.NumImpulses == 1 && calls == 2 && a.LinearImpulse.y == 2 && a.LinearPush.y == .5f);
    a = {};
    a.LinearVelocity.y = -1;
    first.Impact(&hit, &second, 0, 0, 0);
    assert(a.LinearImpulse.y == 1 && b.LinearImpulse.y == -1);
    assert(a.LinearPush.y == .25f && b.LinearPush.y == -.25f);
    a = {}; b = {};
    a.LinearVelocity = {3, -1, 0};
    first.Impact(&hit, nullptr, 0, 0, 0);
    assert(a.LinearImpulse.x == -2 && a.LinearImpulse.y == 2);
    a = {}; b = {};
    a.LinearVelocity.y = -1;
    b.ImpulseLimit2 = 1;
    assert(first.Impact(&hit, &second, 1, 0, 0));
    assert(a.LinearImpulse.y == 1.5f && b.LinearImpulse.y == -.5f);
    a = {}; b = {};
    a.LinearVelocity.y = -1;
    b.ImpulseLimit2 = 4;
    assert(!first.Impact(&hit, &second, 1, 0, 0));
    assert(a.LinearImpulse.y == 2 && !b.NumImpulses);
    a = {};
    mmCullCity::GetInstance()->water = true;
    a.LinearVelocity.y = -1;
    first.Impact(&hit, nullptr, 0, 0, 0);
    assert(a.NumImpulses == 1 && !a.LinearImpulse.y && !a.LinearPush.y);
    mmCullCity::GetInstance()->water = false;
    a = {};
    hit.Normal = {};
    hit.HitPoly = nullptr;
    a.Matrix.m3 = {0, 5, 0};
    first.Impact(&hit, nullptr, 0, 0, 0);
    assert(hit.Normal.y == 1 && std::fabs(hit.field_78 - .02f) < 1.e-6f);
}

int main()
{
    impactCases();
    asInertialCS a, b;
    Joint3Dof hitch;
    hitch.InitJoint3Dof(&a, {1, 2, 3}, &b, {-2, -3, -4});
    assert(a.Matrix.m3.x == -1 && b.Matrix.m3.z == 4);
    hitch.SetPosition({3, 4, 5});
    assert(a.Matrix.m3.y == 2 && b.Matrix.m3.x == 5);
    assert(a.Joint == &hitch && b.Joint == &hitch);
    hitch.SetFrictionLean(1, 0, 0);
    assert(hitch.JointFlags == JOINT_FLAG_LIMIT);
    hitch.BreakJoint();
    assert(!a.Constraints && !b.Constraints && hitch.JointFlags == 3);
    hitch.SetFrictionLean(0, 0, 0);
    assert(hitch.JointFlags == JOINT_FLAG_BROKEN);
    hitch.UnbreakJoint();
    assert(a.Constraints == 64 && b.Constraints == 64 && !hitch.JointFlags);
    Matrix34 c {};
    a.GetCMatrix(c, {});
    assert(hitch.matrixCalls == 1);
    a.Update();
    assert(!a.ticks);
    hitch.Reset();
    assert(hitch.resets == 1);
    a.Constraints = 0;
    a.Matrix.Identity();
    a.World.m3 = {3, 0, 1};
    Vector3 p {4, 0, 1};
    a.ApplyImpulse({0, 2, 0}, p);
    assert(a.AngularImpulse.z == 2);
    a.ApplyForce({0, 4, 0}, p);
    assert(a.AngularTorque.z == 4);
    a.Update();
    assert(a.ticks == 1 && a.LinearVelocity.y == 1.5f && a.AngularVelocity.z == .75f);
    assert(a.Matrix.m3.y == .375f && rotations == 1 && axis.z == 1 && angle == .1875f);
    assert(a.GetVelocity(&p).y == 2.25f);
    a.ApplyPush({0, 2, 0});
    a.ApplyPush({0, 1, 0}, p);
    assert(a.LinearPush.y == 2);
    a.ApplyPush({0, -1, 0});
    assert(a.LinearPush.y == 1);
    a.NumImpulses = 2;
    a.MoveICS();
    assert(a.LinearPush.y == 0 && a.FramePush.y == 1 && a.Matrix.m3.y == 1.375f);
    a.CalcCMatrix(c, a.Matrix.m3 + Vector3 {1, 0, 0});
    assert(c.m0.x == .5f && c.m1.y == .75f && c.m2.z == 1.0f);
    a.Constraints = 0x80;
    a.GetCMatrix(c, {});
    assert((c.m0 ^ c.m0) + (c.m1 ^ c.m1) + (c.m2 ^ c.m2) == 0);
    a.Constraints = 0x3f;
    a.ApplyForce({1, 2, 3});
    a.Update();
    assert(!a.LinearForce.z && !a.FramePush.y && a.ticks == 2);
    b.Constraints = 0;
    b.State = ICS_STATE_AWAKE;
    for (int i = 0; i < 5; ++i) b.Update();
    assert(b.State == ICS_STATE_ASLEEP && std::fabs(b.ImpulseLimit2 - .4f) < 1.0e-6f && b.Counter == 0);
    asInertialCS f;
    f.LimitAngVelocity = true;
    f.ApplyAngImpulse({10, 10, 0});
    f.Update();
    assert(f.AngularVelocity.x == 4 && f.AngularVelocity.y == 2);
    f.LinearVelocity = {-2, .5f, 1.5f};
    f.AngularVelocity = {1, 0, -1};
    asAero aero;
    aero.ICS = &f;
    aero.CDamp = {1, 2, 3};
    aero.VelDamp = {2, 2, 2};
    aero.Vel2Damp = {1, 1, 1};
    aero.AngCDamp = {1, 1, 1};
    aero.Update();
    assert(f.LinearForce.x == 18 && f.LinearForce.y == -6 && f.LinearForce.z == -16);
    assert(f.AngularTorque.x == -1 && f.AngularTorque.y == 0 && f.AngularTorque.z == 4);
    aero.Enabled = 0;
    aero.Update();
    assert(aero.ticks == 2 && f.LinearForce.x == 18);
}
"""

if __name__ == "__main__":
    unittest.main()
