"""Open1560 animated city sound controls. The audio interfaces stay external."""
from hashlib import sha256
from string import Template


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 city sound assembly")
    # The two instruction sequences differ only in storage and constant addresses.
    return _HEAD + _CONTROL.substitute(
        owner="mmAnimPlane", minimum="50000", coefficient="dword_705E4C",
        pan="field_60", gain="field_64", squared="field_6C", change="field_70",
        distance="field_74", previous="field_78",
    ) + _CONTROL.substitute(
        owner="mmAnimTrain", minimum="20000", coefficient="dword_705F04",
        pan="field_4C", gain="field_50", squared="field_58", change="field_5C",
        distance="field_60", previous="field_64",
    )


_HEAD = r"""
#include "arts7/camera.h"
#include "arts7/sim.h"
#include "mmanim/plane.h"
#include "mmanim/train.h"
#include "mmaudio/manager.h"
#include "mmaudio/sound.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include "mmgame/hud.h"
#include <cmath>

// game.asm 2721. The HUD creates this sound only in network mode.
void mmHUD::PlayNetAlert()
{
    if (AlertSound)
        AlertSound->PlayOnce(-1, -1);
}
"""

# game.asm 249376-249614 and 250934-251172. Startup owns the Doppler
# reciprocals, the attenuation scale and the maximum squared distances.
_CONTROL = Template(r"""
extern f32 $coefficient;
f32 $owner::s_fAudioMinDistance = $minimum.f;
f32 $owner::s_fCloserMinDistMult = 1.05f;
f32 $owner::s_fAudioVolume = 1.f;

void $owner::CalculateDistToPlayer2()
{
    const auto& listener = CullCity()->Camera->GetCameraMatrix()->m3;
    const auto& source = PathMatrix.m3;
    const double x = double(listener.x) - source.x;
    const double y = double(listener.y) - source.y;
    const double z = double(listener.z) - source.z;
    // The original spills one operand per squared term to binary32.
    const double length = std::abs(x) + std::abs(y) + std::abs(z);
    $previous = $previous == -1.f ? f32(length) : $distance;
    $distance = f32(length);
    $change = f32($previous - length);
    $squared = f32(y * f32(y) + z * f32(z) + x * f32(x));
}

void $owner::CalculateAudioPanning()
{
    Vector3 local;
    local.Dot(PathMatrix.m3, CullCity()->Camera->GetCameraMatrix()->Inverse());
    $pan = $distance > 0 ? f32(double(local.x) / $distance * .2f) : 0.f;
}

f32 $owner::CalculateDoppler(f32 factor)
{
    return f32(double($change) * factor * Sim()->GetUpdateDelta() + 1.0);
}

void $owner::UpdateAudio()
{
    CalculateDistToPlayer2();
    if ($squared > s_fAudioMaxDistance)
    {
        if (Sound->IsPlaying(0))
            Sound->Stop();
        return;
    }

    f32 gain = f32((double(s_fAudioMaxDistance) - $squared) * s_fAudioAttenuationMult);
    if ($squared >= s_fAudioMinDistance)
        gain *= s_fCloserMinDistMult;
    if (MMSTATE.AudFlags & AudManager::GetEchoOnMask())
        gain *= .5f;
    $gain = gain;
    gain *= s_fAudioVolume;

    if (AudMgr()->IsStereo())
    {
        // The original passes the previous pan and computes the next one.
        const f32 previousPan = $pan;
        CalculateAudioPanning();
        Sound->SetPan(previousPan, -1);
    }
    const f32 frequency = CalculateDoppler($coefficient);
    if (!(gain > 0.f))
        gain = 0.f;
    else if (gain >= 1.f)
        gain = 1.f;
    Sound->SetVolume(gain, -1);
    Sound->SetFrequency(frequency, -1);
    if (!Sound->IsPlaying(0))
        Sound->PlayLoop(-1, -1);
}
""")
