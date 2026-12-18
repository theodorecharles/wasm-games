"""Open1560 vehicle sound selection and distance updates. Sound devices remain external."""

import hashlib


ASSEMBLY_DIGEST = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _police(text):
    old = "    u8 gapE0[0x34];"
    if text.count(old) != 1:
        raise ValueError("Unexpected mmPoliceCarAudio layout")
    return text.replace(old, """public:
    AudSound* Siren;
    AudSound* Voice;
    AudSound* Explosion;
    f32 SirenVolume, VoiceVolume, ExplosionVolume;
    f32 FadeVolume, DamageTime;
    f32 SirenTime, SirenTime3, SirenTime2;
    u8 SirenDamaged, SirenActive, SirenFading, field_10F;
    i16 SirenPhase, SirenMode;""")


PORTS = {
    "mmcar/policecaraudio.h": ("efc8e471b0ad0b63c3062812cd98198b768367e596eed590ee810305c30dc527", _police),
}


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != ASSEMBLY_DIGEST:
        raise ValueError("Expected supplied Open1560 assembly")
    return CPP


CPP = r"""// From the supplied Open1560 game.asm, GPL-3.0.
#include "arts7/camera.h"
#include "arts7/sim.h"
#include "mmaudio/manager.h"
#include "mmaudio/sound.h"
#include "mmcar/carsim.h"
#include "mmcar/netaudiomanager.h"
#include "mmcar/networkcaraudio.h"
#include "mmcar/opponentimpactaudio.h"
#include "mmcar/opponentsurfaceaudio.h"
#include "mmcar/playercaraudio.h"
#include "mmcar/policecaraudio.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include <algorithm>
#include <cmath>

static_assert(sizeof(AudSound::Position) == sizeof(Vector3*));
static_assert(sizeof(mmPoliceCarAudio) == sizeof(mmOpponentCarAudio) + 0x34);

i16 mmPoliceCarAudio::s_iPlayingFluctuator {};
i16 mmNetworkCarAudio::s_iPlayingFluctuator {};

namespace {
// The original startup initializers divide the same float constants.
constexpr f32 dopplerFactor = 1.f / 56.716663f;
constexpr f32 maxDistance2 = 30000.f;
constexpr f32 inverseDistance2 = 1.f / maxDistance2;

bool audio3D()
{
    return (MMSTATE.AudFlags & AudManager::GetDSound3DMask()) != 0;
}

void stopPlaying(AudSound* sound)
{
    if (sound && sound->IsPlaying(0))
        sound->Stop();
}

void tune(AudSound* sound, f32 volume, f32 frequency)
{
    if (sound)
    {
        sound->SetVolume(volume, -1);
        sound->SetFrequency(frequency, -1);
    }
}

// Each of the three classes has its own mutable timing constants. The
// player has no shared voice lock and advances its fast clock earlier.
struct Intervals
{
    f32 first, second, third;
};

Intervals playerTimes {.35f, .65f, .1f};
Intervals networkTimes {.5f, 1.1f, .41f};
Intervals policeTimes {.5f, 1.1f, .41f};

struct SirenClock
{
    AudSound* sound;
    f32& time;
    f32& pulse;
    f32& elapsed;
    i16& phase;
    i16* busy;
    f32 distance, volume;

    void select(i32 index)
    {
        sound->Stop();
        sound->ActiveSound = index;
        if (busy && audio3D())
            sound->SetVolume(volume, -1);
        sound->PlayLoop(-1.f, -1.f);
        if (busy)
            *busy = index >= 2;
    }

    f32 period(f32 low, f32 high) const
    {
        return std::clamp(distance + std::clamp(time, .01f, low), low, high);
    }

    bool slow()
    {
        if (!sound)
            return false;
        const i32 entry = sound->ActiveSound;
        if (entry == 2 && pulse >= (busy ? 2.7f : .65f))
            select(0);
        if (entry == 0 && time >= 2.f && time <= 2.5f)
        {
            if (busy && *busy)
            {
                time += .1f;
                return false;
            }
            select(2);
            pulse = 0;
        }
        const f32 dt = Sim()->GetUpdateDelta();
        time += dt;
        elapsed += dt;
        pulse += dt;
        const f32 cycle = busy ? period(7.f, 15.f) : period(3.f, 8.f);
        if (time > cycle && entry == 0)
            time = 0;
        if (elapsed <= 5.f + 2.f * cycle)
            return false;
        select(1);
        elapsed = 0;
        phase = 0;
        return true;
    }

    bool fast(Intervals& delays)
    {
        if (!sound)
            return false;
        const i32 entry = sound->ActiveSound;
        if (phase == 1 && time >= delays.first)
        {
            select(1);
            time = 0;
            phase = 3;
            delays.first = busy ? (elapsed > 10.f ? .41f : 1.5f) : (elapsed > 10.f ? .15f : .35f);
        }
        if (phase == 2 && time >= delays.second)
        {
            select(1);
            time = 0;
            phase = 0;
            delays.second = busy ? (elapsed > 10.f ? 2.f : 1.f) : (elapsed > 10.f ? .45f : .65f);
        }
        if (phase == 3 && time >= delays.third && (!busy || !*busy))
        {
            select(3);
            time = 0;
            phase = 2;
            delays.third = elapsed < 10.f ? .43f : .75f;
        }
        const auto advance = [&] {
            const f32 dt = Sim()->GetUpdateDelta();
            time += dt;
            elapsed += dt;
        };
        if (!busy)
            advance();
        const f32 cycle = busy ? period(7.f, 15.f) : period(2.5f, 7.f);
        if (!phase && time >= cycle - 1.f && time <= cycle)
        {
            if (busy && *busy)
            {
                time += .1f;
                return false;
            }
            select(3);
            phase = 1;
        }
        if (busy)
            advance();
        if (time > cycle && entry == 1)
            time = 0;
        if (elapsed <= 5.f + 2.f * cycle)
            return false;
        select(0);
        elapsed = 0;
        return true;
    }
};

f32 playerDistance()
{
    return NETAUDMGRPTR ? NETAUDMGRPTR->GetAvailableDistance() : 10000.f;
}
} // namespace

void mmPlayerCarAudio::FluctuateSlowSiren()
{
    SirenClock clock {Siren, SirenTime, SirenTime2, SirenTime3, SirenPhase, nullptr, playerDistance(), 0};
    if (clock.slow())
        SirenMode = 1;
}

void mmPlayerCarAudio::FluctuateFastSiren()
{
    SirenClock clock {Siren, SirenTime, SirenTime2, SirenTime3, SirenPhase, nullptr, playerDistance(), 0};
    if (clock.fast(playerTimes))
        SirenMode = 0;
}

void mmNetworkCarAudio::FluctuateSlowSiren()
{
    SirenClock clock {Siren, SirenTime, SirenTime2, SirenTime3, SirenPhase, &s_iPlayingFluctuator,
                      DistanceToPlayer2, SirenVolume};
    if (clock.slow())
        SirenMode = 1;
}

void mmNetworkCarAudio::FluctuateFastSiren()
{
    SirenClock clock {Siren, SirenTime, SirenTime2, SirenTime3, SirenPhase, &s_iPlayingFluctuator,
                      DistanceToPlayer2, SirenVolume};
    if (clock.fast(networkTimes))
        SirenMode = 0;
}

void mmPoliceCarAudio::FluctuateSlowSiren()
{
    SirenClock clock {Siren, SirenTime, SirenTime2, SirenTime3, SirenPhase, &s_iPlayingFluctuator,
                      DistanceToPlayer2, FadeVolume};
    if (clock.slow())
        SirenMode = 1;
}

void mmPoliceCarAudio::FluctuateFastSiren()
{
    SirenClock clock {Siren, SirenTime, SirenTime2, SirenTime3, SirenPhase, &s_iPlayingFluctuator,
                      DistanceToPlayer2, FadeVolume};
    if (clock.fast(policeTimes))
        SirenMode = 0;
}

mmNetworkCarAudio::mmNetworkCarAudio() : Surface(nullptr) {}

mmNetworkCarAudio::mmNetworkCarAudio(mmCarSim* car)
{
    Init(car, 0);
}

mmNetworkCarAudio::~mmNetworkCarAudio()
{
    delete Surface;
}

void mmNetworkCarAudio::Reset()
{
    DistanceToPlayer2 = 100000.f;
    PreviousDistance = -1.f;
    DistanceDelta = Distance = 0;
}

void mmNetworkCarAudio::Init(mmCarSim* car, u16 reinit)
{
    Reset();
    Car = car;
    Volume = Doppler = 1.f;
    Pan = field_40 = 0;
    ReverseVolume = .87f;
    m_bFlags = SirenActive = 0;
    Position = &car->ICS.Matrix.m3;
    Impact = nullptr;
    s_iPlayingFluctuator = SirenPhase = 0;
    SirenTime = SirenTime2 = SirenTime3 = 0;
    SirenMode = 0;
    if (!reinit)
    {
        Surface = new mmOpponentSurfaceAudio();
        IndexNumber = -1;
    }
    else
        RemoveFromManager();
    Horn = Siren = Reverse = nullptr;
    Surface->SetWheelPointers(&car->FrontLeft, &car->FrontRight, &car->BackLeft, &car->BackRight);
    const char* name = car->GetNodeName();
    m_EngineAudio.ClearName();
    SetName(name);
    Load();
    if (!m_EngineAudio.m_pcEngineWave)
    {
        SetName("default");
        Load();
        if (!m_EngineAudio.m_pcEngineWave)
        {
            Errorf("Error in mmNetworkCarAudio:Init failed to load default vehicle");
            return;
        }
    }
    LoadSucessful(car);
}

void mmNetworkCarAudio::LoadSucessful(mmCarSim* car)
{
    const i16 reverse = (m_bFlags & 3) != 0;
    m_EngineAudio.Init();
    m_EngineAudio.MaxRPM = car->Engine.MaxRPM;
    if (m_bFlags & 4)
    {
        NETAUDMGRPTR->AllocatePoliceSiren();
        SirenVolume = .95f;
    }
    if (reverse)
        NETAUDMGRPTR->AllocateReverseBeep();
    NETAUDMGRPTR->AllocateImpacts();
    NETAUDMGRPTR->AllocateSkids();
    NETAUDMGRPTR->AllocateHorn(reverse);
}

void mmNetworkCarAudio::CalculateDistToPlayer2()
{
    const auto delta = *Position - CullCity()->Camera->GetCameraMatrix()->m3;
    const f32 current = std::abs(delta.x) + std::abs(delta.y) + std::abs(delta.z);
    PreviousDistance = PreviousDistance == -1.f ? current : Distance;
    DistanceDelta = PreviousDistance - current;
    Distance = current;
    DistanceToPlayer2 = delta.Mag2();
}

void mmNetworkCarAudio::CalculateDoppler()
{
    Doppler = DistanceDelta * dopplerFactor * Sim()->GetUpdateDelta() + 1.f;
}

void mmNetworkCarAudio::RemoveFromManager()
{
    if (IndexNumber != -1)
        NETAUDMGRPTR->RemoveVehicle(this, static_cast<i16>(IndexNumber));
}

void mmNetworkCarAudio::Update()
{
    if (IndexNumber != -1)
        return;
    CalculateDistToPlayer2();
    if (DistanceToPlayer2 < maxDistance2)
        IndexNumber = NETAUDMGRPTR->AddVehicle(this);
}

void mmNetworkCarAudio::UpdateAudio()
{
    if (IndexNumber == -1)
        Abortf("m_iIndexNumber != -1");
    CalculateDistToPlayer2();
    if (DistanceToPlayer2 >= maxDistance2)
    {
        RemoveFromManager();
        return;
    }
    if (Reverse)
    {
        if (Car->Trans.GetCurrentGear() == -1)
        {
            if (!Reverse->IsPlaying(0))
            {
                Reverse->SetPlayPosition(0);
                Reverse->PlayLoop(-1.f, -1.f);
            }
        }
        else
            stopPlaying(Reverse);
    }
    if (!SirenActive)
        m_EngineAudio.UpdateRPM(Car->Engine.RPM);
    else if (SirenMode == 0)
        FluctuateSlowSiren();
    else
        FluctuateFastSiren();
    if (Surface)
        Surface->Update(Car->Speed);
    if (Impact)
        Impact->Update();
    if (!audio3D())
        UpdateDoppler();
}

void mmNetworkCarAudio::UpdateDoppler()
{
    const bool far = DistanceToPlayer2 >= maxDistance2;
    if (far)
    {
        Doppler = 1.f;
        Volume = Pan = 0;
    }
    else
    {
        Volume = (maxDistance2 - DistanceToPlayer2) * inverseDistance2;
        if (DistanceToPlayer2 < 10000.f)
            Volume *= 1.05f;
        CalculateDoppler();
    }
    m_EngineAudio.Volume = Volume;
    m_EngineAudio.Doppler = Doppler;
    if (Surface)
        Surface->Volume = Volume;
    if (Impact)
        Impact->Volume = Volume;
    if (Horn)
        tune(Horn, m_fHornVolume * Volume, Doppler);
    if (Siren)
        tune(Siren, SirenVolume * Volume, Doppler);
    if (Reverse)
        tune(Reverse, ReverseVolume * Volume, Doppler);
    if (!AudMgr()->IsStereo())
        return;
    if (!far)
    {
        Vector3 local;
        local.Dot(*Position, CullCity()->Camera->GetCameraMatrix()->Inverse());
        Pan = Distance ? local.x / Distance * .2f : 0.f;
    }
    m_EngineAudio.Pan = Pan;
    if (Surface)
        Surface->Pan = Pan;
    if (Impact)
        Impact->Pan = Pan;
    if (Horn)
        Horn->SetPan(Pan, -1);
    if (Siren)
        Siren->SetPan(Pan, -1);
    if (Reverse)
        Reverse->SetPan(Pan, -1);
}

void mmNetworkCarAudio::StartSiren()
{
    SirenActive = Siren != nullptr;
    if (Siren && !Siren->IsPlaying(0))
        Siren->PlayLoop(-1.f, -1.f);
    if (m_EngineAudio.Sound)
        m_EngineAudio.Sound->Stop();
}

void mmNetworkCarAudio::StopSiren()
{
    SirenActive = 0;
    s_iPlayingFluctuator = SirenPhase = 0;
    SirenMode = 0;
    SirenTime = SirenTime2 = SirenTime3 = 0;
    stopPlaying(Siren);
}

void mmNetworkCarAudio::DeactivateAudio()
{
    stopPlaying(Horn);
    Horn = nullptr;
    stopPlaying(Siren);
    Siren = Reverse = nullptr;
    if (m_EngineAudio.Sound)
    {
        m_EngineAudio.Sound->Stop();
        m_EngineAudio.Sound->SetPriority(13);
        m_EngineAudio.Sound = nullptr;
    }
    if (Surface)
    {
        stopPlaying(Surface->Skid);
        Surface->Skid = nullptr;
    }
    Impact = nullptr;
    IndexNumber = -1;
    m_bFlags = SirenActive = 0;
}

mmPoliceCarAudio::mmPoliceCarAudio(mmCarSim* car, f32 volume)
    : Siren(nullptr), Voice(nullptr), Explosion(nullptr), SirenVolume(volume), VoiceVolume(1.f),
      ExplosionVolume(1.f), FadeVolume(volume), DamageTime(.01f), SirenTime(0), SirenTime3(0), SirenTime2(0),
      SirenDamaged(0), SirenActive(0), SirenFading(0), field_10F(0), SirenPhase(0), SirenMode(0)
{
    s_iPlayingFluctuator = 0;
    Init(car);
}

i32 mmPoliceCarAudio::ExplosionIsPlaying()
{
    return Explosion ? Explosion->IsPlaying(0) : 0;
}

void mmPoliceCarAudio::StartSiren()
{
    SirenActive = 1;
    SirenFading = 0;
    if (Siren && !Siren->IsPlaying(0))
    {
        if (audio3D())
            Siren->SetVolume(SirenVolume, -1);
        else
            tune(Siren, Volume * SirenVolume, Doppler);
        Siren->PlayLoop(-1.f, -1.f);
    }
    if (m_EngineAudio.Sound)
        m_EngineAudio.Sound->Stop();
}

void mmPoliceCarAudio::StopSiren()
{
    SirenActive = SirenFading = field_10F = 0;
    s_iPlayingFluctuator = SirenPhase = SirenMode = 0;
    SirenTime = SirenTime2 = SirenTime3 = 0;
    stopPlaying(Siren);
}

void mmPoliceCarAudio::PlayExplosion()
{
    if (Explosion && !Explosion->IsPlaying(0))
    {
        Explosion->SetVolume(audio3D() ? ExplosionVolume : Volume * ExplosionVolume, -1);
        Explosion->PlayOnce(-1.f, -1.f);
    }
    FadeVolume = SirenVolume;
    field_10F = 1;
    if (Siren)
    {
        SirenDamaged = 1;
        SirenFading = 0;
        DamageTime = .01f;
        DamageSiren();
    }
    SirenActive = 0;
}

void mmPoliceCarAudio::DamageSiren()
{
    if (!Siren)
        return;
    if (DamageTime <= 1.75f)
    {
        if (audio3D())
            Siren->SetVolume(SirenVolume, -1);
        else
            tune(Siren, Volume * SirenVolume, Doppler * (DamageTime <= 1.f ? .5f : .45f));
        DamageTime += Sim()->GetUpdateDelta();
    }
    else if (FadeVolume > .2f)
    {
        FadeVolume *= .5f;
        Siren->SetVolume(audio3D() ? FadeVolume : Volume * FadeVolume, -1);
    }
    else
    {
        Siren->Stop();
        SirenDamaged = SirenActive = 0;
    }
}

void mmPoliceCarAudio::Update(i32, f32 rpm, f32 speed)
{
    if (Surface)
        Surface->Update(speed);
    if (SirenDamaged)
        DamageSiren();
    if (!SirenActive)
    {
        m_EngineAudio.UpdateRPM(rpm);
        return;
    }
    if (!Siren)
        return;
    if (!Siren->IsPlaying(0))
        Siren->PlayLoop(-1.f, -1.f);
    if (!SirenMode)
        FluctuateSlowSiren();
    else
        FluctuateFastSiren();
    if (!audio3D())
        return;
    if (!SirenFading)
    {
        FadeVolume = SirenVolume;
        return;
    }
    FadeVolume *= SirenVolume * .95f;
    Siren->SetVolume(FadeVolume, -1);
    if (FadeVolume <= .2f)
    {
        SirenActive = SirenFading = 0;
        FadeVolume = SirenVolume;
        Siren->Stop();
    }
}

void mmPoliceCarAudio::UpdateDoppler()
{
    UpdateDoppler(dopplerFactor);
}

void mmPoliceCarAudio::UpdateDoppler(f32)
{
    mmOpponentCarAudio::UpdateDoppler();
    if (!SirenActive || !Siren)
        return;
    if (SirenFading)
    {
        FadeVolume *= SirenVolume * .95f;
        Siren->SetVolume(Volume * FadeVolume, -1);
        if (FadeVolume <= .2f)
        {
            SirenActive = SirenFading = 0;
            FadeVolume = SirenVolume;
            Siren->Stop();
        }
        return;
    }
    if (!SirenDamaged)
        tune(Siren, std::max(Volume * SirenVolume, .85f), Doppler);
    if (ExplosionIsPlaying())
        Explosion->SetVolume(std::max(Volume * ExplosionVolume, .85f), -1);
    if (Voice && Voice->IsPlaying(0))
        Voice->SetVolume(std::min(Volume * VoiceVolume * 1.25f, 1.f), -1);
    if (AudMgr()->IsStereo())
    {
        Siren->SetPan(Pan, -1);
        if (ExplosionIsPlaying())
            Explosion->SetPan(Pan, -1);
        if (Voice && Voice->IsPlaying(0))
            Voice->SetPan(Pan, -1);
    }
}

void mmPoliceCarAudio::PlayVoice()
{
    if (Voice && !Voice->IsPlaying(0) && !Voice->IsPlaying(0))
    {
        Voice->SetVolume(audio3D() ? VoiceVolume : std::min(Volume * VoiceVolume * 1.25f, 1.f), -1);
        Voice->PlayOnce(-1.f, -1.f);
    }
}

void mmPoliceCarAudio::AssignSounds(AudSound* siren, AudSound* explosion, AudSound* engine,
                                    AudSound* skid, mmOpponentImpactAudio* impact, AudSound* voice)
{
    stopPlaying(Siren);
    Siren = siren;
    Explosion = explosion;
    Voice = voice;
    if (audio3D())
    {
        for (auto* sound : {Siren, Explosion})
            if (sound)
            {
                sound->Position = reinterpret_cast<isize>(Position);
                sound->field_28 = 1;
            }
        if (Siren)
            Siren->Enable3DMode();
        if (Explosion)
            Explosion->Enable3DMode();
    }
    if (Siren)
        Siren->SetVolume(SirenVolume, -1);
    if (Explosion)
        Explosion->SetVolume(ExplosionVolume, -1);
    mmOpponentCarAudio::AssignSounds(engine, skid, impact, nullptr);
}

void mmPoliceCarAudio::UnAssignSounds()
{
    if (audio3D())
    {
        if (Siren)
            Siren->Disable3DMode();
        if (Explosion)
            Explosion->Disable3DMode();
    }
    stopPlaying(Siren);
    stopPlaying(Voice);
    Siren = Explosion = Voice = nullptr;
    mmOpponentCarAudio::UnAssignSounds();
}
"""
