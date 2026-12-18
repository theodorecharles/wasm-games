"""Open1560 listener and per-buffer environmental reverb property controls.

Only the supplied DirectSound interfaces are used. There is no transport,
device initialization or software synthesis in this unit.
"""
from hashlib import sha256


def _properties(text):
    before = "u8 gap0[0x4];"
    if text.count(before) != 1:
        raise ValueError("Unexpected Open1560 reverb layout")
    return text.replace(before, "struct IKsPropertySet* Properties {};")


PORTS = {
    "mmaudio/creverb.h": ("6a7f0f4bd260cf967623624ce0b61c1285cbc1ce1a59337959c0e700e5c6c6f3", _properties),
    "mmaudio/crevbuf.h": ("7f18f73f5f8ad6dce40b9c96bfbabfc25e57c33521b0890524b116fa99c58b50", _properties),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("ascii")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 reverb assembly")
    return _CPP


_CPP = r"""
#include "mmaudio/creverb.h"
#include "mmaudio/crevbuf.h"
#include "platform_types.h"
#include <cstddef>
#include <cstring>

// Match the tagged public declaration used by AudManager. The DX6 header
// uses anonymous typedefs, which cannot complete that forward declaration.
struct EAX_REVERBPROPERTIES {
    u32 environment;
    f32 fVolume, fDecayTime_sec, fDamping;
};

namespace {
namespace dx6 {
#define DEFINE_GUID(name, a, b, c, ...) constexpr GUID name {a, b, c, {__VA_ARGS__}}
#include "dx6/include/eax.h"
#undef DEFINE_GUID
}
static_assert(sizeof(ulong) == 4 && sizeof(long) == 4 && sizeof(f32) == 4);
static_assert(sizeof(EAX_REVERBPROPERTIES) == 16 && sizeof(dx6::EAX_REVERBPROPERTIES) == 16);
static_assert(offsetof(EAX_REVERBPROPERTIES, environment) == offsetof(dx6::EAX_REVERBPROPERTIES, environment));
static_assert(offsetof(EAX_REVERBPROPERTIES, fVolume) == offsetof(dx6::EAX_REVERBPROPERTIES, fVolume));
static_assert(offsetof(EAX_REVERBPROPERTIES, fDecayTime_sec) == offsetof(dx6::EAX_REVERBPROPERTIES, fDecayTime_sec));
static_assert(offsetof(EAX_REVERBPROPERTIES, fDamping) == offsetof(dx6::EAX_REVERBPROPERTIES, fDamping));
static_assert(sizeof(CReverb) == 4 && sizeof(CReverbBuffer) == 4);

// vendor/dx6/include/dsound.h, IUnknown prefix of IDirectSound3DBuffer
// and IKsPropertySet. HRESULT is signed and the support mask is ULONG.
using SpatialQuery = long (ARTS_STDCALL *)(IDirectSound3DBuffer*, const GUID*, void**);
struct PropertyMethods
{
    long (ARTS_STDCALL *QueryInterface)(IKsPropertySet*, const GUID*, void**);
    ulong (ARTS_STDCALL *AddRef)(IKsPropertySet*);
    ulong (ARTS_STDCALL *Release)(IKsPropertySet*);
    long (ARTS_STDCALL *Get)(IKsPropertySet*, const GUID*, ulong, void*, ulong, void*, ulong, ulong*);
    long (ARTS_STDCALL *Set)(IKsPropertySet*, const GUID*, ulong, void*, ulong, void*, ulong);
    long (ARTS_STDCALL *QuerySupport)(IKsPropertySet*, const GUID*, ulong, ulong*);
};
static_assert(offsetof(PropertyMethods, Release) == 8 && offsetof(PropertyMethods, Get) == 0xC &&
    offsetof(PropertyMethods, Set) == 0x10 && offsetof(PropertyMethods, QuerySupport) == 0x14);

constexpr GUID ksId {0x31efac30, 0x515c, 0x11d0, {0xa9, 0xaa, 0x00, 0xaa, 0x00, 0x61, 0xbe, 0x93}};
constexpr ulong readWrite = 1 | 2; // KSPROPERTY_SUPPORT_GET | KSPROPERTY_SUPPORT_SET
constexpr f32 missingValue = -1.0e30f; // original getter sentinel, 0xf149f2ca
constexpr auto& listener = dx6::DSPROPSETID_EAX_ReverbProperties;
constexpr auto& secondary = dx6::DSPROPSETID_EAXBUFFER_ReverbProperties;

IKsPropertySet* acquire(IDirectSound3DBuffer* buffer)
{
    if (!buffer) return nullptr;
    const SpatialQuery* table;
    std::memcpy(&table, buffer, sizeof(table));
    void* out {};
    if ((*table)(buffer, &ksId, &out) < 0) return nullptr;
    return static_cast<IKsPropertySet*>(out);
}

const PropertyMethods& methods(IKsPropertySet* properties)
{
    const PropertyMethods* table;
    std::memcpy(&table, properties, sizeof(table));
    return *table;
}

void release(IKsPropertySet*& properties)
{
    if (properties) methods(properties).Release(properties);
    properties = nullptr;
}

i32 supported(IKsPropertySet* properties, const GUID& group, ulong selector)
{
    ulong flags {};
    return properties && methods(properties).QuerySupport(properties, &group, selector, &flags) >= 0
        && (flags & readWrite) == readWrite;
}

template<typename T>
void setProperty(IKsPropertySet* properties, const GUID& group, ulong selector, T& value)
{
    if (properties)
        methods(properties).Set(properties, &group, selector, nullptr, 0, &value, sizeof(value));
}

template<typename T>
void readProperty(IKsPropertySet* properties, const GUID& group, ulong selector, T& value)
{
    T result {};
    ulong returned {};
    if (!properties || methods(properties).Get(properties, &group, selector, nullptr, 0,
            &result, sizeof(result), &returned) < 0 || returned != sizeof(result))
        return;
    value = result;
}

template<typename T>
T getProperty(IKsPropertySet* properties, const GUID& group, ulong selector, T fallback)
{
    readProperty(properties, group, selector, fallback);
    return fallback;
}
} // namespace

CReverb::CReverb(IDirectSound3DBuffer* buffer) : Properties(acquire(buffer))
{
    if (!QueryProperty(dx6::DSPROPERTY_EAX_ALL) || !QueryProperty(dx6::DSPROPERTY_EAX_ENVIRONMENT) ||
        !QueryProperty(dx6::DSPROPERTY_EAX_VOLUME) || !QueryProperty(dx6::DSPROPERTY_EAX_DECAYTIME) ||
        !QueryProperty(dx6::DSPROPERTY_EAX_DAMPING))
        release(Properties);
}

CReverb::~CReverb() { release(Properties); }
i32 CReverb::QueryProperty(ulong id) { return supported(Properties, listener, id); }
i32 CReverb::PropertySetOk() { return Properties != nullptr; }

void CReverb::SetEnvironment(ulong value) { setProperty(Properties, listener, dx6::DSPROPERTY_EAX_ENVIRONMENT, value); }
void CReverb::SetVolume(f32 value) { setProperty(Properties, listener, dx6::DSPROPERTY_EAX_VOLUME, value); }
void CReverb::SetDecayTime(f32 value) { setProperty(Properties, listener, dx6::DSPROPERTY_EAX_DECAYTIME, value); }
void CReverb::SetDamping(f32 value) { setProperty(Properties, listener, dx6::DSPROPERTY_EAX_DAMPING, value); }

void CReverb::SetPreset(ulong environment, f32 volume, f32 decay, f32 damping)
{
    EAX_REVERBPROPERTIES preset {static_cast<u32>(environment), volume, decay, damping};
    SetPreset(&preset);
}

void CReverb::SetPreset(EAX_REVERBPROPERTIES* preset)
{
    if (preset) setProperty(Properties, listener, dx6::DSPROPERTY_EAX_ALL, *preset);
}

ulong CReverb::GetEnvironment() { return getProperty(Properties, listener, dx6::DSPROPERTY_EAX_ENVIRONMENT, 0ul); }
f32 CReverb::GetVolume() { return getProperty(Properties, listener, dx6::DSPROPERTY_EAX_VOLUME, missingValue); }
f32 CReverb::GetDecayTime() { return getProperty(Properties, listener, dx6::DSPROPERTY_EAX_DECAYTIME, missingValue); }
f32 CReverb::GetDamping() { return getProperty(Properties, listener, dx6::DSPROPERTY_EAX_DAMPING, missingValue); }

void CReverb::GetAll(EAX_REVERBPROPERTIES* preset)
{
    if (preset) readProperty(Properties, listener, dx6::DSPROPERTY_EAX_ALL, *preset);
}

CReverbBuffer::CReverbBuffer(IDirectSound3DBuffer* buffer) : Properties(acquire(buffer))
{
    if (!QueryProperty(dx6::DSPROPERTY_EAXBUFFER_ALL) || !QueryProperty(dx6::DSPROPERTY_EAXBUFFER_REVERBMIX))
        release(Properties);
}

CReverbBuffer::~CReverbBuffer() { release(Properties); }
i32 CReverbBuffer::QueryProperty(ulong id) { return supported(Properties, secondary, id); }
i32 CReverbBuffer::PropertySetOk() { return Properties != nullptr; }

void CReverbBuffer::SetReverbMix(f32 mix)
{
    setProperty(Properties, secondary, dx6::DSPROPERTY_EAXBUFFER_REVERBMIX, mix);
}

f32 CReverbBuffer::GetReverbMix()
{
    return getProperty(Properties, secondary, dx6::DSPROPERTY_EAXBUFFER_REVERBMIX, missingValue);
}
"""
