"""Open1560 collision and opponent tire callbacks, with external sound services."""

import re

if __package__:
    from .statics import _number, _table
else:
    from statics import _number, _table


def _loads(assembly, name, offset, count):
    start = assembly.index(f"\n??0{name}@@QAE@")
    body = assembly[start:assembly.index(" ENDP", start)]
    names = dict(re.findall(r"^(asc_63C\w+) db '(\w+)',0$", assembly, re.M))
    if name == "mmImpactAudio":
        flags = re.findall(r"call \?(Get(?:FreqChange)?2DFlags)@AudSound@@", body)
    else:
        flags = [None] * count
    loads = re.findall(r"push offset (asc_\w+)\n    mov ecx, eax\n    mov dword ptr \[ebp-4\], edi\n"
                       r"    mov dword ptr \[esi\+(\w+)\], eax\n    call \?Load@AudSound@@", body)
    if len(flags) != count or len(loads) != count:
        raise ValueError(f"Unexpected {name} original sound count")
    fields = set()
    for flag, (label, address) in zip(flags, loads):
        index, misaligned = divmod(_number(address) - offset, 4)
        if misaligned or index not in range(count) or index in fields:
            raise ValueError(f"Invalid {name} sound slot")
        fields.add(index)
        method = f"AudSound::{flag}()" if flag else "flags"
        yield f'    static char wave{index}[] = "{names[label]}";'
        yield f"    loadImpact(Sounds[{index}], wave{index}, {method}, {20 if flag is None else 22});"


def generate(assembly: str) -> str:
    _table(assembly)
    source = SOURCE.replace("@PLAYER@", "\n".join(_loads(assembly, "mmImpactAudio", 0x60, 17)))
    return source.replace("@OPPONENT@", "\n".join(_loads(assembly, "mmOpponentImpactAudio", 0x0C, 3)))


SOURCE = r"""
#include "agi/physdef.h"
#include "mmaudio/manager.h"
#include "mmaudio/sound.h"
#include "mmcar/impactaudio.h"
#include "mmcar/opponentimpactaudio.h"
#include "mmcar/opponentsurfaceaudio.h"
#include "mmcar/surfaceaudioinfo.h"
#include "mmcar/wheel.h"
#include "mmcityinfo/state.h"
#include <algorithm>
#include <cmath>

static_assert(sizeof(mmImpactAudio) == 0x1EC && offsetof(mmImpactAudio, Sounds) == 0x60);
static_assert(offsetof(mmImpactAudio, Bangers) == 0xA4 && offsetof(mmImpactAudio, Position) == 0x1E8);
static_assert(sizeof(mmOpponentImpactAudio) == 0x18 && sizeof(mmOpponentSurfaceAudio) == 0x2C);
static_assert(offsetof(mmOpponentSurfaceAudio, Wheels) == 0x1C && offsetof(agiPhysParameters, Sound) == 0x40);

namespace
{
bool spatialSounds()
{
    return (MMSTATE.AudFlags & AudManager::GetDSound3DMask()) != 0;
}

void loadImpact(AudSound*& sound, char* name, ulong flags, i32 priority)
{
    sound = new AudSound(flags, 1, -1);
    sound->Load(name, 0);
    if (priority == 20)
        sound->SetVolume(1, -1);
    sound->SetPriority(priority);
}

bool ready(AudSound& sound)
{
    return (sound.GetEffect() & 4) ? sound.ReadyOneShotLayerBuf() : !sound.IsPlaying(0);
}

f32 impactVolume(f32 speed, const mmImpactAudio::VolumeRange& level)
{
    const f32 value = speed * level.Multiplier;
    return value > level.Min ? std::min(value, level.Max) : level.Min;
}

void impactOnce(AudSound& sound, f32 volume)
{
    sound.SetVolume(volume, -1);
    sound.PlayOnce(-1, -1);
}
}

// game.asm 152376-152795. The volume multipliers use startup slots 41-43.
f32 mmOpponentImpactAudio::m_fMinSoftVolume = .89f;
f32 mmOpponentImpactAudio::m_fMaxSoftVolume = .92f;
f32 mmOpponentImpactAudio::m_fMinMedVolume = .9f;
f32 mmOpponentImpactAudio::m_fMaxMedVolume = .93f;
f32 mmOpponentImpactAudio::m_fMinHugeVolume = .88f;
f32 mmOpponentImpactAudio::m_fMaxHugeVolume = .9f;
f32 mmOpponentImpactAudio::s_fSecondsElapsed {};

mmOpponentImpactAudio::mmOpponentImpactAudio()
    : CurrentImpact(0), PreviousImpact(0), Volume(1), Pan(0), Sounds{}
{
    const bool spatial = spatialSounds();
    const auto flags = spatial ? AudSound::Get3DFlags() : AudSound::Get2DFlags();
@OPPONENT@
    if (spatial)
        for (auto* sound : Sounds)
            sound->SetRamp(500000, 10000000);
    s_fSecondsElapsed = 0;
}

mmOpponentImpactAudio::~mmOpponentImpactAudio()
{
    for (auto* sound : Sounds)
        delete sound;
}

void mmOpponentImpactAudio::Play(f32 speed, i16 material, f32, f32)
{
    if (material == 10 || speed < m_fBareMinimum)
        return;
    const i32 index = speed <= m_fSoft ? 0 : speed <= m_fMedium ? 1 : 2;
    auto& sound = *Sounds[index];
    if (!ready(sound))
        return;
    const mmImpactAudio::VolumeRange ranges[] {
        {m_fMinSoftVolume, m_fMaxSoftVolume, m_fSoftVolumeMultiplier},
        {m_fMinMedVolume, m_fMaxMedVolume, m_fMedVolumeMultiplier},
        {m_fMinHugeVolume, m_fMaxHugeVolume, m_fHugeVolumeMultiplier},
    };
    const auto volume = impactVolume(speed, ranges[index]);
    if (spatialSounds())
        sound.SetVolume(volume, -1);
    else
    {
        sound.SetVolume(Volume * volume, -1);
        sound.SetPan(Pan, -1);
    }
    sound.PlayOnce(-1, -1);
    sound.Update();
}

void mmOpponentImpactAudio::Update()
{
    PreviousImpact = CurrentImpact;
    CurrentImpact = i16(CurrentImpact + 1);
    // flt_61C450 is -1 in this revision.
    s_fSecondsElapsed = std::max(0.f, s_fSecondsElapsed + 1);
    if (spatialSounds())
        for (auto* sound : Sounds)
            sound->Update();
}

void mmOpponentImpactAudio::Enable3DMode(Vector3* position)
{
    for (auto* sound : Sounds)
        sound->Enable3DMode();
    for (auto* sound : Sounds)
    {
        sound->Position = reinterpret_cast<isize>(position);
        sound->field_28 = 1;
    }
}

void mmOpponentImpactAudio::Disable3DMode()
{
    for (auto* sound : Sounds)
        sound->Disable3DMode();
}

void mmOpponentImpactAudio::SetSecondsElapsed(f32 seconds)
{
    s_fSecondsElapsed = seconds;
}

f32 mmOpponentImpactAudio::GetSecondsElapsed()
{
    return s_fSecondsElapsed;
}

// game.asm 165672-167059. PlayCar remains in the supplied mmcar/impactaudio.cpp.
mmImpactAudio::mmImpactAudio(mmCarSim* car, Vector3* position)
    : Car(car), field_4(0), field_6(6), CurrentImpact(0), PreviousImpact(0), field_C(0), field_E{},
      Walls{}, WallThreshold(2), SoftLimit(5), MediumLimit(15), BangerThreshold(3),
      Sounds{}, Bangers{}, Position(position)
{
@PLAYER@
    for (auto& level : Walls)
        level = {.2f, 1, 1.f / 35};
    Walls[3].Multiplier = .04f;
}

mmImpactAudio::~mmImpactAudio()
{
    // The constructor also owns the splash and glass slots 15 and 16.
    for (auto* sound : Sounds)
        delete sound;
}

void mmImpactAudio::Play(f32 speed, i16 material, f32 mass, f32 y)
{
    switch (material)
    {
    case -1: return;
    case 0:
    case 1:
    case 2: PlayWall(speed, mass, y); return;
    case 9: PlayCar(speed); return;
    default: PlayBanger(speed, material); return;
    }
}

void mmImpactAudio::PlayWall(f32 speed, f32, f32)
{
    if (speed < WallThreshold)
        return;
    const i32 index = speed <= SoftLimit ? 0 : speed <= MediumLimit ? 1 : 2;
    auto& sound = *Sounds[index];
    if (ready(sound))
        impactOnce(sound, impactVolume(speed, Walls[index]));
}

void mmImpactAudio::SetWallSoftVolumeRange(f32 low, f32 high)
{
    Walls[0].Min = low;
    Walls[0].Max = high;
}

void mmImpactAudio::SetWallMedVolumeRange(f32 low, f32 high)
{
    Walls[1].Min = low;
    Walls[1].Max = high;
}

void mmImpactAudio::SetWallHugeVolumeRange(f32 low, f32 high)
{
    Walls[2].Min = low;
    Walls[2].Max = high;
}

void mmImpactAudio::SetWallSoftVolumeMultiplier(f32 value)
{
    if (value != 0)
        Walls[0].Multiplier = 1 / value;
}

void mmImpactAudio::SetWallMedVolumeMultiplier(f32 value)
{
    if (value != 0)
        Walls[1].Multiplier = 1 / value;
}

void mmImpactAudio::SetWallHugeVolumeMultiplier(f32 value)
{
    if (value != 0)
        Walls[2].Multiplier = 1 / value;
}

void mmImpactAudio::GetBangerPtrs(i16 material, AudSound** first, AudSound** second)
{
    *first = *second = nullptr;
    auto pitched = [&](i32 index, f32 pitch) {
        Sounds[index]->SetFrequency(pitch, -1);
        *first = Sounds[index];
    };
    // Original jump table sym_485230, indexed by material - 3.
    switch (material)
    {
    case 3: pitched(12, 1); break;
    case 4:
    {
        static u8 sign;
        if (++sign > 10)
            sign = 0;
        *first = Sounds[sign <= 5 ? 6 : 7];
        break;
    }
    case 5: pitched(5, 1); break;
    case 6: *first = Sounds[4]; break;
    case 7: pitched(8, 1); break;
    case 8: *first = Sounds[10]; break;
    case 10: *first = Sounds[9]; break;
    case 11: *first = Sounds[1]; *second = Sounds[9]; break;
    case 12: *first = Sounds[11]; break;
    case 13: *first = Sounds[13]; break;
    case 14:
    case 26: pitched(15, .5f); field_C = 1; break;
    case 15: pitched(8, 1.4984f); break;
    case 16: pitched(5, 1.26f); break;
    case 17: *first = Sounds[1]; break;
    case 18:
    case 19: *first = Sounds[0]; break;
    case 20: *first = Sounds[3]; *second = Sounds[10]; break;
    case 22: *first = Sounds[14]; break;
    case 23: *first = Sounds[3]; break;
    case 24: pitched(12, 1.5f); break;
    case 25: pitched(5, 1.5f); break;
    case 27: *first = Sounds[16]; break;
    }
}

void mmImpactAudio::PlayBanger(f32 speed, i16 material)
{
    if (speed < BangerThreshold || material < 1 || material > 27)
        return;
    AudSound *first, *second;
    GetBangerPtrs(material, &first, &second);
    if (!first || !ready(*first))
        return;
    const f32 volume = impactVolume(speed, Bangers[material - 1]);
    impactOnce(*first, volume);
    if (second && ready(*second))
        impactOnce(*second, volume);
}

void mmImpactAudio::SetBangerVolumeRange(f32 low, f32 high, f32 value, i16 material)
{
    auto set = [&](VolumeRange& range) {
        range.Min = low;
        range.Max = high;
        if (value != -1 && value != 0)
            range.Multiplier = 1 / value;
    };
    if (material == -1)
        for (auto& range : Bangers)
            set(range);
    else if (material >= 1 && material <= 27)
        set(Bangers[material - 1]);
}

void mmImpactAudio::Update()
{
    PreviousImpact = CurrentImpact;
    CurrentImpact = i16(CurrentImpact + 1);
}

// game.asm 158913-158923, 167835-168423.
i32 mmWheel::GetSurfaceSound()
{
    return Phys ? i32(Phys->Sound) : 0;
}

mmOpponentSurfaceAudio::mmOpponentSurfaceAudio()
    : MinVolume(.5f), MaxVolume(.9f), Volume(1), Pan(0), Surface(0), Skid(nullptr), Wheels{}
{}

void mmOpponentSurfaceAudio::SetWheelPointers(mmWheel* fl, mmWheel* fr, mmWheel* bl, mmWheel* br)
{
    Wheels[0] = fl;
    Wheels[1] = fr;
    Wheels[2] = bl;
    Wheels[3] = br;
}

void mmOpponentSurfaceAudio::Enable3DMode(Vector3* position)
{
    if (!Skid)
        return;
    Skid->Position = reinterpret_cast<isize>(position);
    Skid->field_28 = 1;
    Skid->Enable3DMode();
}

void mmOpponentSurfaceAudio::Disable3DMode()
{
    if (Skid)
        Skid->Disable3DMode();
}

namespace
{
i32 surfaceIndex(mmWheel* wheel)
{
    const i32 index = wheel ? wheel->GetSurfaceSound() : 0;
    return index >= 0 && index < 6 ? index : 0;
}

void updateTires(mmOpponentSurfaceAudio& car, f32 speed, bool snow)
{
    if (!car.Skid)
        return;
    bool slipping = false;
    if (speed > (snow ? 1.f : 5.f))
        for (auto* wheel : car.Wheels)
            if (wheel && wheel->OnGround &&
                (std::abs(wheel->LatSlipPercent) > .5f || std::abs(wheel->LongSlipPercent) > .5f))
                slipping = true;

    auto& sound = *car.Skid;
    // Keep the prior sound while either rear tire still touches that surface.
    const auto left = surfaceIndex(car.Wheels[2]);
    if (car.Surface != left && car.Surface != surfaceIndex(car.Wheels[3]))
    {
        car.Surface = left;
        const i32 sample = !snow && left <= 1 ? 3 : SURFACEAUDIOINFO[left].sound1;
        if (sample == -1 && !snow)
        {
            if (sound.IsPlaying(0))
                sound.Stop();
        }
        else
        {
            sound.Stop();
            sound.ActiveSound = sample;
        }
    }
    if (!slipping)
    {
        if (sound.IsPlaying(0))
            sound.Stop();
        return;
    }

    f32 level = SURFACEAUDIOINFO[car.Surface].fields[4];
    if (snow)
    {
        // Preserve the first snow sample's cached level (flt_6A8280).
        static const f32 snowLevel = level;
        level = snowLevel;
    }
    if (spatialSounds())
        sound.SetVolume(level, -1);
    else
    {
        sound.SetVolume(car.Volume * level, -1);
        if (AudMgr()->IsStereo())
            sound.SetPan(car.Pan, -1);
    }
    if (!sound.IsPlaying(0))
        sound.PlayLoop(-1, -1);
}
}

void mmOpponentSurfaceAudio::UpdateSkid(f32 speed)
{
    updateTires(*this, speed, false);
}

void mmOpponentSurfaceAudio::UpdateSkidSnow(f32 speed)
{
    updateTires(*this, speed, true);
}

void mmOpponentSurfaceAudio::Update(f32 speed)
{
    if (MMSTATE.Weather == mmWeather::Snow)
        UpdateSkidSnow(speed);
    else
        UpdateSkid(speed);
    if (spatialSounds() && Skid)
        Skid->Update();
}
"""
