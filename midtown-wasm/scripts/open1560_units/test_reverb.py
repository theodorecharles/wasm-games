"""Offline, synthetic 32-bit property traffic checks for Open1560 reverb."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import reverb
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import reverb
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
VENDOR = ENGINE_ROOT / "vendor"
SCRATCH = TEST_ROOT / "reverb"


class ReverbTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "reverb assembly"):
            reverb.generate("")
        for _, patch in reverb.PORTS.values():
            with self.assertRaisesRegex(ValueError, "reverb layout"):
                patch("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and C++")
    def test_reverb(self):
        source = reverb.generate((CODE / "game.asm").read_text())
        vendor = VENDOR / "dx6/include"
        self.assertEqual(sha256((vendor / "eax.h").read_bytes()).hexdigest(),
                         "bd3459166e6e19656a073595383195755683aea6de86f48c32d8f99293da067f")
        sound = (vendor / "dsound.h").read_bytes()
        self.assertEqual(sha256(sound).hexdigest(),
                         "4cc7967da0f26e62b5dae9d6510e2dd66b57aed755ef2feb5474f385fe3e64da")
        # Compile the pinned IKsPropertySet declarations in C-interface
        # form and compare every slot against the translation unit.
        dsound = sound.decode("latin-1")
        start = dsound.index("#define KSPROPERTY_SUPPORT_GET")
        ks = dsound[start:dsound.index("};", start) + 2]
        fixture = CHECKS.replace("// DX6 interface", ks)
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            stage = Path(tmp)
            for name, (digest, patch) in reverb.PORTS.items():
                data = (CODE / name).read_bytes()
                self.assertEqual(sha256(data).hexdigest(), digest)
                (stage / name).parent.mkdir(exist_ok=True)
                (stage / name).write_text(patch(data.decode()))
            port = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"
            compiler = ["c++", "-std=c++17", "-m32", "-DARTS_STANDALONE", "-D__wasm__",
                        "-DARTS_TARGET_BUILD=1560", "-include", "cstring", "-include", "cfloat",
                        "-include", str(CODE / "arts_pch.h"), "-I" + str(stage), "-I" + str(CODE),
                        "-I" + str(VENDOR / "hedley"), "-I" + str(VENDOR / "mem"), "-I" + str(VENDOR),
                        "-I" + str(port), "-x", "c++", "-"]
            opts = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=45)
            subprocess.run([*compiler, "-c", "-o", "reverb.o"], input=source, **opts)
            subprocess.run([*compiler, "-o", "check"], input=source + fixture, **opts)
            subprocess.run([str(stage / "check")], cwd=tmp, check=True, timeout=5)


CHECKS = r"""
#include <cassert>
#include <type_traits>

namespace fixture {
using REFGUID = const GUID*;
using REFIID = const GUID*;
using ULONG = ulong;
using PULONG = ulong*;
using LPVOID = void*;
#define DEFINE_GUID(name, a, b, c, ...) constexpr GUID name {a, b, c, {__VA_ARGS__}}
#define DECLARE_INTERFACE_(name, base) struct VendorMethods
#define STDMETHOD(name) long (ARTS_STDCALL *name)
#define STDMETHOD_(result, name) result (ARTS_STDCALL *name)
#define THIS_ IKsPropertySet*,
#define THIS IKsPropertySet*
#define PURE
// DX6 interface
#undef PURE
#undef THIS
#undef THIS_
#undef STDMETHOD_
#undef STDMETHOD
#undef DECLARE_INTERFACE_
#undef DEFINE_GUID
#undef INTERFACE
#define CHECK_SLOT(name) static_assert(offsetof(PropertyMethods, name) == offsetof(VendorMethods, name) && \
    std::is_same_v<decltype(PropertyMethods::name), decltype(VendorMethods::name)>)
CHECK_SLOT(QueryInterface);
CHECK_SLOT(AddRef);
CHECK_SLOT(Release);
CHECK_SLOT(Get);
CHECK_SLOT(Set);
CHECK_SLOT(QuerySupport);
#undef CHECK_SLOT
static_assert(readWrite == (KSPROPERTY_SUPPORT_GET | KSPROPERTY_SUPPORT_SET));
static_assert(sizeof(PropertyMethods) == sizeof(VendorMethods));
} // namespace fixture

// Record property calls in memory only. No real endpoint is opened.
struct IKsPropertySet
{
    const PropertyMethods* Table;
    const GUID& Group;
    EAX_REVERBPROPERTIES Values {};
    f32 Mix {};
    ulong Queries {}, Gets {}, Sets {}, Releases {};
    ulong Unsupported {~0ul}, Mask {3};
    long SupportStatus {}, ReadStatus {};
    bool Truncate {};
};
struct IDirectSound3DBuffer
{
    const SpatialQuery* Table;
    IKsPropertySet* Result;
    long Status {};
    ulong Calls {};
};

namespace fixture {
long ARTS_STDCALL query(IDirectSound3DBuffer* buffer, const GUID* id, void** out)
{
    assert(!std::memcmp(id, &IID_IKsPropertySet, sizeof(GUID)) && out);
    ++buffer->Calls;
    *out = buffer->Result;
    return buffer->Status;
}
ulong ARTS_STDCALL close(IKsPropertySet* props)
{
    assert(!props->Releases);
    ++props->Releases;
    return 0;
}
long ARTS_STDCALL support(IKsPropertySet* props, const GUID* group, ulong selector, ulong* flags)
{
    assert(!props->Releases && flags && !*flags && !std::memcmp(group, &props->Group, sizeof(GUID)));
    assert(selector == props->Queries++);
    *flags = selector == props->Unsupported ? props->Mask : 7;
    return selector == props->Unsupported ? props->SupportStatus : 1;
}
void* target(IKsPropertySet* props, const GUID* group, ulong selector, ulong bytes)
{
    assert(!props->Releases && !std::memcmp(group, &props->Group, sizeof(GUID)));
    assert(bytes == (selector ? 4 : 16));
    if (group->Data1 == 0x4a4e6fc0)
    {
        assert(selector == 1);
        return &props->Mix;
    }
    assert(group->Data1 == 0x4a4e6fc1);
    switch (selector)
    {
        case 0: return &props->Values;
        case 1: return &props->Values.environment;
        case 2: return &props->Values.fVolume;
        case 3: return &props->Values.fDecayTime_sec;
        case 4: return &props->Values.fDamping;
        default: std::abort();
    }
}
long ARTS_STDCALL get(IKsPropertySet* props, const GUID* group, ulong selector, void* instance, ulong instanceBytes,
    void* data, ulong bytes, ulong* returned)
{
    assert(!instance && !instanceBytes && data && returned);
    ++props->Gets;
    std::memcpy(data, target(props, group, selector, bytes), bytes);
    *returned = props->Truncate ? bytes - 1 : bytes;
    return props->ReadStatus;
}
long ARTS_STDCALL set(IKsPropertySet* props, const GUID* group, ulong selector, void* instance, ulong instanceBytes,
    void* data, ulong bytes)
{
    assert(!instance && !instanceBytes && data);
    ++props->Sets;
    std::memcpy(target(props, group, selector, bytes), data, bytes);
    return 0;
}
constexpr PropertyMethods propertyTable {nullptr, nullptr, &close, &get, &set, &support};
constexpr SpatialQuery spatialQuery = &query;

bool missing(f32 value)
{
    u32 bits;
    std::memcpy(&bits, &value, sizeof(bits));
    return bits == 0xf149f2ca; // exact dword in the original 32-bit getters
}

template<typename Control>
void rejected(const GUID& group, ulong count)
{
    Control withoutBuffer(nullptr);
    assert(!withoutBuffer.PropertySetOk());

    IKsPropertySet unavailable {&propertyTable, group};
    IDirectSound3DBuffer buffer {&spatialQuery, &unavailable, -1};
    {
        Control failed(&buffer);
        assert(!failed.PropertySetOk());
        buffer.Result = nullptr;
        buffer.Status = 0;
        Control absent(&buffer);
        assert(!absent.PropertySetOk());
    }
    assert(buffer.Calls == 2 && !unavailable.Queries && !unavailable.Releases);
    for (ulong slot = 0; slot < count; ++slot)
    {
        for (ulong mask = 0; mask <= 3; ++mask)
        {
            IKsPropertySet props {&propertyTable, group};
            props.Unsupported = slot;
            props.Mask = mask;
            props.SupportStatus = mask == 3 ? -1 : 0;
            buffer.Result = &props;
            {
                Control partial(&buffer);
                assert(!partial.PropertySetOk());
                assert(props.Queries == slot + 1 && props.Releases == 1);
            }
            assert(props.Releases == 1 && !props.Sets && !props.Gets);
        }
    }
}
} // namespace fixture

int main()
{
    using namespace fixture;
    rejected<CReverb>(dx6::DSPROPSETID_EAX_ReverbProperties, 5);
    rejected<CReverbBuffer>(dx6::DSPROPSETID_EAXBUFFER_ReverbProperties, 2);
    IKsPropertySet room {&propertyTable, dx6::DSPROPSETID_EAX_ReverbProperties};
    IDirectSound3DBuffer buffer {&spatialQuery, &room, 1};
    EAX_REVERBPROPERTIES result;
    {
        CReverb control(&buffer);
        assert(control.PropertySetOk() && room.Queries == 5 && buffer.Calls == 1);
        control.SetPreset(16, 0.25f, 3.0f, 0.5f);
        assert(room.Sets == 1 && room.Values.environment == 16 && room.Values.fVolume == 0.25f &&
               room.Values.fDecayTime_sec == 3.0f && room.Values.fDamping == 0.5f);
        control.GetAll(&result);
        assert(!std::memcmp(&result, &room.Values, sizeof(result)));
        control.SetEnvironment(7);
        control.SetVolume(0.125f);
        control.SetDecayTime(1.5f);
        control.SetDamping(1.25f);
        assert(room.Values.environment == 7 && room.Values.fVolume == 0.125f &&
               room.Values.fDecayTime_sec == 1.5f && room.Values.fDamping == 1.25f);
        assert(control.GetEnvironment() == 7 && control.GetVolume() == 0.125f &&
               control.GetDecayTime() == 1.5f && control.GetDamping() == 1.25f);
        control.SetPreset(&result);
        control.SetPreset(nullptr);
        control.GetAll(nullptr);
        assert(room.Sets == 6 && room.Gets == 5 && !room.Releases);
        assert(!std::memcmp(&result, &room.Values, sizeof(result)));
        room.ReadStatus = -1;
        result.environment = 22;
        control.GetAll(&result);
        assert(result.environment == 22 && control.GetEnvironment() == 0 && missing(control.GetVolume()));
        room.ReadStatus = 0;
        room.Truncate = true;
        control.GetAll(&result);
        assert(result.environment == 22 && missing(control.GetDecayTime()) && missing(control.GetDamping()));
    }
    assert(room.Releases == 1);
    IKsPropertySet source {&propertyTable, dx6::DSPROPSETID_EAXBUFFER_ReverbProperties};
    buffer.Result = &source;
    {
        CReverbBuffer control(&buffer);
        assert(control.PropertySetOk() && source.Queries == 2);
        control.SetReverbMix(0.75f);
        assert(control.GetReverbMix() == 0.75f && source.Mix == 0.75f);
        control.SetReverbMix(EAX_REVERBMIX_USEDISTANCE);
        assert(control.GetReverbMix() == -1.0f && source.Mix == -1.0f);
        source.ReadStatus = -1;
        assert(missing(control.GetReverbMix()) && source.Sets == 2 && source.Gets == 3);
    }
    assert(source.Releases == 1 && room.Releases == 1);
    CReverb inactive(nullptr);
    inactive.SetPreset(&result);
    inactive.GetAll(&result);
    assert(result.environment == 22 && !inactive.GetEnvironment() && missing(inactive.GetDamping()));
    CReverbBuffer disabled(nullptr);
    disabled.SetReverbMix(0.3f);
    assert(missing(disabled.GetReverbMix()));
}
"""
