"""Open1560 ambient traffic and spatial parameters. Audio backends remain external."""
import json
import re

if __package__:
    from .statics import _float, _number, _table
else:
    from statics import _float, _number, _table


def _ambient_audio(text):
    old = "    u8 gap0[0x14];"
    if text.count(old) != 1:
        raise ValueError("Unexpected mmAmbientAudio layout")
    return text.replace(old, """    class AudSound* Sound;
    mmPlayer* Player;
    f32 Volume, LowSpeedVolume, HighSpeedVolume;""")


PORTS = {
    "mmgame/mmambientaudio.h": ("e906eec60f5eaca7379014c8d101bca62de3c9b3538431af441bd7d90e7173a0", _ambient_audio),
}


def generate(assembly: str) -> str:
    _table(assembly)
    raw = assembly.split("\nsym_639888 dd ", 1)[1].split("\n\n", 1)[0]
    palette = [f"0x{_number(word):08x}u" for word in raw.split("\n    dd ")]
    if len(palette) != 10:
        raise ValueError("Unexpected ambient palette")
    strings = dict(re.findall(r"^asc_(63(?:99|9A|A0|A1|6C)\w+) db '([^']+)',0$", assembly, re.M))
    constants = dict(re.findall(r"^flt_(6\w+) dd (\w+)$", assembly, re.M))
    scalars = dict(re.findall(r"^\?(s_f\w+)@aiVehicleAmbient@@0MA dd (\w+r)$", assembly, re.M))
    # startup owns the max distance, its reciprocal and the model hash.
    del scalars["s_fAudioMaxDistance"]
    if len(scalars) != 5:
        raise ValueError("Unexpected aiVehicleAmbient scalar count")
    declarations = "\n".join(f"f32 aiVehicleAmbient::{key} = {_float(value)};" for key, value in scalars.items())
    source = _SOURCE.replace("@PALETTE@", ", ".join(palette)).replace("@SCALARS@", declarations)
    source = re.sub(r"@asc_(\w+)@", lambda m: json.dumps(strings[m[1]]), source)
    return re.sub(r"@flt_(\w+)@", lambda m: _float(constants[m[1]]), source)


_SOURCE = r"""
#include "agi/dlptmpl.h"
#include "agi/getdlp.h"
#include "agiworld/meshlight.h"
#include "agiworld/meshset.h"
#include "arts7/camera.h"
#include "arts7/sim.h"
#include "data7/hash.h"
#include "data7/printer.h"
#include "dyna7/gfx.h"
#include "mmai/aiGoalAvoidPlayer.h"
#include "mmai/aiGoalCollision.h"
#include "mmai/aiGoalRandomDrive.h"
#include "mmai/aiGoalRegainRail.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiVehicleAmbient.h"
#include "mmai/aiVehicleMGR.h"
#include "mmai/aiaudiomanager.h"
#include "mmaudio/manager.h"
#include "mmaudio/sound.h"
#include "mmcar/opponentimpactaudio.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include "mmgame/mmambientaudio.h"
#include "mmgame/player.h"
#include "vector7/const.h"
#include "vector7/randmath.h"
#include <algorithm>
#include <cmath>
#include <cstring>

extern HashTable& AmbientVehicleHash;
@SCALARS@
i16 aiVehicleAmbient::s_iPrevSoundObjIndex {};
extern f32 dword_6A7ACC; // slot 23 in startup
static u8 previousHornPattern {}; // byte_6A7AD4
static_assert(sizeof(mmAmbientAudio) == 0x14 && sizeof(aiVehicleAmbient) == 0x138);
static_assert(offsetof(aiVehicleInstance, Variants) == 0x18 && offsetof(aiVehicleInstance, LastDrawLod) == 0x20);
static_assert(offsetof(aiVehicleSpline, Matrix) == 0xB8 && offsetof(aiVehicleSpline, State) == 0xC2);

mmAmbientAudio::mmAmbientAudio(mmPlayer* player)
{
    Sound = new AudSound(AudSound::Get2DFlags(), 1, -1);
    Sound->Load(const_cast<char*>(@asc_636C14@), 0);
    Sound->SetPriority(10);
    Player = player;
    Volume = 0.05f;
    LowSpeedVolume = 0.85f;
    HighSpeedVolume = 0.82f;
}

mmAmbientAudio::~mmAmbientAudio()
{
    delete Sound;
}

void mmAmbientAudio::Update()
{
    // The original tests the nullable simulation pointer at player+2344.
    // The header now recommends an embedded reference, which cannot be null.
#if defined(__GNUC__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wdeprecated-declarations"
#endif
    auto* simulation = Player->CarSim;
#if defined(__GNUC__)
#pragma GCC diagnostic pop
#endif
    const f32 speed = simulation ? simulation->Speed : 0.0f;
    const f32 high = MMSTATE.AudFlags & AudManager::GetEchoOnMask() ? 0.0f : HighSpeedVolume;
    if (speed > @flt_61ADD4@)
    {
        if (Volume > high)
        {
            // The sound gets the target immediately. The local volume
            // approaches it one step at a time in the supplied routine.
            const f32 next = std::max(Volume - @flt_636C10@, high);
            Sound->SetVolume(high, -1);
            Volume = next;
        }
        return;
    }
    if (Volume < LowSpeedVolume)
    {
        const f32 next = std::min(Volume + @flt_636C10@, LowSpeedVolume);
        Sound->SetVolume(next, -1);
        Volume = next;
    }
    if (!Sound->IsPlaying(0))
        Sound->PlayLoop(-1, -1);
}

void aiVehicleSpline::Init(char* model, i32 id)
{
    aiVehicle::Init(id);
    Inst = new aiVehicleInstance;
    Inst->Flags |= 0x2506;
    Inst->Spline = this;
    Inst->Random = static_cast<i16>(irand(reinterpret_cast<isize>(Inst)));
    Inst->Indicators = 0;
    Inst->InitMeshes(model, 0x107, @asc_63A0B0@_xconst, nullptr);
    Inst->AddMeshes(model, 0x47, @asc_63A0B8@_xconst, nullptr);
    Inst->AddMeshes(model, 0x47, @asc_63A0C0@_xconst, nullptr);
    auto* body = Inst->GetMeshSet(3, 0);
    auto* light = Inst->GetMeshSet(3, 2);
    if (body && light && mmInstance::ShowLights && body->Radius < light->Radius)
    {
        body->Radius = light->Radius;
        body->RadiusSqr = light->RadiusSqr;
    }
    Inst->AddMeshes(model, 0x47, @asc_63A0C8@_xconst, nullptr);
    Inst->AddMeshes(model, 0x47, @asc_63A0D0@_xconst, nullptr);
    Inst->AddMeshes(model, 0x47, @asc_63A0D8@_xconst, nullptr);
    Dlp = GetDLPTemplate(model);
    if (Dlp)
    {
        Vector3 low, high, center;
        Dlp->BoundBox(low, high, @asc_63A0E0@_xconst);
        RailSet.FrontBumperDist = -low.z;
        RailSet.LSideDist = -low.x;
        RailSet.BackBumperDist = high.z;
        RailSet.RSideDist = high.x;
        auto wheel = [&](aconst char* part, aconst char* mesh, i32 flags) {
            Dlp->GetCentroid(center, part);
            Inst->AddMeshes(model, flags, mesh, &center);
        };
        wheel(@asc_63A0E8@_xconst, @asc_63A0F0@_xconst, 0x87);
        wheel(@asc_63A0F8@_xconst, @asc_63A100@_xconst, 0x47);
        wheel(@asc_63A108@_xconst, @asc_63A110@_xconst, 0x47);
        wheel(@asc_63A118@_xconst, @asc_63A120@_xconst, 0x47);
        wheel(@asc_63A128@_xconst, @asc_63A130@_xconst, 0x47);
        wheel(@asc_63A138@_xconst, @asc_63A140@_xconst, 0x47);
    }
    Inst->SubType = static_cast<u8>(AiVehicleMgr()->AddVehicleDataEntry(model));
}

aiVehicleAmbient::aiVehicleAmbient()
    : CollisionGoal(nullptr), RandomDriveGoal(nullptr), RegainRailGoal(nullptr), AvoidPlayerGoal(nullptr),
      SoundIndex(-1), EngineType(1), Engine(nullptr), Horn(nullptr), Voice(nullptr), ImpactAudio(nullptr),
      Pan(0), PanGain(1), Volume(0), Pitch(1), PreviousSpeed(0),
      DistanceChange(0), Distance(0), LastDistance(-1), DistToPlayer2(100000.0f),
      HornStart(-1), HornStop(-1), HornDuration(-1), HornDelay(-1), HornResume(-1),
      HornState(1), HornType(0), AudioFlags(0)
{
    CurSpeed = 0;
    previousHornPattern = 0;
}

namespace
{
u32*** ambientVariants(aiVehicleInstance& instance, const char* name)
{
    if (auto* cached = AmbientVehicleHash.Access(name))
        return static_cast<u32***>(cached);
    static constexpr u32 palette[10] = {@PALETTE@};
    auto*** variants = new u32**[10];
    for (i32 i = 0; i < 10; ++i)
    {
        variants[i] = new u32*[4];
        for (i32 lod = 0; lod < 4; ++lod)
        {
            auto* mesh = instance.GetMeshSet(lod, 0);
            if (!mesh || !mesh->Colors)
            {
                variants[i][lod] = nullptr;
                continue;
            }
            auto* colors = variants[i][lod] = new u32[mesh->AdjunctCount];
            for (u32 j = 0; j < mesh->AdjunctCount; ++j)
            {
                const auto original = mesh->Colors[j];
                const bool tint = original == 0xff7f7f7fu || original == 0xff808080u || original == 0xff7e7e7eu;
                colors[j] = tint ? palette[i] : original;
            }
        }
    }
    AmbientVehicleHash.Insert(name, variants);
    return variants;
}
}

void aiVehicleAmbient::Init(char* model, i32 id)
{
    Matrix = new Matrix34;
    HornType = AudioFlags = 0;
    aiVehicleSpline::Init(model, id);
    if (!std::strcmp(model, @asc_639918@))
        EngineType = 0;
    else if (!std::strcmp(model, @asc_639924@) || !std::strcmp(model, @asc_639944@) ||
             !std::strcmp(model, @asc_639970@) || !std::strcmp(model, @asc_639978@) ||
             !std::strcmp(model, @asc_639984@))
        EngineType = 1;
    else if (!std::strcmp(model, @asc_639930@))
    {
        EngineType = 1;
        HornType = 1;
    }
    else if (!std::strcmp(model, @asc_639938@) || !std::strcmp(model, @asc_639964@))
    {
        EngineType = 7;
        HornType = 2;
    }
    else if (!std::strcmp(model, @asc_639950@))
    {
        EngineType = 7;
        HornType = 1;
    }
    else if (!std::strcmp(model, @asc_63995C@))
    {
        EngineType = 7;
        HornType = 3;
        AudioFlags |= 1;
        RailSet.LaneRandomness = -0.5f;
    }
    if (!MMSTATE.NetworkStatus && AiAudMgr())
        AiAudMgr()->AllocateEngine(EngineType, 1);
    auto*** variants = ambientVariants(*Inst, model);
    Inst->Variants = variants[irand(reinterpret_cast<isize>(this)) % 10];
    CollisionGoal = new aiGoalCollision(&RailSet, this);
    RandomDriveGoal = new aiGoalRandomDrive(&RailSet, this);
    RegainRailGoal = new aiGoalRegainRail(&RailSet, this);
    AvoidPlayerGoal = new aiGoalAvoidPlayer(&RailSet, this);
    ImpactAudio = nullptr;
}

void aiVehicleAmbient::Reset()
{
    aiVehicleSpline::Reset();
    RailSet.TargetLane = RailSet.CurLane;
    State = LastState = 2;
    TireRotation = 0;
    CollisionGoal->Init();
    RandomDriveGoal->Init();
    RegainRailGoal->Init();
    AvoidPlayerGoal->Init();
    RailSet.CurLink->AddVehicle(this, RailSet.CurLane, RailSet.RoadDist);
    CurSpeed = 0;
    if (SoundIndex != -1 && !MMSTATE.NetworkStatus && AiAudMgr())
        AiAudMgr()->RemoveVehicle(this, SoundIndex);
    Pan = Volume = DistanceChange = Distance = 0;
    PanGain = Pitch = 1;
    DistToPlayer2 = 100000.0f;
    LastDistance = -1;
}

void aiVehicleAmbient::Update()
{
    if (SoundIndex == -1)
        AddToAiAudMgr();
    const double rotation = double(Sim()->GetUpdateDelta()) * AIMAP.SpeedRacerCheat * CurSpeed + TireRotation;
    constexpr f32 period = @flt_61B73C@;
    TireRotation = f32(rotation > period ? rotation - period : rotation);
    if (UpdateGroup == AIMAP.UpdateGroup)
    {
        auto run = [](aiGoal* goal) {
            if (!goal->UpdateCount)
                goal->Reset();
            goal->Update();
        };
        switch (State)
        {
            case 2: run(RandomDriveGoal); break;
            case 6: run(CollisionGoal); break;
            case 7: run(RegainRailGoal); break;
            case 8: run(AvoidPlayerGoal); break;
            case 10: break;
            default: Displayf(@asc_63998C@); break;
        }
        UpdateGroup = !UpdateGroup;
    }
    if (Inst->ChainId > -1 && CurSpeed != 0)
        CullCity()->ReparentObject(Inst);
    if (MMSTATE.TimeOfDay == mmTimeOfDay::Night)
        agiDeclareCone(CullCity()->Camera->GetCameraMatrix()->m3, Matrix->m3, Matrix->m2, 0.7f, 50, ColWhite, 1);
    Inst->LastDrawLod = 0;
}

void aiVehicleAmbient::SetAudioMaxDistance(f32 distance)
{
    s_fAudioMaxDistance = distance;
    s_fAttenuationMult = 1.0f / distance;
}

mmOpponentImpactAudio* aiVehicleAmbient::GetImpactAudioPtr()
{
    return ImpactAudio;
}

f32 aiVehicleAmbient::GetSecsSinceImpactReaction()
{
    return s_fSecsSinceImpactReaction;
}

void aiVehicleAmbient::CalculateDistToPlayer2()
{
    const auto& camera = CullCity()->Camera->GetCameraMatrix()->m3;
    const auto& car = Matrix->m3;
    const f32 distance2 = camera.Dist2(car);
    if (!(MMSTATE.AudFlags & AudManager::GetDSound3DMask()))
    {
        const double sum = std::abs(double(car.z) - camera.z) + std::abs(double(car.x) - camera.x) +
                           std::abs(double(car.y) - camera.y);
        LastDistance = LastDistance == -1.0f ? f32(sum) : Distance;
        Distance = f32(sum);
        DistanceChange = f32(LastDistance - sum);
    }
    DistToPlayer2 = distance2;
}

f32 aiVehicleAmbient::CalculateDoppler(f32 scale)
{
    return f32(double(DistanceChange) * scale * (double(Sim()->GetUpdateDelta()) * AIMAP.SpeedRacerCheat) + 1.0);
}

void aiVehicleAmbient::CalculateAudioPanning()
{
    Vector3 local;
    local.Dot(Matrix->m3, CullCity()->Camera->GetCameraMatrix()->Inverse());
    Pan = f32(double(local.x) / Distance * @flt_61B768@);
    const double depth = double(local.z) / Distance;
    PanGain = depth > 0 ? f32(1.0 - depth * @flt_61B794@) : 0.0f;
}

void aiVehicleAmbient::AddToAiAudMgr()
{
    if (SoundIndex != -1)
        Abortf(__assertFailed, "C:\\mm\\src\\mmai\\aiVehicleAmbient.c", 0x4CD, @asc_6399F0@);
    if (Engine)
        Abortf(__assertFailed, "C:\\mm\\src\\mmai\\aiVehicleAmbient.c", 0x4CE, @asc_639A2C@);
    CalculateDistToPlayer2();
    if (DistToPlayer2 < s_fAudioMaxDistance)
    {
        if (!MMSTATE.NetworkStatus)
            SoundIndex = AiAudMgr()->AddVehicle(this);
        if (SoundIndex != -1)
        {
            Engine->SetPriority(13);
            if (!(MMSTATE.AudFlags & AudManager::GetDSound3DMask()))
                Engine->SetVolume(0, -1);
            UpdateHorn();
            if (AudioFlags & 2)
                UpdateAudImpactReaction();
        }
    }
}

void aiVehicleAmbient::AssignSounds(AudSound* engine, AudSound* horn, AudSound* voice, mmOpponentImpactAudio* impact)
{
    Engine = engine;
    Horn = horn;
    Voice = voice;
    ImpactAudio = impact;
    if (MMSTATE.AudFlags & AudManager::GetDSound3DMask())
    {
        for (auto* sound : {Engine, Horn, Voice})
        {
            sound->Position = reinterpret_cast<isize>(&Matrix->m3);
            sound->field_28 = 1;
        }
        ImpactAudio->Enable3DMode(&CullCity()->Camera->GetCameraMatrix()->m3);
        Engine->Enable3DMode();
        Horn->Enable3DMode();
        Voice->Enable3DMode();
        Engine->SetVolume(EngineType == 7 ? s_fAudioVolumeSemi : s_fAudioVolume, -1);
        Horn->SetVolume(s_fHornVolume, -1);
        Voice->SetVolume(s_fVoiceVolume, -1);
        Engine->SetVolume(EngineType == 7 ? s_fAudioVolumeSemi : s_fAudioVolume, -1);
        Engine->PlayLoop(-1, -1);
    }
}

void aiVehicleAmbient::UnAssignSounds()
{
    if (MMSTATE.AudFlags & AudManager::GetDSound3DMask())
    {
        Engine->Disable3DMode();
        Horn->Disable3DMode();
        Voice->Disable3DMode();
        ImpactAudio->Disable3DMode();
    }
    if (Engine->IsPlaying(0))
        Engine->Stop();
    Engine = nullptr;
    if (Horn->IsPlaying(0))
        Horn->Stop();
    Horn = nullptr;
    HornStart = HornStop = HornDuration = HornDelay = HornResume = -1;
    AudioFlags &= 0xF1;
    Voice = nullptr;
    ImpactAudio = nullptr;
    SoundIndex = -1;
    HornState = 1;
}

void aiVehicleAmbient::StopVoice()
{
    if ((AudioFlags & 4) && Voice && Voice->IsPlaying(0))
    {
        Voice->Stop();
        Voice->SetPlayPosition(0);
    }
}

void aiVehicleAmbient::ImpactAudioReaction(f32 force)
{
    if (!Voice || (AudioFlags & 6))
        return;
    if (!(AudioFlags & 1))
    {
        if (AudioFlags & 8)
            return;
        if (force >= @flt_639904@)
            AudioFlags |= 8;
    }
    AudioFlags |= 2;
    AiAudMgr()->Value10C = 0;
}

void aiVehicleAmbient::UpdateAudImpactReaction()
{
    const f32 delay = (AudioFlags & 1) ? @flt_6398FC@ : @flt_639900@;
    if (AiAudMgr()->Value10C >= delay)
        ImpactAudioReaction();
}

void aiVehicleAmbient::ImpactAudioReaction()
{
    if (!Voice)
        return;
    if (AudioFlags & 1)
        Voice->ActiveSound = s_iPrevSoundObjIndex = 6;
    else
    {
        const f32 t = AiAudMgr()->Value110;
        Voice->ActiveSound = t > 0 && t <= 1;
    }
    if (!Voice->IsPlaying(0))
    {
        if (!(MMSTATE.AudFlags & AudManager::GetDSound3DMask()))
            Voice->SetVolume(Volume * s_fVoiceVolume, -1);
        Voice->PlayOnce(-1, -1);
    }
    s_fSecsSinceImpactReaction = 0;
    AudioFlags = (AudioFlags & 0xFD) | 4;
}

void aiVehicleAmbient::PlayVoice()
{
    if (!Voice || MMSTATE.NetworkStatus)
        return;
    const f32 volume = Volume;
    const f32 t = AiAudMgr() ? AiAudMgr()->ValueFC : 0.0f;
    const bool first = (HornState & 8) != 0;
    if (!first && mmOpponentImpactAudio::GetSecondsElapsed() < @flt_61B798@)
        return;
    i16 index = first ? 0 : 3;
    if (t >= 0 && t < 1)
        AiAudMgr()->ValueFC = t + 1;
    else if (t >= 1 && t < @flt_6398D8@)
    {
        ++index;
        AiAudMgr()->ValueFC = 8.6f;
    }
    else if (t >= @flt_6398D8@ && t < @flt_6398DC@)
    {
        index += 2;
        AiAudMgr()->ValueFC = 10.5f;
    }
    else if (t >= @flt_6398DC@ && t < @flt_6398E0@)
        AiAudMgr()->ValueFC = 9;
    else if (t >= @flt_6398E0@ && t < @flt_6398E4@)
    {
        ++index;
        AiAudMgr()->ValueFC = t + @flt_6398E4@;
    }
    else if (t >= @flt_6398E4@ && t < @flt_6398E8@)
        index += 2;
    else if (!(t >= @flt_6398E8@ && t < @flt_6398EC@))
        return;
    if (index == s_iPrevSoundObjIndex)
    {
        ++index;
        if (index > (first ? 10 : 5))
            index = first ? 0 : 3;
    }
    Voice->ActiveSound = index;
    s_iPrevSoundObjIndex = index;
    if (!Voice->IsPlaying(0))
    {
        if (!(MMSTATE.AudFlags & AudManager::GetDSound3DMask()))
            Voice->SetVolume(volume * s_fVoiceVolume, -1);
        Voice->PlayOnce(-1, -1);
    }
}

namespace
{
void startAmbientHorn(AudSound* sound, f32 volume, f32 pitch, f32 scale)
{
    if (!(MMSTATE.AudFlags & AudManager::GetDSound3DMask()))
    {
        sound->SetVolume(volume, -1);
        sound->SetFrequency(pitch * scale, -1);
    }
    sound->PlayLoop(-1, -1);
}
}

void aiVehicleAmbient::PlayHorn(f32 duration, f32 scale)
{
    if (MMSTATE.NetworkStatus || (duration > @flt_61B74C@ && AiAudMgr()->ValueF4 > @flt_61B768@))
        return;
    if (!Horn || Horn->IsPlaying(0))
        return;
    startAmbientHorn(Horn, Volume * s_fHornVolume, Pitch, scale);
    HornStart = duration;
    HornStop = HornDuration = HornDelay = HornResume = -1;
}

void aiVehicleAmbient::PlayDoubleHorn(f32 scale)
{
    if (!Horn || Horn->IsPlaying(0))
        return;
    startAmbientHorn(Horn, Volume * s_fHornVolume, Pitch, scale);
    HornStart = @flt_639908@;
    HornStop = @flt_63990C@;
    HornDuration = -1;
    HornDelay = @flt_639910@;
    HornResume = -1;
}

void aiVehicleAmbient::PlayTrippleHorn(f32 scale)
{
    if (!Horn || MMSTATE.NetworkStatus || Horn->IsPlaying(0))
        return;
    startAmbientHorn(Horn, Volume * s_fHornVolume, Pitch, scale);
    HornStart = 0.15f;
    HornStop = 0.1f;
    HornDuration = 1.5f;
    HornDelay = 0.05f;
    HornResume = 0.02f;
}

void aiVehicleAmbient::PlayHorn()
{
    if (MMSTATE.NetworkStatus)
        return;
    const f32 t = AiAudMgr()->ValueF4;
    if (t > 0 && t <= @flt_61B770@)
    {
        previousHornPattern = 0;
        PlayHorn(1, 1.15f);
        AiAudMgr()->ValueF4 = 0.31f;
    }
    else if (t > @flt_61B770@ && t <= @flt_61B79C@)
    {
        if (previousHornPattern != 2)
        {
            PlayTrippleHorn(1.25f);
            previousHornPattern = 2;
        }
        else
        {
            PlayHorn(1, 1.5f);
            previousHornPattern = 0;
        }
        AiAudMgr()->ValueF4 = 1;
    }
    else if (t > @flt_61B79C@ && t <= @flt_61B7A0@)
    {
        if (previousHornPattern != 1)
        {
            PlayDoubleHorn(1.25f);
            previousHornPattern = 1;
        }
        else
        {
            PlayHorn(0.75f, 1);
            previousHornPattern = 0;
        }
        AiAudMgr()->ValueF4 = 0.5f;
    }
    else if (t > @flt_61B7A0@ && t <= @flt_61B7A4@)
        PlayHorn(0.5f, 0.45f);
    else if (t > @flt_61B7A4@ && t <= @flt_61B7A8@)
    {
        if (previousHornPattern != 2)
        {
            PlayTrippleHorn(0.65f);
            previousHornPattern = 2;
        }
        else
        {
            PlayHorn(0.65f, 1.25f);
            previousHornPattern = 0;
        }
        AiAudMgr()->ValueF4 = 1;
    }
    else if (t > @flt_61B7A8@ && t <= @flt_61B7AC@)
    {
        if (previousHornPattern != 1)
        {
            PlayDoubleHorn(0.7f);
            previousHornPattern = 1;
        }
        else
        {
            PlayHorn(0.7f, 1);
            previousHornPattern = 0;
        }
        AiAudMgr()->ValueF4 = 1;
    }
}

void aiVehicleAmbient::UpdateHorn()
{
    if (!Horn || MMSTATE.NetworkStatus)
        return;
    const f32 delta = Sim()->GetUpdateDelta() * AIMAP.SpeedRacerCheat;
    const f32 level = AiAudMgr()->Value104;
    s_fSecsSinceImpactReaction = std::max(0.0f, s_fSecsSinceImpactReaction + delta);
    auto schedule = [&] {
        if (AiAudMgr()->ValueF8 >= @flt_6398F8@)
            HornState = level <= @flt_6398F4@ ? 10 : 2;
    };
    if (HornStart > 0)
    {
        HornStart -= delta;
        if (HornStop == -1 && HornStart <= 0.5f && (HornState & 1))
            schedule();
        if (HornStart <= 0)
            Horn->Stop();
    }
    else if (HornDelay > 0)
    {
        if ((HornDelay -= delta) <= 0)
            Horn->PlayLoop(-1, -1);
    }
    else if (HornStop > 0)
    {
        if ((HornStop -= delta) <= 0)
            Horn->Stop();
    }
    else if (HornResume > 0)
    {
        if ((HornResume -= delta) <= 0)
            Horn->PlayLoop(-1, -1);
    }
    else if (HornDuration > 0 && (HornState & 1))
    {
        if ((HornDuration -= delta) <= 0)
        {
            Horn->Stop();
            schedule();
        }
    }
    else if (DistToPlayer2 <= @flt_6398F0@ && (HornState & 2))
    {
        if (mmOpponentImpactAudio::GetSecondsElapsed() > @flt_61B7B0@)
            PlayVoice();
        HornState = 4;
        AiAudMgr()->ValueF8 += 1;
    }
}

f32 aiVehicleAmbient::CalculateFerrariPitch(f32 speed, i32 slowing)
{
    if (speed < PreviousSpeed || slowing)
        return std::clamp(speed * @flt_61B778@, @flt_61B770@, @flt_61B760@);
    if (speed >= 0 && speed <= @flt_61B74C@)
        return std::clamp(speed * @flt_61B728@, @flt_61B750@, @flt_61B754@);
    if (speed > @flt_61B74C@ && speed <= @flt_61B758@)
        return std::clamp(speed * @flt_61B72C@, @flt_61B75C@, @flt_61B760@);
    if (speed > @flt_61B758@ && speed <= @flt_61B764@)
        return std::clamp(speed * @flt_61B730@, @flt_61B768@, @flt_61B76C@);
    if (speed > @flt_61B764@)
        return std::clamp(speed * @flt_61B734@, @flt_61B770@, @flt_61B774@);
    return @flt_61B770@;
}

void aiVehicleAmbient::UpdateAudio()
{
    if (MMSTATE.AudFlags & AudManager::GetDSound3DMask())
        UpdateDSound3DAudio();
    else
        UpdateAudio(dword_6A7ACC);
}

void aiVehicleAmbient::UpdateAudio(f32 doppler)
{
    if (SoundIndex == -1)
        Abortf(__assertFailed, "C:\\mm\\src\\mmai\\aiVehicleAmbient.c", 0x1EB, @asc_6399B4@);
    CalculateDistToPlayer2();
    if (DistToPlayer2 >= s_fAudioMaxDistance && !MMSTATE.NetworkStatus)
    {
        if (AiAudMgr())
            AiAudMgr()->RemoveVehicle(this, SoundIndex);
        return;
    }
    const bool slowing = PreviousSpeed - CurSpeed > @flt_61B77C@;
    const f32 speed = slowing ? (PreviousSpeed *= @flt_6398C8@) : CurSpeed;
    const f32 volume = Volume = (s_fAudioMaxDistance - DistToPlayer2) * s_fAttenuationMult;
    const bool horn = i16(Horn->IsPlaying(0)) != 0;
    bool voice = i16(Voice->IsPlaying(0)) != 0;
    if (mmOpponentImpactAudio::GetSecondsElapsed() <= 1 && voice && !(AudioFlags & 4))
    {
        Voice->Stop();
        voice = false;
    }
    f32 engineVolume = volume * (EngineType == 7 ? s_fAudioVolumeSemi : s_fAudioVolume);
    f32 enginePitch = speed;
    if (EngineType == 1)
        enginePitch = std::clamp(speed * @flt_61B780@, @flt_61B784@, 1.0f);
    else if (EngineType == 0)
        enginePitch = CalculateFerrariPitch(speed, slowing);
    else if (EngineType == 7)
        enginePitch = std::clamp(speed * @flt_61B788@, 0.5f, @flt_61B790@);
    // This frame applies the saved pan, but uses the freshly calculated gain.
    const f32 previousPan = Pan;
    if (AudMgr()->IsStereo())
    {
        CalculateAudioPanning();
        Engine->SetPan(previousPan, -1);
        if (horn)
            Horn->SetPan(previousPan, -1);
        if (voice)
            Voice->SetPan(previousPan, -1);
        ImpactAudio->Pan = previousPan;
        if (PanGain != 0)
            engineVolume *= PanGain;
    }
    const f32 pitch = Pitch = CalculateDoppler(doppler);
    Engine->SetVolume(engineVolume, -1);
    Engine->SetFrequency(pitch * enginePitch, -1);
    if (horn)
    {
        Horn->SetVolume(volume * s_fHornVolume, -1);
        Horn->SetFrequency(pitch, -1);
    }
    if (voice)
        Voice->SetVolume(volume * s_fVoiceVolume, -1);
    else
        AudioFlags &= 0xFB;
    ImpactAudio->Volume = volume;
    if (!Engine->IsPlaying(0))
        Engine->PlayLoop(-1, -1);
    ImpactAudio->Update();
    if (!slowing)
        PreviousSpeed = CurSpeed;
    UpdateHorn();
    if (AudioFlags & 2)
        UpdateAudImpactReaction();
}

void aiVehicleAmbient::UpdateDSound3DAudio()
{
    if (SoundIndex == -1)
        Abortf(__assertFailed, "C:\\mm\\src\\mmai\\aiVehicleAmbient.c", 0x4F3, @asc_639A60@);
    CalculateDistToPlayer2();
    if (DistToPlayer2 >= s_fAudioMaxDistance && !MMSTATE.NetworkStatus)
    {
        AiAudMgr()->RemoveVehicle(this, SoundIndex);
        return;
    }
    Engine->Update();
    Horn->Update();
    Voice->Update();
    const bool slowing = PreviousSpeed - CurSpeed > @flt_61B77C@;
    const f32 speed = slowing ? (PreviousSpeed *= @flt_639914@) : CurSpeed;
    Horn->IsPlaying(0);
    bool voice = i16(Voice->IsPlaying(0)) != 0;
    if (mmOpponentImpactAudio::GetSecondsElapsed() <= 1 && voice && !(AudioFlags & 4))
    {
        Voice->Stop();
        voice = false;
    }
    f32 pitch = speed;
    if (EngineType == 1)
        pitch = std::clamp(speed * @flt_61B780@, @flt_61B784@, 1.0f);
    else if (EngineType == 0)
        pitch = CalculateFerrariPitch(speed, slowing);
    else if (EngineType == 7)
        pitch = std::clamp(speed * @flt_61B788@, 0.5f, @flt_61B790@);
    Engine->SetFrequency(pitch, -1);
    if (!voice)
        AudioFlags &= 0xFB;
    if (!Engine->IsPlaying(0))
        Engine->PlayLoop(-1, -1);
    ImpactAudio->Update();
    if (!slowing)
        PreviousSpeed = CurSpeed;
    UpdateHorn();
    if (AudioFlags & 2)
        UpdateAudImpactReaction();
}

void aiVehicleAmbient::Dump()
{
    Displayf(@asc_639A9C@, i32(OppId), reinterpret_cast<isize>(this));
    aiVehicleSpline::Dump();
    RandomDriveGoal->Dump();
    RegainRailGoal->Dump();
    AvoidPlayerGoal->Dump();
}
"""
