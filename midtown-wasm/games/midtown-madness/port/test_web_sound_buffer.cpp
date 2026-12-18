// Native only. Compile with -std=c++17 -m32 and web_sound_buffer.cpp,
// web_wave.cpp and web_spatial.cpp. Record bridge traffic without a device.
#include "web_audio.h"
#include "web_sound_buffer.h"
#include "web_spatial.h"

#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <cstddef>
#include <cstring>
#include <array>

using u8 = std::uint8_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
#include "platform_types.h"

namespace {
using M = mm1::SoundBufferMethods;
static_assert(sizeof(M) == 0x54);
static_assert(offsetof(M, Release) == 0x08 && offsetof(M, GetCurrentPosition) == 0x10);
static_assert(offsetof(M, GetVolume) == 0x18 && offsetof(M, GetFrequency) == 0x20);
static_assert(offsetof(M, GetStatus) == 0x24 && offsetof(M, Play) == 0x30);
static_assert(offsetof(M, SetCurrentPosition) == 0x34 && offsetof(M, SetVolume) == 0x3c);
static_assert(offsetof(M, SetPan) == 0x40 && offsetof(M, SetFrequency) == 0x44);
static_assert(offsetof(M, Stop) == 0x48 && offsetof(M, Restore) == 0x50);
constexpr GUID own {0x279afa85, 0x4981, 0x11ce, {0xa5, 0x21, 0, 0x20, 0xaf, 0x0b, 0xe5, 0x60}};
constexpr GUID spatialId {0x279afa86, 0x4981, 0x11ce, {0xa5, 0x21, 0, 0x20, 0xaf, 0x0b, 0xe5, 0x60}};
constexpr GUID unknown {0, 0, 0, {0xc0, 0, 0, 0, 0, 0, 0, 0x46}};
constexpr u8 stereo[] {1,0, 2,0, 0x22,0x56,0,0, 0x88,0x58,1,0, 4,0, 16,0};
constexpr u8 mono[] {1,0, 1,0, 0x40,0x1f,0,0, 0x40,0x1f,0,0, 1,0, 8,0};
constexpr u8 wave[] {0,1,2,3,4,5,6,7};

struct Record {
    const u8* samples {};
    unsigned bytes {}, channels {}, bits {}, hz {}, fills {}, drops {};
    int volume {}, pan {}, state {}, cursor {};
};
std::array<Record, 10> calls {};
int last {}, sourceId {}, spatialRelease {};
bool failCreate {}, failDuplicate {}, failControls {}, failSpatial {};
Record& record(int id)
{
    assert(id > 0 && id <= last && unsigned(id) < calls.size());
    assert(!calls[id].drops);
    return calls[id];
}
} // namespace

namespace mm1::audio {
int create(const u8* samples, unsigned bytes, unsigned channels, unsigned bits, unsigned rate)
{
    if (failCreate) return 0;
    ++last;
    record(last) = {samples, bytes, channels, bits, rate};
    return last;
}
int duplicate(int id)
{
    if (failDuplicate) return 0;
    const auto& src = record(id);
    return create(src.samples, src.bytes, src.channels, src.bits, src.hz);
}
bool release(int id) { ++record(id).drops; return true; }
bool fill(int id, const u8* pcm, unsigned bytes)
{
    auto& call = record(id);
    assert(pcm && bytes == call.bytes);
    call.samples = pcm;
    ++call.fills;
    return true;
}
int cursor(int id) { return record(id).cursor; }
int status(int id) { return record(id).state; }
bool play(int id, bool loop) { record(id).state = loop ? 5 : 1; return true; }
bool stop(int id) { record(id).state = 0; return true; }
bool seek(int id, unsigned offset) { record(id).cursor = int(offset); return true; }
bool setVolume(int id, int amount)
{
    if (failControls) return false;
    record(id).volume = amount;
    return true;
}
bool setPan(int id, int amount) { record(id).pan = amount; return true; }
bool setFrequency(int id, unsigned hz) { record(id).hz = hz; return true; }
} // namespace mm1::audio

extern "C" int mm1_spatial_source(int id, const void* params)
{
    assert(params && record(id).channels == 1);
    if (failSpatial) return 0;
    sourceId = id;
    return 1;
}
extern "C" int mm1_spatial_listener(const void*) { return 0; }
extern "C" void mm1_spatial_release(int id)
{
    assert(sourceId == id);
    ++spatialRelease;
}

int main()
{
    using namespace mm1;
    assert(!createSoundBuffer(nullptr, wave, 8, 0));
    assert(!createSoundBuffer(stereo, nullptr, 8, 1)); // primary
    assert(!createSoundBuffer(stereo, wave, 8, 0x10)); // stereo cannot be spatial
    assert(!createSoundBuffer(stereo, wave, 7, 0)); // incomplete frame
    assert(!createSoundBuffer(mono, wave, 3, 0));
    assert(!createSoundBuffer(mono, nullptr, 0x10000000, 0));
    assert(!duplicateSoundBuffer(nullptr) && !releaseSoundBuffer(nullptr));
    assert(!last);
    failCreate = true;
    assert(!createSoundBuffer(mono, wave, 8, 0));
    failCreate = false;

    IDirectSoundBuffer* a = createSoundBuffer(stereo, wave, 8, 0xe0);
    assert(a && soundBufferSampleRate(a) == 22050 && !mm1::spatial::muteAtMaximum(a));
    const auto& api = *a->methods;
    const int id = soundBufferHandle(a);
    auto& r = record(id);
    assert(r.samples == wave && r.bytes == 8 && r.channels == 2 && r.bits == 16 && r.hz == 22050);
    assert(api.AddRef(a) == 2 && api.Release(a) == 1);
    void* out = a;
    assert(api.QueryInterface(a, &spatialId, &out) < 0 && !out);
    assert(!api.QueryInterface(a, &own, &out) && out == a && api.Release(a) == 1);
    assert(!api.QueryInterface(a, &unknown, &out) && out == a && api.Release(a) == 1);
    assert(api.QueryInterface(a, nullptr, &out) < 0 && !out);

    u32 size {};
    u8 fmt[18] {};
    auto* wf = reinterpret_cast<tWAVEFORMATEX*>(fmt);
    assert(!api.GetFormat(a, nullptr, 0, &size) && size == 18);
    assert(api.GetFormat(a, wf, 17, &size) < 0);
    assert(!api.GetFormat(a, wf, size, nullptr) && !std::memcmp(fmt, stereo, 16) && !fmt[16] && !fmt[17]);

    u32 cursor {}, write {}, state {}, hz {};
    std::int32_t gain {}, bias {};
    assert(!api.GetStatus(a, &state) && !state);
    assert(api.Play(a, 1, 0, 0) < 0 && api.Play(a, 0, 0, 2) < 0 && !r.state);
    assert(!api.Play(a, 0, 0, 1) && !api.GetStatus(a, &state) && state == 5);
    assert(api.SetCurrentPosition(a, 8) < 0 && !api.SetCurrentPosition(a, 7) && r.cursor == 4);
    assert(!api.GetCurrentPosition(a, &cursor, &write) && cursor == 4 && write == 4);
    assert(api.GetCurrentPosition(a, nullptr, nullptr) < 0);
    assert(!api.SetVolume(a, -475) && !api.SetPan(a, -249) && !api.SetFrequency(a, 33075));
    assert(api.SetVolume(a, -10001) < 0 && api.SetVolume(a, 1) < 0 && api.SetPan(a, 10001) < 0);
    assert(api.SetFrequency(a, 99) < 0 && api.SetFrequency(a, 100001) < 0 && r.hz == 33075);
    assert(!api.GetVolume(a, &gain) && gain == -475 && !api.GetPan(a, &bias) && bias == -249);
    assert(!api.GetFrequency(a, &hz) && hz == 33075 && soundBufferSampleRate(a) == 22050);

    failDuplicate = true;
    assert(!duplicateSoundBuffer(a) && last == id);
    failDuplicate = false;
    failControls = true;
    assert(api.SetVolume(a, -200) < 0 && !api.GetVolume(a, &gain) && gain == -475);
    assert(!duplicateSoundBuffer(a) && calls[last].drops == 1 && !r.drops);
    failControls = false;
    auto* b = duplicateSoundBuffer(a);
    const int second = soundBufferHandle(b);
    assert(b && second != id && soundBufferSampleRate(b) == 22050);
    const auto& other = record(second);
    assert(other.cursor == 4 && other.hz == 33075 && other.volume == -475 && other.pan == -249 && !other.state);
    assert(!api.SetFrequency(b, 0) && other.hz == 22050 && r.hz == 33075);
    assert(!api.Stop(a) && !r.state && !api.Play(b, 0, 0, 0) && other.state == 1);
    record(second).state = 0;
    record(second).cursor = 8;
    assert(!api.GetStatus(b, &state) && !state && !api.GetCurrentPosition(b, &cursor, nullptr) && !cursor);
    r.state = -1;
    assert(!api.GetStatus(a, &state) && state == 2 && api.Restore(a) < 0 && !duplicateSoundBuffer(a));
    r.state = 0;
    assert(!api.Restore(a));
    assert(!api.Release(a) && calls[id].drops == 1 && !other.drops);
    assert(!api.Release(b) && calls[second].drops == 1);

    auto* c = createSoundBuffer(mono, nullptr, 8, 0x20092);
    const int source = soundBufferHandle(c);
    assert(c && !record(source).samples && record(source).hz == 8000 && record(source).bits == 8);
    assert(mm1::spatial::muteAtMaximum(c));
    auto* spatialCopy = duplicateSoundBuffer(c);
    assert(spatialCopy && mm1::spatial::muteAtMaximum(spatialCopy));
    assert(!releaseSoundBuffer(spatialCopy));
    failSpatial = true;
    assert(querySoundBuffer(c, &spatialId, &out) < 0 && !out);
    failSpatial = false;
    assert(!querySoundBuffer(c, &spatialId, &out) && out && sourceId == source);
    auto* attached = static_cast<IDirectSound3DBuffer*>(out);
    assert(!querySoundBuffer(c, &spatialId, &out) && out == attached);
    assert(!fillSoundBuffer(c, nullptr, 8) && !fillSoundBuffer(c, wave, 7) && !record(source).fills);
    assert(fillSoundBuffer(c, wave, 8) && record(source).fills == 1 && soundBufferHandle(c) == source);
    assert(releaseSoundBuffer(c) == 1 && !calls[source].drops);
    assert(attached->methods->Release(attached) == 1 && !calls[source].drops);
    assert(!attached->methods->Release(attached) && calls[source].drops == 1 && spatialRelease == 1);
    for (int i = 1; i <= last; ++i) assert(calls[i].drops == 1);
}
