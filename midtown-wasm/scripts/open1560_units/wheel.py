"""Pinned Open1560 wheel contact and coupled drivetrain calculation."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 wheel assembly")
    return _SOURCE


_SOURCE = r"""
#include "arts7/sim.h"
#include "data7/timer.h"
#include "mmcar/car.h"
#include "mmcity/cullcity.h"
#include "mmphysics/phys.h"
#include "vector7/const.h"
#include <algorithm>
#include <cmath>
#include <type_traits>

namespace {
Vector3 contactVelocity(const mmWheel& wheel, const Matrix34& frame)
{
    const auto& body = *wheel.ICS;
    const Vector3 speed = (wheel.Flags & 4) ? body.LinearVelocity : body.FrameVelocity;
    return speed + (body.AngularVelocity % (wheel.Intersection.Position - frame.m3));
}

f32 rollingLimit(f32 torque, f32 speed, f32 radius, f32 slip, f32 optimum, f32 rotation)
{
    const f32 free = -speed / radius;
    const f32 a = f32((1.0 - optimum) * (-double(speed) / radius));
    const f32 b = f32((1.0 + optimum) * free);
    const double target = (1.0 - std::max(-optimum, std::min(slip, optimum))) * free;
    const f32 first = f32(a > b ? std::max(double(free), target) : std::min(double(free), target));
    const double second = a > b ? std::min(double(free), target) : std::max(double(free), target);
    if (torque < 0)
    {
        if (speed > 0)
            return rotation <= second ? f32(second) : rotation <= a ? a : 1.0e11f;
        return rotation <= first ? first : rotation <= b ? b : 1.0e11f;
    }
    if (speed > 0)
        return rotation >= first ? first : rotation >= b ? b : -1.0e11f;
    return rotation >= second ? f32(second) : rotation >= a ? a : -1.0e11f;
}
}

// game.asm 156841-157564. All return paths overwrite both slope outputs
// with zero, including the branches that first store a rubber coefficient.
f32 mmWheel::ComputeDwtdw(f32 torque, f32* start, f32* limit, f32* end)
{
    const f32 steer = f32(-double(SteerMultiplier) * SteeringInput * SteeringRatio);
    Matrix34 frame = (Flags & 1) ? ICS->World : CarSim->LCS.World;
    Vector3 center;
    center.Dot(Center, frame);
    const double range = double(SuspensionLimit) + Radius;
    const Vector3 upper {f32(center.x + range * frame.m1.x), f32(center.y + range * frame.m1.y),
                         f32(center.z + range * frame.m1.z)};
    const Vector3 lower = center - frame.m1 * f32(range);
    Intersection.InitSegment(upper, lower, Bound, 2, 0);
    dword168 = 0;
#ifdef ARTS_DEV_BUILD
    Timer timer;
#endif
    // The supplied 1560 patch explicitly skips cached polygon probes.
    dword168 = PHYS.Collide(&Intersection, PHYS_COLLIDE_ROOM);
#ifdef ARTS_DEV_BUILD
    const f32 elapsed = timer.Time();
    mmCar::ProbeTime += elapsed;
    mmCar::UpdateTime -= elapsed;
#endif
    *start = *end = 0;
    const auto& normal = Intersection.Normal;
    if (!dword168 || CullCity()->IsPolyWater(Intersection.HitPoly) || normal.Mag2() == 0)
    {
        dword168 = 0;
        *limit = torque < 0 ? 1.0e10f : -1.0e10f;
        return 0;
    }
    HitPoly = Intersection.HitPoly;
    frame.Rotate(YAXIS, steer);
    Vector3 velocity = contactVelocity(*this, frame);
    velocity -= normal * (normal ^ velocity);
    const f32 speed = -(frame.m2 ^ velocity);
    field_178.Mag();
    const f32 previous = Suspension;
    gap1C4 = 0;
    Suspension = f32(double(SuspensionLimit) + 2.0 * Radius - std::sqrt(Intersection.field_74));
    const double rate = std::clamp((double(Suspension) - previous) * (1.0f / Sim()->GetUpdateDelta()), -3.0, 3.0);
    CurrentLoad = f32(std::max(0.0, double(Spring) * Suspension + Damping * rate + NormalLoad));
    dword1E4 = f32(rate);
    CurrentLoad *= normal ^ frame.m1;
    BlendedLoad = f32((1.0 - SuspensionBlend) * ((Flags & 1) ? NormalLoad : OtherNormalLoad)
                    + double(SuspensionBlend) * CurrentLoad);
    *limit = rollingLimit(torque, speed, Radius, LongSlipPercent, OptimumSlipPercent, RotationSpeed);
    return 0;
}

// game.asm 159596-160085
void mmDrivetrain::Update()
{
    constexpr i32 capacity = std::extent_v<decltype(Wheels)>;
    if (NumWheels <= 0 || NumWheels > capacity)
        return;
    auto& wheel = *Wheels[0];
    const double brake = (wheel.Flags & 2) ? CarSim->HandBrake : double(CarSim->Brakes) * wheel.BrakeRatio + .002;
    const f32 resistance = f32(brake * (wheel.RotationSpeed == 0 ? StaticCoeff : DynamicCoeff));
    double total = 0;
    for (i32 i = 0; i < NumWheels; ++i)
        total += double(resistance) / wheel.Radius;
    const f32 braking = f32(total);
    const f32 ratio = !Trans ? 1.0f : (Trans->IsAutomatic ? Trans->GearRatios : Trans->ManualGearRatios)[Trans->CurrentGear];
    double applied = Engine ? double(Engine->Torque) * ratio : 0;
    for (i32 i = 0; i < NumWheels; ++i)
        applied -= Wheels[i]->TireResistance;
    bool stopAtZero = false;
    if (wheel.RotationSpeed == 0)
        applied = applied < 0 ? std::min(0.0, applied + braking) : std::max(0.0, applied - braking);
    else
    {
        stopAtZero = std::abs(applied) <= std::abs(braking);
        applied += wheel.RotationSpeed < 0 ? -braking : braking;
    }
    const f32 torque = f32(applied);
    const f32 inertia = f32(CarSim->ICS.Mass * (Engine ? .02 + .0002 * ratio * ratio : .01));
    // ConfigureDrivetrain type 2 couples all four wheels (game.asm 136545).
    // The original two-slot branch skipped three of their ground probes.
    // Refresh each contact once before dispatching the child wheel updates.
    f32 start[capacity], limit[capacity], end[capacity];
    double coefficient = wheel.ComputeDwtdw(torque, &start[0], &limit[0], &end[0]) + 300.0;
    for (i32 i = 1; i < NumWheels; ++i)
        coefficient = f32(coefficient) + Wheels[i]->ComputeDwtdw(torque, &start[i], &limit[i], &end[i]);
    const f32 delta = Sim()->GetUpdateDelta();
    double drive = -torque, previous = wheel.RotationSpeed;
    f32 speed;
    for (i32 iteration = 0; iteration <= 20; ++iteration)
    {
        speed = f32(drive / (delta * coefficient + inertia) * delta + previous);
        const bool increasing = torque < 0;
        i32 i = 0;
        for (i32 j = 1; j < NumWheels; ++j)
            if (increasing ? limit[j] < limit[i] : limit[j] > limit[i])
                i = j;
        if (!(increasing ? speed > limit[i] : torque > 0 && speed < limit[i]))
            break;
        drive -= (limit[i] - previous) * coefficient;
        previous = limit[i];
        coefficient += double(end[i]) - start[i];
        limit[i] = increasing ? 1.0e11f : -1.0e11f;
    }
    if (stopAtZero && ((speed < 0 && wheel.RotationSpeed > 0) || (speed > 0 && wheel.RotationSpeed < 0)))
        speed = 0;
    if (Engine && Trans)
    {
        const f32 maximum = Engine->MaxRotationSpeed / std::abs(ratio);
        const f32 magnitude = std::abs(speed) > 0 ? std::min(std::abs(speed), maximum) : 0.0f;
        speed = speed < 0 ? -magnitude : magnitude;
    }
    for (i32 i = 0; i < NumWheels; ++i)
        Wheels[i]->RotationSpeed = speed;
    if (Engine)
        Engine->RotationSpeed = std::max(0.0f, -ratio * wheel.RotationSpeed);
    asNode::Update();
}

// game.asm 157567-158812
#include "agi/physlib.h"
#include "mmbangers/active.h"
#include "mmcityinfo/state.h"
#include "mmdyna/poly.h"

namespace {
f32 wheelSlip(f32 displacement, f32 speed)
{
    if (displacement == 0)
        return 0;
    if (std::abs(displacement) > std::abs(speed))
        return displacement < 0 ? -1.0f : 1.0f;
    return displacement / std::abs(speed);
}

double tireLimit(const mmWheel& wheel, f32 slip, bool lateral)
{
    const double amount = std::abs(slip);
    if (amount >= wheel.UnkFriction2)
        return wheel.SlidingFric * (lateral ? double(wheel.FricMultiplier) : 1.0);
    return amount * (2.0 * wheel.OptimumSlipPercent - amount) * wheel.UnkFriction1;
}

f32 displaceTire(f32 old, f32 increment, double limit)
{
    if (increment < 0)
        return f32(std::max(double(old + increment), std::min(limit, double(old))));
    return f32(std::min(double(old + increment), std::max(limit, double(old))));
}

void wheelParticles(mmWheel& wheel)
{
    auto& car = *wheel.CarSim;
    u32 type = wheel.Phys ? wheel.Phys->Type : 1;
    if (type != 2)
    {
        if (MMSTATE.Weather == mmWeather::Rain)
            type = 3;
        else if (MMSTATE.Weather == mmWeather::Snow)
            type = 4;
    }
    if (type == 2 || type == 8)
    {
        auto& rule = type == 2 ? car.OffroadRule : car.SlushRule;
        car.GrassParticles.SetTexture(mmCarSim::GrassTex);
        // The supplied 1560 fixes do not also emit tire smoke on grass.
        if (std::abs(wheel.RotationSpeed) > 13)
        {
            const double particles = wheel.PtxCount + .3 * ParticleMultiplier;
            const i32 count = i32(particles);
            wheel.PtxCount = f32(particles - count);
            if (count > 0)
            {
                rule.Position = wheel.Intersection.Position;
                rule.Position.y += wheel.Radius;
                rule.Velocity = (wheel.World.m2 * wheel.RotationSpeed) * .25f;
                car.GrassParticles.Blast(count, &rule);
            }
        }
    }
    else if (wheel.ParticleCount >= 1 && EnableSmoke)
    {
        wheel.ParticleCount -= i32(wheel.ParticleCount);
        auto& rule = car.AsphaltRule;
        const auto before = rule.Velocity;
        rule.Velocity -= car.ICS.Matrix.m2 * (wheel.RotationSpeed < 0 ? -4.0f : 4.0f);
        rule.Position = wheel.Intersection.Position;
        car.SmokeParticles.Blast(1, &rule);
        rule.Velocity = before;
    }
    wheel.FullUpdated = 1;
}
}

void mmWheel::Update()
{
    FullUpdated = 0;
    Steering = f32(-double(SteeringInput) * SteeringRatio * SteerMultiplier);
    Matrix34 frame = (Flags & 1) ? ICS->World : CarSim->LCS.World;
    Vector3 center;
    center.Dot(Center, frame);
    const f32 dt = Sim()->GetUpdateDelta();
    if (dword168)
    {
        Position = Intersection.Position;
        OnGround = true;
        Vector3 force = ICS->Matrix.m1 * CurrentLoad;
        frame.Rotate(YAXIS, Steering);
        const Vector3 speed = contactVelocity(*this, frame);
        MaybeGrip = -(speed ^ frame.m2) / Radius;
        const auto& normal = Intersection.Normal;
        field_178 = speed - normal * (normal ^ speed);

        Friction = 1;
        const auto material = Intersection.HitPoly->MtlIndex;
        Phys = material && material <= agiPhysLib.Count() ? &agiPhysLib[material] : nullptr;
        if (Phys)
        {
            BumpHeight = Phys->BumpHeight;
            BumpWidth = Phys->BumpWidth;
            BumpDepth = Phys->BumpDepth;
            Friction = Phys->Friction;
        }
        else
            BumpHeight = 0;
        if (!(CullCity()->GetRoomFlags(CarSim->Model->ChainId) & 3))
            Friction *= WeatherFriction;
        if (Friction < 1)
        {
            const double handling = CarSim->CarFrictionHandling;
            Friction = f32(handling < 1 ? Friction - (1.0 - Friction) * (handling - 1.0) : Friction / handling);
        }

        field_178.Mag();
        gap1C4 = 0;
        const f32 lateral = field_178 ^ frame.m0;
        const f32 forward = -(field_178 ^ frame.m2);
        const f32 longitudinal = f32(forward + double(RotationSpeed) * Radius);
        LatSlipPercent = wheelSlip(lateral, forward);
        LongSlipPercent = wheelSlip(longitudinal, forward);
        const double load = std::max(CurrentLoad, NormalLoad);
        const f32 latLimit = f32(tireLimit(*this, LatSlipPercent, true) * load * Friction
                                 / RubberSpringLat * (lateral < 0 ? -1 : 1));
        const double scale = CarSim->LongSlideMultiplier;
        const double longLimit = tireLimit(*this, LongSlipPercent, false) * scale * load * scale * Friction
                               / RubberSpring * (longitudinal < 0 ? -1 : 1);
        const f32 latDelta = dt * lateral;
        const f32 longDelta = dt * longitudinal;
        const f32 oldLat = CurrentTireDispLat, oldLong = CurrentTireDispLong;
        CurrentTireDispLat = displaceTire(oldLat, latDelta, latLimit);
        const f32 sameDirection = (latDelta < 0) == (latLimit < 0)
            ? std::copysign(std::min(std::abs(latLimit), std::abs(latDelta)), latLimit) : 0;
        const double realism = *CarSim->Realism;
        const f32 damping = f32((1.0 - realism) * sameDirection + (double(CurrentTireDispLat) - oldLat) * realism);
        CurrentTireDispLong = displaceTire(oldLong, longDelta, longLimit);
        const f32 inverse = 1.0f / dt;
        TireGripLat = f32(-double(CurrentTireDispLat) * RubberSpringLat - double(inverse) * damping * RubberDampLat);
        TireGripLong = f32(-double(CurrentTireDispLong) * RubberSpring
                           - double(inverse) * (double(CurrentTireDispLong) - oldLong) * RubberDamp);
        TireResistance = TireGripLong * Radius;
        force += frame.m0 * TireGripLat - frame.m2 * TireGripLong;
        field_16C = BrakingInput > .5f ? speed : frame.m0 * (speed ^ frame.m0);
        ICS->ApplyForce(force, Intersection.Position);
    }
    else
    {
        OnGround = false;
        Suspension = -SuspensionLimit;
        CurrentTireDispLat = CurrentTireDispLong = 0;
        TireResistance = TireGripLat = TireGripLong = 0;
    }
    if (Sim()->IsFullUpdate())
        wheelParticles(*this);

    // The fixed 1560 version integrates angular speed once per update.
    Rotation = f32(Rotation + double(dt) * RotationSpeed);
    Matrix.Identity();
    Matrix.Rotate(ZAXIS, Wobble);
    Matrix.RotateFull(XAXIS, Rotation);
    if (!(Flags & 2))
        Matrix.RotateFull(YAXIS, CarSim->IsPlayer()
            ? f32(-double(mmCarSim::PlayerRawSteering) * SteeringRatio * SteerMultiplier) : Steering);
    const f32 height = std::max(-RenderableSuspensionLimit, std::min(Suspension, RenderableSuspensionLimit));
    Matrix.m3 += Vector3 {f32(Center.x - .01 * CurrentTireDispLat), Center.y + height,
                         f32(Center.z + .01 * CurrentTireDispLong)};
    asLinearCS::Update();
}
"""
