"""Open1560 player tire, skid and suspension decisions. Keep AudSound calls external."""

from hashlib import sha256
import re


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 player surface assembly")
    names = dict(re.findall(r"^(asc_63D[01][A-F0-9]{2}) db '([A-Za-z0-9]+)',0$", assembly, re.M))
    return re.sub(r"\$(asc_63D[01][A-F0-9]{2})", lambda m: names[m[1]], SOURCE)


SOURCE = r"""// Generated from the pinned GPL-3.0 Open1560 game.asm.
#include "arts7/sim.h"
#include "mmaudio/manager.h"
#include "mmaudio/sound.h"
#include "mmcar/carsim.h"
#include "mmcar/surfaceaudio.h"
#include "mmcar/surfaceaudioinfo.h"
#include "mmcityinfo/state.h"
#include <cmath>
#include <initializer_list>

static_assert(sizeof(mmSurfaceAudio) == 0xAC);
static_assert(sizeof(tagSurfaceAudioInfo) == 0x2C);

namespace {
f32 surfaceClamp(f32 value, f32 low, f32 high)
{
    return value <= low ? low : value >= high ? high : value;
}

bool validSurface(i32 index)
{
    return index >= 0 && index < 6;
}

void surfaceStop(AudSound* sound)
{
    if (sound && sound->IsPlaying(0))
        sound->Stop();
}

void surfaceLoop(AudSound* sound, f32 volume)
{
    sound->SetVolume(volume, -1);
    if (!sound->IsPlaying(0))
        sound->PlayLoop(-1, -1);
}

bool surfaceReady(AudSound* sound)
{
    return sound->GetEffect() & 4 ? sound->ReadyOneShotLayerBuf() != 0 : !sound->IsPlaying(0);
}

template <int Count>
AudSound* skidBank(char (&names)[Count][20], i32 active)
{
    auto* sound = new AudSound(AudSound::Get2DFlags(), Count, -1);
    i32 slot = 0;
    for (auto* name : names)
        sound->Load(name, slot++);
    sound->ActiveSound = active;
    return sound;
}
} // namespace

mmSurfaceAudio::mmSurfaceAudio(mmCarSim* car, Vector3* position) : Position(position), Car(car)
{
    // The original queries 3D availability, then uses 2D buffers for all skid banks.
    if ((MMSTATE.AudFlags & AudManager::GetDSound3DMask()) && AudMgr()->EAXEnabled())
        AudSound::Get3DFlags();
    else
        AudSound::Get2DFlags();
    if (MMSTATE.Weather == mmWeather::Rain)
    {
        static char SkidNames[][20] = {"$asc_63D00C", "$asc_63D01C", "$asc_63D028", "$asc_63D038", "$asc_63D040", "$asc_63D04C"};
        Skid = skidBank(SkidNames, 3);
        static char FastSkidNames[][20] = {"$asc_63D058", "$asc_63D060"};
        FastSkid = skidBank(FastSkidNames, 0);
        SlowVariant = 4;
    }
    else if (MMSTATE.Weather == mmWeather::Snow)
    {
        static char SkidNames[][20] = {"$asc_63D06C", "$asc_63D078"};
        Skid = skidBank(SkidNames, 0);
        FastVariant = SlowVariant = -1;
    }
    else
    {
        static char SkidNames[][20] = {"$asc_63D084", "$asc_63D098", "$asc_63D0A4", "$asc_63D0B4", "$asc_63D0C0", "$asc_63D0CC"};
        Skid = skidBank(SkidNames, 3);
        static char FastSkidNames[][20] = {"$asc_63D0D8", "$asc_63D0E4", "$asc_63D0F0"};
        FastSkid = skidBank(FastSkidNames, 0);
        SlowVariant = 5;
    }
    Skid->SetPriority(17);
    if (FastSkid)
        FastSkid->SetPriority(17);
}

mmSurfaceAudio::~mmSurfaceAudio()
{
    delete Skid;
    delete FastSkid;
    delete Road;
    delete field_88;
    delete Suspension;
    delete TireWobble;
    delete field_90;
}

void mmSurfaceAudio::SetWheelPointers(mmWheel* fl, mmWheel* fr, mmWheel* bl, mmWheel* br)
{
    Wheels[0] = fl;
    Wheels[1] = fr;
    Wheels[2] = bl;
    Wheels[3] = br;
}

void mmSurfaceAudio::SetWobblePitch(f32 low, f32 high)
{
    WobblePitchMin = low;
    WobblePitchMax = high;
    WobblePitchScale = high * (1.f / 15);
}

void mmSurfaceAudio::SetWobbleVol(f32 low, f32 high)
{
    WobbleVolumeMin = low;
    WobbleVolumeMax = high;
    WobbleVolumeScale = 1.f / 15;
}

void mmSurfaceAudio::EnableTireWobble()
{
    if (!TireWobble)
    {
        TireWobble = new AudSound(AudSound::GetFreqChange2DFlags(), 1, -1);
        char name[] = "$asc_63D0FC";
        TireWobble->Load(name, 0);
        TireWobble->SetPriority(22);
    }
    if (!TireWobble->GetParentNode())
        Car->AddChild(TireWobble);
    Circumference = Wheels[2]->Radius * 6.28318023681640625f;
}

i32 mmSurfaceAudio::EnableSuspension(mmCarSim*)
{
    if (!Suspension)
    {
        Suspension = new AudSound(AudSound::Get2DFlags(), 1, -1);
        if (!Suspension)
            return 0;
        Suspension->SetPriority(16);
        char name[] = "$asc_63D108";
        Suspension->Load(name, 0);
    }
    return 1;
}

i32 mmSurfaceAudio::EnableSurface(mmCarSim* car)
{
    const bool snow = MMSTATE.Weather == mmWeather::Snow;
    if (!Road)
    {
        Road = new AudSound(AudSound::GetFreqChange2DFlags(), snow ? 1 : 2, -1);
        if (!Road)
            return 0;
        Road->SetPriority(15);
        if (snow)
        {
            char name[] = "$asc_63D114";
            Road->Load(name, 0);
        }
        else
        {
            char grass[] = "$asc_63D120", cobble[] = "$asc_63D130";
            Road->Load(grass, 0);
            Road->Load(cobble, 1);
            Road->SetEffect(4);
            Road->SetupOneShotLayerBuffers(2, .07f, -1);
            car->AddChild(Road);
        }
    }
    if (!snow)
        RoadMaterial = 0;
    return 1;
}

void mmSurfaceAudio::EchoOn(mmCarSim* car, f32 delay)
{
    for (auto* sound : {Skid, FastSkid, Suspension, TireWobble})
    {
        if (!sound)
            continue;
        sound->SetEffect(2);
        sound->SetDelayTime(delay);
        sound->SetEchoAttenuation(.96f);
        if (sound == Skid && MMSTATE.Weather == mmWeather::Snow)
        {
            sound->Stop();
            sound->ActiveSound = 1;
        }
        if (!sound->GetParentNode())
            car->AddChild(sound);
    }
    Echo = 1;
}

void mmSurfaceAudio::EchoOff(mmCarSim* car)
{
    for (auto* sound : {Skid, FastSkid, Suspension, TireWobble})
    {
        if (!sound)
            continue;
        sound->DisableEffect(2);
        if (sound == Skid && MMSTATE.Weather == mmWeather::Snow)
        {
            sound->Stop();
            sound->ActiveSound = 0;
        }
        car->RemoveChild(sound);
    }
    Echo = 0;
}

void mmSurfaceAudio::Update(f32 speed)
{
    if (Road)
    {
        if (MMSTATE.Weather == mmWeather::Snow)
            UpdateSurfaceSnow(speed);
        else
            UpdateSurface(speed);
    }
    if (Suspension)
        UpdateSuspension();
    switch (MMSTATE.Weather)
    {
        case mmWeather::Rain: UpdateSkidRain(speed); break;
        case mmWeather::Snow: UpdateSkidSnow(speed); break;
        default: UpdateSkidClear(speed); break;
    }
    UpdateTireWobble();
}

void mmSurfaceAudio::UpdateTireWobble()
{
    if (!TireWobble)
        return;
    const f32 speed = Car->Speed;
    const f32 damage = Car->Damage;
    if (damage > .05f)
    {
        const double distance = double(speed) * Sim()->GetUpdateDelta() + Travel;
        if (distance < Circumference)
            Travel = f32(distance);
        else
        {
            if (!surfaceReady(TireWobble))
                return;
            TireWobble->SetVolume(surfaceClamp(damage, WobbleVolumeMin, WobbleVolumeMax), -1);
            TireWobble->SetFrequency(surfaceClamp(speed * WobblePitchScale, WobblePitchMin, WobblePitchMax), -1);
            TireWobble->PlayOnce(-1, -1);
            Travel = 0;
        }
    }
    LastSpeed = speed;
}

void mmSurfaceAudio::UpdateSuspension()
{
    const f32 firstThree = f32(double(Wheels[0]->dword1E4) + Wheels[1]->dword1E4 + Wheels[2]->dword1E4);
    const double average = (double(firstThree) + Wheels[3]->dword1E4) * .25;
    const i32 grounded = Wheels[0]->OnGround + Wheels[1]->OnGround + Wheels[2]->OnGround + Wheels[3]->OnGround;
    if (average >= std::fabs(field_58) && grounded >= 2 && !Suspension->IsPlaying(0))
    {
        Suspension->SetVolume(surfaceClamp(field_10 * f32(average), field_C, field_8), -1);
        Suspension->PlayOnce(-1, -1);
    }
}

void mmSurfaceAudio::UpdateSurface(f32 speed)
{
    UpdateRoad(speed, false);
}

void mmSurfaceAudio::UpdateSurfaceSnow(f32 speed)
{
    UpdateRoad(speed, true);
}

void mmSurfaceAudio::UpdateRoad(f32 speed, bool snow)
{
    const i32 grounded = Wheels[0]->OnGround + Wheels[1]->OnGround + Wheels[2]->OnGround + Wheels[3]->OnGround;
    if (speed <= 2 || grounded < 2 || (snow && (MMSTATE.AudFlags & AudManager::GetEchoOnMask()))
        || Skid->IsPlaying(0) || (!snow && FastSkid && FastSkid->IsPlaying(0)))
    {
        surfaceStop(Road);
        return;
    }
    if (!snow && (Wheels[2]->GetSurfaceSound() == 3 || Wheels[3]->GetSurfaceSound() == 3
               || Wheels[0]->GetSurfaceSound() == 3 || Wheels[1]->GetSurfaceSound() == 3))
    {
        PlayCobble(speed);
        return;
    }
    if (RoadMaterial != Wheels[0]->GetSurfaceSound() && RoadMaterial != Wheels[1]->GetSurfaceSound())
    {
        const i32 next = Wheels[0]->GetSurfaceSound();
        if (!validSurface(next))
        {
            surfaceStop(Road);
            return;
        }
        RoadMaterial = i16(next);
        const i32 slot = SURFACEAUDIOINFO[RoadMaterial].sound0;
        if (snow || slot != -1)
            Road->Stop();
        if (slot != -1)
            Road->ActiveSound = slot;
    }
    if (!validSurface(RoadMaterial) || SURFACEAUDIOINFO[RoadMaterial].sound0 == -1)
    {
        surfaceStop(Road);
        return;
    }
    const auto& row = SURFACEAUDIOINFO[RoadMaterial].fields;
    Road->SetFrequency(surfaceClamp(speed * row[8], snow ? .85f : row[6], snow ? 2.f : row[7]), -1);
    surfaceLoop(Road, snow ? row[1] : surfaceClamp(speed * row[2], row[0], row[1]));
}

void mmSurfaceAudio::PlayCobble(f32 speed)
{
    if (RoadMaterial != 3)
    {
        RoadMaterial = 3;
        Road->Stop();
        Road->ActiveSound = SURFACEAUDIOINFO[RoadMaterial].sound0;
    }
    const double distance = double(speed) * 5280 * (1.f / 3600) * Sim()->GetUpdateDelta() + CobbleDistance;
    CobbleDistance = f32(distance);
    if (distance >= 1 && surfaceReady(Road))
    {
        const auto& row = SURFACEAUDIOINFO[RoadMaterial].fields;
        Road->SetVolume(surfaceClamp(speed * row[2], row[0], row[1]), -1);
        Road->PlayOnce(-1, -1);
        CobbleDistance = 0;
    }
}

void mmSurfaceAudio::UpdateSkidClear(f32 speed)
{
    UpdateSkidding(speed, false, false);
}

void mmSurfaceAudio::UpdateSkidRain(f32 speed)
{
    UpdateSkidding(speed, true, false);
}

void mmSurfaceAudio::UpdateSkidSnow(f32 speed)
{
    UpdateSkidding(speed, false, true);
}

void mmSurfaceAudio::UpdateSkidding(f32 speed, bool rain, bool snow)
{
    f32 slip = 0;
    i32 count = 0;
    if (speed > 1)
    {
        for (auto* wheel : Wheels)
        {
            if (!wheel->OnGround)
                continue;
            const f32 lat = std::fabs(wheel->LatSlipPercent);
            const f32 longitudinal = std::fabs(wheel->LongSlipPercent);
            count += lat > Car->SlipPercentThresh;
            count += longitudinal > Car->SlipPercentThresh;
            slip = f32(double(slip) + lat + longitudinal);
        }
    }
    const bool echoMaterial = (rain || snow) && Echo;
    const bool changed = echoMaterial ? LastSkidMaterial != 5 :
        SkidMaterial != Wheels[2]->GetSurfaceSound() && SkidMaterial != Wheels[3]->GetSurfaceSound();
    if (changed)
    {
        const i32 next = echoMaterial ? 5 : Wheels[2]->GetSurfaceSound();
        if (!validSurface(next))
        {
            surfaceStop(Skid);
            surfaceStop(FastSkid);
            return;
        }
        SkidMaterial = i16(next);
        if (snow || SkidMaterial > 1)
        {
            if (!snow)
            {
                ActiveSkid = Skid;
                surfaceStop(FastSkid);
            }
            surfaceStop(Skid);
            const i32 slot = SURFACEAUDIOINFO[SkidMaterial].sound1;
            if (slot != -1)
                Skid->ActiveSound = slot;
        }
        else if (LastSkidMaterial > 1)
        {
            surfaceStop(Skid);
            Skid->ActiveSound = SlowVariant;
        }
        LastSkidMaterial = SkidMaterial;
    }

    const auto& row = SURFACEAUDIOINFO[SkidMaterial].fields;
    if (snow)
    {
        // The snow routine captures these three values on first use.
        static const f32 high = row[4], low = row[3], scale = row[5];
        if (count)
        {
            surfaceLoop(Skid, surfaceClamp(slip * scale, low, high));
            Skidding = 1;
        }
        else if (Skidding)
            surfaceStop(Skid);
        return;
    }
    if (SkidMaterial < 2)
    {
        ActiveSkid = speed > 35 && FastSkid ? FastSkid : Skid;
        if (LastSkid && LastSkid != ActiveSkid)
            LastSkid->Stop();
    }
    if (!rain && !Car->ShouldSkid())
        count = 0;
    if (count)
    {
        surfaceLoop(ActiveSkid, surfaceClamp(slip * row[5], row[3], row[4]));
        Skidding = 1;
    }
    else if (Skidding)
    {
        surfaceStop(Skid);
        surfaceStop(FastSkid);
        if (SkidMaterial < 2 && FastSkid)
        {
            const i32 variants = rain ? 2 : 3;
            if (++SlowVariant >= variants)
                SlowVariant = 3;
            if (++FastVariant >= variants)
                FastVariant = 0;
            Skid->ActiveSound = SlowVariant;
            FastSkid->ActiveSound = FastVariant;
        }
        Skidding = 0;
    }
    LastSkid = ActiveSkid;
}
"""
