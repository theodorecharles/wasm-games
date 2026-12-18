"""Open1560 SoundObj buffer lifetime, playback, one-shot layers and echo.

The native loaders, device creation, fill, and EAX property sets remain
external. The supplied DirectSound interfaces are called through their
original 32-bit ABI. No device or backend is created here.
"""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode("ascii")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 sound buffer assembly")
    return _HEADER + _PCM + _LIFETIME + _ECHO + _PLAYBACK + _CONTROL


_HEADER = r"""
#include "arts7/sim.h"
#include "mmaudio/manager.h"
#include "mmaudio/crevbuf.h"
#include "mmaudio/creverb.h"
#include "mmaudio/soundobj.h"
#include "platform_types.h"
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstring>
#include <limits>

static_assert(sizeof(SoundObj) == 0x88 && sizeof(SoundObj::EchoStep) == 8 && sizeof(SoundObj::BufferInfo) == 20);
static_assert(offsetof(SoundObj, Buffer) == 4 && offsetof(SoundObj, Buffer3D) == 0x20 &&
    offsetof(SoundObj, ListenerEAX) == 0x24 && offsetof(SoundObj, BaseFrequency) == 0x34 &&
    offsetof(SoundObj, Effects) == 0x5c && offsetof(SoundObj, Capacity) == 0x66 &&
    offsetof(SoundObj, Flags) == 0x6c && offsetof(SoundObj, Volumes) == 0x74 && offsetof(SoundObj, Info) == 0x84);

namespace {
// vendor/dx6/include/dsound.h, IDirectSoundBuffer and IDirectSound3DBuffer.
// Only name the slots invoked by these original methods.
using Buffer = IDirectSoundBuffer;
using Spatial = IDirectSound3DBuffer;
struct BufferMethods
{
    i32 (ARTS_STDCALL *QueryInterface)(Buffer*, const GUID*, void**);
    void* AddRef;
    u32 (ARTS_STDCALL *Release)(Buffer*);
    void* GetCaps;
    i32 (ARTS_STDCALL *GetCurrentPosition)(Buffer*, u32*, u32*);
    void* GetFormat;
    i32 (ARTS_STDCALL *GetVolume)(Buffer*, i32*);
    void* GetPan;
    i32 (ARTS_STDCALL *GetFrequency)(Buffer*, u32*);
    i32 (ARTS_STDCALL *GetStatus)(Buffer*, u32*);
    void* Initialize;
    void* Lock;
    i32 (ARTS_STDCALL *Play)(Buffer*, u32, u32, u32);
    i32 (ARTS_STDCALL *SetCurrentPosition)(Buffer*, u32);
    void* SetFormat;
    i32 (ARTS_STDCALL *SetVolume)(Buffer*, i32);
    i32 (ARTS_STDCALL *SetPan)(Buffer*, i32);
    i32 (ARTS_STDCALL *SetFrequency)(Buffer*, u32);
    i32 (ARTS_STDCALL *Stop)(Buffer*);
    void* Unlock;
    i32 (ARTS_STDCALL *Restore)(Buffer*);
};
struct SpatialMethods
{
    void* preceding[2];
    u32 (ARTS_STDCALL *Release)(Spatial*);
    void* getters[10];
    i32 (ARTS_STDCALL *SetConeAngles)(Spatial*, u32, u32, u32);
    i32 (ARTS_STDCALL *SetConeOrientation)(Spatial*, f32, f32, f32, u32);
    i32 (ARTS_STDCALL *SetConeOutsideVolume)(Spatial*, i32, u32);
    i32 (ARTS_STDCALL *SetMaxDistance)(Spatial*, f32, u32);
    i32 (ARTS_STDCALL *SetMinDistance)(Spatial*, f32, u32);
    i32 (ARTS_STDCALL *SetMode)(Spatial*, u32, u32);
    i32 (ARTS_STDCALL *SetPosition)(Spatial*, f32, f32, f32, u32);
    i32 (ARTS_STDCALL *SetVelocity)(Spatial*, f32, f32, f32, u32);
};
static_assert(offsetof(BufferMethods, Play) == 0x30 && offsetof(BufferMethods, Restore) == 0x50);
static_assert(offsetof(SpatialMethods, SetConeAngles) == 0x34 && offsetof(SpatialMethods, SetVelocity) == 0x50);
constexpr GUID spatialId {0x279afa86u, 0x4981, 0x11ce, {0xa5, 0x21, 0, 0x20, 0xaf, 0x0b, 0xe5, 0x60}};
constexpr u32 deferred = 1, immediate = 0;
constexpr u32 playing = 1, lost = 2, looping = 4;
constexpr i16 chorus = 1, echo = 2, oneShot = 4, doubleChorus = 8;
constexpr u32 has3D = 0x10, hasPitch = 0x20;

const BufferMethods& ops(Buffer* object)
{
    const BufferMethods* table;
    std::memcpy(&table, object, sizeof(table));
    return *table;
}

const SpatialMethods& ops(Spatial* object)
{
    const SpatialMethods* table;
    std::memcpy(&table, object, sizeof(table));
    return *table;
}

void stopBuffer(Buffer* object)
{
    if (object) ops(object).Stop(object);
}

void releaseBuffer(Buffer*& object)
{
    if (!object) return;
    stopBuffer(object);
    ops(object).Release(object);
    object = nullptr;
}

bool status(Buffer* buffer, u32& bits)
{
    bits = 0;
    if (!buffer) return false;
    if (ops(buffer).GetStatus(buffer, &bits) != 0)
    {
        Errorf("SoundObj::IsPlaying GetStatus() failed");
        bits = 0;
        return false;
    }
    return true;
}

void matchCursor(Buffer* base, Buffer* copy)
{
    u32 cursor {};
    if (base && copy && !ops(base).GetCurrentPosition(base, &cursor, nullptr))
        ops(copy).SetCurrentPosition(copy, cursor);
}

template<typename Func>
void forLayers(SoundObj& sound, Func fn)
{
    if (!sound.Layers) return;
    for (i32 i = 0; i < sound.LayerCount; ++i)
        if (auto* layer = sound.Layers[i]) fn(layer);
}
} // namespace
"""

_PCM = r"""
namespace {
u32 soundWord(const u8* ptr)
{
    u32 value;
    std::memcpy(&value, ptr, sizeof(value));
    return value;
}

// RIFF chunks are little-endian with word padding. Defer exposing
// pointers until all requested outputs have been found and validated.
bool readWave(u8* data, usize size, tWAVEFORMATEX** format, u8** samples, ulong* bytes)
{
    if (format) *format = nullptr;
    if (samples) *samples = nullptr;
    if (bytes) *bytes = 0;
    if (!data || size < 12 || std::memcmp(data, "RIFF", 4) || std::memcmp(data + 8, "WAVE", 4)) return false;
    const usize declared = soundWord(data + 4);
    if (declared < 4 || declared > size - 8) return false;
    const usize end = declared + 8;
    u8* fmt = nullptr;
    u8* pcm = nullptr;
    u32 count = 0;
    for (usize pos = 12; pos < end;)
    {
        if (end - pos < 8) return false;
        const u8* id = data + pos;
        const usize length = soundWord(id + 4);
        pos += 8;
        if (length > end - pos) return false;
        if (format && !fmt && !std::memcmp(id, "fmt ", 4))
        {
            if (length < 14) return false;
            fmt = data + pos;
        }
        if ((samples || bytes) && !pcm && !std::memcmp(id, "data", 4))
        {
            pcm = data + pos;
            count = length;
        }
        if ((!format || fmt) && (!samples || pcm) && (!bytes || count) && (format || samples || bytes))
        {
            if (format) *format = reinterpret_cast<tWAVEFORMATEX*>(fmt);
            if (samples) *samples = pcm;
            if (bytes) *bytes = count;
            return true;
        }
        pos += length;
        if ((length & 1u) && pos < end) ++pos;
    }
    return false;
}
} // namespace

i32 SoundObj::DSParseWaveResource(void* resource, tWAVEFORMATEX** format, u8** samples, ulong* bytes)
{
    // The legacy interface carries no allocation length. The resource
    // loader must first ensure the RIFF envelope fits the supplied block.
    auto* data = static_cast<u8*>(resource);
    const u32 declared = data ? soundWord(data + 4) : 0;
    return readWave(data, declared <= std::numeric_limits<usize>::max() - 8 ? declared + 8 : 0,
                    format, samples, bytes);
}

void SoundObj::ConvertTo8Bit()
{
    if (!Info || !Samples || !Info->Format || !Info->Bytes || (Info->Bytes & 1u)) return;
    auto* format = Info->Format;
    u16 bits, channels;
    std::memcpy(&bits, format + 14, 2);
    std::memcpy(&channels, format + 2, 2);
    const u32 rate = soundWord(format + 4);
    if (bits != 16 || !channels || rate > std::numeric_limits<u32>::max() / channels) return;
    // PCM 16-bit signed to 8-bit offset binary. Only the high byte is
    // retained. Compact forward in the owned allocation to avoid two copies.
    const u32 count = Info->Bytes / 2;
    for (u32 i = 0; i < count; ++i)
        Samples[i] = Samples[i * 2 + 1] ^ 0x80u;
    bits = 8;
    const u32 average = rate * channels;
    std::memcpy(format + 14, &bits, 2);
    std::memcpy(format + 12, &channels, 2);
    std::memcpy(format + 8, &average, 4);
    Info->Bytes = count;
}
"""

_LIFETIME = r"""
namespace {
void resetEcho(SoundObj& object)
{
    delete[] object.Plays;
    delete[] object.Stops;
    delete[] object.Pitches;
    delete[] object.Volumes;
    object.Plays = nullptr;
    object.Stops = nullptr;
    object.Pitches = nullptr;
    object.Volumes = nullptr;
    object.LastPitch = object.LastVolume = object.LastStop = object.LastPlay = -1;
    object.Capacity = 0;
    object.EchoActive = 0;
}

i32 initSound(SoundObj& sound, i16 effects, char* name)
{
    if (!sound.Buffer) return 0;
    sound.FromFile = name != nullptr;
    if (name) sound.OwnRecord = 0;
    if (sound.Flags & has3D)
    {
        if (sound.Buffer3D)
        {
            ops(sound.Buffer3D).Release(sound.Buffer3D);
            sound.Buffer3D = nullptr;
        }
        void* output {};
        if (ops(sound.Buffer).QueryInterface(sound.Buffer, &spatialId, &output) || !output)
        {
            Errorf("SoundObj::Init Direct Sound 3D buffer not available");
            ops(sound.Buffer).Release(sound.Buffer);
            sound.Buffer = nullptr;
            return 0;
        }
        sound.Buffer3D = static_cast<Spatial*>(output);
        if (name) ops(sound.Buffer3D).SetMode(sound.Buffer3D, 0, deferred);
    }
    sound.Initialized = 1;
    if (effects) sound.SetEffect(effects, name);
    return sound.Initialized;
}

template<typename T>
u16 initReverb(T*& effect, Spatial* buffer)
{
    if (effect && effect->PropertySetOk()) return 1;
    delete effect;
    effect = new T(buffer);
    if (effect->PropertySetOk()) return 1;
    delete effect;
    effect = nullptr;
    return 0;
}
} // namespace

SoundObj::SoundObj() : Info(new BufferInfo {}) {}

SoundObj::~SoundObj()
{
    DeallocateEffects();
    releaseBuffer(Buffer);
    if (Buffer3D) ops(Buffer3D).Release(Buffer3D);
    // Resident ADF records lend their sample and format storage. The
    // descriptor itself belongs to this object unless the loader freed it.
    if (FromFile || OwnRecord)
    {
        if (Info) delete[] Info->Format;
        delete[] Samples;
    }
    delete Info;
    delete ListenerEAX;
    delete SecondaryEAX;
}

i32 SoundObj::Init(const char* name, ulong flags, i16 effects)
{
    if (!name || Buffer) return 0;
    Flags = flags;
    Buffer = DSLoadSoundBuffer(name, flags);
    return initSound(*this, effects, const_cast<char*>(name));
}

i32 SoundObj::Init(u16 resource, ulong flags, i16 effects)
{
    if (Buffer) return 0;
    Flags = flags;
    DSLoadSoundBuffer(resource, flags);
    return initSound(*this, effects, nullptr);
}

u16 SoundObj::CreateListenerEAXObj() { return initReverb(ListenerEAX, Buffer3D); }

u16 SoundObj::CreateSecondaryEAXObj()
{
    return Buffer3D ? initReverb(SecondaryEAX, Buffer3D) : 0;
}

void SoundObj::DeallocateEffects()
{
    FreeOneShotLayerBuffers();
    for (auto*& buffer : Echo) releaseBuffer(buffer);
    for (auto*& buffer : Chorus) releaseBuffer(buffer);
    resetEcho(*this);
    Effects = 0;
}

void SoundObj::FreeOneShotLayerBuffers()
{
    if (Layers)
    {
        for (i32 i = 0; i < LayerCount; ++i) releaseBuffer(Layers[i]);
        delete[] Layers;
        Layers = nullptr;
    }
    Current = Buffer;
    LayerCount = 0;
}

i16 SoundObj::SetupOneShotLayerBuffers(i16 count, f32 interval, char* name)
{
    FreeOneShotLayerBuffers();
    Interval = interval;
    count = std::max<i16>(count, 1);
    if (!name) return 0;
    Layers = new IDirectSoundBuffer*[count] {};
    for (; LayerCount < count; ++LayerCount)
    {
        Layers[LayerCount] = DSLoadSoundBuffer(name, Flags);
        if (!Layers[LayerCount]) break;
    }
    return LayerCount;
}

void SoundObj::SetupEchoBuffer(char* name)
{
    if (!Buffer || !name || Echo[0]) return;
    auto* buffer = Echo[0] = DSLoadSoundBuffer(name, Flags);
    if (!buffer) return;
    i32 volume {};
    if (!ops(Buffer).GetVolume(Buffer, &volume)) ops(buffer).SetVolume(buffer, volume);
    matchCursor(Buffer, buffer);
    if (Flags & hasPitch)
    {
        u32 frequency = 22050;
        ops(Buffer).GetFrequency(Buffer, &frequency);
        if (ops(buffer).SetFrequency(buffer, frequency))
            Displayf("SetFrequency is bad in SoundObj::SetupEchoBuffer");
    }
}

IDirectSoundBuffer* SoundObj::SetupChorusBuffer(char* name)
{
    if (!Buffer || !name) return nullptr;
    auto* buffer = DSLoadSoundBuffer(name, Flags);
    if (!buffer) return nullptr;
    u32 frequency = 22050;
    ops(Buffer).GetFrequency(Buffer, &frequency);
    if (Flags & hasPitch)
    {
        const double value = double(frequency) * field_40;
        if (!(value >= 0 && value <= std::numeric_limits<u32>::max()) ||
            ops(buffer).SetFrequency(buffer, u32(value)))
            Displayf("SetFrequency is bad in SoundObj::SetupChorusBuffer");
    }
    return buffer;
}

void SoundObj::DisableEffect(i16 effect)
{
    if (!(Effects & effect)) return;
    Effects &= ~effect;
    if (effect & echo)
    {
        resetEcho(*this);
        stopBuffer(Echo[0]);
    }
    if (effect & (chorus | doubleChorus)) stopBuffer(Chorus[0]);
    if (effect & doubleChorus) stopBuffer(Chorus[1]);
    if (effect & oneShot)
    {
        FreeOneShotLayerBuffers();
        Seconds = Interval;
    }
}

void SoundObj::SetEffect(i16 effect, char* name)
{
    if (!Buffer || (Effects & effect)) return;
    Effects |= effect;
    if (Effects & oneShot)
    {
        Current = Buffer;
        Seconds = Interval;
    }
    else if (Effects & chorus)
    {
        if (!Chorus[0]) Chorus[0] = SetupChorusBuffer(name);
        if (!Chorus[0]) DisableEffect(chorus);
        else if (IsPlaying(1)) ops(Chorus[0]).Play(Chorus[0], 0, 0, 1);
    }
    else if (Effects & doubleChorus)
    {
        for (auto*& buffer : Chorus)
            if (!buffer) buffer = SetupChorusBuffer(name);
        if (!Chorus[0] || !Chorus[1]) { DisableEffect(doubleChorus); return; }
        ops(Chorus[0]).SetPan(Chorus[0], 5000);
        ops(Chorus[1]).SetPan(Chorus[1], -5000);
        if (IsPlaying(1))
            for (auto* buffer : Chorus) ops(buffer).Play(buffer, 0, 0, 1);
    }
    else if (Effects & echo)
    {
        if (!Echo[0]) SetupEchoBuffer(name);
        if (!Echo[0]) DisableEffect(echo);
        else matchCursor(Buffer, Echo[0]);
    }
}
"""

_ECHO = r"""
namespace {
f32 elapsed() { return ARTSPTR ? ARTSPTR->GetUpdateDelta() : 0.0f; }

f32& age(SoundObj::EchoStep& event) { return event.Time; }
f32& age(f32& time) { return time; }

template<typename Event>
void enqueue(Event* queue, i16& last, i16 capacity, Event event)
{
    if (!queue || capacity <= 0) return;
    if (++last >= capacity) last = 0;
    queue[last] = event;
}

template<typename Event, typename Action>
void processEcho(Event* queue, i16& last, f32 delay, Action invoke)
{
    if (!queue || last < 0) return;
    const f32 delta = elapsed();
    for (i32 i = 0; i <= last; ++i) age(queue[i]) += delta;
    if (age(queue[0]) < delay || !invoke(queue[0])) return;
    // A slow frame can expire several entries. As in the original,
    // send the first and remove all expired entries in a single tick.
    i32 remove = 1;
    while (remove <= last && age(queue[remove]) >= delay) ++remove;
    const i32 keep = last + 1 - remove;
    if (keep) std::memmove(queue, queue + remove, keep * sizeof(Event));
    else age(queue[0]) = 0.0f;
    last = i16(keep - 1);
}
} // namespace

void SoundObj::SetDelayTime(f32 delay)
{
    if (Capacity > 0 || !std::isfinite(delay) || delay < 0.0f) return;
    Delay = delay;
    // The original queue holds 180 events per second. Always reserve
    // one entry for sub-frame delays and avoid signed 16-bit wrap.
    Capacity = i16(std::clamp(double(delay) * 180.0, 1.0, 32767.0));
    Volumes = new EchoStep[Capacity] {};
    Pitches = new EchoStep[Capacity] {};
    Stops = new f32[Capacity] {};
    Plays = new EchoStep[Capacity] {};
    if (IsPlaying(0)) enqueue(Plays, LastPlay, Capacity, EchoStep {1, 0});
}

void SoundObj::UpdateSeconds() { Seconds = std::max(0.0f, Seconds + elapsed()); }

void SoundObj::UpdateVolumeEcho()
{
    if (!Echo[0]) return;
    processEcho(Volumes, LastVolume, Delay, [this](EchoStep event) {
        ops(Echo[0]).SetVolume(Echo[0], event.Value);
        return true;
    });
}

void SoundObj::UpdatePitchEcho()
{
    if (!Echo[0]) return;
    processEcho(Pitches, LastPitch, Delay, [this](EchoStep event) {
        ops(Echo[0]).SetFrequency(Echo[0], u32(event.Value));
        return true;
    });
}

void SoundObj::UpdatePlayEcho()
{
    if (!Echo[0]) return;
    processEcho(Plays, LastPlay, Delay, [this](EchoStep event) {
        if (!AUDMGRPTR || !AUDMGRPTR->CheckPriority(SoundIndex, 1, -1))
        {
            if (Stops) Stops[0] -= event.Time - Delay;
            return false;
        }
        ops(Echo[0]).Play(Echo[0], 0, 0, u32(event.Value));
        return true;
    });
}

void SoundObj::UpdateStopEcho()
{
    if (!Echo[0]) return;
    processEcho(Stops, LastStop, Delay, [this](f32) {
        stopBuffer(Echo[0]);
        if (AUDMGRPTR) AUDMGRPTR->RemoveSoundFromPlayList(SoundIndex);
        return true;
    });
}

void SoundObj::UpdateEcho()
{
    if (LastVolume >= 0) UpdateVolumeEcho();
    if (LastPitch >= 0) UpdatePitchEcho();
    if (LastStop >= LastPlay)
    {
        if (LastPlay >= 0) UpdatePlayEcho();
        if (LastStop >= 0) UpdateStopEcho();
    }
    else
    {
        if (LastStop >= 0) UpdateStopEcho();
        if (LastPlay >= 0) UpdatePlayEcho();
    }
}
"""

_PLAYBACK = r"""
i16 SoundObj::IsPlaying(i16 mode)
{
    if (!Buffer) return 0;
    auto check = [=](IDirectSoundBuffer* buffer) {
        u32 bits {};
        if (!status(buffer, bits)) return false;
        if (bits & lost) Errorf("SoundObj::IsPlaying buffer lost");
        return (bits & (mode ? looping : playing)) != 0;
    };
    if (check(Buffer)) return 1;
    if ((Effects & oneShot) && Layers)
        for (i32 i = 0; i < LayerCount; ++i)
            if (check(Layers[i])) return 1;
    return 0;
}

i16 SoundObj::ReadyOneShotLayerBuf()
{
    if (!Buffer) return 0;
    u32 bits {};
    if (status(Buffer, bits) && !(bits & playing))
    {
        Current = Buffer;
        return 1;
    }
    if (Layers)
        for (i32 i = 0; i < LayerCount; ++i)
            if (status(Layers[i], bits) && !(bits & playing))
            {
                Current = Layers[i];
                return 1;
            }
    return 0;
}

i16 SoundObj::AllOneShotLayersPlaying()
{
    if (!Buffer) return 1;
    u32 bits {};
    if (!status(Buffer, bits) || !(bits & playing)) return 0;
    for (i32 i = 0; i < LayerCount; ++i)
        if (!Layers || !status(Layers[i], bits) || !(bits & playing)) return 0;
    return 1;
}

void SoundObj::SetPlayPosition(ulong cursor)
{
    if (Buffer) ops(Buffer).SetCurrentPosition(Buffer, cursor);
}

i32 SoundObj::Play(ulong flags, char* name)
{
    if (!Initialized || !Buffer) return 0;
    auto* target = Buffer;
    if (Effects & oneShot)
    {
        if (Seconds < Interval || !Current) return 0;
        target = Current;
        Seconds = 0.0f;
    }
    const auto& api = ops(target);
    u32 bits {};
    if (!status(target, bits)) return 0;
    if (bits & looping)
    {
        Errorf("SoundObj::Play attempted to play a sound that is already looping.");
        return 0;
    }
    if ((bits & lost) && (api.Restore(target) < 0 || !DSFillSoundBuffer(target)))
    {
        Errorf("SoundObj::Play m_pSoundBuffer lost, could not restore.");
        return 0;
    }
    if (Effects & (chorus | doubleChorus))
    {
        const bool stereo = !(Effects & chorus);
        if (!Chorus[0]) Chorus[0] = SetupChorusBuffer(name);
        if (stereo && !Chorus[1]) Chorus[1] = SetupChorusBuffer(name);
        if (!Chorus[0] || (stereo && !Chorus[1]))
            DisableEffect(stereo ? doubleChorus : chorus);
        else
        {
            const i32 result = api.Play(target, 0, 0, flags);
            if (stereo)
            {
                ops(Chorus[0]).SetPan(Chorus[0], 5000);
                ops(Chorus[1]).SetPan(Chorus[1], -5000);
            }
            ops(Chorus[0]).Play(Chorus[0], 0, 0, flags);
            if (stereo) ops(Chorus[1]).Play(Chorus[1], 0, 0, flags);
            return result;
        }
    }
    else if (Effects & echo)
    {
        if (!Echo[0]) SetupEchoBuffer(name);
        if (!Echo[0]) DisableEffect(echo);
        else
        {
            matchCursor(target, Echo[0]);
            EchoActive = 1;
            enqueue(Plays, LastPlay, Capacity, EchoStep {i32(flags), 0});
        }
    }
    return api.Play(target, 0, 0, flags);
}

i32 SoundObj::Stop()
{
    if (!Initialized) return 0;
    stopBuffer(Buffer);
    if (Effects & (chorus | doubleChorus))
        for (auto* buffer : Chorus) stopBuffer(buffer);
    if (Effects & echo) enqueue(Stops, LastStop, Capacity, 0.0f);
    if (Effects & oneShot) forLayers(*this, stopBuffer);
    return 1;
}

void SoundObj::StopEchoBuffers()
{
    if (Effects & echo) stopBuffer(Echo[0]);
}
"""

_CONTROL = r"""
namespace {
double limitRate(double value)
{
    return value > 100.0 ? std::min(value, 100000.0) : 100.0;
}

i32 panUnits(double pan)
{
    return i32((pan > -1.0 ? std::min(1.0, pan) : -1.0) * 10000.0);
}

i32 volumeUnits(double gain)
{
    return i32((gain > 0.0 ? std::min(1.0, gain) : 0.0) * 10000.0 - 10000.0);
}

void frequencyError(const char* action, i32 code)
{
    const char* reason;
    switch (u32(code))
    {
        case 0x8878001eu: reason = "DSERR_CONTROLUNAVAIL"; break;
        case 0x80004005u: reason = "DSERR_GENERIC"; break;
        case 0x80070057u: reason = "DSERR_INVALIDPARAM"; break;
        case 0x88780046u: reason = "DSERR_PRIOLEVELNEEDED"; break;
        default: return;
    }
    Errorf("SoundObj::%s failed %s", action, reason);
}
} // namespace

void SoundObj::SetFrequency(f32 multiplier)
{
    if (!Buffer) return;
    const f32 rate = f32(limitRate(double(BaseFrequency) * multiplier));
    const u32 hz = u32(rate);
    frequencyError("SetFrequency", ops(Buffer).SetFrequency(Buffer, hz));
    if (Effects & (chorus | doubleChorus))
    {
        if (Chorus[0]) ops(Chorus[0]).SetFrequency(Chorus[0], u32(limitRate(double(rate) * field_40)));
        if (!(Effects & chorus) && Chorus[1])
            ops(Chorus[1]).SetFrequency(Chorus[1], u32(limitRate(double(rate) * field_44)));
    }
    else if (Effects & echo) enqueue(Pitches, LastPitch, Capacity, EchoStep {i32(hz), 0});
    else if (Effects & oneShot)
        forLayers(*this, [=](IDirectSoundBuffer* b) {
            if (ops(b).SetFrequency(b, hz)) Errorf("SoundObj::SetFrequency failed");
        });
}

void SoundObj::SetEchoFrequency(f32 multiplier)
{
    if (Buffer && (Effects & echo) && Echo[0])
        frequencyError("SetEchoFrequency", ops(Echo[0]).SetFrequency(Echo[0], u32(limitRate(double(BaseFrequency) * multiplier))));
}

void SoundObj::SetVolume(f32 value)
{
    if (!Buffer) return;
    const i32 gain = volumeUnits(value);
    if (ops(Buffer).SetVolume(Buffer, gain))
    {
        Errorf("SoundObj::SetVolume failed");
        return;
    }
    if (Effects & (chorus | doubleChorus))
    {
        const i32 adjusted = volumeUnits(double(field_3C) * value);
        if (Chorus[0]) ops(Chorus[0]).SetVolume(Chorus[0], adjusted);
        if (!(Effects & chorus) && Chorus[1]) ops(Chorus[1]).SetVolume(Chorus[1], adjusted);
    }
    else if (Effects & echo)
        enqueue(Volumes, LastVolume, Capacity, EchoStep {volumeUnits(double(EchoAttenuation) * value), 0});
    else if (Effects & oneShot)
        forLayers(*this, [=](IDirectSoundBuffer* b) { ops(b).SetVolume(b, gain); });
}

void SoundObj::SetPan(f32 value)
{
    if (!Buffer) return;
    i32 pan = panUnits(value);
    if (ops(Buffer).SetPan(Buffer, pan))
    {
        Errorf("SoundObj::SetPan Failed");
        return;
    }
    if ((Effects & chorus) && Chorus[0])
    {
        pan = panUnits(-0.75 * value);
        ops(Chorus[0]).SetPan(Chorus[0], pan);
    }
    if ((Effects & echo) && Echo[0]) ops(Echo[0]).SetPan(Echo[0], panUnits(-0.25 * value));
    else if (Effects & oneShot) forLayers(*this, [=](IDirectSoundBuffer* b) { ops(b).SetPan(b, pan); });
}

void SoundObj::SetEchoPan(f32 value)
{
    if (Buffer && (Effects & echo) && Echo[0]) ops(Echo[0]).SetPan(Echo[0], panUnits(value));
}

void SoundObj::SetPosition(f32 x, f32 y, f32 z)
{
    if (Buffer3D && ops(Buffer3D).SetPosition(Buffer3D, x, y, z, deferred))
        Errorf("SoundObj::SetPosition failed");
}

void SoundObj::SetVelocity(f32 x, f32 y, f32 z)
{
    if (Buffer3D && ops(Buffer3D).SetVelocity(Buffer3D, x, y, z, deferred))
        Errorf("SoundObj::SetVelocity failed");
}

void SoundObj::SetRamp(f32 minimum, f32 maximum)
{
    if (!Buffer3D) return;
    ops(Buffer3D).SetMinDistance(Buffer3D, minimum, deferred);
    ops(Buffer3D).SetMaxDistance(Buffer3D, maximum, deferred);
}

void SoundObj::Set3DMode(ulong mode)
{
    if (Buffer3D) ops(Buffer3D).SetMode(Buffer3D, mode, immediate);
}

void SoundObj::SetConeOutsideVolume(ilong volume)
{
    if (Buffer3D && u32(ops(Buffer3D).SetConeOutsideVolume(Buffer3D, volume, deferred)) == 0x80070057u)
        Displayf("SetConeOutsideVolume failed");
}

void SoundObj::SetConeAngles(ulong inside, ulong outside)
{
    HasCone = 1;
    if (Buffer3D && u32(ops(Buffer3D).SetConeAngles(Buffer3D, inside, outside, deferred)) == 0x80070057u)
        Displayf("SetConeAngles failed");
}

void SoundObj::SetConeOrientation(Vector3* direction)
{
    if (Buffer3D && direction)
        ops(Buffer3D).SetConeOrientation(Buffer3D, direction->x, direction->y, direction->z, deferred);
}

void SoundObj::Enable3DMode()
{
    // The original BSS selector at 719340 has no writes in the pinned source.
    if (Buffer3D) ops(Buffer3D).SetMode(Buffer3D, 0, deferred);
}

void SoundObj::Disable3DMode()
{
    if (Buffer3D) ops(Buffer3D).SetMode(Buffer3D, 2, deferred);
}
"""
