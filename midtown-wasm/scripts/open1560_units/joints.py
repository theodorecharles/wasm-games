"""Pinned Open1560 hitch setup, external forces and aerodynamic damping."""

from hashlib import sha256


def _aero(source):
    gap = "    u8 gap20[0x54];"
    if source.count(gap) != 1:
        raise ValueError("Unexpected asAero payload")
    source = source.replace('#include "arts7/node.h"', '#include "arts7/node.h"\n#include "vector7/vector3.h"')
    return source.replace(gap, """    class asInertialCS* ICS;
    Vector3 CDamp, VelDamp, Vel2Damp;
    Vector3 AngCDamp, AngVelDamp, AngVel2Damp;
    i32 Enabled;
    f32 Multiplier;""")


PORTS = {"mmphysics/aero.h": (
    "fbd2e4623c6142be602dd5f610d462957c3f5e6cf4508d654da266041d5e6106", _aero)}


def generate(assembly):
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Expected supplied Open1560 assembly")
    return HEADERS + HITCH + INERTIA + FORCES + AERO


HEADERS = r"""
#include "arts7/sim.h"
#include "dyna7/dyna.h"
#include "mmphysics/inertia.h"
#include "mmphysics/aero.h"
#include "mmphysics/joint3dof.h"
#include "vector7/algmath.h"
#include <cmath>
#include <limits>
static_assert(sizeof(asAero) == sizeof(asNode) + 0x54);
static_assert(sizeof(Joint3Dof) == sizeof(JointedStruct) + 0xC0);
"""


HITCH = r"""
Joint3Dof::Joint3Dof() { Init(); }

void Joint3Dof::Init()
{
    LeanLimit1 = RollLimit2 = 0x1.921fb6p+1f;
    RollLimit1 = -LeanLimit1;
    LeanLimit2 = RollLimit3 = 1;
    ForceLimit = 0;
    JointFlags = 0;
    FrictionLean = FrictionRoll = {0, 0, 0};
    Orientation1.Identity();
    Orientation2.Identity();
}

void Joint3Dof::Reset() { asNode::Reset(); }

void Joint3Dof::InitJoint3Dof(asInertialCS* a, const Vector3& first,
                             asInertialCS* b, const Vector3& second)
{
    ICS1 = a;
    ICS2 = b;
    Offset1 = first;
    Offset2 = second;
    SetPosition(ORIGIN);
    ICS1->Constraints = ICS2->Constraints = 0x40;
    ICS1->Joint = ICS2->Joint = this;
}

void Joint3Dof::SetPosition(const Vector3& p)
{
    const auto place = [&p](asInertialCS* body, const Vector3& offset) {
        body->Matrix.m3 = p;
        Vector3 translated;
        translated.Dot(-offset, body->Matrix);
        body->Matrix.m3 = translated;
    };
    place(ICS1, Offset1);
    place(ICS2, Offset2);
    Position = p;
}

void Joint3Dof::SetFrictionLean(f32 x, f32 y, f32 z)
{
    FrictionLean = {x, y, z};
    SetJointForceFlag();
}

void Joint3Dof::SetFrictionRoll(f32 x, f32 y, f32 z)
{
    FrictionRoll = {x, y, z};
    SetJointForceFlag();
}

void Joint3Dof::SetLeanLimit(f32 first, f32 second)
{
    LeanLimit1 = first;
    LeanLimit2 = second;
    SetJointForceFlag();
}

void Joint3Dof::SetRollLimit(f32 first, f32 second, f32 third)
{
    RollLimit1 = first;
    RollLimit2 = second;
    RollLimit3 = third;
    SetJointForceFlag();
}

void Joint3Dof::SetRestOrientMat(const Matrix34& second)
{
    Orientation2 = second;
    Orientation2.m3 = {0, 0, 0};
    Orientation1.Identity();
}

void Joint3Dof::SetRestOrientMat(const Matrix34& first, const Matrix34& second)
{
    Orientation1 = first;
    Orientation1.m3 = {0, 0, 0};
    Orientation2 = second;
    Orientation2.m3 = {0, 0, 0};
}

void Joint3Dof::SetJointForceFlag()
{
    const auto nonzero = [](const Vector3& v) { return v.x != 0 || v.y != 0 || v.z != 0; };
    if (nonzero(FrictionLean) || nonzero(FrictionRoll) || !(LeanLimit1 >= 0x1.921fb6p+1f))
        JointFlags |= JOINT_FLAG_LIMIT;
    else
        JointFlags &= ~JOINT_FLAG_LIMIT;
}

void Joint3Dof::BreakJoint()
{
    JointFlags |= JOINT_FLAG_BROKEN;
    ICS1->Constraints &= ~0x40;
    ICS2->Constraints &= ~0x40;
}

void Joint3Dof::UnbreakJoint()
{
    JointFlags &= ~JOINT_FLAG_BROKEN;
    ICS1->Constraints |= 0x40;
    ICS2->Constraints |= 0x40;
}
"""


FORCES = r"""
void asInertialCS::ApplyForce(const Vector3& value)
{
    LinearForce += value;
#ifdef ARTS_DEV_BUILD
    if (Sim()->IsDebugDrawEnabled() && (DynaDrawMode & 16))
        DrawForce(value * (1.0f / Mass), ForceColor);
#endif
}

void asInertialCS::ApplyForce(const Vector3& value, const Vector3& point)
{
    LinearForce += value;
    AngularTorque += (point - World.m3) % value;
#ifdef ARTS_DEV_BUILD
    if (Sim()->IsDebugDrawEnabled() && (DynaDrawMode & 16))
        DrawForce(value * (1.0f / Mass), point, ForceColor);
#endif
}

void asInertialCS::ApplyTorque(const Vector3& value)
{
    AngularTorque += value;
#ifdef ARTS_DEV_BUILD
    if (Sim()->IsDebugDrawEnabled() && (DynaDrawMode & 16))
        DrawForce(value * (1.0f / Mass), TorqueColor);
#endif
}

void asInertialCS::ApplyImpulse(const Vector3& impulse, const Vector3& point)
{
    LinearImpulse += impulse;
    AngularImpulse += (point - World.m3) % impulse;
#ifdef ARTS_DEV_BUILD
    if (Sim()->IsDebugDrawEnabled() && (DynaDrawMode & 16))
        DrawForce(impulse * (1.0f / Mass), point, ImpulseColor);
#endif
}

void asInertialCS::ApplyAngImpulse(const Vector3& impulse)
{
    AngularImpulse += impulse;
#ifdef ARTS_DEV_BUILD
    if (Sim()->IsDebugDrawEnabled() && (DynaDrawMode & 16))
        DrawForce(impulse * (1.0f / Mass), ImpulseColor);
#endif
}

Vector3 asInertialCS::GetVelocity(const Vector3* point)
{
    return point ? LinearVelocity + (AngularVelocity % (*point - World.m3)) : LinearVelocity;
}

void asInertialCS::MoveICS()
{
    if (NumImpulses != 0)
    {
        Matrix.m3 += LinearPush;
        FramePush += LinearPush;
        LinearPush = {0, 0, 0};
    }
}

void asInertialCS::Update()
{
    if (Constraints == 0x3F)
    {
        LinearForce = AngularTorque = LinearImpulse = AngularImpulse =
            LinearPush = FramePush = TurnForce = {0, 0, 0};
    }
    else if (Constraints & 0x40)
        return;
    else
    {
        FinishForces();
        FinishUpdate();
    }
    asLinearCS::Update();
}
"""


AERO = r"""
asAero::asAero() : ICS(nullptr), CDamp {}, VelDamp {}, Vel2Damp {},
    AngCDamp {}, AngVelDamp {}, AngVel2Damp {}, Enabled(1), Multiplier(1.0f)
{}

namespace {
f32 dampingAxis(f32 velocity, f32 constant, f32 linear, f32 quadratic)
{
    const int sign = (velocity > 0) - (velocity < 0);
    const f32 base = -sign * constant - linear * velocity;
    // This particular path explicitly calls __ftol on v * abs(v) before
    // applying the quadratic coefficient. Preserve the truncation to zero.
    const double q = static_cast<double>(velocity) * std::fabs(velocity);
    const i32 square = q >= -0x1p31 && q < 0x1p31 ? static_cast<i32>(q) :
        std::numeric_limits<i32>::min();
    return base - square * quadratic;
}

Vector3 aeroAxes(const Matrix34& matrix, const Vector3& speed,
                 const Vector3& friction, const Vector3& linear, const Vector3& quadratic)
{
    return {dampingAxis(matrix.m0 ^ speed, friction.x, linear.x, quadratic.x),
            dampingAxis(matrix.m1 ^ speed, friction.y, linear.y, quadratic.y),
            dampingAxis(matrix.m2 ^ speed, friction.z, linear.z, quadratic.z)};
}
}

void asAero::Update()
{
    if (Enabled)
    {
        Vector3 force = aeroAxes(ICS->Matrix, ICS->LinearVelocity, CDamp, VelDamp, Vel2Damp);
        force *= ICS->Mass * Multiplier;
        Vector3 world;
        world.Dot3x3(force, ICS->Matrix);
        ICS->ApplyForce(world);
        Vector3 torque = aeroAxes(ICS->Matrix, ICS->AngularVelocity, AngCDamp, AngVelDamp, AngVel2Damp);
        torque.x *= ICS->Inertia.x * Multiplier;
        torque.y *= ICS->Inertia.y * Multiplier;
        torque.z *= ICS->Inertia.z * Multiplier;
        world.Dot3x3(torque, ICS->Matrix);
        ICS->ApplyTorque(world);
    }
    asNode::Update();
}
"""

INERTIA = r"""
namespace {
void clearFrameForces(asInertialCS& b)
{
    b.LinearForce = b.AngularTorque = b.LinearImpulse = b.AngularImpulse =
        b.LinearPush = b.FramePush = b.TurnForce = {0, 0, 0};
}

void mergePush(Vector3& total, const Vector3& incoming)
{
    const f32 dot = total ^ incoming;
    if (dot < 0)
        total += incoming;
    else
    {
        const f32 norm2 = incoming ^ incoming;
        if (norm2 > 0)
        {
            const Vector3 difference = incoming * (dot / norm2) - incoming;
            if ((difference ^ incoming) < 0)
                total -= difference;
        }
    }
}
}

void asInertialCS::ApplyPush(const Vector3& value, [[maybe_unused]] const Vector3& point)
{
    mergePush(LinearPush, value);
#ifdef ARTS_DEV_BUILD
    if (Sim()->IsDebugDrawEnabled() && (DynaDrawMode & 0x1000))
        DrawForce(value, point, PushColor);
#endif
}

void asInertialCS::ApplyPush(const Vector3& value)
{
    mergePush(LinearPush, value);
#ifdef ARTS_DEV_BUILD
    if (Sim()->IsDebugDrawEnabled() && (DynaDrawMode & 0x1000))
        DrawForce(value, PushColor);
#endif
}

void asInertialCS::DoConstrain()
{
    auto constrain = [&](i32 bit, f32 Vector3::*axis)
    {
        if (Constraints & bit)
            LinearMomentum.*axis = LinearForce.*axis = LinearImpulse.*axis = LinearPush.*axis = 0;
        if (Constraints & (bit << 3))
            AngularMomentum.*axis = AngularTorque.*axis = AngularImpulse.*axis = 0;
    };
    constrain(1, &Vector3::x);
    constrain(2, &Vector3::y);
    constrain(4, &Vector3::z);
}

void asInertialCS::FinishForces()
{
    if (NumImpulses)
    {
        const f32 reciprocal = 1.0f / static_cast<f32>(NumImpulses);
        LinearImpulse *= reciprocal;
        AngularImpulse *= reciprocal;
        NumImpulses = 0;
    }
    const f32 dt = Sim()->GetUpdateDelta();
    FrameVelocity = (LinearPush + FramePush) * Sim()->inv_seconds_ + LinearVelocity;
    if (State == ICS_STATE_ASLEEP || (Constraints & 0x400))
    {
        clearFrameForces(*this);
        return;
    }
    if (State == ICS_STATE_AWAKE)
    {
        const Vector3 impulseVelocity = LinearImpulse * InvMass;
        if ((FrameVelocity ^ FrameVelocity) < Vel2 && (impulseVelocity ^ impulseVelocity) < Vel2 &&
            (AngularVelocity ^ AngularVelocity) < AngVel2)
        {
            Counter += dt;
            if (Counter > Time)
            {
                State = ICS_STATE_ASLEEP;
                Counter = 0;
                ForceLimit2 = std::numeric_limits<f32>::max();
                ImpulseLimit2 = Mass * Mass * Vel2;
                LinearVelocity = AngularVelocity = {0, 0, 0};
            }
        }
        else
            Counter = 0;
    }
    ApplyForce(Gravity * Mass);
    if (Constraints & 0x3F) DoConstrain();
}

void asInertialCS::FinishUpdate()
{
    if (State == ICS_STATE_ASLEEP || (Constraints & 0x400)) return;
    const f32 dt = Sim()->GetUpdateDelta();
    Matrix.m3 += LinearPush;
    LinearMomentum += LinearImpulse;
    AngularMomentum += AngularImpulse;
    LinearMomentum += LinearForce * dt;
    LinearVelocity = LinearMomentum * InvMass;
    Matrix.m3 += LinearVelocity * dt;
    AngularMomentum += AngularTorque * dt;
    Vector3 local {Matrix.m0 ^ AngularMomentum, Matrix.m1 ^ AngularMomentum, Matrix.m2 ^ AngularMomentum};
    if (LimitAngVelocity)
    {
        // All axes share a single scale, preserving the momentum direction.
        f32 scale = 1.0f;
        auto limit = [&](f32 speed)
        {
            if (speed * scale > MaxAngVelocity)
                scale = MaxAngVelocity / speed;
            else if (speed * scale < -MaxAngVelocity)
                scale = -MaxAngVelocity / speed;
        };
        limit(local.x * InvInertia.x);
        limit(local.y * InvInertia.y);
        limit(local.z * InvInertia.z);
        local *= scale;
        AngularMomentum *= scale;
    }
    AngularVelocity = (Matrix.m0 * local.x) * InvInertia.x;
    AngularVelocity += (Matrix.m1 * local.y) * InvInertia.y;
    AngularVelocity += (Matrix.m2 * local.z) * InvInertia.z;
    const Vector3 delta = AngularVelocity * dt + TurnForce;
    const f32 length2 = delta ^ delta;
    if (length2 != 0)
    {
        const f32 angle = invsqrtf_fast(length2) * length2;
        Matrix.Rotate(delta * (1.0f / angle), angle);
    }
    clearFrameForces(*this);
}

void asInertialCS::CalcCMatrix(Matrix34& output, const Vector3& point) const
{
    const Vector3 p = point - Matrix.m3;
    Matrix34 cross {};
    cross.m0 = {0, -p.z, p.y};
    cross.m1 = {p.z, 0, -p.x};
    cross.m2 = {-p.y, p.x, 0};
    Matrix34 rotated {}, transpose {};
    rotated.Dot3x3(Matrix, cross);
    transpose.Transpose(rotated);
    rotated.m0 *= InvInertia.x;
    rotated.m1 *= InvInertia.y;
    rotated.m2 *= InvInertia.z;
    output.Dot3x3(transpose, rotated);
    output.m0.x += InvMass;
    output.m1.y += InvMass;
    output.m2.z += InvMass;
    output.m3 = {0, 0, 0};
}

void asInertialCS::GetCMatrix(Matrix34& output, const Vector3& point) const
{
    if (Constraints & 0x40)
        Joint->GetCMatrix(this, output, point);
    else if (Constraints & 0x80)
        output.m0 = output.m1 = output.m2 = output.m3 = {0, 0, 0};
    else
        CalcCMatrix(output, point);
}
"""
