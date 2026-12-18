"""Exercise the default browser output and verify optical APIs stay external."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_device, audio_reinit, audio_manager, audio_mix, audio_options
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import audio_device, audio_reinit, audio_manager, audio_mix, audio_options
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class DeviceTests(unittest.TestCase):
    def test_guard(self):
        with self.assertRaises(ValueError):
            audio_device.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires source and multilib")
    def test_methods(self):
        source = audio_device.generate(ASM.read_text())
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            patches = {**audio_manager.PORTS, **audio_mix.PORTS, **audio_reinit.PORTS,
                       "eventq7/dispatchable.h": audio_options.PORTS["eventq7/dispatchable.h"]}
            for name, (digest, transform) in patches.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                (stage / name).unlink(missing_ok=True)
                (stage / name).write_text(transform(raw.decode()))
            args = ["c++", "-m32", "-std=c++17", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                    "-D__wasm__", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                    "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                    "-I" + str(ENGINE_ROOT / "vendor/mem")]
            run = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), check=True, text=True, timeout=20)
            subprocess.run(args + ["-c", "-x", "c++", "-", "-o", "device.o"], input=source, **run)
            imports = subprocess.run(["nm", "-C", "-u", "device.o"], stdout=subprocess.PIPE, **run).stdout
            for required in ("CDMan::CDMan(", "CDMan::Init(", "CDMan::~CDMan(", "mm1::audio::open(",
                             "mm1::audio::setStereo(", "MixerCTL::Init(", "mm1::createListener("):
                self.assertIn(required, imports)
            # Only the non-optical, device-independent setup functions run
            # here. The recording listener exposes the real ABI slots.
            setup = source[source.index("// A single AudioContext"):source.index("i32 DSGlobal::Init(")]
            subprocess.run(args + ["-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                   "-x", "c++", "-", "-o", "setup"], input=PRE + setup + CHECKS, **run)
            subprocess.run([str(stage / "setup")], **run)


PRE = r"""
#include "web_audio.h"
#include "web_spatial.h"
#include <cassert>

struct DSDeviceDesc {char* pszDeviceDesc;};
struct DSGlobal {
    i32 field_18 {}, NumDevices {}, Flags {}, HasDSBuffer {};
    DSDeviceDesc* DevicesList {};
    DSDeviceDesc* SelectedDevice {};
    DSDeviceDesc** DevicesArray {};
    void ClearDSDeviceList();
    i32 EnumDSDevices();
    b32 InitPrimarySoundBuffer(ulong, u8, char*);
    i32 Init3DListener(f32,f32,f32,f32,f32);
};

static bool available, stereoOn;
static int calls, releases, failure, warnings;
void Warningf(const char*, ...) { ++warnings; }
bool mm1::audio::ready() {return available;}
bool mm1::audio::setStereo(bool stereo) {stereoOn = stereo; return available;}

static mm1::spatial::ListenerMethods controls {};
static IDirectSound3DListener listener {&controls};
IDirectSound3DListener* mm1::createListener(IDirectSoundBuffer* owner)
{
    assert(!owner);
    return &listener;
}
std::uint32_t mm1::releaseListener(IDirectSound3DListener* value)
{
    assert(value == &listener);
    ++releases;
    return 0;
}
"""

CHECKS = r"""
int main()
{
    DSGlobal device;
    assert(device.EnumDSDevices() < 0 && !device.NumDevices);
    assert(!device.Init3DListener(1,2,3,1,0));
    available = true;
    controls.SetPosition = [](IDirectSound3DListener* p, f32 x, f32 y, f32 z, u32 when) -> i32 {
        assert(p == &listener && x == 1 && y == 2 && z == 3 && when == 1);
        return ++calls == failure;
    };
    controls.SetDopplerFactor = [](IDirectSound3DListener*, f32 d, u32 when) -> i32 {
        assert(d == 1 && when == 1);
        return ++calls == failure;
    };
    controls.SetRolloffFactor = [](IDirectSound3DListener*, f32 r, u32 when) -> i32 {
        assert(!r && when == 1);
        return ++calls == failure;
    };
    controls.CommitDeferredSettings = [](IDirectSound3DListener*) -> i32 { return ++calls == failure; };
    for (int i = 0; i < 48; ++i)
    {
        assert(!device.EnumDSDevices() && device.NumDevices == 1);
        char missing[] = "old preference";
        assert(!device.InitPrimarySoundBuffer(0,1,nullptr));
        device.HasDSBuffer = device.InitPrimarySoundBuffer(22050, i & 1, missing);
        assert(device.HasDSBuffer && stereoOn == bool(i & 1) && device.Flags == 3);
        assert(!strcmp(device.SelectedDevice->pszDeviceDesc,"Default Web Audio"));
        assert(warnings == i + 1);
        failure = calls = 0;
        assert(device.Init3DListener(1,2,3,1,0) && calls == 4 && device.field_18);
        failure = (i % 4) + 1;
        calls = 0;
        assert(!device.Init3DListener(1,2,3,1,0) && calls == failure);
        assert(!device.field_18 && releases == i + 1);
        device.ClearDSDeviceList();
        device.ClearDSDeviceList();
        assert(!device.SelectedDevice && !device.DevicesList && !device.DevicesArray);
    }
}
"""

if __name__ == "__main__":
    unittest.main()
