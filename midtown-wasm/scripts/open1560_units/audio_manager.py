"""Open1560 manager, channels and sound priority from the checked engine source.

The real device, optical and media-check entry points remain external.
"""

from hashlib import sha256
import re


def _devices(text):
    for old, new in (
        ("#include <Windows.h>\n\n#include <mmeapi.h>\n\n#include <dsound.h>",
         '#include "platform_types.h"\nstruct IDirectSound;\nstruct IDirectSoundBuffer;\n'
         'struct tWAVEFORMATEX;\nstruct HWND__;'),
        ("PSTR pszDeviceDesc", "char* pszDeviceDesc"),
        ("DWORD dwRating", "u32 dwRating"),
        ("DWORD dwCode", "u32 dwCode"),
        ("BOOL fEnabled", "i32 fEnabled"),
        ("HWND Window;", "HWND__* Window;"),
        ("class DSGlobal\n", "struct UIWaveData;\nclass DSGlobal\n"),
        ("    i32 field_B0;", "    UIWaveData* ui_waves_;"),
        ("    IDirectSoundBuffer* DSBuffer;", "    friend class AudManager;\n    friend class AudHead;\n"
                                               "    friend class SoundObj;\n"
                                               "    IDirectSoundBuffer* DSBuffer;"),
    ):
        if text.count(old) != 1:
            raise ValueError("Unexpected device layout near " + old)
        text = text.replace(old, new)
    return text


PORTS = {
    "mmaudio/dsglobal.h": ("207017ba02527a513af4fc2b08d8898e40508afafd556c9563bcb295e9eba9c2", _devices),
}

# The owner supplies GetNum3DHalBufs and Reset. Keep these methods as supplied.
SOURCES = ("mmaudio/manager.cpp",)


def generate(assembly):
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Expected supplied Open1560 sources")
    result = _CPP
    for label in set(re.findall(r"asc_[0-9A-F]+", result)):
        phrase = re.search(rf"^{label} db '([^']+)',0$", assembly, re.M)
        if not phrase:
            raise ValueError("Missing original sound diagnostic " + label)
        result = result.replace(label, phrase[1])
    for method in re.findall(r"AudManager::(\w+)\(", result):
        if not re.search(rf"^\?{method}@AudManager@@\S+ PROC PUBLIC$", assembly, re.M) and method != "AudManager":
            raise ValueError("Missing original method " + method)
    return result


_CPP = r"""
#include "arts7/sim.h"
#include "memory/allocator.h"
#include "mmaudio/creverb.h"
#include "mmaudio/manager.h"
#include "mmaudio/dsglobal.h"
#include "mmaudio/head.h"
#include "mmaudio/audstream.h"
#include "mmaudio/sound.h"
#include "mmaudio/soundobj.h"
#include "mmaudio/dupbufcreator.h"
#include <algorithm>
#include <limits>

// Field layout supplied in vendor/dx6/include/eax.h.
struct EAX_REVERBPROPERTIES {
    u32 environment;
    f32 fVolume, fDecayTime_sec, fDamping;
};
static_assert(sizeof(EAX_REVERBPROPERTIES) == 16);
DSGlobal* DSGlobalPtr {};
DupBuffCreator* DUPBUFCREATORPTR {};

AudManager::AudManager()
{
    if (AUDMGRPTR)
        Abortf("AudManager is already present");
    AUDMGRPTR = this;
    dword20 = NumChannels = field_28 = field_2C = field_30 = 0;
    MaxSounds = MaxStreams = NumSounds = NumStreams = dword44 = HasDSound = AudFlags = 0;
    SteroOn = 1;
    word54 = CDIsPlayer = NotDsound3D = SfxOn = CdMusicOn = word68 = 0;
    CDTrack = CDMinute = CDSecond = CDFrame = CDPlayMode = 0;
    SampleRate = 22050;
    Widgets = nullptr;
    dword70 = 100.0f;
    dword74 = 1000.0f;
    dword78 = 0x1.234568p-10f;
    Channels = Sounds = nullptr;
    Streams = nullptr;
    Listener = nullptr;
    Head = nullptr;
    dword90 = nullptr;
    VoiceCommentary = nullptr;
    DefaultDeviceName = nullptr;
    Reverb = nullptr;
    // These constructors publish their singleton pointers to the manager.
    DSGlobalPtr = new DSGlobal();
    DUPBUFCREATORPTR = new DupBuffCreator();
}

AudManager::~AudManager()
{
    if (DefaultDeviceName)
        arts_free(DefaultDeviceName);
    // Failed reinitialization clears HasDSound, but existing slots
    // still need cleanup. Stream wrappers are owned by their callers.
    if (Sounds)
        for (i32 i = 0; i < MaxSounds; ++i)
            delete Sounds[i];
    if (Streams)
        for (i32 i = 0; i < MaxStreams; ++i)
            if (Streams[i])
                Streams[i]->DeallocateStreamObjs();
    delete[] Sounds;
    delete[] Streams;
    delete[] Channels;
    delete Listener;
    delete Reverb;
    Head = nullptr; // mmGame::Init adopts the listener node.
    delete DUPBUFCREATORPTR;
    DUPBUFCREATORPTR = nullptr;
    delete DSGlobalPtr;
    DSGlobalPtr = nullptr;
    AUDMGRPTR = nullptr;
    if (GetParentNode())
        Sim()->RemoveChild(this);
}

void AudManager::SetDeviceName(char* device)
{
    if (!device)
        return;
    char* copy = arts_strdup(device);
    if (DefaultDeviceName)
        arts_free(DefaultDeviceName);
    DefaultDeviceName = copy;
}

void AudManager::Init(i32 count, u32 flags, char* device, i16 effects, i16 music)
{
    if (count < 0 || usize(count) > std::numeric_limits<usize>::max() / sizeof(*Sounds) || Sounds || Streams)
    {
        Errorf("Invalid or repeated AudManager::Init");
        return;
    }
    if (!GetParentNode())
        Sim()->AddChild(this);
    if (device && *device)
    {
        SetDeviceName(device);
        device = DefaultDeviceName;
    }
    SfxOn = effects;
    CdMusicOn = music;
    SetName("asc_64688C");
    field_2C = dword20 = 0;
    MaxSounds = count;
    MaxStreams = 10;
    Sounds = new AudSound*[count] {};
    Streams = new AudStream*[MaxStreams] {};
    NumSounds = NumStreams = 0;
    HasDSound = DSGlobalPtr->Init(SampleRate, static_cast<u8>(SteroOn), &flags, device, effects, music);
    AudFlags = static_cast<i32>(flags);
    if (HasDSound && DSGlobalPtr->EAXEnabled())
        CreateListenerSoundObj();
    SetNumChannels(4);
    word54 = 0;
}

void AudManager::SetNumChannels(i32 count)
{
    if (!HasDSound || !SfxOn)
        return;
    count = std::max(count, 0);
    if (usize(count) > std::numeric_limits<usize>::max() / sizeof(*Channels))
        return;
    auto** channels = count ? new AudSound*[count] {} : nullptr;
    if (Channels && count)
        std::copy_n(Channels, std::min(count, NumChannels), channels);
    delete[] Channels;
    Channels = channels;
    NumChannels = count;
}

i32 AudManager::CheckPriority(i32 index, i32 layer, i32 priority)
{
    if (NumChannels <= 0 || !Channels || index < 0 || index >= MaxSounds || !Sounds || !Sounds[index])
        return 0;
    AudSound* wanted = Sounds[index];
    if (priority == -1)
        priority = wanted->Priority;
    i32 low = 0, duplicate = 0;
    for (i32 i = 0; i < NumChannels; ++i)
    {
        AudSound* sound = Channels[i];
        if (!sound || ((sound->GetEffect() & 4) ? !sound->AllOneShotLayersPlaying() : !sound->IsPlaying(0)))
        {
            Channels[i] = wanted;
            return 1;
        }
        if (sound->Priority < Channels[low]->Priority)
            low = i;
        if (layer != -1 && sound == wanted)
        {
            // Channel zero only seeds the duplicate counter.
            if (i && duplicate == layer)
                return 1;
            ++duplicate;
        }
    }
    if (Channels[low]->Priority >= priority || !Channels[low]->IsPlaying(1))
        return 0;
    Channels[low]->Stop();
    Channels[low] = wanted;
    return 1;
}

void AudManager::RemoveSoundFromPlayList(AudSound* sound)
{
    if (Channels)
        for (i32 i = 0; i < NumChannels; ++i)
            if (Channels[i] == sound)
                Channels[i] = nullptr;
}

void AudManager::RemoveSoundFromPlayList(i32 index)
{
    if (index >= 0 && index < MaxSounds && Sounds)
        for (i32 i = 0; i < NumChannels; ++i)
            if (Channels[i] == Sounds[index])
                Channels[i] = nullptr;
}

namespace {
template<class T> i32 addSlot(T** slots, T* item, i32& count, i32 capacity)
{
    if (slots && item && count < capacity)
        for (i32 i = 0; i < capacity; ++i)
            if (!slots[i])
            {
                slots[i] = item;
                ++count;
                return i;
            }
    return -1;
}
}

i32 AudManager::AddSound(AudSound* sound)
{
    return SfxOn && HasDSound ? addSlot(Sounds, sound, NumSounds, MaxSounds) : -1;
}

i32 AudManager::AddStream(AudStream* stream)
{
    return addSlot(Streams, stream, NumStreams, MaxStreams);
}

void AudManager::RemoveSound(AudSound* sound, i32 index)
{
    if (!Sounds)
        return;
    if (index < 0 || index >= MaxSounds || !NumSounds)
        Errorf("asc_646988");
    else if (!sound || Sounds[index] != sound)
        Errorf("asc_6469C4");
    else
    {
        Sounds[index] = nullptr;
        --NumSounds;
    }
}

void AudManager::RemoveStream(AudStream* stream, i32 index)
{
    if (!Streams)
        return;
    if (index < 0 || index >= MaxStreams || !NumStreams)
        Errorf("asc_646A00");
    else if (!stream || Streams[index] != stream)
        Errorf("asc_646A3C");
    else
    {
        Streams[index] = nullptr;
        --NumStreams;
    }
}

void AudManager::StopAllSounds()
{
    for (i32 i = 0; i < MaxSounds; ++i)
        if (AudSound* sound = Sounds[i])
        {
            if (sound->IsPlaying(0))
                sound->Stop();
            sound->StopEchoBuffers();
            sound->SetPlayPosition(0);
        }
    for (i32 i = 0; i < MaxStreams; ++i)
        if (Streams[i] && Streams[i]->IsPlaying())
            Streams[i]->Stop();
}

void AudManager::Update()
{
    word54 = 0;
    if (dword90)
    {
        Displayf("asc_646884");
        Update3DCDMusic();
    }
}

void AudManager::UpdatePaused()
{
    if (!word54)
    {
        StopAllSounds();
        word54 = 1;
    }
}

void AudManager::SetBitDepthAndSampleRate(i32 depth, ulong rate)
{
    if (!HasDSound || !SfxOn)
        return;
    if (SampleRate != static_cast<i32>(rate))
    {
        SampleRate = static_cast<i32>(rate);
        Disable(-1, -1);
        Enable(nullptr, -1, -1);
    }
    if (rate == 22050 || rate == 11025)
        DSGlobalPtr->SetBitDepth(depth);
    else
    {
        Errorf("asc_646FC8");
        Disable(-1, -1);
    }
}

void AudManager::AlwaysEAX(u32 value)
{
    if (DSGlobalPtr->EAXEnabled())
        AudFlags = DSGlobalPtr->AlwaysEAX(value);
}
u32 AudManager::IsAlwaysEAX() { return DSGlobalPtr->IsAlwaysEAX(); }
u32 AudManager::EAXEnabled() { return DSGlobalPtr->EAXEnabled(); }
u32 AudManager::DSound3DEnabled() { return DSGlobalPtr->DSound3DEnabled(); }
i32 AudManager::IsStereo() { return DSGlobalPtr->Flags & 1; }
i16 AudManager::Supports16Bit() { return DSGlobalPtr->Flags & 2; }
void AudManager::DeallocateUIADF() { DSGlobalPtr->DeallocateUIADF(); }
i32 AudManager::GetNumDevices() { return HasDSound ? DSGlobalPtr->NumDevices : 0; }
char** AudManager::GetDeviceNames() { return HasDSound ? DSGlobalPtr->GetDeviceNames() : nullptr; }
char* AudManager::GetActiveDeviceName()
{
    return HasDSound && DSGlobalPtr->SelectedDevice ? DSGlobalPtr->SelectedDevice->pszDeviceDesc : nullptr;
}
MixerCTL* AudManager::GetMixerPtr() { return DSGlobalPtr->Mixer; }

void AudManager::Enable(char* device, i16 effects, i16 music)
{
    SfxOn = SfxOn != 0;
    CdMusicOn = CdMusicOn != 0;
    if (effects == -1) effects = !SfxOn;
    if (music == -1) music = !CdMusicOn;
    if (!HasDSound || (effects == SfxOn && music == CdMusicOn))
        return;
    SfxOn = effects;
    CdMusicOn = music;
    ALLOCATOR.SanityCheck();
    ReallocateDSound(device ? device : DefaultDeviceName, effects, music);
    ALLOCATOR.SanityCheck();
}

void AudManager::Disable(i16 effects, i16 music)
{
    SfxOn = SfxOn != 0;
    CdMusicOn = CdMusicOn != 0;
    if (effects == -1) effects = SfxOn;
    if (music == -1) music = CdMusicOn;
    if (!HasDSound)
    {
        if (music)
            DeallocateDSound(0, music);
        return;
    }
    // Disabling an already inactive channel has no effect.
    const bool noEffectsChange = effects ? effects == !SfxOn : !SfxOn;
    const bool noMusicChange = music ? music == !CdMusicOn : !CdMusicOn;
    if (noEffectsChange && noMusicChange)
        return;
    ALLOCATOR.SanityCheck();
    DeallocateDSound(effects, music);
    ALLOCATOR.SanityCheck();
    SfxOn = !effects;
    CdMusicOn = !music;
}

void DSGlobal::SetBitDepth(i32 depth) { BitDepth = (Flags & 2) ? depth : 0; }
u32 DSGlobal::EAXEnabled() { return AudFlags & 0x80; }
u32 DSGlobal::IsAlwaysEAX() { return AudFlags & 0x100; }
u32 DSGlobal::AlwaysEAX(u32 value)
{
    AudFlags = value ? AudFlags | 0x100 : AudFlags & ~0x100;
    return AudFlags;
}
u32 DSGlobal::DSound3DEnabled() { return AudFlags & 0x10; }
void DSGlobal::DisableEAXFlag() { AudFlags &= ~0x80; }

CReverb* AudManager::GetListenerEAXObj()
{
    return Listener ? Listener->ListenerEAX : nullptr;
}

i32 AudManager::SetEAXPreset(ulong environment, f32 volume, f32 decay, f32 damping)
{
    CReverb* effect = GetListenerEAXObj();
    if (!effect || !Reverb)
    {
        Errorf("%s", !effect ? "asc_646A88" : "asc_646AB4");
        return 0;
    }
    effect->SetPreset(environment, volume, decay, damping);
    effect->GetAll(Reverb);
    return 1;
}

i32 AudManager::SetEAXPreset(EAX_REVERBPROPERTIES* preset)
{
    CReverb* effect = GetListenerEAXObj();
    if (!effect || !Reverb || !preset)
    {
        Errorf("%s", !effect ? "asc_646B00" : "asc_646B2C");
        return 0;
    }
    effect->SetPreset(preset);
    effect->GetAll(Reverb);
    return 1;
}

u32 AudManager::CreateListenerSoundObj()
{
    Listener = new SoundObj();
    if (!Listener->InitDummy() || !Listener->CreateListenerEAXObj())
    {
        delete Listener;
        Listener = nullptr;
        DSGlobalPtr->DisableEAXFlag();
        AudFlags &= ~GetUsingEAXMask();
        if (!DSGlobalPtr->DSound3DEnabled())
        {
            Disable(-1, -1);
            Enable(nullptr, -1, -1);
        }
        return 0;
    }
    if (!Reverb)
        Reverb = new EAX_REVERBPROPERTIES {~u32(0), 0, 0, 0};
    else if (Reverb->environment != ~u32(0))
        SetEAXPreset(Reverb);
    return 1;
}
"""
