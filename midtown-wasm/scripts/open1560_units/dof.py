"""Open1560 degrees-of-freedom transforms from the pinned owner code."""

from hashlib import sha256


def _fields(source):
    old = "    u8 gap88[0x70];"
    if source.count(old) != 1:
        raise ValueError("Unexpected asDofCS layout")
    return source.replace(old, """    friend class mmBoat;
    friend class VehicleSelectBase;
    i32 type_ {}, mode_ {};
    Vector3 axis_ {1,0,0}, offset_ {}, origin_ {};
    Vector3 previous_offset_ {56267.1015625f, 30631.69921875f, 93781.5f};
    f32 value_ {}, previous_value_ {41172.0f};
    f32 minimum_ {-1.0e6f}, maximum_ {1.0e6f}, delta_ {}, goal_ {}, field_D8 {};
    f32 amplitude_ {}, frequency_ {1.0f}, phase_ {}, wait_ {}, delay_ {};
    i32 clamp_ {1}, next_mode_ {2};""")


# The main CMake target already includes the owner arts7/dof.cpp.
PORTS = {"arts7/dof.h": ("c50256986821fb027e922343893520b6946920145adbceecda0613332750e1e7", _fields)}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 degree of freedom assembly")
    return _SOURCE


_SOURCE = r'''// Generated from the pinned GPL-3.0 Open1560 game.asm.
#include "arts7/dof.h"
#include "arts7/sim.h"
#include <cmath>

static_assert(sizeof(asDofCS) == sizeof(asLinearCS) + 0x70);

namespace {
enum TransformType { rotateAxis, translateAxis, scaleAxis };
enum MotionMode { bounce, loop, stop, approachGoal };

f32 wrapDof(f32 value, f32 low, f32 high)
{
    if (high < low) return value;
    if (high == low) return low;
    const double span = double(high) - low;
    if (value < low) return f32(high - std::fmod(double(low) - value, span));
    if (value > high) return f32(low + std::fmod(double(value) - high, span));
    return value;
}
}

// game.asm 359236-359292. Constructor values for fields at 0x88..0xF4
// live with the declarations, including the initial cache sentinels.
asDofCS::asDofCS()
{
    ClearNodeFlag(NODE_FLAG_2);
}

void asDofCS::Reset()
{
    value_ = type_ == scaleAxis ? 1.0f : 0.0f;
    previous_value_ = -1.0f;
    asNode::Reset();
}

// game.asm 359295-359796. Waiting pauses rate integration but not the
// optional sine wave or propagation of the parent's world transform.
void asDofCS::Update()
{
    const f32 dt = Sim()->GetUpdateDelta();
    if (wait_ > 0)
        wait_ -= dt;
    else if (delta_ != 0)
    {
        if (mode_ == approachGoal)
        {
            const f32 step = std::fabs(delta_) * dt;
            const double distance = double(goal_) - value_;
            if (distance > step) value_ += step;
            else if (-distance > step) value_ -= step;
            else value_ = goal_;
            if (value_ == goal_)
            {
                wait_ = delay_;
                delta_ = 0;
                mode_ = next_mode_;
            }
        }
        else
        {
            const double next = double(dt) * delta_ + value_;
            value_ = f32(next);
            if (next < minimum_ || value_ > maximum_)
            {
                wait_ = delay_;
                if (mode_ == bounce) delta_ = -delta_;
                else if (mode_ == stop) delta_ = 0;
                else if (mode_ == loop) value_ = wrapDof(value_, minimum_, maximum_);
            }
        }
    }

    if (value_ != previous_value_ || !offset_.Equal(previous_offset_, 0.001f) || amplitude_ != 0)
    {
        if (clamp_)
            value_ = value_ <= minimum_ ? minimum_ : value_ < maximum_ ? value_ : maximum_;
        f32 amount = value_;
        if (amplitude_ != 0)
        {
            const double phase = double(frequency_) * dt + phase_;
            phase_ = f32(phase);
            amount = f32(std::sin(phase * 0x1.921fb6p+1f) * amplitude_ + value_);
        }
        if (type_ == translateAxis)
        {
            Matrix.Identity();
            Matrix.m3 = offset_ + axis_ * amount;
        }
        else if (type_ == rotateAxis || type_ == scaleAxis)
        {
            if (type_ == rotateAxis)
            {
                Matrix.RotateAbs(axis_, amount);
                Matrix.m3 = {};
            }
            else
            {
                const auto scale = [amount](f32 axis) { return axis != 0 ? axis * amount : 1.0f; };
                Matrix.ScaleFullAbs(scale(axis_.x), scale(axis_.y), scale(axis_.z));
            }
            if (origin_ == Vector3 {})
                Matrix.m3 += offset_;
            else
                Matrix.m3 = ((-origin_ ^ Matrix) + offset_) + origin_;
        }
        previous_value_ = value_;
        previous_offset_ = offset_;
    }
    asLinearCS::Update();
}

#ifdef ARTS_DEV_BUILD
void asDofCS::ModeCB()
{
    if (mode_ == bounce || mode_ == loop || mode_ == stop)
        next_mode_ = mode_;
}
#endif
'''
