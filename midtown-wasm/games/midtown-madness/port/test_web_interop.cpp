// WebAssembly only. The Node harness supplies all audio graph objects.
#include "web_audio.h"
#include "web_sound_buffer.h"
#include "web_spatial.h"

#include <cstddef>
#include <cstring>
#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#endif

using u8 = std::uint8_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
#include "platform_types.h"

namespace {
using Buffer = IDirectSoundBuffer;
using Source = IDirectSound3DBuffer;
using Listener = IDirectSound3DListener;
using Methods = mm1::SoundBufferMethods;

static_assert(offsetof(Methods, Play) == 0x30 && offsetof(Methods, SetFrequency) == 0x44);
static_assert(offsetof(mm1::spatial::SourceMethods, SetPosition) == 0x4c);
static_assert(offsetof(mm1::spatial::ListenerMethods, CommitDeferredSettings) == 0x44);

constexpr GUID sourceId {0x279afa86, 0x4981, 0x11ce, {0xa5, 0x21, 0, 0x20, 0xaf, 0x0b, 0xe5, 0x60}};
constexpr GUID unknownId {0, 0, 0, {0xc0, 0, 0, 0, 0, 0, 0, 0x46}};
constexpr GUID ksId {0x31efac30, 0x515c, 0x11d0, {0xa9, 0xaa, 0, 0xaa, 0, 0x61, 0xbe, 0x93}};
constexpr u8 mono16[] {1,0, 1,0, 0x40,0x1f,0,0, 0x80,0x3e,0,0, 2,0, 16,0};
Buffer* original {};
Buffer* copy {};
Source* emitter {};
Source* relative {};
Listener* listener {};

// Use the same leading method-table pointer dispatch as SoundObj.
const Methods& methods(Buffer* buffer)
{
    const Methods* table;
    std::memcpy(&table, buffer, sizeof(table));
    return *table;
}
Source* spatialInterface(Buffer* owner)
{
    void* out {};
    if (methods(owner).QueryInterface(owner, &sourceId, &out) || !out) return nullptr;
    auto* source = static_cast<Source*>(out);
    if (source->methods->QueryInterface(source, &unknownId, &out) || out != owner ||
        methods(owner).Release(owner) != 2) return nullptr;
    // No EAX extension is installed in the browser bridge.
    if (source->methods->QueryInterface(source, &ksId, &out) >= 0 || out) return nullptr;
    return source;
}
bool at(Buffer* buffer, u32 expectedCursor, u32 expectedState)
{
    u32 state {}, cursor {};
    return !methods(buffer).GetCurrentPosition(buffer, &cursor, nullptr) && cursor == expectedCursor &&
           !methods(buffer).GetStatus(buffer, &state) && state == expectedState;
}
} // namespace

extern "C"
#ifdef __EMSCRIPTEN__
EMSCRIPTEN_KEEPALIVE
#endif
int exerciseInterop(int phase)
{
    using namespace mm1;
    if (phase == 0) {
        if (audio::ready() || !audio::open()) return 1;
        listener = createListener();
        const u8 samples[64] {0,128,255,127};
        original = createSoundBuffer(mono16, samples, sizeof(samples), 0x200b2);
        if (!listener || !original || !(emitter = spatialInterface(original))) return 2;
        const auto& b = methods(original);
        if (b.SetVolume(original, -2000) || b.SetFrequency(original, 16000) ||
            b.Play(original, 0, 0, 1) || !at(original, 0, 5)) return 3;

        const auto& l = *listener->methods;
        const auto& s = *emitter->methods;
        if (l.SetPosition(listener, 10, 2, 3, 1) ||
            l.SetOrientation(listener, 1, 0, 0, 0, 1, 0, 1) ||
            s.SetPosition(emitter, 18, 2, 3, 1) || s.SetVelocity(emitter, -10, 0, 0, 1) ||
            s.SetConeAngles(emitter, 60, 120, 1) || s.SetConeOutsideVolume(emitter, -2000, 1) ||
            s.SetMinDistance(emitter, 2, 1) || s.SetMaxDistance(emitter, 30, 1)) return 4;
        return 0;
    }
    if (!original || !emitter || !listener) return 5;
    if (phase == 1) {
        if (!at(original, 16, 5) || !(copy = duplicateSoundBuffer(original)) || !at(copy, 16, 0)) return 6;
        relative = spatialInterface(copy);
        if (!relative || relative == emitter) return 7;
        if (relative->methods->SetMode(relative, 1, 1) ||
            relative->methods->SetPosition(relative, 2, 1, 4, 1) ||
            methods(copy).SetFrequency(copy, 8000) || methods(copy).Play(copy, 0, 0, 0) ||
            listener->methods->CommitDeferredSettings(listener)) return 8;
        return 0;
    }
    if (!relative || !copy) return 9;
    if (phase == 2) {
        if (!at(original, 32, 5) || !at(copy, 24, 1)) return 10;
        const u8 replacement[64] {0,64,0,192};
        if (!fillSoundBuffer(copy, replacement, sizeof(replacement)) ||
            !at(original, 32, 5) || !at(copy, 24, 1)) return 11;
        return 0;
    }
    if (phase == 3) {
        if (emitter->methods->SetMode(emitter, 2, 0) ||
            listener->methods->SetPosition(listener, 11, 2, 3, 0)) return 12;
        return 0;
    }
    if (phase == 4) {
        if (emitter->methods->SetMode(emitter, 0, 0) ||
            emitter->methods->SetPosition(emitter, 41, 2, 3, 0)) return 13;
        return 0;
    }
    if (phase == 5) {
        if (listener->methods->SetPosition(listener, 12, 2, 3, 0) ||
            !at(copy, 24, 1) || !at(original, 32, 5)) return 14;
        return 0;
    }
    if (phase != 6) return 15;
    // Last spatial reference owns its parent even after SoundObj's release.
    if (methods(original).Release(original) != 1 || emitter->methods->Release(emitter)) return 16;
    if (relative->methods->Release(relative) || methods(copy).Release(copy) ||
        listener->methods->Release(listener)) return 17;
    original = copy = nullptr;
    emitter = relative = nullptr;
    listener = nullptr;
    audio::close();
    return audio::ready() ? 18 : 0;
}
