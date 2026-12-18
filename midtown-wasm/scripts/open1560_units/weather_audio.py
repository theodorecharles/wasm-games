"""Weather, surface and audio preference routines from the supplied Open1560 revision.

All playback, device and manager operations remain calls to the owner imports.
"""

import hashlib
import re


def _rain(source):
    marker = "    u8 gap0[0x1C];"
    if source.count(marker) != 1:
        raise ValueError("Unexpected mmRainAudio layout")
    # AudManager owns the registered sounds. Current aliases either rain loop.
    return source.replace(marker, """    u8 SecondPending {};
    u8 Interior {};
    u8 FlashPhase {};
    u8 Sheltered {};
    f32 Elapsed {};
    class AudSound* ExteriorLoop {};
    class AudSound* InteriorLoop {};
    class AudSound* Current {};
    class AudSound* ThunderLeft {};
    class AudSound* ThunderRight {};""")


def _surface(source):
    marker = "struct tagSurfaceAudioInfo;"
    if source.count(marker) != 1:
        raise ValueError("Unexpected surface audio table declaration")
    return source.replace(marker, """struct tagSurfaceAudioInfo
{
    i16 sound0;
    i16 sound1;
    u8 flag;
    f32 fields[9];
};
static_assert(sizeof(tagSurfaceAudioInfo) == 0x2C);""")


PORTS = {
    "mmgame/rainaudio.h": ("282fc6c8893acbd522547e5745d1e30058abb2f95e6c0419e1b6d7c26260397f", _rain),
    "mmcar/surfaceaudioinfo.h": ("b5bb8564e39fc7afb5611f4d5d47b28cc5fe6c7f9aa70e9cec039e4d4b9a9c0a", _surface),
}


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unsupported Open1560 weather assembly")
    body = HEADERS + PREFERENCES + SURFACES + RAIN
    for label in re.findall(r"\$(asc_[0-9A-F]+)", body):
        value = re.search(rf"^{label} db '([A-Za-z]+)',0$", assembly, re.M)
        if value is None:
            raise ValueError(f"Unknown weather sound {label}")
        body = body.replace("$" + label, value[1])
    return body


HEADERS = r"""
#include "arts7/sim.h"
#include "mmaudio/manager.h"
#include "mmaudio/sound.h"
#include "mmcar/surfaceaudioinfo.h"
#include "mmcity/cullcity.h"
#include "mmcity/inst.h"
#include "mmcity/sky.h"
#include "mmcityinfo/playercfg.h"
#include "mmcityinfo/state.h"
#include "mmgame/rainaudio.h"
"""


PREFERENCES = r"""
static void CopyAudioDevice(char (&to)[200], const char (&from)[200])
{
    unsigned i = 0;
    while (i < 199 && from[i])
    {
        to[i] = from[i];
        ++i;
    }
    to[i] = '\0';
}

void mmPlayerConfig::GetAudio()
{
    Audio.WavVol = MMSTATE.WaveVolume;
    Audio.CDVol = MMSTATE.CDVolume;
    Audio.Bal = MMSTATE.AudBalance;
    Audio.Flags = static_cast<u32>(MMSTATE.AudFlags);
    Audio.Channels = static_cast<u32>(MMSTATE.AudNumChannels);
    CopyAudioDevice(Audio.DeviceName, MMSTATE.AudDeviceName);
}

void mmPlayerConfig::SetAudio()
{
    const i16 oldEffects = static_cast<i16>(AudManager::GetSoundFXOnMask() & MMSTATE.AudFlags);
    const i16 oldMusic = static_cast<i16>(AudManager::GetCDMusicOnMask() & MMSTATE.AudFlags);
    MMSTATE.WaveVolume = Audio.WavVol;
    MMSTATE.CDVolume = Audio.CDVol;
    MMSTATE.AudBalance = Audio.Bal;
    MMSTATE.AudFlags = static_cast<i32>(Audio.Flags);
    MMSTATE.AudNumChannels = static_cast<i16>(Audio.Channels);
    CopyAudioDevice(MMSTATE.AudDeviceName, Audio.DeviceName);

    // The original compares the low words and passes the actual masks
    // to Enable. Volume and balance updates occur even with no mode change.
    const i16 effects = static_cast<i16>(AudManager::GetSoundFXOnMask() & MMSTATE.AudFlags);
    const i16 music = static_cast<i16>(AudManager::GetCDMusicOnMask() & MMSTATE.AudFlags);
    if (effects != oldEffects || music != oldMusic)
    {
        AudMgr()->Disable(!effects, !music);
        AudMgr()->Enable(MMSTATE.AudDeviceName, effects, music);
        if (music && !oldMusic && MMSTATE.HasMidtownCD)
        {
            AudMgr()->AssignCDVolume(MMSTATE.CDVolume);
            if (MMSTATE.HasMidtownCD && !AudMgr()->CDIsPlaying())
                AudMgr()->PlayCDTrack(3, 1);
        }
    }
    AudMgr()->AssignWaveVolume(MMSTATE.WaveVolume);
    AudMgr()->AssignWaveBalance(MMSTATE.AudBalance);
    AudMgr()->AssignCDBalance(MMSTATE.AudBalance);
}
"""


SURFACES = r"""
tagSurfaceAudioInfo SURFACEAUDIOINFO[6] {};

namespace {
constexpr f32 surfaceRate = 1.25f / 60.f;

// The rain and clear tables differ only in the second index of row five.
void SetRoadSounds(i16 lastSound)
{
    SURFACEAUDIOINFO[0] = {-1, -1, 0, {0, 0, 0, 0.8f, 0.88f, 0.5f, 0, 0, 0}};
    SURFACEAUDIOINFO[1] = SURFACEAUDIOINFO[0];
    SURFACEAUDIOINFO[2] = {0, 0, 0,
        {0.35f, 0.77f, 0.0533333346f, 0.5f, 0.8f, 0.5f, 0.85f, 1.25f, surfaceRate}};
    SURFACEAUDIOINFO[3] = {1, 1, 0,
        {0.75f, 0.84f, 0.0593333319f, 0.5f, 0.84f, 0.5f, 0.85f, 1.25f, surfaceRate}};
    SURFACEAUDIOINFO[4] = {-1, 2, 0,
        {0.3f, 0.9f, 0.06f, 0.5f, 0.8f, 0.5f, 0.85f, 1.25f, surfaceRate}};
    SURFACEAUDIOINFO[5] = SURFACEAUDIOINFO[4];
    SURFACEAUDIOINFO[5].sound1 = lastSound;
}
} // namespace

void SetClearSurfaceAudioInfos() { SetRoadSounds(-1); }
void SetRainSurfaceAudioInfos() { SetRoadSounds(5); }

void SetSnowSurfaceAudioInfos()
{
    for (int i = 0; i < 5; ++i)
        SURFACEAUDIOINFO[i] = {0, 0, 0, {0.88f, 0.88f, 0.5f, 0.5f, 0.88f, 0.5f,
            i < 2 ? 0.f : 0.85f, i < 2 ? 0.f : 1.25f, 1.f / 30.f}};
    SURFACEAUDIOINFO[5] = {-1, 1, 0,
        {0.3f, 0.9f, 0.06f, 0.5f, 0.88f, 0.5f, 0.85f, 1.25f, surfaceRate}};
}
"""


RAIN = r"""
mmRainAudio::mmRainAudio()
{
    char exterior[] = "$asc_637784";
    char interior[] = "$asc_637794";
    ExteriorLoop = new AudSound(AudSound::Get2DFlags(), 1, -1);
    ExteriorLoop->Load(exterior, 0);
    ExteriorLoop->SetVolume(0.82f, -1);
    ExteriorLoop->SetPriority(12);
    Current = ExteriorLoop;
    InteriorLoop = new AudSound(AudSound::Get2DFlags(), 1, -1);
    InteriorLoop->Load(interior, 0);
    InteriorLoop->SetVolume(0.85f, -1);
    InteriorLoop->SetPriority(12);

    if (MMSTATE.TimeOfDay == mmTimeOfDay::Night)
    {
        char left[] = "$asc_6377A4";
        char right[] = "$asc_6377AC";
        ThunderLeft = new AudSound(AudSound::GetFreqChange2DFlags(), 1, -1);
        ThunderLeft->Load(left, 0);
        ThunderLeft->SetVolume(1.f, -1);
        ThunderLeft->SetPan(-0.2f, -1);
        ThunderLeft->SetPriority(12);
        ThunderRight = new AudSound(AudSound::GetFreqChange2DFlags(), 1, -1);
        ThunderRight->Load(right, 0);
        ThunderRight->SetVolume(1.f, -1);
        ThunderRight->SetPan(0.2f, -1);
        ThunderRight->SetFrequency(0.8f, -1);
        ThunderRight->SetPriority(12);
    }
}

void mmRainAudio::SetInterior(u8 interior)
{
    if (Interior == interior)
        return;
    AudSound* next = interior ? InteriorLoop : ExteriorLoop;
    AudSound* other = interior ? ExteriorLoop : InteriorLoop;
    if (MMSTATE.Weather == mmWeather::Rain)
    {
        next->PlayLoop(-1.f, -1.f);
        if (other->IsPlaying(0))
            other->Stop();
    }
    Interior = interior;
    Current = next;
}

void mmRainAudio::ShelterOn()
{
    ExteriorLoop->SetVolume(0.65f, -1);
    InteriorLoop->SetVolume(0.f, -1);
    if (MMSTATE.TimeOfDay == mmTimeOfDay::Night)
    {
        ThunderLeft->SetVolume(0.85f, -1);
        ThunderRight->SetVolume(0.85f, -1);
        ThunderLeft->SetPan(0.f, -1);
        ThunderRight->SetPan(0.f, -1);
    }
    Sheltered = 1;
}

void mmRainAudio::ShelterOff()
{
    ExteriorLoop->SetVolume(0.76f, -1);
    InteriorLoop->SetVolume(0.83f, -1);
    if (MMSTATE.TimeOfDay == mmTimeOfDay::Night)
    {
        ThunderLeft->SetVolume(1.f, -1);
        ThunderRight->SetVolume(1.f, -1);
        // ShelterOff uses +/-20, unlike the constructor's +/-0.2.
        ThunderLeft->SetPan(-20.f, -1);
        ThunderRight->SetPan(20.f, -1);
    }
    Sheltered = 0;
}

void mmRainAudio::Update()
{
    const i16 echo = static_cast<i16>(AudManager::GetEchoOnMask() & MMSTATE.AudFlags);
    if (echo && !Sheltered)
        ShelterOn();
    else if (!echo && Sheltered)
        ShelterOff();
    if (!Current->IsPlaying(0))
        Current->PlayLoop(-1.f, -1.f);
    if (MMSTATE.TimeOfDay != mmTimeOfDay::Night)
    {
        Elapsed = 0;
        return;
    }

    // dword_6A77EC and dword_6A77F0 save city lighting for the second flash.
    static f32 previousFog;
    static decltype(mmInstance::StaticLighter) previousLight;
    if (!FlashPhase && Elapsed > 13.f)
    {
        FlashPhase = 1;
        previousLight = mmInstance::StaticLighter;
        mmSky::DoFlash = 1;
        mmInstance::StaticLighter = nullptr;
        previousFog = CullCity()->FogEnd;
        CullCity()->FogEnd = 0;
    }
    else if (FlashPhase == 1)
    {
        FlashPhase = 2;
        mmSky::DoFlash = 1;
        mmInstance::StaticLighter = previousLight;
        CullCity()->FogEnd = previousFog;
    }
    if (Elapsed >= 15.f && !SecondPending)
    {
        if (!ThunderLeft->IsPlaying(0))
            ThunderLeft->PlayOnce(-1.f, -1.f);
        SecondPending = 1;
        Elapsed = 0;
    }
    if (Elapsed > 1.f && SecondPending)
    {
        if (!ThunderRight->IsPlaying(0))
            ThunderRight->PlayOnce(-1.f, -1.f);
        SecondPending = 0;
        Elapsed = 0;
        FlashPhase = 0;
    }
    Elapsed += Sim()->GetUpdateDelta();
}
"""
