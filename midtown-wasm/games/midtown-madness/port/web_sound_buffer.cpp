#include "web_sound_buffer.h"

#include "web_audio.h"
#include "web_spatial.h"
#include "web_wave.h"

#include <cstddef>
#include <cstring>
#include <limits>
#include <new>

// platform_types.h normally gets these aliases via the engine's PCH.
using u8 = std::uint8_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
#include "platform_types.h"

namespace mm1 {
namespace {
using I = std::int32_t;
using B = IDirectSoundBuffer;
using Methods = SoundBufferMethods;
static_assert(sizeof(Methods) == 21 * sizeof(void*));
static_assert(offsetof(Methods, Release) == 2 * sizeof(void*) &&
    offsetof(Methods, GetCurrentPosition) == 4 * sizeof(void*) &&
    offsetof(Methods, GetStatus) == 9 * sizeof(void*) &&
    offsetof(Methods, Play) == 12 * sizeof(void*) &&
    offsetof(Methods, Stop) == 18 * sizeof(void*) &&
    offsetof(Methods, Restore) == 20 * sizeof(void*));

// DX6 HRESULT values and secondary buffer flags from dsound.h.
constexpr I invalidParam = I(0x80070057u), failure = I(0x80004005u);
constexpr I noInterface = I(0x80004002u), bufferLost = I(0x88780096u);
constexpr u32 primary = 1, spatialControl = 0x10, playLooping = 1, statusLost = 2;
constexpr GUID unknownId {0, 0, 0, {0xc0, 0, 0, 0, 0, 0, 0, 0x46}};
constexpr GUID bufferId {0x279afa85, 0x4981, 0x11ce, {0xa5, 0x21, 0, 0x20, 0xaf, 0x0b, 0xe5, 0x60}};
constexpr GUID spatialId {0x279afa86, 0x4981, 0x11ce, {0xa5, 0x21, 0, 0x20, 0xaf, 0x0b, 0xe5, 0x60}};

// Only the public method pointer is visible in engine code. Sample storage,
// playback state, and the playback clock belong to the Web Audio bridge.
struct Voice final : B {
    int handle {};
    u32 refs {1}, bytes {}, flags {}, rate {}, frequency {};
    I volume {}, pan {};
    u8 format[18] {};
};

Voice* voice(B* buffer) { return static_cast<Voice*>(buffer); }

I position(B* buffer, u32* playCursor, u32* writeCursor)
{
    if (!buffer || (!playCursor && !writeCursor)) return invalidParam;
    const auto* sound = voice(buffer);
    const int offset = audio::cursor(sound->handle);
    if (offset < 0 || u32(offset) > sound->bytes) return failure;
    // A completed nonlooping source may end exactly one frame past the
    // sample array. DirectSound cursors always address a byte in the ring.
    const u32 cursor = u32(offset) % sound->bytes;
    if (playCursor) *playCursor = cursor;
    // Uploads replace the source as a unit. There is no hardware write lead.
    if (writeCursor) *writeCursor = cursor;
    return 0;
}

I format(B* buffer, tWAVEFORMATEX* output, u32 capacity, u32* written)
{
    constexpr u32 size = sizeof(Voice::format);
    if (!buffer || (!output && !written) || (output && capacity < size)) return invalidParam;
    if (output) std::memcpy(output, voice(buffer)->format, size);
    if (written) *written = size;
    return 0;
}

template<auto Field, typename T>
I get(B* buffer, T* output)
{
    if (!buffer || !output) return invalidParam;
    *output = voice(buffer)->*Field;
    return 0;
}

I status(B* buffer, u32* bits)
{
    if (!buffer || !bits) return invalidParam;
    const int state = audio::status(voice(buffer)->handle);
    *bits = state < 0 ? statusLost : u32(state);
    return 0;
}

I play(B* buffer, u32 reserved, u32 priority, u32 flags)
{
    if (!buffer || reserved || priority || (flags & ~playLooping)) return invalidParam;
    return audio::play(voice(buffer)->handle, (flags & playLooping) != 0) ? 0 : failure;
}

I seek(B* buffer, u32 cursor)
{
    if (!buffer || cursor >= voice(buffer)->bytes) return invalidParam;
    auto* sound = voice(buffer);
    // Block alignment fits in one byte for every accepted PCM format.
    cursor -= cursor % sound->format[12];
    return audio::seek(sound->handle, cursor) ? 0 : failure;
}

I volume(B* buffer, I value)
{
    if (!buffer || value < -10000 || value > 0) return invalidParam;
    auto* sound = voice(buffer);
    if (!audio::setVolume(sound->handle, value)) return failure;
    sound->volume = value;
    return 0;
}

I pan(B* buffer, I value)
{
    if (!buffer || value < -10000 || value > 10000) return invalidParam;
    auto* sound = voice(buffer);
    if (!audio::setPan(sound->handle, value)) return failure;
    sound->pan = value;
    return 0;
}

I frequency(B* buffer, u32 value)
{
    if (!buffer || (value && (value < 100 || value > 100000))) return invalidParam;
    auto* sound = voice(buffer);
    if (!value) value = sound->rate;
    if (!audio::setFrequency(sound->handle, value)) return failure;
    sound->frequency = value;
    return 0;
}

I stop(B* buffer)
{
    if (!buffer) return invalidParam;
    return audio::stop(voice(buffer)->handle) ? 0 : failure;
}

I restore(B* buffer)
{
    if (!buffer) return invalidParam;
    // A suspended context can resume with its original handle. A destroyed
    // handle cannot be restored without invalidating attached spatial nodes.
    return audio::status(voice(buffer)->handle) < 0 ? bufferLost : 0;
}

constexpr Methods methods {
    querySoundBuffer, retainSoundBuffer, releaseSoundBuffer, nullptr,
    position, format, get<&Voice::volume>, get<&Voice::pan>, get<&Voice::frequency>, status,
    nullptr, nullptr, play, seek, nullptr, volume, pan, frequency, stop, nullptr, restore
};
} // namespace

IDirectSoundBuffer* createSoundBuffer(const u8* format, const u8* samples, u32 bytes, u32 flags)
{
    if ((flags & primary) || bytes < 4 || bytes > 0x0fffffffu ||
        !validWaveFormat(format, bytes) || ((flags & spatialControl) && format[2] != 1))
        return nullptr;

    auto* sound = new (std::nothrow) Voice {};
    if (!sound) return nullptr;
    sound->methods = &methods;
    sound->flags = flags;
    sound->bytes = bytes;
    std::memcpy(sound->format, format, 16);
    sound->rate = u32(format[4]) | (u32(format[5]) << 8) | (u32(format[6]) << 16) | (u32(format[7]) << 24);
    sound->frequency = sound->rate;
    sound->handle = audio::create(samples, bytes, format[2], format[14], sound->rate);
    if (sound->handle > 0) return sound;
    delete sound;
    return nullptr;
}

IDirectSoundBuffer* duplicateSoundBuffer(B* original)
{
    u32 cursor {}, state {};
    if (status(original, &state) || (state & statusLost) || position(original, &cursor, nullptr))
        return nullptr;
    const auto* source = voice(original);
    auto* copy = new (std::nothrow) Voice(*source);
    if (!copy) return nullptr;
    copy->refs = 1;
    copy->handle = audio::duplicate(source->handle);
    if (copy->handle <= 0) {
        delete copy;
        return nullptr;
    }
    // A duplicate shares sample data, never a playing node. Mirror the
    // source's current controls independently of backend default settings.
    if (volume(copy, source->volume) || pan(copy, source->pan) ||
        frequency(copy, source->frequency) || seek(copy, cursor)) {
        releaseSoundBuffer(copy);
        return nullptr;
    }
    return copy;
}

bool fillSoundBuffer(B* buffer, const u8* samples, u32 bytes)
{
    return buffer && samples && bytes == voice(buffer)->bytes &&
        audio::fill(voice(buffer)->handle, samples, bytes);
}

u32 retainSoundBuffer(B* buffer)
{
    if (!buffer || voice(buffer)->refs == std::numeric_limits<u32>::max()) return 0;
    return ++voice(buffer)->refs;
}

u32 releaseSoundBuffer(B* buffer)
{
    if (!buffer) return 0;
    auto* sound = voice(buffer);
    if (--sound->refs) return sound->refs;
    audio::release(sound->handle);
    delete sound;
    return 0;
}

I querySoundBuffer(B* buffer, const GUID* iid, void** result)
{
    if (!result) return invalidParam;
    *result = nullptr;
    if (!buffer || !iid) return invalidParam;
    if (!std::memcmp(iid, &unknownId, sizeof(GUID)) || !std::memcmp(iid, &bufferId, sizeof(GUID))) {
        if (!retainSoundBuffer(buffer)) return failure;
        *result = buffer;
        return 0;
    }
    if ((voice(buffer)->flags & spatialControl) && !std::memcmp(iid, &spatialId, sizeof(GUID))) {
        *result = createSpatialBuffer(buffer, voice(buffer)->handle);
        return *result ? 0 : failure;
    }
    return noInterface;
}

bool spatial::muteAtMaximum(const B* owner) noexcept
{
    constexpr u32 mute3DAtMaxDistance = 0x20000; // DSBCAPS_MUTE3DATMAXDISTANCE
    return owner && (static_cast<const Voice*>(owner)->flags & mute3DAtMaxDistance) != 0;
}

u32 soundBufferSampleRate(B* buffer) noexcept { return buffer ? voice(buffer)->rate : 0; }
int soundBufferHandle(B* buffer) noexcept { return buffer ? voice(buffer)->handle : 0; }
} // namespace mm1
