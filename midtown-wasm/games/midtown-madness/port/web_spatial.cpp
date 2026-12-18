#include "web_spatial.h"
#include "web_sound_buffer.h"

// The standalone host fixture and the engine PCH use the same aliases.
using u8 = std::uint8_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
#include "platform_types.h"

#include <cmath>
#include <cstddef>
#include <cstring>
#include <new>

#ifdef __EMSCRIPTEN__
#include <emscripten.h>
EM_JS(int, mm1_spatial_source, (int id, const void* params, int muteAtMax), {
    return MM1Spatial.source(id, params, !!muteAtMax) ? 1 : 0;
});
EM_JS(int, mm1_spatial_listener, (const void* params), {
    return MM1Spatial.listener(params) ? 1 : 0;
});
EM_JS(void, mm1_spatial_release, (int id), { MM1Spatial.release(id); });
#else
// The isolated native fixture records the same calls without an audio device.
extern "C" int mm1_spatial_source(int, const void*);
extern "C" int mm1_spatial_listener(const void*);
extern "C" void mm1_spatial_release(int);
#endif

namespace mm1 {
namespace {
using namespace spatial;
using S = IDirectSound3DBuffer;
using L = IDirectSound3DListener;

static_assert(sizeof(long) == 4 && sizeof(Vec) == 12);
static_assert(sizeof(SourceParams) == 64 && offsetof(SourceParams, mode) == 60);
static_assert(sizeof(ListenerParams) == 64 && offsetof(ListenerParams, distance) == 52);
static_assert(offsetof(SourceMethods, SetConeAngles) == 0x34 && offsetof(SourceMethods, SetVelocity) == 0x50);
static_assert(offsetof(ListenerMethods, SetDopplerFactor) == 0x30 &&
              offsetof(ListenerMethods, CommitDeferredSettings) == 0x44);

constexpr I invalid = static_cast<I>(0x80070057u);
constexpr I failed = static_cast<I>(0x80004005u);
constexpr I noInterface = static_cast<I>(0x80004002u);
constexpr GUID listenerId {0x279afa84u, 0x4981, 0x11ce, {0xa5, 0x21, 0, 0x20, 0xaf, 0x0b, 0xe5, 0x60}};
constexpr GUID unknownId {0, 0, 0, {0xc0, 0, 0, 0, 0, 0, 0, 0x46}};

// One listener and a list of live spatial buffers for the Web Audio context.
// COM references, pending settings and applied settings belong to the interface.
template<class Interface, class Params>
struct Entry : Interface {
    IDirectSoundBuffer* owner;
    U refs = 1;
    Params applied, pending;
};
struct Source : Entry<S, SourceParams> {
    int id;
    Source* next;
};
using Listener = Entry<L, ListenerParams>;
Source* sources;
Listener* current;

bool finite(Vec v) { return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z); }
bool direction(Vec v) { return finite(v) && (v.x || v.y || v.z); }
bool valid(const SourceParams& p)
{
    return p.size == sizeof(p) && finite(p.position) && finite(p.velocity) && direction(p.direction) &&
           p.inside <= p.outside && p.outside <= 360 && p.outsideVolume >= -10000 && p.outsideVolume <= 0 &&
           p.minimum >= 0 && std::isfinite(p.minimum) && p.maximum >= 0 && std::isfinite(p.maximum) && p.mode <= 2;
}
bool valid(const ListenerParams& p)
{
    if (p.size != sizeof(p) || !finite(p.position) || !finite(p.velocity) || !direction(p.forward) ||
        !direction(p.up) || !(p.distance >= 0 && p.distance <= 10 && p.rolloff >= 0 && p.rolloff <= 10 &&
                              p.doppler >= 0 && p.doppler <= 10)) return false;
    const auto& a = p.forward;
    const auto& b = p.up;
    return double(a.x) * b.y != double(a.y) * b.x || double(a.x) * b.z != double(a.z) * b.x ||
           double(a.y) * b.z != double(a.z) * b.y;
}

Source* entry(S* p) { return static_cast<Source*>(p); }
Listener* entry(L* p) { return static_cast<Listener*>(p); }

bool emit(Source* s, const SourceParams& p)
{
#ifdef __EMSCRIPTEN__
    return mm1_spatial_source(s->id, &p, muteAtMaximum(s->owner)) != 0;
#else
    return mm1_spatial_source(s->id, &p) != 0;
#endif
}
bool emit(Listener*, const ListenerParams& p) { return mm1_spatial_listener(&p) != 0; }

template<class T, class P>
I publish(T* state, const P& p)
{
    if (std::memcmp(&p, &state->applied, sizeof(p)) == 0) return 0;
    if (!emit(state, p)) return failed;
    state->applied = p;
    return 0;
}

// Each deferred change replaces only its field. An immediate setter also
// supersedes an earlier deferred change to the same field, keeping others.
template<class T, class Edit>
I change(T* self, U deferred, Edit edit)
{
    if (deferred > 1) return invalid;
    auto* state = entry(self);
    auto proposed = deferred ? state->pending : state->applied;
    edit(proposed);
    if (!valid(proposed)) return invalid;
    if (!deferred && publish(state, proposed)) return failed;
    edit(state->pending);
    return 0;
}

template<class T, class P>
I setAll(T* self, const P* params, U apply)
{
    if (!params || params->size != sizeof(P) || params->minimum > params->maximum) return invalid;
    return change(self, apply, [=](P& p) { p = *params; });
}
I commit(L* listener)
{
    auto* state = entry(listener);
    if (publish(state, state->pending)) return failed;
    I result = 0;
    for (auto* s = sources; s; s = s->next)
        if (publish(s, s->pending)) result = failed;
    return result;
}

template<class T, class P>
I getAll(T* self, P* params)
{
    if (!params || params->size != sizeof(P)) return invalid;
    *params = entry(self)->applied;
    return 0;
}

template<class V>
I get(V* out, const V& value)
{
    if (!out) return invalid;
    *out = value;
    return 0;
}

template<class T>
U addRef(T* self) { return ++entry(self)->refs; }
U releaseSource(S* self)
{
    auto* state = entry(self);
    if (--state->refs) return state->refs;
    auto** slot = &sources;
    while (*slot != state) slot = &(*slot)->next;
    *slot = state->next;
    mm1_spatial_release(state->id);
    releaseSoundBuffer(state->owner);
    delete state;
    return 0;
}

long querySource(S* self, const GUID* id, void** out)
{
    // Delegating to the owner preserves IUnknown identity and rejects EAX.
    return querySoundBuffer(entry(self)->owner, id, out);
}
I queryListener(L* self, const GUID* id, void** out)
{
    if (!out) return invalid;
    *out = nullptr;
    if (!id) return invalid;
    auto* owner = entry(self)->owner;
    if (!std::memcmp(id, &listenerId, sizeof(GUID)) || (!owner && !std::memcmp(id, &unknownId, sizeof(GUID))))
    {
        addRef(self);
        *out = self;
        return 0;
    }
    return owner ? querySoundBuffer(owner, id, out) : noInterface;
}

const SourceMethods sourceMethods {
    querySource, addRef, releaseSource, getAll,
    [](S* s, U* inside, U* outside) {
        if (!inside || !outside) return invalid;
        *inside = entry(s)->applied.inside;
        *outside = entry(s)->applied.outside;
        return I(0);
    },
    [](S* s, Vec* v) { return get(v, entry(s)->applied.direction); },
    [](S* s, I* v) { return get(v, entry(s)->applied.outsideVolume); },
    [](S* s, float* v) { return get(v, entry(s)->applied.maximum); },
    [](S* s, float* v) { return get(v, entry(s)->applied.minimum); },
    [](S* s, U* v) { return get(v, entry(s)->applied.mode); },
    [](S* s, Vec* v) { return get(v, entry(s)->applied.position); },
    [](S* s, Vec* v) { return get(v, entry(s)->applied.velocity); },
    setAll,
    [](S* s, U in, U out, U a) { return change(s, a, [=](auto& p) { p.inside = in; p.outside = out; }); },
    [](S* s, float x, float y, float z, U a) { return change(s, a, [=](auto& p) { p.direction = {x,y,z}; }); },
    [](S* s, I v, U a) { return change(s, a, [=](auto& p) { p.outsideVolume = v; }); },
    [](S* s, float v, U a) { return change(s, a, [=](auto& p) { p.maximum = v; }); },
    [](S* s, float v, U a) { return change(s, a, [=](auto& p) { p.minimum = v; }); },
    [](S* s, U v, U a) { return change(s, a, [=](auto& p) { p.mode = v; }); },
    [](S* s, float x, float y, float z, U a) { return change(s, a, [=](auto& p) { p.position = {x,y,z}; }); },
    [](S* s, float x, float y, float z, U a) { return change(s, a, [=](auto& p) { p.velocity = {x,y,z}; }); },
};
const ListenerMethods listenerMethods {
    queryListener, addRef, releaseListener, getAll,
    [](L* l, float* v) { return get(v, entry(l)->applied.distance); },
    [](L* l, float* v) { return get(v, entry(l)->applied.doppler); },
    [](L* l, Vec* front, Vec* up) {
        if (!front || !up) return invalid;
        *front = entry(l)->applied.forward;
        *up = entry(l)->applied.up;
        return I(0);
    },
    [](L* l, Vec* v) { return get(v, entry(l)->applied.position); },
    [](L* l, float* v) { return get(v, entry(l)->applied.rolloff); },
    [](L* l, Vec* v) { return get(v, entry(l)->applied.velocity); },
    [](L* l, const ListenerParams* p, U a) {
        if (!p || p->size != sizeof(*p)) return invalid;
        return change(l, a, [=](auto& v) { v = *p; });
    },
    [](L* l, float v, U a) { return change(l, a, [=](auto& p) { p.distance = v; }); },
    [](L* l, float v, U a) { return change(l, a, [=](auto& p) { p.doppler = v; }); },
    [](L* l, float x, float y, float z, float u, float v, float w, U a) {
        return change(l, a, [=](auto& p) { p.forward = {x,y,z}; p.up = {u,v,w}; });
    },
    [](L* l, float x, float y, float z, U a) { return change(l, a, [=](auto& p) { p.position = {x,y,z}; }); },
    [](L* l, float v, U a) { return change(l, a, [=](auto& p) { p.rolloff = v; }); },
    [](L* l, float x, float y, float z, U a) { return change(l, a, [=](auto& p) { p.velocity = {x,y,z}; }); },
    commit,
};
} // namespace

IDirectSound3DBuffer* createSpatialBuffer(IDirectSoundBuffer* owner, int handle)
{
    if (!owner || handle <= 0) return nullptr;
    for (auto* p = sources; p; p = p->next)
    {
        if (p->owner != owner && p->id != handle) continue;
        if (p->owner != owner || p->id != handle) return nullptr;
        ++p->refs;
        return p;
    }
    auto* p = new (std::nothrow) Source {};
    if (!p) return nullptr;
    p->owner = owner;
    p->methods = &sourceMethods;
    p->id = handle;
    if (!emit(p, p->applied))
    {
        delete p;
        return nullptr;
    }
    retainSoundBuffer(owner);
    p->next = sources;
    sources = p;
    return p;
}

IDirectSound3DListener* createListener(IDirectSoundBuffer* owner)
{
    if (current)
    {
        if (owner != current->owner) return nullptr;
        ++current->refs;
        return current;
    }
    auto* l = new (std::nothrow) Listener {};
    if (!l) return nullptr;
    l->owner = owner;
    l->methods = &listenerMethods;
    if (!emit(l, l->applied))
    {
        delete l;
        return nullptr;
    }
    if (owner) retainSoundBuffer(owner);
    return current = l;
}

std::uint32_t releaseListener(IDirectSound3DListener* listener)
{
    if (!listener) return 0;
    auto* l = entry(listener);
    if (--l->refs) return l->refs;
    current = nullptr;
    mm1_spatial_release(0);
    if (l->owner) releaseSoundBuffer(l->owner);
    delete l;
    return 0;
}
} // namespace mm1
