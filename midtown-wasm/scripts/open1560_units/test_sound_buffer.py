"""Native isolated checks of Open1560 SoundObj, without an audio device."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_manager, sound, sound_buffer
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import audio_manager, sound, sound_buffer
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "sound_buffer"


class SoundBufferTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "sound buffer assembly"):
            sound_buffer.generate("")
        for _, patch in sound.PORTS.values():
            with self.assertRaisesRegex(ValueError, "sound field"):
                patch("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and C++")
    def test_buffer(self):
        source = sound_buffer.generate((CODE / "game.asm").read_text())
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            stage = Path(tmp)
            ports = {**sound.PORTS, "mmaudio/dsglobal.h": audio_manager.PORTS["mmaudio/dsglobal.h"]}
            ports["data7/callback.h"] = (
                "d1c028ce6e6301853f010b477084fc8f9778abd5050da6ae284c1f158aabd18f",
                lambda text: text.replace("#else\n#    error This optimisation might not be valid",
                                          "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))
            ports["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda text: text.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;"))
            for name, (digest, patch) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                (stage / name).parent.mkdir(exist_ok=True)
                (stage / name).write_text(patch(raw.decode()))
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-DARTS_STANDALONE",
                        "-D__wasm__", "-DARTS_TARGET_BUILD=1560", "-include", "cstring", "-include", "cfloat",
                        "-include", str(CODE / "arts_pch.h"), "-I" + str(stage), "-I" + str(CODE),
                        "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                        "-I" + str(CODE / "data7"),
                        "-I" + str(Path(audio_manager.__file__).resolve().parents[2] / "games/midtown-madness/port"),
                        "-ffunction-sections", "-fdata-sections", "-x", "c++", "-"]
            opts = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=45)
            subprocess.run([*compiler, "-c", "-o", "sound_buffer.o"], input=source, **opts)
            if shutil.which("nm"):
                symbols = subprocess.run(["nm", "-uC", "sound_buffer.o"], capture_output=True, **opts).stdout
                for requirement in ("SoundObj::DSLoadSoundBuffer(char const*", "SoundObj::DSLoadSoundBuffer(unsigned short",
                                    "SoundObj::DSFillSoundBuffer(", "AudManager::CheckPriority(",
                                    "CReverbBuffer::PropertySetOk()", "CReverb::PropertySetOk()"):
                    self.assertIn(requirement, symbols)

            # Keep real class layout and code, separating the two unreachable
            # EAX destructors. The fixture never constructs a transport.
            probe = source.replace("delete ListenerEAX;", "assert(!ListenerEAX);")
            probe = probe.replace("delete SecondaryEAX;", "assert(!SecondaryEAX);")
            probe = probe.replace("ARTSPTR ? ARTSPTR->GetUpdateDelta() : 0.0f", "tick")
            probe = probe.replace("namespace {", """#include <cassert>
static f32 tick {};
#define Errorf(...) std::abort()
#define Displayf(...) std::abort()
namespace {""", 1)
            subprocess.run([*compiler, "-Wl,--gc-sections", "-o", "check"], input=probe + CHECKS, **opts)
            subprocess.run([str(stage / "check")], cwd=tmp, check=True, timeout=5)


CHECKS = r"""
int main()
{
    SoundObj sound;
    assert(!sound.Buffer && !sound.Buffer3D && sound.Info && sound.ResourceId == -1);
    assert(!sound.IsPlaying(0) && !sound.ReadyOneShotLayerBuf() && sound.AllOneShotLayersPlaying());
    assert(!sound.Stop() && !sound.Effects && sound.LastVolume == -1 && sound.LastPitch == -1);
    assert(panUnits(-1) == -10000 && panUnits(0.5) == 5000 && panUnits(2) == 10000);
    assert(volumeUnits(-1) == -10000 && volumeUnits(0.75) == -2500 && volumeUnits(2) == 0);
    assert(limitRate(-1) == 100 && limitRate(22050) == 22050 && limitRate(200000) == 100000);
    assert(limitRate(std::numeric_limits<double>::quiet_NaN()) == 100);

    // 16-bit stereo synthetic PCM, with a padded chunk before fmt.
    u8 wave[] = {
        'R','I','F','F', 54,0,0,0, 'W','A','V','E',
        'J','U','N','K', 1,0,0,0, 7,0,
        'f','m','t',' ', 16,0,0,0, 1,0, 2,0, 0x22,0x56,0,0,
        0x88,0x58,0x01,0, 4,0, 16,0,
        'd','a','t','a', 8,0,0,0, 0,128,255,255,0,0,255,127
    };
    tWAVEFORMATEX* format {};
    u8* pcm {};
    ulong count {};
    assert(sound.DSParseWaveResource(wave, &format, &pcm, &count));
    assert(reinterpret_cast<u8*>(format) == wave + 30 && pcm == wave + 54 && count == 8);
    for (usize length = 0; length < sizeof(wave); ++length)
    {
        assert(!readWave(wave, length, &format, &pcm, &count));
        assert(!format && !pcm && !count);
    }
    wave[50] = 250;
    assert(!sound.DSParseWaveResource(wave, &format, &pcm, &count));
    wave[50] = 8;
    assert(sound.DSParseWaveResource(wave, &format, &pcm, &count));
    sound.Samples = pcm;
    sound.Info->Format = reinterpret_cast<u8*>(format);
    sound.Info->Bytes = count;
    sound.ConvertTo8Bit();
    assert(sound.Info->Bytes == 4 && soundWord(wave + 38) == 44100 && wave[42] == 2 && wave[44] == 8);
    assert(pcm[0] == 0 && pcm[1] == 127 && pcm[2] == 128 && pcm[3] == 255);
    sound.ConvertTo8Bit();
    assert(sound.Info->Bytes == 4);

    sound.SetDelayTime(-1);
    assert(!sound.Capacity);
    sound.SetDelayTime(0);
    assert(sound.Capacity == 1 && sound.LastPlay == -1);
    enqueue(sound.Plays, sound.LastPlay, sound.Capacity, SoundObj::EchoStep {1, 0});
    enqueue(sound.Plays, sound.LastPlay, sound.Capacity, SoundObj::EchoStep {3, 0});
    i32 observed = 0;
    auto capture = [&](SoundObj::EchoStep step) { observed += step.Value; return true; };
    processEcho(sound.Plays, sound.LastPlay, sound.Delay, capture);
    assert(observed == 3 && sound.LastPlay == -1);
    sound.Effects = echo;
    sound.DisableEffect(echo);
    assert(!sound.Capacity && !sound.Plays && !sound.Stops && !sound.Pitches && !sound.Volumes);

    sound.SetDelayTime(0.5f);
    assert(sound.Capacity == 90);
    tick = 0.25f;
    enqueue(sound.Volumes, sound.LastVolume, sound.Capacity, SoundObj::EchoStep {-20, 0});
    processEcho(sound.Volumes, sound.LastVolume, sound.Delay, capture);
    assert(observed == 3 && sound.LastVolume == 0);
    enqueue(sound.Volumes, sound.LastVolume, sound.Capacity, SoundObj::EchoStep {-5, 0});
    processEcho(sound.Volumes, sound.LastVolume, sound.Delay, capture);
    assert(observed == -17 && sound.LastVolume == 0 && sound.Volumes[0].Value == -5);
    processEcho(sound.Volumes, sound.LastVolume, sound.Delay, [](SoundObj::EchoStep) { return false; });
    assert(sound.LastVolume == 0);
    processEcho(sound.Volumes, sound.LastVolume, sound.Delay, capture);
    assert(observed == -22 && sound.LastVolume == -1);
    for (i32 i = 0; i < sound.Capacity; ++i)
        enqueue(sound.Stops, sound.LastStop, sound.Capacity, 0.0f);
    tick = 1;
    i32 calls = 0;
    processEcho(sound.Stops, sound.LastStop, sound.Delay, [&](f32) { ++calls; return true; });
    assert(calls == 1 && sound.LastStop == -1 && sound.Stops[0] == 0.0f);
    sound.UpdateSeconds();
    assert(sound.Seconds == 1);
    sound.DeallocateEffects();
    sound.DeallocateEffects();
    assert(!sound.Capacity && !sound.LayerCount);
    sound.SetDelayTime(1e10f);
    assert(sound.Capacity == 32767);
    sound.SetDelayTime(0.5f);
    assert(sound.Capacity == 32767);
    SoundObj owned;
    owned.FromFile = 1;
    owned.Info->Format = new u8[18] {};
    owned.Samples = new u8[8] {};
}
"""
