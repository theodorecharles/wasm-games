"""Joined-body update translated from the supplied Open1560 source."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 joint update assembly")
    return _SOURCE


_SOURCE = r'''// Generated from the pinned GPL-3.0 Open1560 game.asm.
#include "arts7/sim.h"
#include "mmphysics/inertia.h"
#include "mmphysics/joint3dof.h"
#include <algorithm>
#include <cmath>

// game.asm 507174-507179. Only discrepancy is written by Update.
Vector3 Veldiscrepancy {};
Vector3 discrepancy {};

namespace {
Matrix34 worldInertia(const Matrix34& rotation, const Matrix34& transpose, const Vector3& diagonal)
{
    const Matrix34 local {{diagonal.x,0,0}, {0,diagonal.y,0}, {0,0,diagonal.z}, {}};
    Matrix34 product, tensor;
    product.Dot(transpose, local);
    tensor.Dot(product, rotation);
    return tensor;
}

Vector3 jointCross(const Vector3& a, const Vector3& b)
{
    return {f32(double(a.y) * b.z - double(a.z) * b.y),
            f32(double(a.z) * b.x - double(a.x) * b.z),
            f32(double(a.x) * b.y - double(a.y) * b.x)};
}

Vector3 angularContribution(const Vector3& velocity, const Vector3& torque,
    const Matrix34& inertia, const Matrix34& inverse, const Matrix34& cross)
{
    const Vector3 momentum = velocity ^ inertia;
    const Vector3 correction = torque - jointCross(velocity, momentum);
    return (correction ^ inverse) ^ cross;
}

// Integrate the joint force halfway through the average rotation of the
// two bodies, including the original small-angle approximation.
void rotateJointForce(Vector3& force, const Vector3& rotation)
{
    const f32 length2 = rotation.Mag2();
    if (!(length2 > 1.0e-5)) return;
    const f32 length = std::sqrt(length2);
    const f32 reciprocal = 1.0f / length;
    const Vector3 axis = rotation * reciprocal;
    const f32 half = length * 0.5f;
    Matrix34 matrix;
    matrix.RotateAbs(axis, half);
    const f32 projection = f32((double(axis.x) * force.x + double(axis.z) * force.z) +
                               double(axis.y) * force.y);
    const Vector3 parallel = axis * projection;
    force = matrix.RotateNoTrans(force - parallel) + parallel;
    force *= length2 < 1.0f ? f32(1.0 - double(length2) * (1.0f / 24.0f))
                            : f32(2.0 * std::sin(double(half)) * reciprocal);
}
}

// game.asm 275525-276934.
void Joint3Dof::Update()
{
    if (JointFlags & JOINT_FLAG_BROKEN)
    {
        asNode::Update();
        return;
    }
    Matrix34 first = ICS1->Matrix, second = ICS2->Matrix;
    first.m3 = second.m3 = {};
    Matrix34 firstT, secondT;
    firstT.Transpose(first);
    secondT.Transpose(second);
    ICS1->FinishForces();
    ICS2->FinishForces();

    Matrix34 a, b;
    ICS1->CalcCMatrix(a, Position);
    ICS2->CalcCMatrix(b, Position);
    a.m0 += b.m0;
    a.m1 += b.m1;
    a.m2 += b.m2;
    const Matrix34 constraint = a.Inverse();
    const Vector3 arm1 = Position - ICS1->Matrix.m3;
    const Vector3 arm2 = Position - ICS2->Matrix.m3;
    Matrix34 cross1, cross2;
    CrossProdMatrix(&cross1, arm1);
    CrossProdMatrix(&cross2, arm2);
    const Matrix34 inertia1 = worldInertia(first, firstT, ICS1->Inertia);
    const Matrix34 inverse1 = inertia1.Inverse();
    const Matrix34 inertia2 = worldInertia(second, secondT, ICS2->Inertia);
    const Matrix34 inverse2 = inertia2.Inverse();

    f32 leanAngle {}, leanSpeed {}, rollAngle {}, rollSpeed {};
    Vector3 leanAxis;
    Matrix34 oriented2;
    if (JointFlags & JOINT_FLAG_LIMIT)
    {
        Matrix34 oriented1, inv1, inv2;
        oriented2.Dot3x3(Orientation2, second);
        oriented1.Dot3x3(Orientation1, first);
        inv2.Transpose(oriented2);
        inv1.Transpose(oriented1);
        DoJointTorque(oriented1, inv1, oriented2, inv2, leanAngle, leanSpeed, leanAxis, rollAngle, rollSpeed);
    }

    const f32 rate = Sim()->inv_seconds_;
    const auto force1 = ICS1->LinearForce + ICS1->LinearImpulse * rate;
    const auto torque1 = ICS1->AngularTorque + ICS1->AngularImpulse * rate;
    const auto force2 = ICS2->LinearForce + ICS2->LinearImpulse * rate;
    const auto torque2 = ICS2->AngularTorque + ICS2->AngularImpulse * rate;
    const auto& w1 = ICS1->AngularVelocity;
    const auto& w2 = ICS2->AngularVelocity;
    Vector3 difference = force2 * ICS2->InvMass;
    difference += jointCross(w2, jointCross(w2, arm2));
    difference += angularContribution(w2, torque2, inertia2, inverse2, cross2);
    difference -= force1 * ICS1->InvMass;
    difference -= jointCross(w1, jointCross(w1, arm1));
    difference -= angularContribution(w1, torque1, inertia1, inverse1, cross1);
    const auto velocity1 = ICS1->GetVelocity(&Position);
    const auto velocity2 = ICS2->GetVelocity(&Position);
    difference += ((velocity2 - velocity1) * 0.33f) * rate;
    Vector3 force = difference ^ constraint;

    if (JointFlags & JOINT_FLAG_LIMIT)
    {
        f32 lean {}, roll {};
        if (leanAngle >= LeanLimit1)
            lean = std::max(0.0f, f32(leanSpeed + 3.0 * (double(leanAngle) - LeanLimit1)));
        if (rollAngle > RollLimit2)
            roll = std::max(0.0f, f32(rollSpeed + 3.0 * (double(rollAngle) - RollLimit2)));
        else if (rollAngle < RollLimit1)
            roll = std::min(0.0f, f32(rollSpeed + 3.0 * (double(rollAngle) - RollLimit1)));
        if (lean != 0 || roll != 0)
            DoJointLimits(lean, leanAxis, roll, oriented2.m2, force, constraint, inverse1, inverse2, cross1, cross2);
    }

    if (ForceLimit > 0 && double(ForceLimit) * ForceLimit <
        (double(force.y) * force.y + double(force.z) * force.z) + double(force.x) * force.x)
        BreakJoint();

    ICS1->ApplyTorque(jointCross(arm1, force));
    ICS2->ApplyTorque(jointCross(-arm2, force));
    rotateJointForce(force, ((w1 + w2) * 0.5f) * Sim()->GetUpdateDelta());
    ICS1->ApplyForce(force);
    ICS2->ApplyForce(-force);
    ICS1->ApplyPush(ICS2->LinearPush);
    ICS2->LinearPush = ICS1->LinearPush;
    ICS1->FinishUpdate();
    ICS2->FinishUpdate();

    const auto hitch1 = Offset1 ^ ICS1->Matrix;
    const auto hitch2 = Offset2 ^ ICS2->Matrix;
    discrepancy = hitch2 - hitch1;
    // Both operands are [ebp-0F8h] at 276896 and 276903.
    SetPosition((hitch1 + hitch1) * 0.5f);
    ICS1->asLinearCS::Update();
    ICS2->asLinearCS::Update();
    asNode::Update();
}
'''
