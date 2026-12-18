"""Paired-body hitch torque and angular-limit response from supplied Open1560."""

from hashlib import sha256
import re
import struct


_PIN = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _scalar(assembly, name):
    double = name.startswith("dbl_")
    form, count = ("dq", 16) if double else ("dd", 8)
    value = re.search(rf"^{name} {form} 0([0-9A-F]{{{count}}})r$", assembly, re.M)
    if not value:
        raise ValueError(f"Unexpected {name} constant")
    number, = struct.unpack(">d" if double else ">f", bytes.fromhex(value[1]))
    return number.hex() + ("" if double else "f")


def generate(assembly):
    if sha256(assembly.encode()).hexdigest() != _PIN:
        raise ValueError("Expected pinned Open1560 assembly for joint torque")
    return (HEADERS + TORQUE + LIMITS).replace(
        "@SPRING@", _scalar(assembly, "flt_61FA90")).replace(
        "@DRY@", _scalar(assembly, "flt_61FACC")).replace(
        "@PI@", _scalar(assembly, "flt_61FAA0")).replace(
        "@EPSILON@", _scalar(assembly, "dbl_61FAB0"))


HEADERS = r"""// Translated from the supplied GPL-3.0 Open1560 game.asm.
#include "arts7/sim.h"
#include "mmphysics/inertia.h"
#include "mmphysics/joint3dof.h"
#include <cmath>

static_assert(sizeof(Joint3Dof) == sizeof(JointedStruct) + 0xC0);
static_assert(sizeof(Matrix34) == 48 && sizeof(Vector3) == 12);
"""


TORQUE = r"""
// Initialized by startup.py, CRT slot 123 (_$E404).
extern f32 flt_719110;

void Joint3Dof::DoJointTorque(const Matrix34& first, const Matrix34& inverseFirst,
    const Matrix34& second, const Matrix34& inverseSecond,
    f32& leanAngle, f32& leanSpeed, Vector3& leanAxis, f32& rollAngle, f32& rollSpeed)
{
    constexpr double epsilon = @EPSILON@;
    constexpr f32 spring = @SPRING@;
    constexpr f32 dry = @DRY@;
    const Vector3& axis = second.m2;
    const Vector3 direction = axis ^ inverseFirst;
    const double angle = direction.z >= 1 ? 0.0 : direction.z <= -1 ? @PI@ : std::acos(double(direction.z));
    leanAngle = static_cast<f32>(angle);
    Vector3 hinge {1, 0, 0};
    if (angle > epsilon && (direction.x != 0 || direction.y != 0))
    {
        hinge = {direction.y, -direction.x, 0};
        hinge.Scale(hinge, hinge.InvMag());
    }
    leanAxis = hinge ^ first;

    // The original spills x then y, retaining z in the x87 stack.
    const f32 x = ICS2->AngularVelocity.x - ICS1->AngularVelocity.x;
    const double y = double(ICS2->AngularVelocity.y) - ICS1->AngularVelocity.y;
    const double z = double(ICS2->AngularVelocity.z) - ICS1->AngularVelocity.z;
    leanSpeed = static_cast<f32>(-((z * leanAxis.z + y * leanAxis.y) + double(x) * leanAxis.x));
    const double spin = -((z * axis.z + double(static_cast<f32>(y)) * axis.y) + double(x) * axis.x);
    rollSpeed = static_cast<f32>(spin);
    const Vector3 transverse {static_cast<f32>(spin * axis.x + x),
        static_cast<f32>(spin * axis.y + static_cast<f32>(y)), static_cast<f32>(spin * axis.z + z)};

    const double a = Offset1.Mag(), b = Offset2.Mag();
    const double denominator = ICS1->InvMass * b + ICS2->InvMass * a;
    // A centered pair of pivots gives the legacy formula a zero denominator.
    const double lever = denominator != 0 ? (a > 0 ? a : 1.0) * (b > 0 ? b : 1.0) / denominator : 0.0;
    const f32 stiffness = static_cast<f32>(lever * spring);
    const f32 damping = static_cast<f32>(lever * flt_719110);
    const f32 resistance = static_cast<f32>(lever * dry);

    Vector3 unit {};
    // The original sums the absolute values of three integers truncated
    // toward zero, so a sub-unit component cannot trigger dry friction.
    if (std::abs(transverse.x) >= 1 || std::abs(transverse.y) >= 1 || std::abs(transverse.z) >= 1)
        unit.Scale(transverse, transverse.InvMag());
    const double restoring = double(FrictionLean.x) * leanAngle * stiffness;
    const f32 dryLean = FrictionLean.y * resistance;
    const double viscous = double(FrictionLean.z) * damping;
    const auto component = [&](f32 directionValue, f32 normal, f32 speed, bool wide) {
        const double pull = restoring * directionValue;
        const double net = (wide ? pull : static_cast<f32>(pull)) - dryLean * normal;
        const double viscousForce = wide ? viscous * speed : static_cast<f32>(viscous) * speed;
        return static_cast<f32>(net - static_cast<f32>(viscousForce));
    };
    Vector3 torque {component(leanAxis.x, unit.x, transverse.x, true),
        component(leanAxis.y, unit.y, transverse.y, false), component(leanAxis.z, unit.z, transverse.z, false)};

    // With no roll friction the caller's roll-angle output is untouched.
    if (FrictionRoll.x != 0 || FrictionRoll.y != 0 || FrictionRoll.z != 0)
    {
        const Vector3 other = leanAxis ^ inverseSecond;
        const double crossX = double(direction.y) * hinge.z - double(direction.z) * hinge.y;
        const double crossY = double(direction.z) * hinge.x - double(direction.x) * hinge.z;
        const double crossZ = double(direction.x) * hinge.y - double(direction.y) * hinge.x;
        const double sine = (crossX * other.x + crossY * other.y) + crossZ * other.z;
        const double cosine = (double(other.x) * hinge.x + double(other.y) * hinge.y) + double(other.z) * hinge.z;
        const double twist = std::atan2(sine, cosine);
        rollAngle = static_cast<f32>(twist);
        const double inertia = double(ICS2->InvInertia.z) + ICS1->InvInertia.z;
        const double scale = inertia != 0 ? 1.0 / inertia : 0.0;
        const f32 drag = static_cast<f32>(scale * flt_719110);
        const f32 friction = static_cast<f32>(scale * dry);
        const double sign = rollSpeed > epsilon ? 1.0 : rollSpeed < -epsilon ? -1.0 : 0.0;
        const double twistForce = ((twist * (scale * spring)) * FrictionRoll.x +
            double(FrictionRoll.z) * rollSpeed * drag) + FrictionRoll.y * sign * friction;
        torque.x = static_cast<f32>(torque.x + twistForce * axis.x);
        torque.y = static_cast<f32>(torque.y + twistForce * axis.y);
        torque.z = static_cast<f32>(torque.z + twistForce * axis.z);
    }
    ICS1->ApplyTorque(-torque);
    ICS2->ApplyTorque(torque);
}
"""


LIMITS = r"""
void Joint3Dof::DoJointLimits(f32 lean, const Vector3& leanAxis, f32 roll, const Vector3& rollAxis,
    Vector3& force, const Matrix34& inverse, const Matrix34& inertia1, const Matrix34& inertia2,
    const Matrix34& cross1, const Matrix34& cross2)
{
    Matrix34 lever {}, other {}, coupling {}, transpose {}, response {};
    lever.Dot3x3(inertia1, cross1);
    other.Dot3x3(inertia2, cross2);
    lever.m0 += other.m0;
    lever.m1 += other.m1;
    lever.m2 += other.m2;
    coupling.Dot3x3(lever, inverse);
    transpose.Transpose(lever);
    response.Dot3x3(coupling, transpose);
    response.m0 += inertia1.m0;
    response.m1 += inertia1.m1;
    response.m2 += inertia1.m2;
    response.m0 += inertia2.m0;
    response.m1 += inertia2.m1;
    response.m2 += inertia2.m2;

    const f32 delta = Sim()->GetUpdateDelta();
    const Vector3 push = force * delta;
    // Evaluate the cross products in wide temporaries, then round the
    // three components once, as at the original Vector3 constructors.
    const auto atHitch = [&](const Vector3& radius) {
        return Vector3 {static_cast<f32>(double(radius.y) * push.z - double(radius.z) * push.y),
            static_cast<f32>(double(radius.z) * push.x - double(radius.x) * push.z),
            static_cast<f32>(double(radius.x) * push.y - double(radius.y) * push.x)};
    };
    const Vector3 a = (ICS1->AngularTorque * delta + ICS1->AngularImpulse) + atHitch(Position - ICS1->Matrix.m3);
    const Vector3 b = (ICS2->AngularTorque * delta + ICS2->AngularImpulse) - atHitch(Position - ICS2->Matrix.m3);
    const Vector3 relative = (a ^ inertia1) - (b ^ inertia2);
    Vector3 impulse {};
    if (lean != 0)
    {
        const double incoming = (double(leanAxis.z) * relative.z + double(leanAxis.y) * relative.y) +
            double(leanAxis.x) * relative.x;
        if (incoming > 0)
            lean = static_cast<f32>(lean + incoming);
        const f32 projected = leanAxis ^ (leanAxis ^ response);
        const double value = projected != 0 ? double(lean) / projected : 0.0;
        impulse = leanAxis * static_cast<f32>((double(LeanLimit2) + 1.0) * value);
    }
    if (roll != 0)
    {
        const f32 incoming = relative ^ rollAxis;
        if ((roll > 0 && incoming > 0) || (roll < 0 && incoming < 0))
            roll += incoming;
        const f32 projected = rollAxis ^ (rollAxis ^ response);
        const double value = projected != 0 ? double(roll) / projected : 0.0;
        impulse += rollAxis * static_cast<f32>((double(RollLimit3) + 1.0) * value);
    }
    ICS1->ApplyAngImpulse(-impulse);
    ICS2->ApplyAngImpulse(impulse);
    force += ((impulse * Sim()->inv_seconds_) ^ lever) ^ inverse;
}
"""
