"""Vehicle-side sound updates. Audio managers and device I/O remain external."""

import re

if __package__:
    from .statics import _float, _number, _table
else:
    from statics import _float, _number, _table


def _payload(old, new):
    def patch(text):
        if text.count(old) != 1:
            raise ValueError(f"Unexpected car sound layout {old}")
        return text.replace(old, new)

    return patch


PORTS = {
    "mmcar/impactaudio.h": ("1b7451c4fd3b34f392c7c7588d393c64a501037d726d155de5c4b41330f83bb6",
                           _payload("    u8 gap0[0x1EC];", """    struct VolumeRange
    {
        f32 Min, Max, Multiplier;
    };

    mmCarSim* Car;
    i16 field_4, field_6;
    i16 CurrentImpact, PreviousImpact;
    i16 field_C, field_E[9];
    VolumeRange Walls[4];
    f32 WallThreshold, SoftLimit, MediumLimit, BangerThreshold;
    AudSound* Sounds[17];
    VolumeRange Bangers[27];
    Vector3* Position;""")),
    "mmcar/opponentsurfaceaudio.h": ("b5335f133aa873f539d1a920fdd461c60cb27afab82b020a0efb17c4a87b2e01",
                                    _payload("    u8 gap0[0x2C];", """    f32 MinVolume, MaxVolume, Volume;
    u8 gapC[4];
    f32 Pan;
    i32 Surface;
    class AudSound* Skid;
    mmWheel* Wheels[4];""")),
    "mmcar/surfaceaudio.h": ("9456cd992189b620033bd2554878052be8c7476e0fcd2dc3b20674483f824688",
                            _payload("    u8 gap0[0xAC];", """    friend class mmPlayerCarAudio;
    f32 field_0 {.5f}, field_4 {.9f};
    f32 field_8 {1}, field_C {.75f}, field_10 {1.f / 3};
    f32 field_14 {.45f}, field_18 {1}, field_1C {.25f}, field_20 {3};
    f32 field_24 {1}, field_28 {1.f / 3}, field_2C {};
    f32 CobbleDistance {1};
    f32 WobbleVolumeMin {.95f}, WobbleVolumeMax {1}, WobbleVolumeScale {.063333333f};
    f32 WobblePitchMin {.75f}, WobblePitchMax {.95f}, WobblePitchScale {.063333333f};
    f32 Circumference {}, Travel {}, LastSpeed {};
    f32 field_58 {2}, field_5C {3};
    i16 SkidMaterial {}, RoadMaterial {-1}, LastSkidMaterial {};
    i16 FastVariant {}, SlowVariant {}, Skidding {}, Echo {}, field_6E {};
    class AudSound *Skid {}, *FastSkid {}, *ActiveSkid {}, *LastSkid {};
    class AudSound *Road {}, *Suspension {}, *field_88 {}, *TireWobble {}, *field_90 {};
    Vector3* Position {};
    mmWheel* Wheels[4] {};
    mmCarSim* Car {};

    void UpdateRoad(f32 speed, bool snow);
    void UpdateSkidding(f32 speed, bool rain, bool snow);""")),
}


def generate(assembly: str) -> str:
    _table(assembly)
    # Read the per-material ranges from the pinned initialization sequence.
    body = assembly.split("?Init@mmPlayerCarAudio@@QAEXPAVmmCarSim@@@Z PROC PUBLIC\n", 1)[-1]
    body = body.split("?Init@mmPlayerCarAudio@@QAEXPAVmmCarSim@@@Z ENDP", 1)[0]
    ranges = re.findall(
        r"    push (-?\w+)\n    push (\w+)\n    push (\w+)\n    push (\w+)\n"
        r"    call \?SetBangerVolumeRange@mmImpactAudio@@", body)
    if len(ranges) != 14 or len(ranges) != body.count("call ?SetBangerVolumeRange@"):
        raise ValueError("Unexpected impact volume table")
    values = (f"    Impact->SetBangerVolumeRange({_float(lo)}, {_float(hi)}, {_float(gain)}, {_number(idx)});"
              for idx, gain, hi, lo in ranges)
    return SOURCE.replace("@RANGES@", "\n".join(values))


SOURCE = r"""
#include "arts7/camera.h"
#include "arts7/sim.h"
#include "core/string.h"
#include "memory/stub.h"
#include "mmai/aiaudiomanager.h"
#include "mmaudio/manager.h"
#include "mmaudio/sound.h"
#include "mmcar/carsim.h"
#include "mmcar/engineaudio.h"
#include "mmcar/engineaudioopponent.h"
#include "mmcar/impactaudio.h"
#include "mmcar/netaudiomanager.h"
#include "mmcar/networkcaraudio.h"
#include "mmcar/opponentcaraudio.h"
#include "mmcar/opponentimpactaudio.h"
#include "mmcar/opponentsurfaceaudio.h"
#include "mmcar/playercaraudio.h"
#include "mmcar/policecaraudio.h"
#include "mmcar/surfaceaudio.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include "mmdyna/isect.h"
#include <algorithm>
#include <cmath>

static_assert(sizeof(mmImpactAudio) == 0x1EC && sizeof(mmOpponentSurfaceAudio) == 0x2C);
static_assert(sizeof(mmSurfaceAudio) == 0xAC && sizeof(mmOpponentImpactAudio) == 0x18);
static_assert(sizeof(AudSound::Position) == sizeof(Vector3*));

namespace
{
bool use3D()
{
    return (MMSTATE.AudFlags & AudManager::GetDSound3DMask()) != 0;
}

bool useReverb()
{
    return use3D() && AudMgr()->EAXEnabled();
}

void positionSound(AudSound& sound, Vector3* position)
{
    sound.Position = reinterpret_cast<isize>(position);
    sound.field_28 = 1;
}

void playLoop(AudSound* sound, bool rewind)
{
    if (sound && !sound->IsPlaying(0))
    {
        if (rewind)
            sound->SetPlayPosition(0);
        sound->PlayLoop(-1, -1);
    }
}

void stopLoop(AudSound* sound)
{
    if (sound && sound->IsPlaying(0))
        sound->Stop();
}

void enableEcho(AudSound* sound, f32 delay)
{
    if (sound)
    {
        sound->SetEffect(2);
        sound->SetDelayTime(delay);
        sound->SetEchoAttenuation(.96f);
    }
}

void loadRpmSound(AudSound*& sound, char* name, ulong flags)
{
    sound = new AudSound(flags, 1, -1);
    sound->SetPriority(21);
    sound->Load(name, 0);
    sound->SetVolume(0, -1);
    sound->PlayLoop(-1, -1);
}

void engineDefaults(EngineAudio& engine)
{
    engine.m_fClutchVolume = 0;
    engine.PreviousRPM = engine.field_38 = 0;
    for (i32 i = 0; i < 2; ++i)
    {
        engine.m_fMinVolume[i] = engine.DefaultMinVolume[i] = .5f;
        engine.m_fMaxVolume[i] = engine.DefaultMaxVolume[i] = 1;
        engine.m_fMinPitch[i] = .35f;
        engine.m_fMaxPitch[i] = 1;
        engine.m_fPitchMultiplier[i] = engine.m_fVolumeMultiplier[i] = 0;
    }
}

// The original comparisons give precedence to the lower bound even for
// inverted user-supplied ranges, which std::clamp does not support.
f32 engineLevel(f32 value, f32 low, f32 high)
{
    return value > low ? std::min(value, high) : low;
}

void updateEngineBand(EngineAudio& engine, i32 index, f32 rpm)
{
    auto* sound = engine.RpmSounds[index];
    if (!sound)
        return;
    const auto level = index ? engine.MaxRPM - rpm : rpm;
    const auto volume = engineLevel(level * engine.m_fVolumeMultiplier[index],
        engine.m_fMinVolume[index], engine.m_fMaxVolume[index]);
    if (volume < .25f)
    {
        stopLoop(sound);
        return;
    }
    const auto pitch = engineLevel(rpm * engine.m_fPitchMultiplier[index],
        engine.m_fMinPitch[index], engine.m_fMaxPitch[index]);
    sound->SetVolume(volume, -1);
    sound->SetFrequency(pitch, -1);
    playLoop(sound, false);
}
}

// game.asm 168426-169279.
EngineAudio::EngineAudio()
    : MaxRPM(0), Gear(1), PreviousGear(1), Echo(0), RpmSounds{}, Clutch(nullptr),
      m_pcHighRpmWave(nullptr), m_pcLowRpmWave(nullptr), m_pcClutchWave(nullptr)
{
    engineDefaults(*this);
}

EngineAudio::~EngineAudio()
{
    for (auto* name : {m_pcHighRpmWave, m_pcLowRpmWave, m_pcClutchWave})
        if (name)
            arts_free(name);
    delete RpmSounds[0];
    delete RpmSounds[1];
    delete Clutch;
}

void EngineAudio::Init(Vector3*)
{
    if (RpmSounds[0] || RpmSounds[1])
        return;
    const bool spatial = useReverb();
    const auto flags = spatial ? AudSound::Get3DFlags() : AudSound::Get2DFlags();
    const auto rpmFlags = spatial ? AudSound::GetFreqChange3DFlags() : AudSound::GetFreqChange2DFlags();
    loadRpmSound(RpmSounds[0], m_pcHighRpmWave, rpmFlags);
    loadRpmSound(RpmSounds[1], m_pcLowRpmWave, rpmFlags);
    if (m_fClutchVolume == 0 || Clutch)
        return;
    Clutch = new AudSound(flags, 1, -1);
    Clutch->SetPriority(21);
    Clutch->Load(m_pcClutchWave, 0);
    Clutch->SetVolume(m_fClutchVolume, -1);
    if (useReverb())
    {
        auto* listener = &CullCity()->Camera->GetCameraMatrix()->m3;
        for (auto* sound : {Clutch, RpmSounds[0], RpmSounds[1]})
            positionSound(*sound, listener);
    }
    for (i32 i = 0; i < 2; ++i)
    {
        DefaultMinVolume[i] = m_fMinVolume[i];
        DefaultMaxVolume[i] = m_fMaxVolume[i];
    }
}

void EngineAudio::Init(char* high, char* low)
{
    if (RpmSounds[0] || RpmSounds[1])
        return;
    auto* highName = arts_strdup(high);
    auto* lowName = arts_strdup(low);
    if (m_pcHighRpmWave)
        arts_free(m_pcHighRpmWave);
    if (m_pcLowRpmWave)
        arts_free(m_pcLowRpmWave);
    m_pcHighRpmWave = highName;
    m_pcLowRpmWave = lowName;
    if (highName)
        loadRpmSound(RpmSounds[0], highName, AudSound::GetFreqChange2DFlags());
    if (lowName)
        loadRpmSound(RpmSounds[1], lowName, AudSound::GetFreqChange2DFlags());
    engineDefaults(*this);
    Gear = 1;
    PreviousGear = 0;
}

void EngineAudio::EnableClutch(char* name, f32 volume)
{
    if (Clutch)
        return;
    auto* copy = arts_strdup(name);
    if (m_pcClutchWave)
        arts_free(m_pcClutchWave);
    m_pcClutchWave = copy;
    m_fClutchVolume = volume;
    Clutch = new AudSound(AudSound::Get2DFlags(), 1, -1);
    Clutch->SetPriority(21);
    Clutch->Load(m_pcClutchWave, 0);
    Clutch->SetVolume(volume, -1);
}

void EngineAudio::EchoOn(f32 delay)
{
    Echo = 1;
    for (auto* sound : RpmSounds)
        enableEcho(sound, delay);
}

void EngineAudio::EchoOff()
{
    Echo = 0;
    for (auto* sound : RpmSounds)
        if (sound)
            sound->DisableEffect(2);
}

void EngineAudio::UpdateRPM(f32 rpm)
{
    updateEngineBand(*this, 0, rpm);
    updateEngineBand(*this, 1, rpm);
    if (Clutch && ((PreviousGear == 0 && Gear == 2) || (PreviousGear == 2 && Gear == 0)))
    {
        Clutch->SetVolume(m_fClutchVolume, -1);
        Clutch->PlayOnce(-1, -1);
    }
    PreviousGear = Gear;
    PreviousRPM = rpm;
    if (useReverb() || Echo)
        for (auto* sound : RpmSounds)
            if (sound)
                sound->Update();
}

void EngineAudio::ResetVolume()
{
    for (i32 i = 0; i < 2; ++i)
    {
        m_fMinVolume[i] = DefaultMinVolume[i];
        m_fMaxVolume[i] = DefaultMaxVolume[i];
    }
}

// game.asm 135591-135713, 138310-138318, 139334-139440.
void mmCarSim::PlayHorn()
{
    if (HornPlaying)
        return;
    if (PlayerCarAudio)
        PlayerCarAudio->PlayHorn();
    if (NetworkCarAudio)
        playLoop(NetworkCarAudio->Horn, true);
    HornPlaying = 1;
}

void mmCarSim::StopHorn()
{
    if (!HornPlaying)
        return;
    if (PlayerCarAudio)
        stopLoop(PlayerCarAudio->Horn);
    if (NetworkCarAudio)
        stopLoop(NetworkCarAudio->Horn);
    HornPlaying = 0;
}

void mmCarSim::StartSiren()
{
    if (PlayerCarAudio)
        PlayerCarAudio->StartSiren();
    if (NetworkCarAudio)
        NetworkCarAudio->StartSiren();
}

void mmCarSim::StopSiren()
{
    if (PlayerCarAudio)
        PlayerCarAudio->StopSiren();
    if (NetworkCarAudio)
        NetworkCarAudio->StopSiren();
}

void mmCarSim::RemoveNetVehicleAudio()
{
    if (NetworkCarAudio)
        NetworkCarAudio->RemoveFromManager();
}

namespace
{
template <class ImpactAudio>
void emitImpact(ImpactAudio* impact, i16 material, const Vector3& normal, const Vector3& velocity)
{
    if (impact && impact->CurrentImpact != impact->PreviousImpact)
        impact->Play(std::abs(normal ^ velocity), material, 1000, normal.y);
}
}

void mmCarSim::PlayImpactAudio(i16 material, mmIntersection* hit, Vector3* velocity)
{
    if (PlayerCarAudio)
        emitImpact(PlayerCarAudio->Impact, material, hit->Normal, *velocity);
    else if (NetworkCarAudio)
        emitImpact(NetworkCarAudio->Impact, material, hit->Normal, *velocity);
    else if (OpponentCarAudio)
        emitImpact(OpponentCarAudio->Impact, material, hit->Normal, *velocity);
    else if (PoliceCarAudio)
        emitImpact(PoliceCarAudio->Impact, material, hit->Normal, *velocity);
}

// game.asm 148777-148802 and 167383-167596.
EngineAudioOpponent::EngineAudioOpponent()
    : m_fVolumeMultiplier(0), m_fPitchMultiplier(0), MaxRPM(0), m_fMinPitch(.35f),
      m_fMinVolume(.5f), m_fMaxPitch(2.5f), m_fMaxVolume(1), Volume(1), Doppler(1),
      Pan(0), m_iSoundIndex(-1), AddOnIndex(-1), m_pcEngineWave(nullptr), Sound(nullptr)
{}

EngineAudioOpponent::~EngineAudioOpponent()
{
    ClearName();
}

void EngineAudioOpponent::ClearName()
{
    if (m_pcEngineWave)
        arts_free(m_pcEngineWave);
    m_pcEngineWave = nullptr;
}

void EngineAudioOpponent::Init()
{
    if (!MMSTATE.NetworkStatus)
    {
        if (m_iSoundIndex != -1)
            AiAudMgr()->AllocateEngine(m_iSoundIndex, 0);
        else if (AddOnIndex == -1)
            AddOnIndex = AiAudMgr()->AllocateAddOnEngine(m_pcEngineWave);
    }
    else if (m_iSoundIndex != -1)
        NETAUDMGRPTR->AllocateEngine(m_iSoundIndex);
    else
        AddOnIndex = NETAUDMGRPTR->AllocateAddOnEngine(m_pcEngineWave);
}

void EngineAudioOpponent::UpdateRPM(f32 rpm)
{
    if (!Sound)
        return;
    if (!use3D())
    {
        Sound->SetVolume(Volume * m_fMaxVolume, -1);
        Sound->SetFrequency(Doppler * engineLevel(m_fPitchMultiplier * rpm, m_fMinPitch, m_fMaxPitch), -1);
        if (AudMgr()->IsStereo())
            Sound->SetPan(Pan, -1);
    }
    playLoop(Sound, false);
}

void EngineAudioOpponent::SetSoundPtr(AudSound* sound)
{
    if (!sound && Sound)
    {
        Sound->Stop();
        Sound->SetPriority(13);
    }
    Sound = sound;
    if (sound)
        sound->SetPriority(18);
}

void EngineAudioOpponent::Enable3DMode(Vector3* position)
{
    if (Sound)
    {
        positionSound(*Sound, position);
        Sound->Enable3DMode();
    }
}

void EngineAudioOpponent::Disable3DMode()
{
    if (Sound)
        Sound->Disable3DMode();
}

// game.asm 154061-154740, 154969-154992.
mmOpponentCarAudio::mmOpponentCarAudio()
    : DistanceToPlayer2(100000), PreviousDistance(-1), DistanceDelta(0), Distance(0),
      Volume(1), Doppler(1), Pan(0), AmpRange2(1), MaxDistance2(40000), InvMaxDistance2(.000025f),
      MaxAmp(1), ReverseVolume(.87f), field_50(0), Speed(0), MinAmpSpeed(10), AmpSlope(.05f),
      Surface(nullptr), Impact(nullptr), Position(nullptr), Reverse(nullptr), m_bFlags(0)
{}

mmOpponentCarAudio::mmOpponentCarAudio(mmCarSim* car) : mmOpponentCarAudio()
{
    Init(car);
}

mmOpponentCarAudio::~mmOpponentCarAudio()
{
    delete Surface;
}

void mmOpponentCarAudio::Init(mmCarSim* car)
{
    Reset();
    Position = &car->ICS.Matrix.m3;
    Volume = Doppler = AmpRange2 = MaxAmp = 1;
    Pan = Speed = field_50 = 0;
    MaxDistance2 = 40000;
    InvMaxDistance2 = .000025f;
    ReverseVolume = .87f;
    MinAmpSpeed = 10;
    AmpSlope = .05f;
    if (!Surface)
        Surface = new mmOpponentSurfaceAudio;
    Surface->SetWheelPointers(&car->FrontLeft, &car->FrontRight, &car->BackLeft, &car->BackRight);
    if (!m_EngineAudio.m_pcEngineWave)
    {
        SetName(car->GetNodeName());
        Load();
    }
    if (!m_EngineAudio.m_pcEngineWave)
    {
        SetName("default");
        Load();
    }
    if (!m_EngineAudio.m_pcEngineWave)
    {
        Errorf("Error in mmOpponentCarAudio:Init failed to load default vehicle");
        return;
    }
    LoadSucessful(car);
}

void mmOpponentCarAudio::LoadSucessful(mmCarSim* car)
{
    m_EngineAudio.Init();
    m_EngineAudio.MaxRPM = car->Engine.MaxRPM;
}

void mmOpponentCarAudio::Reset()
{
    DistanceToPlayer2 = 100000;
    PreviousDistance = -1;
    Distance = DistanceDelta = 0;
}

void mmOpponentCarAudio::Update(i32 gear, f32 rpm, f32 speed)
{
    Speed = speed;
    if (gear == -1)
        playLoop(Reverse, true);
    else
        stopLoop(Reverse);
    m_EngineAudio.UpdateRPM(rpm);
    if (Surface)
        Surface->Update(speed);
    if (use3D() && Impact)
        Impact->Update();
}

void mmOpponentCarAudio::CalculateDistToPlayer2()
{
    const auto& listener = CullCity()->Camera->GetCameraMatrix()->m3;
    DistanceToPlayer2 = listener.Dist2(*Position);
    if (!use3D())
    {
        const auto delta = *Position - listener;
        const auto next = std::abs(delta.x) + std::abs(delta.y) + std::abs(delta.z);
        PreviousDistance = PreviousDistance == -1 ? next : Distance;
        DistanceDelta = PreviousDistance - next;
        Distance = next;
    }
}

void mmOpponentCarAudio::CalculatePan()
{
    const auto local = *Position ^ CullCity()->Camera->GetCameraMatrix()->Inverse();
    Pan = Distance > 0 ? local.x / Distance * .2f : 0;
}

void mmOpponentCarAudio::CalculateDoppler(f32 rate)
{
    Doppler = 1 + DistanceDelta * rate * Sim()->GetUpdateDelta();
}

void mmOpponentCarAudio::UpdateDoppler()
{
    // Startup slot 45, dword_6A802C = flt_61C4F4 / flt_61C4DC.
    UpdateDoppler(1.f / 56.716663f);
}

void mmOpponentCarAudio::UpdateDoppler(f32 rate)
{
    Volume = (MaxDistance2 - DistanceToPlayer2) * InvMaxDistance2;
    if (DistanceToPlayer2 < AmpRange2)
        Volume *= Speed < MinAmpSpeed ? 1 + AmpSlope * Speed : MaxAmp;
    CalculateDoppler(rate);
    if (AudMgr()->IsStereo())
    {
        CalculatePan();
        m_EngineAudio.Pan = Pan;
        if (Surface)
            Surface->Pan = Pan;
        if (Impact)
            Impact->Pan = Pan;
        if (Reverse)
            Reverse->SetPan(Pan, -1);
    }
    m_EngineAudio.Volume = Volume;
    m_EngineAudio.Doppler = Doppler;
    if (Surface)
        Surface->Volume = Volume;
    if (Impact)
        Impact->Volume = Volume;
    if (Reverse)
    {
        Reverse->SetVolume(Volume * ReverseVolume, -1);
        Reverse->SetFrequency(Doppler, -1);
    }
    if (Impact)
        Impact->Update();
}

void mmOpponentCarAudio::AssignSounds(AudSound* engine, AudSound* skid, mmOpponentImpactAudio* impact,
    AudSound* reverse)
{
    stopLoop(Reverse);
    Reverse = reverse;
    if (Surface)
    {
        stopLoop(Surface->Skid);
        Surface->Skid = skid;
    }
    m_EngineAudio.SetSoundPtr(engine);
    Impact = impact;
    if (use3D())
    {
        m_EngineAudio.Enable3DMode(Position);
        if (Surface)
            Surface->Enable3DMode(Position);
        if (Impact)
            Impact->Enable3DMode(Position);
    }
}

void mmOpponentCarAudio::UnAssignSounds()
{
    if (use3D())
    {
        m_EngineAudio.Disable3DMode();
        if (Surface)
            Surface->Disable3DMode();
        if (Impact)
            Impact->Disable3DMode();
    }
    stopLoop(Reverse);
    Reverse = nullptr;
    if (Surface)
    {
        stopLoop(Surface->Skid);
        Surface->Skid = nullptr;
    }
    m_EngineAudio.SetSoundPtr(nullptr);
    Impact = nullptr;
    Volume = 0;
}

void mmOpponentCarAudio::SetMinAmpSpeed(f32 speed)
{
    MinAmpSpeed = speed;
    AmpSlope = speed != 0 ? (MaxAmp - 1) / speed : 0;
}

// game.asm 162254-163052, 163437-163813, 164042-164066.
mmPlayerCarAudio::mmPlayerCarAudio()
    : Surface(nullptr), Impact(nullptr), Car(nullptr), Echo(0), SirenMode(-1), PreviousSirenMode(0),
      SirenPhase(0), m_bFlags(0), SirenVolume(1), Speed(0), SirenTime(0), SirenTime2(0), SirenTime3(0),
      m_fHornVolume(0), Horn(nullptr), Reverse(nullptr), BrakeStop(nullptr), BrakeStart(nullptr),
      Siren(nullptr), m_pcHornWaveName(nullptr)
{}

mmPlayerCarAudio::mmPlayerCarAudio(mmCarSim* car) : mmPlayerCarAudio()
{
    Init(car);
}

mmPlayerCarAudio::~mmPlayerCarAudio()
{
    delete Impact;
    delete Surface;
    delete Horn;
    delete Siren;
    delete Reverse;
    delete BrakeStop;
    delete BrakeStart;
    if (m_pcHornWaveName)
        arts_free(m_pcHornWaveName);
}

void mmPlayerCarAudio::Init(mmCarSim* car)
{
    if (Echo)
        EchoOff();
    if (!Impact)
        Impact = new mmImpactAudio(car, &car->ICS.Matrix.m3);
    Impact->SetWallSoftVolumeRange(.89f, .92f);
    Impact->SetWallSoftVolumeMultiplier(35);
    Impact->SetWallMedVolumeRange(.9f, .93f);
    Impact->SetWallMedVolumeMultiplier(35);
    Impact->SetWallHugeVolumeRange(.88f, .9f);
    Impact->SetWallHugeVolumeMultiplier(35);
@RANGES@
    if (!Surface)
        Surface = new mmSurfaceAudio(car, &car->ICS.Matrix.m3);
    Surface->SetWheelPointers(&car->FrontLeft, &car->FrontRight, &car->BackLeft, &car->BackRight);
    Surface->EnableTireWobble();
    Surface->SetWobbleVol(.95f, .97f);
    Surface->SetWobblePitch(.75f, 1.5f);
    Surface->EnableSuspension(car);
    Surface->EnableSurface(car);

    Echo = 0;
    SirenTime = SirenTime2 = SirenTime3 = 0;
    SirenPhase = 0;
    SirenMode = -1;
    PreviousSirenMode = 0;
    SirenVolume = 1;
    Speed = 0;
    Car = car;
    if (!m_EngineAudio.m_pcHighRpmWave)
    {
        SetName(car->GetNodeName());
        Load();
    }
    if (!m_EngineAudio.m_pcHighRpmWave)
    {
        SetName("default");
        Load();
    }
    if (!m_EngineAudio.m_pcHighRpmWave)
    {
        Errorf("Error in mmPlayCarAudio:Init failed to load default vehicle");
        return;
    }
    LoadSucessful();
}

void mmPlayerCarAudio::LoadSucessful()
{
    const bool spatial = useReverb();
    const auto flags = spatial ? AudSound::Get3DFlags() : AudSound::Get2DFlags();
    m_EngineAudio.Init(&Car->ICS.Matrix.m3);
    m_EngineAudio.MaxRPM = Car->Engine.MaxRPM;
    if (!Horn)
    {
        Horn = new AudSound(AudSound::GetFreqChange2DFlags(), 1, -1);
        Horn->Load(m_pcHornWaveName, 0);
        Horn->SetPriority(23);
        Horn->SetVolume(m_fHornVolume, -1);
        if (spatial)
            positionSound(*Horn, &CullCity()->Camera->GetCameraMatrix()->m3);
    }
    Surface->field_58 = 2;
    Surface->field_5C = 3;
    Surface->field_10 = 1.f / 3;
    Surface->field_C = .85f;
    Surface->field_8 = .9f;

    static char reverse[] = "Freightreverse";
    static char airBrake[] = "Freightairblow";
    static char busBrake[] = "Busbreakstop";
    auto load = [](AudSound*& sound, char* name, f32 volume) {
        if (!sound)
        {
            sound = new AudSound(AudSound::Get2DFlags(), 1, -1);
            sound->Load(name, 0);
            sound->SetPriority(21);
            sound->SetVolume(volume, -1);
        }
    };
    if (m_bFlags & 2)
    {
        load(Reverse, reverse, .85f);
        load(BrakeStop, airBrake, .9f);
    }
    else if (m_bFlags & 1)
    {
        load(BrakeStop, busBrake, .92f);
        load(Reverse, reverse, .85f);
    }
    else if ((m_bFlags & 4) && !Siren)
    {
        Siren = new AudSound(flags, 4, -1);
        Siren->SetVolume(.9f, -1);
        static char names[4][24] {"Police2sirenloop", "Police1fastsirenloop", "Police2hilowloop", "Police1whailerloop"};
        for (i32 i = 0; i < 4; ++i)
            Siren->Load(names[i], i);
        Siren->SetPriority(19);
        Siren->SetVolume(.9f, -1);
        if (spatial)
            positionSound(*Siren, &Car->ICS.Matrix.m3);
    }
    EchoOn(.15f);
    EchoOff();
}

void mmPlayerCarAudio::PlayHorn()
{
    playLoop(Horn, true);
}

void mmPlayerCarAudio::EchoOn(f32 delay)
{
    if (AudMgr()->EAXEnabled())
        AudMgr()->SetEAXPreset(9, .361f, 7.284f, .332f);
    else
    {
        enableEcho(Siren, delay);
        m_EngineAudio.EchoOn(delay);
        if (Surface)
            Surface->EchoOn(Car, delay);
        if (Horn)
        {
            enableEcho(Horn, .05f);
            Horn->SetEchoFrequency(.997f, -1);
        }
        if (!MMSTATE.NetworkStatus && AiAudMgr())
            AiAudMgr()->EchoOn(delay);
        if (MMSTATE.NetworkStatus && NETAUDMGRPTR)
            NETAUDMGRPTR->EchoOn(delay);
    }
    Echo = 1;
}

void mmPlayerCarAudio::EchoOff()
{
    if (AudMgr()->EAXEnabled())
        AudMgr()->SetEAXPreset(16, .114329f, 1.865f, .221129f);
    else
    {
        m_EngineAudio.EchoOff();
        if (Surface)
            Surface->EchoOff(Car);
        if (Horn)
            Horn->DisableEffect(2);
        if (Siren)
            Siren->DisableEffect(2);
        if (!MMSTATE.NetworkStatus && AiAudMgr())
            AiAudMgr()->EchoOff();
        if (MMSTATE.NetworkStatus && NETAUDMGRPTR)
            NETAUDMGRPTR->EchoOff();
    }
    Echo = 0;
}

void mmPlayerCarAudio::Update(i32 gear, f32 rpm, f32 speed, i16 braking)
{
    m_EngineAudio.Gear = i16(gear + 1);
    m_EngineAudio.UpdateRPM(rpm);
    if (gear == -1 && Car && !Car->Trans.InPark)
        playLoop(Reverse, true);
    else
        stopLoop(Reverse);

    // Shared one-shot latches word_6A81D8 and word_6A81DC.
    static bool stopped, started;
    if (BrakeStop)
    {
        if (!braking)
            stopped = false;
        else if (speed <= .04f && !stopped)
        {
            BrakeStop->PlayOnce(-1, -1);
            stopped = true;
        }
    }
    if (BrakeStart)
    {
        if (!braking)
            started = false;
        else if (speed > 5 && !started)
        {
            BrakeStart->PlayOnce(-1, -1);
            started = true;
        }
    }
    Speed = speed;
    if (Surface)
    {
        Surface->Update(speed);
        if (MMSTATE.AudFlags & AudManager::GetEchoOnMask())
        {
            if (!Echo)
                EchoOn(.15f);
        }
        else if (Echo)
            EchoOff();
    }
    if (Impact)
        Impact->Update();
    if (SirenMode == 0)
        FluctuateSlowSiren();
    else if (SirenMode != -1)
        FluctuateFastSiren();
    if (useReverb() || Echo)
    {
        if (Siren)
            Siren->Update();
        if (Horn)
            Horn->Update();
    }
}

void mmPlayerCarAudio::StartSiren()
{
    if (!Siren)
        return;
    SirenTime = SirenTime2 = SirenTime3 = 0;
    SirenPhase = 0;
    if (PreviousSirenMode == -1)
        PreviousSirenMode = 0;
    SirenMode = PreviousSirenMode;
    stopLoop(Siren);
    Siren->ActiveSound = SirenMode;
    Siren->SetPlayPosition(0);
    Siren->PlayLoop(-1, -1);
}

void mmPlayerCarAudio::StopSiren()
{
    PreviousSirenMode = SirenMode;
    stopLoop(Siren);
    SirenMode = -1;
}

void mmPlayerCarAudio::Reset()
{
    SirenTime = 0;
    SirenPhase = 0;
    if (Siren)
        StopSiren();
    if (Impact)
        Impact->field_C = 0;
    m_EngineAudio.ResetVolume();
}
"""
