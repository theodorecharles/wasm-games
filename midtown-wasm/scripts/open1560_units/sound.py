"""Open1560 AudSound playback control. SoundObj and the device remain imports."""

from hashlib import sha256


def _patch(*changes):
    def apply(text):
        for before, after in changes:
            if text.count(before) != 1:
                raise ValueError(f"Unexpected Open1560 sound field {before}")
            text = text.replace(before, after)
        return text
    return apply


PORTS = {
    "mmaudio/head.h": ("96943c143c2d4b5d7193a03f91ab4b85e2392452dc2b55842a763bf7b948bf25", _patch(
        ('#include "arts7/node.h"', '#include "arts7/node.h"\n#include "vector7/vector3.h"'),
        ("ARTS_EXPORT ~AudHead() override = default;", "ARTS_EXPORT ~AudHead() override;"),
        ("u8 gap20[0x30];", """f32 Doppler {1.0f};
    f32 Rolloff {1.0f};
    f32 WidgetRolloff {1.0f};
    Matrix34* Head {};
    Vector3 LastPosition {};
    Vector3 Velocity {};
    i32 Initialized {};
    i32 FirstUpdate {1};"""))),
    "mmaudio/sound.h": ("5fe84e20bc6b62ad0c2552d9e48eddd243f22b1891426232edc24f61b14cf132", _patch(
        ("i32 field_44;", "i32* ResourceIds;"),
        ("i32 field_50;", "i32 OneShotLayers;"),
        ("i32 field_70;", "f32 MinDistance;"),
        ("i32 field_74;", "f32 MaxDistance;"),
        ("i32* Volumes;", "f32* Volumes;"),
        ("i32* Frequencies;", "f32* Frequencies;"),
        ("i32* Pans;", "f32* Pans;"),
        ("i32* ReverbMixes;", "f32* ReverbMixes;"),
        *((f"i32 field_{offset:X};", f"f32 field_{offset:X};") for offset in range(0x88, 0xA4, 4)),
        ("i32 field_A4;", "f32 EchoAttenuation;"),
        ("i32 field_A8;", "f32 DelayTime;"),
        ("i32 field_AC;", "f32 OneShotInterval;"),
        ("i32* SoundNames;", "char** SoundNames;"),
        ("i32* SoundObjs;", "SoundObj** SoundObjs;"))),
    "mmaudio/soundobj.h": ("6d6869fcb81b520398b546413e144b30283676ef20690f9e87ee059ea91216f3", _patch(
        ("    u8 gap0[0x88];", """public:
    struct BufferInfo
    {
        u32 Size {}, Flags {}, Bytes {}, Reserved {};
        u8* Format {};
    };
    struct EchoStep
    {
        i32 Value {};
        f32 Time {};
    };

    SoundObj(const SoundObj&) = delete;
    SoundObj& operator=(const SoundObj&) = delete;

    u8* Samples {};
    IDirectSoundBuffer* Buffer {};
    IDirectSoundBuffer* Chorus[2] {};
    IDirectSoundBuffer* Echo[2] {};
    IDirectSoundBuffer* Current {};
    IDirectSoundBuffer** Layers {};
    struct IDirectSound3DBuffer* Buffer3D {};
    class CReverb* ListenerEAX {};
    class CReverbBuffer* SecondaryEAX {};
    i32 Initialized {};
    i32 HasCone {};
    i32 BaseFrequency {};
    i32 field_38 {};
    f32 field_3C {0.8f};
    f32 field_40 {0.99f};
    f32 field_44 {0.98f};
    f32 Delay {-1.0f};
    f32 EchoAttenuation {0.98f};
    f32 Seconds {}, Interval {};
    u8 EchoActive {}, FromFile {}, OwnRecord {};
    i16 Effects {};
    i16 LastPitch {-1}, LastVolume {-1}, LastStop {-1}, LastPlay {-1};
    i16 Capacity {}, LayerCount {}, SoundIndex {};
    u32 Flags {};
    i16 ResourceId {-1};
    EchoStep* Volumes {};
    EchoStep* Pitches {};
    f32* Stops {};
    EchoStep* Plays {};
    BufferInfo* Info {};"""))),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("ascii")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 sound assembly")
    return _HEAD + _CONTROL + _LOAD + _PLAY + _EFFECTS + _LISTENER


_HEAD = r"""
#include "arts7/sim.h"
#include "mmaudio/crevbuf.h"
#include "mmaudio/head.h"
#include "mmaudio/dsglobal.h"
#include "mmaudio/manager.h"
#include "mmaudio/sound.h"
#include "mmaudio/soundobj.h"
#include <algorithm>
#include <cctype>
#include <cstddef>
#include <cstring>

static_assert(sizeof(AudHead) == sizeof(asNode) + 0x30);
static_assert(sizeof(AudSound) == sizeof(asNode) + 0x98 && sizeof(SoundObj) == 0x88);
static_assert(offsetof(SoundObj, SecondaryEAX) == 0x28 && offsetof(SoundObj, HasCone) == 0x30 &&
              offsetof(SoundObj, field_3C) == 0x3c && offsetof(SoundObj, EchoAttenuation) == 0x4c &&
              offsetof(SoundObj, Effects) == 0x5c && offsetof(SoundObj, SoundIndex) == 0x6a);
"""

_CONTROL = r"""
// UpperCase(char*) from dsglobal, independent of the device implementation.
void UpperCase(char* value)
{
    if (value)
        for (; *value; ++value)
            *value = static_cast<char>(std::toupper(static_cast<unsigned char>(*value)));
}

namespace {
constexpr i32 soundNameBytes = 100;
constexpr i32 sound3D = 0x10, soundPitch = 0x20, soundPan = 0x40;
constexpr i32 echo = 2, oneShot = 4;

bool soundAvailable()
{
    return AUDMGRPTR && AUDMGRPTR->HasDSound && AUDMGRPTR->SfxOn;
}

bool soundSlot(const AudSound& sound, i32 index)
{
    return sound.SoundObjs && index >= 0 && index < sound.NumSoundObjs;
}

SoundObj* soundObject(const AudSound& sound, i32 index)
{
    return soundSlot(sound, index) ? sound.SoundObjs[index] : nullptr;
}

template<typename F>
void forEachSound(AudSound& sound, F visit)
{
    if (!sound.SoundObjs) return;
    for (i32 i = 0; i < sound.NumSoundObjs; ++i)
        if (auto* object = sound.SoundObjs[i]) visit(*object, i);
}

f32 soundRange(f32 value, f32 lo, f32 hi)
{
    // The unordered floating comparison follows the low-end clamp.
    return value > lo ? std::min(value, hi) : lo;
}

ulong stereoFlags(ulong flags)
{
    return AUDMGRPTR && AUDMGRPTR->IsStereo() ? flags | soundPan : flags;
}
} // namespace

const ulong AudSound::s_DWDefault2DCtrlFlags = 0x82;
const ulong AudSound::s_DWDefault3DCtrlFlags = 0x20092;
const ulong AudSound::s_DWFreqChange2DCtrlFlags = 0xA2;
const ulong AudSound::s_DWFreqChange3DCtrlFlags = 0x200B2;
const ulong AudSound::s_DWSoft2DCtrlFlags = 0x88;
const ulong AudSound::s_DWSoftFreqChange2DCtrlFlags = 0xA8;

ARTS_DIAGNOSTIC_PUSH;
ARTS_CLANG_DIAGNOSTIC_IGNORED("-Wignored-qualifiers");
const ulong AudSound::Get2DFlags() { return stereoFlags(s_DWDefault2DCtrlFlags); }
const ulong AudSound::Get3DFlags() { return s_DWDefault3DCtrlFlags; }
const ulong AudSound::GetFreqChange2DFlags() { return stereoFlags(s_DWFreqChange2DCtrlFlags); }
const ulong AudSound::GetFreqChange3DFlags() { return s_DWFreqChange3DCtrlFlags; }
const ulong AudSound::GetSoft2DFlags() { return stereoFlags(s_DWSoft2DCtrlFlags); }
ARTS_DIAGNOSTIC_POP;

AudSound::AudSound(ulong flags, i32 count, i16 useEAX)
    : field_20(0), Priority(1), field_28(1), SoundIndex(-1), Enabled(1), field_34(flags),
      AudMask(0), UpdateFlags(0), field_40(0), ResourceIds(nullptr), ActiveSound(0),
      NumSoundObjs(count), OneShotLayers(0), Position(0), LastPosition{}, Velocity{},
      MinDistance(5000.0f), MaxDistance(1.0e9f), Volumes(nullptr), Frequencies(nullptr),
      Pans(nullptr), ReverbMixes(nullptr), field_88(100.0f), field_8C(10000.0f),
      field_90(1.0f / 9900.0f), field_94(1.0f), field_98(1.0f), field_9C(0.98f),
      field_A0(0.96f), EchoAttenuation(0.98f), DelayTime(0.35f), OneShotInterval(0),
      SoundNames(nullptr), SoundObjs(nullptr)
{
    SetName("Sound");
    if (!AUDMGRPTR || count <= 0 || count > 32767) return;
    const bool spatial = flags & sound3D;
    if (useEAX == -1)
        useEAX = spatial && AUDMGRPTR->EAXEnabled() && AUDMGRPTR->IsAlwaysEAX();
    SoundIndex = AUDMGRPTR->AddSound(this);
    if (SoundIndex < 0)
    {
        Errorf("AudSound::AudSound max sounds exceeded or no sound card. Max sounds = %d", AUDMGRPTR->MaxSounds);
        return;
    }
    if (spatial) AudMask |= AudManager::GetDSound3DMask();
    if (useEAX && AUDMGRPTR->EAXEnabled())
    {
        if (!spatial) flags = (flags & soundPitch) | s_DWDefault3DCtrlFlags;
        AudMask |= AudManager::GetUsingEAXMask();
    }
    if ((flags & sound3D) && !AUDMGRPTR->EAXEnabled() && !AUDMGRPTR->DSound3DEnabled())
    {
        AudMask = 0;
        flags = (flags & soundPitch) | s_DWDefault2DCtrlFlags;
    }
    field_34 = flags;
    SetPriority(1);
    SoundObjs = new SoundObj*[count] {};
    SoundNames = new char*[count] {};
    ResourceIds = new i32[count];
    Volumes = new f32[count];
    Frequencies = new f32[count];
    Pans = new f32[count] {};
    if (AudMask & AudManager::GetUsingEAXMask()) ReverbMixes = new f32[count];
    for (i32 i = 0; i < count; ++i)
    {
        SoundNames[i] = new char[soundNameBytes] {};
        ResourceIds[i] = -1;
        Volumes[i] = Frequencies[i] = 1.0f;
        if (ReverbMixes) ReverbMixes[i] = -1.0f;
    }
}

AudSound::~AudSound()
{
    if (SoundIndex >= 0 && AUDMGRPTR) AUDMGRPTR->RemoveSoundFromPlayList(this);
    DeallocateSoundObjs();
    if (SoundNames)
        for (i32 i = 0; i < NumSoundObjs; ++i) delete[] SoundNames[i];
    delete[] ResourceIds;
    delete[] SoundNames;
    delete[] Volumes;
    delete[] Frequencies;
    delete[] Pans;
    delete[] ReverbMixes;
    delete[] SoundObjs;
    if (SoundIndex >= 0 && AUDMGRPTR) AUDMGRPTR->RemoveSound(this, SoundIndex);
}

void AudSound::SetPriority(i32 priority) { Priority = std::max(1, priority); }
void AudSound::Enable() { Enabled = 1; }
void AudSound::Disable() { Stop(); Enabled = 0; }
void AudSound::EnabledAction() { if (Enabled) Disable(); else Enable(); }
void AudSound::Reset() { asNode::Reset(); }
"""

_LOAD = r"""
namespace {
template<typename Key>
i32 loadSoundObject(AudSound& sound, i32 slot, Key key, bool resource)
{
    sound.ActiveSound = slot;
    auto*& target = sound.SoundObjs[slot];
    if (target)
    {
        sound.Stop();
        delete target;
    }
    target = new SoundObj;
    const i32 result = target->Init(key, sound.field_34, i16(sound.UpdateFlags));
    if (!result)
    {
        delete target;
        target = nullptr;
        return 0;
    }
    target->SoundIndex = i16(sound.SoundIndex);
    const bool spatial = sound.AudMask & AudManager::GetDSound3DMask();
    if (spatial)
    {
        target->SetRamp(sound.MinDistance, sound.MaxDistance);
        sound.Update3DSettings();
    }
    if ((resource || spatial) && (sound.AudMask & AudManager::GetUsingEAXMask()) &&
        !target->CreateSecondaryEAXObj())
        sound.AudMask &= ~AudManager::GetUsingEAXMask();
    return result;
}
} // namespace

i32 AudSound::Load(char* name, i32 slot)
{
    if (!name || !soundSlot(*this, slot)) return 0;
    const auto length = std::strlen(name);
    if (length >= soundNameBytes)
    {
        Errorf("AudSound::Load name exceeds buffer");
        return 0;
    }
    // Some engine callers pass literal names. Uppercase the owned copy
    // and allow a reload from that very same buffer.
    auto* copy = SoundNames[slot];
    std::memmove(copy, name, length + 1);
    ResourceIds[slot] = -1;
    if (!soundAvailable()) return 0;
    UpperCase(copy);
    SetName(copy);
    return loadSoundObject(*this, slot, copy, false);
}

i32 AudSound::Load(i32 id, i32 slot)
{
    if (!soundAvailable() || !soundSlot(*this, slot)) return 0;
    ResourceIds[slot] = id;
    return loadSoundObject(*this, slot, u16(id), true);
}

void AudSound::DeallocateSoundObjs()
{
    forEachSound(*this, [this](SoundObj& object, i32 i) {
        delete &object;
        SoundObjs[i] = nullptr;
    });
}

void AudSound::ReallocateSoundObjs()
{
    if (!SoundObjs || !NumSoundObjs || SoundObjs[0]) return;
    const i32 previous = ActiveSound;
    for (i32 i = 0; i < NumSoundObjs; ++i)
    {
        if (ResourceIds[i] == -1)
        {
            if (!SoundNames[i][0]) continue;
            Load(SoundNames[i], i);
        }
        else Load(ResourceIds[i], i);
        auto* object = SoundObjs[i];
        if (!object) continue;
        if (AudMask & AudManager::GetUsingEAXMask())
        {
            object->CreateSecondaryEAXObj();
            SetEAXReverbMix(ReverbMixes[i], i);
        }
        if (UpdateFlags & 8)
        {
            object->SetEffect(8, nullptr);
            object->field_3C = field_98;
            object->field_40 = field_9C;
            object->field_44 = field_A0;
        }
        if (UpdateFlags & 1)
        {
            object->SetEffect(1, nullptr);
            object->field_3C = field_98;
            object->field_40 = field_9C;
        }
        if (UpdateFlags & echo)
        {
            object->SetEffect(echo, nullptr);
            object->EchoAttenuation = EchoAttenuation;
            object->SetDelayTime(DelayTime);
        }
        if (UpdateFlags & oneShot)
        {
            object->SetEffect(oneShot, nullptr);
            object->SetupOneShotLayerBuffers(i16(OneShotLayers), OneShotInterval, SoundNames[i]);
        }
        SetVolume(Volumes[i], i);
        SetPan(Pans[i], i);
        if (field_34 & soundPitch) SetFrequency(Frequencies[i], i);
    }
    ActiveSound = previous;
}
"""

_PLAY = r"""
namespace {
void playSound(AudSound& sound, f32 volume, f32 pitch, bool loop)
{
    if (!soundObject(sound, sound.ActiveSound) || !soundAvailable() || !sound.Enabled) return;
    if (volume >= 0.0f) sound.SetVolume(volume, -1);
    if (pitch >= 0.0f) sound.SetFrequency(pitch, -1);
    if (sound.SoundIndex < 0 || !AUDMGRPTR->CheckPriority(sound.SoundIndex, -1, -1)) return;
    if (auto* object = soundObject(sound, sound.ActiveSound))
        if (object->Play(loop ? 1 : 0, sound.SoundNames[sound.ActiveSound]))
            Errorf(loop ? "AudSound::PlayLoop failed" : "AudSound::PlayOnce() failed");
}
} // namespace

void AudSound::PlayOnce(f32 volume, f32 pitch) { playSound(*this, volume, pitch, false); }
void AudSound::PlayLoop(f32 volume, f32 pitch) { playSound(*this, volume, pitch, true); }

void AudSound::Stop()
{
    auto* object = soundObject(*this, ActiveSound);
    if (object && object->IsPlaying(0)) object->Stop();
}

void AudSound::StopEchoBuffers()
{
    if (auto* object = soundObject(*this, ActiveSound)) object->StopEchoBuffers();
}

i32 AudSound::IsPlaying(i32 mode)
{
    auto* object = soundObject(*this, ActiveSound);
    return object ? object->IsPlaying(i16(mode)) : 0;
}

void AudSound::SetPlayPosition(ulong cursor)
{
    if (auto* object = soundObject(*this, ActiveSound)) object->SetPlayPosition(cursor);
}

void AudSound::SetFrequency(f32 value, i32 slot)
{
    if (slot == -1) slot = ActiveSound;
    if (auto* object = soundObject(*this, slot))
        object->SetFrequency(Frequencies[slot] = soundRange(value, 0.0f, 10.0f));
}

void AudSound::SetVolume(f32 value, i32 slot)
{
    if (slot == -1) slot = ActiveSound;
    if (auto* object = soundObject(*this, slot))
        object->SetVolume(Volumes[slot] = soundRange(value, 0.0f, 1.0f));
}

f32 AudSound::GetVolume(i32 slot)
{
    if (slot == -1) slot = ActiveSound;
    return Volumes && soundSlot(*this, slot) ? Volumes[slot] : 0.0f;
}

void AudSound::SetPan(f32 value, i32 slot)
{
    if (slot == -1) slot = ActiveSound;
    auto* object = soundObject(*this, slot);
    if (object && AUDMGRPTR && AUDMGRPTR->IsStereo())
        object->SetPan(Pans[slot] = soundRange(value, -1.0f, 1.0f));
}

void AudSound::SetRamp(f32 minimum, f32 maximum)
{
    MinDistance = soundRange(minimum, 0.0f, 1.0e9f);
    MaxDistance = soundRange(maximum, 0.0f, 1.0e9f);
    if (!soundObject(*this, ActiveSound)) return;
    MinDistance = std::min(MinDistance, MaxDistance);
    forEachSound(*this, [this](SoundObj& object, i32) { object.SetRamp(MinDistance, MaxDistance); });
}

void AudSound::Update()
{
    if (!soundObject(*this, ActiveSound) || !Enabled || !soundAvailable()) return;
    if (UpdateFlags & echo)
        forEachSound(*this, [](SoundObj& object, i32) { object.UpdateEcho(); });
    if (UpdateFlags & oneShot)
        forEachSound(*this, [](SoundObj& object, i32) { object.UpdateSeconds(); });
    if (AudMask & AudManager::GetDSound3DMask()) Update3DSettings();
}

void AudSound::Update3DSettings()
{
    if (!SoundObjs || !ARTSPTR || !AUDMGRPTR || !AUDMGRPTR->Head) return;
    auto* matrix = ARTSPTR->GetCurrentMatrix();
    if (!Position && matrix) Position = reinterpret_cast<isize>(&matrix->m3);
    if (!Position) return;
    const Vector3 current = *reinterpret_cast<Vector3*>(Position);
    const auto* listener = AUDMGRPTR->Head->GetPositionPtr();
    if (field_28 == 1)
    {
        LastPosition = current;
        field_28 = 0;
    }
    const f32 dt = ARTSPTR->GetUpdateDelta();
    Velocity = (current - LastPosition) * (dt > 0.0f ? 1.0f / dt : 0.0f);
    // The supplied position and velocity selectors (64701C and 647018)
    // are fixed at 2 and 1. Keep computing actual motion for the next frame.
    constexpr i32 positionMode = 2, velocityMode = 1;
    const Vector3 location = positionMode == 0 ? current :
        (positionMode == 1 && listener ? *listener : Vector3 {});
    const Vector3 speed = velocityMode ? Vector3 {} : Velocity;
    forEachSound(*this, [&](SoundObj& object, i32) {
        object.SetPosition(location.x, location.y, location.z);
        object.SetVelocity(speed.x, speed.y, speed.z);
        if (object.HasCone && matrix) object.SetConeOrientation(&matrix->m2);
    });
    LastPosition = current;
}

void AudSound::Enable3DMode()
{
    forEachSound(*this, [](SoundObj& object, i32) { object.Enable3DMode(); });
}

void AudSound::Disable3DMode()
{
    if (!SoundObjs) return;
    forEachSound(*this, [](SoundObj& object, i32) { object.Disable3DMode(); });
    Position = 0;
}
"""

_EFFECTS = r"""
CReverbBuffer* AudSound::GetSecondaryEAXObj(i32 slot)
{
    if (slot == -1) slot = ActiveSound;
    auto* object = soundObject(*this, slot);
    return object ? object->SecondaryEAX : nullptr;
}

void AudSound::SetEAXReverbMix(f32 value, i32 slot)
{
    if (slot == -1) slot = ActiveSound;
    if (slot < 0 || !ReverbMixes) return;
    if (auto* reverb = GetSecondaryEAXObj(slot))
        reverb->SetReverbMix(ReverbMixes[slot] = value);
}

void AudSound::SetEchoFrequency(f32 value, i32 slot)
{
    if (slot == -1) slot = ActiveSound;
    if (auto* object = soundObject(*this, slot))
        object->SetEchoFrequency(soundRange(value, 0.0f, 10.0f));
}

void AudSound::SetEchoAttenuation(f32 attenuation)
{
    if (!SoundObjs) return;
    forEachSound(*this, [=](SoundObj& object, i32) { object.EchoAttenuation = attenuation; });
    EchoAttenuation = attenuation;
}

void AudSound::SetDelayTime(f32 delay)
{
    if (!SoundObjs) return;
    forEachSound(*this, [=](SoundObj& object, i32) { object.SetDelayTime(delay); });
    DelayTime = delay;
}

void AudSound::SetupOneShotLayerBuffers(i32 count, f32 interval, i32)
{
    if (!SoundObjs) return;
    OneShotInterval = interval;
    forEachSound(*this, [&](SoundObj& object, i32 slot) {
        OneShotLayers = object.SetupOneShotLayerBuffers(i16(count), interval, SoundNames[slot]);
    });
}

i32 AudSound::ReadyOneShotLayerBuf()
{
    auto* object = soundObject(*this, ActiveSound);
    return object ? object->ReadyOneShotLayerBuf() : 0;
}

i32 AudSound::AllOneShotLayersPlaying()
{
    auto* object = soundObject(*this, ActiveSound);
    return object ? object->AllOneShotLayersPlaying() : 1;
}

i32 AudSound::GetEffect()
{
    if (!SoundObjs) return 0;
    auto* object = soundObject(*this, ActiveSound);
    return object ? object->Effects : UpdateFlags;
}

void AudSound::SetEffect(i32 effects)
{
    if (!SoundObjs) return;
    if (effects & oneShot)
    {
        DisableEffect(echo);
        DisableEffect(1);
    }
    else DisableEffect(oneShot);
    forEachSound(*this, [&](SoundObj& object, i32 slot) { object.SetEffect(i16(effects), SoundNames[slot]); });
    UpdateFlags |= effects;
}

void AudSound::DisableEffect(i32 effects)
{
    if (!SoundObjs) return;
    UpdateFlags &= ~effects;
    forEachSound(*this, [=](SoundObj& object, i32) { object.DisableEffect(i16(effects)); });
}
"""

_LISTENER = r"""
namespace {
// IDirectSound3DListener C ABI, vendor/dx6/include/dsound.h. DSGlobal
// supplies the object. These declarations do not create a new backend.
struct SoundListener;
struct SoundListenerMethods
{
    void* preceding[12];
    i32 (ARTS_STDCALL *SetDopplerFactor)(SoundListener*, f32, u32);
    i32 (ARTS_STDCALL *SetOrientation)(SoundListener*, f32, f32, f32, f32, f32, f32, u32);
    i32 (ARTS_STDCALL *SetPosition)(SoundListener*, f32, f32, f32, u32);
    i32 (ARTS_STDCALL *SetRolloffFactor)(SoundListener*, f32, u32);
    i32 (ARTS_STDCALL *SetVelocity)(SoundListener*, f32, f32, f32, u32);
    i32 (ARTS_STDCALL *CommitDeferredSettings)(SoundListener*);
};
struct SoundListener { const SoundListenerMethods* Methods; };
static_assert(offsetof(SoundListenerMethods, SetDopplerFactor) == 0x30 &&
              offsetof(SoundListenerMethods, CommitDeferredSettings) == 0x44);
constexpr u32 soundDeferred = 1;
} // namespace

AudHead::AudHead(Matrix34* head) : Head(head)
{
    if (AUDMGRPTR) AUDMGRPTR->Head = this;
}

AudHead::~AudHead()
{
    // The game owns this child. Detach only this camera, since a new
    // listener may already have replaced it during a mode transition.
    if (AUDMGRPTR && AUDMGRPTR->Head == this)
        AUDMGRPTR->Head = nullptr;
}

Matrix34* AudHead::GetHeadPtr() { return Head; }
Vector3* AudHead::GetPositionPtr() { return Head ? &Head->m3 : nullptr; }

i32 AudHead::Init()
{
    if (!DSGlobalPtr) return 0;
    if (!DSGlobalPtr->field_18)
    {
        if (!Head) return 0;
        const auto& pos = Head->m3;
        if (DSGlobalPtr->Init3DListener(pos.x, pos.y, pos.z, Doppler, Rolloff) != 1) return 0;
    }
    return Initialized = 1;
}

void AudHead::Update()
{
    if (!Initialized || !soundAvailable() || !DSGlobalPtr || !DSGlobalPtr->field_18 || !ARTSPTR) return;
    if (!Head) Head = ARTSPTR->GetCurrentMatrix();
    if (!Head) return;
    if (FirstUpdate)
    {
        LastPosition = Head->m3;
        FirstUpdate = 0;
    }
    auto* listener = reinterpret_cast<SoundListener*>(DSGlobalPtr->field_18);
    const auto& methods = *listener->Methods;
    const auto& forward = Head->m2;
    const auto& up = Head->m1;
    methods.SetOrientation(listener, forward.x, forward.y, forward.z, up.x, up.y, up.z, soundDeferred);
    // The pinned listener selectors (647128 and 647124) are both 1.
    methods.SetPosition(listener, 0, 0, 0, soundDeferred);
    Velocity = (Head->m3 - LastPosition) * ARTSPTR->GetUpdateDelta();
    methods.SetVelocity(listener, 0, 0, 0, soundDeferred);
    LastPosition = Head->m3;
    methods.CommitDeferredSettings(listener);
}

void AudHead::WidgetSetRolloff() { SetRolloff(WidgetRolloff); }

void AudHead::SetRolloff(f32 value)
{
    if (!Initialized || !DSGlobalPtr || !DSGlobalPtr->field_18) return;
    Rolloff = soundRange(value, 0.0f, 10.0f);
    auto* listener = reinterpret_cast<SoundListener*>(DSGlobalPtr->field_18);
    listener->Methods->SetRolloffFactor(listener, Rolloff, soundDeferred);
}

void AudHead::SetDoppler(f32 value)
{
    if (!Initialized || !DSGlobalPtr || !DSGlobalPtr->field_18) return;
    Doppler = soundRange(value, 0.0f, 10.0f);
    auto* listener = reinterpret_cast<SoundListener*>(DSGlobalPtr->field_18);
    listener->Methods->SetDopplerFactor(listener, Doppler, soundDeferred);
}
"""
