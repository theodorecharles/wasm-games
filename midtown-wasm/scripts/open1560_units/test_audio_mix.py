"""Isolated checks for the Open1560 wave controls. No device, media or browser."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_mix, audio_options, interface, sound
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import audio_mix, audio_options, interface, sound
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class MixerTests(unittest.TestCase):
    def test_unknown_layout(self):
        with self.assertRaises(ValueError):
            audio_mix.generate("")
        for name, (_, transform) in audio_mix.PORTS.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless(ASM.is_file(), "requires original source")
    def test_boundaries(self):
        managers = audio_mix.generate(ASM.read_text())
        source = (CODE / "mmaudio/mixer.cpp").read_text()
        mixer = audio_mix.PORTS["mmaudio/mixer.cpp"][1](source)
        window = "LRESULT MixerCTL::WindowProc("
        self.assertEqual(source[source.index(window):], mixer[mixer.index(window):])
        for forbidden in ("<mmsystem.h>", "::AssignCD", "::GetCD", "mixerOpen(",
                          "mixerSetControlDetails(", "audio::open(", "audio::close("):
            self.assertNotIn(forbidden, mixer + managers)
        for method in ("AssignMixerBalance", "AssignMixerVolume", "GetMixerBalance"):
            self.assertEqual(mixer.count("MixerCTL::" + method + "("), 1)
        self.assertIn("if (component == opticalLine)\n        return noDriver;", mixer)
        for path, (digest, transform) in audio_mix.PORTS.items():
            raw = (CODE / path).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), digest)
            with self.assertRaises(ValueError):
                transform(transform(raw.decode()))

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires original source and multilib")
    def test_wave_and_records(self):
        managers = audio_mix.generate(ASM.read_text())
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            patches = dict(audio_mix.PORTS)
            for module, name in ((audio_options, "eventq7/dispatchable.h"), (sound, "mmaudio/sound.h"),
                                 (interface, "mmwidget/manager.h")):
                patches[name] = module.PORTS[name]
            for name, (digest, patch) in patches.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                (stage / name).unlink(missing_ok=True)
                (stage / name).write_text(patch(raw.decode()))
            header = (CODE / "mmaudio/manager.h").read_text().replace(
                "#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;").replace(
                "AudSound** Streams;", "AudStream** Streams;")
            (stage / "mmaudio/manager.h").unlink()
            (stage / "mmaudio/manager.h").write_text(header)
            cmd = ["nice", "-n", "15", "c++", "-m32", "-std=c++17", "-Wno-invalid-offsetof",
                   "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                   "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                   "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                   "-I" + str(ENGINE_ROOT / "vendor/mem")]
            opts = dict(cwd=tmp, check=True, timeout=30, text=True, env=dict(os.environ, TMPDIR=tmp))
            subprocess.run(cmd + ["-fsyntax-only", *audio_mix.SOURCES, "-x", "c++", "-"], input=managers, **opts)
            # Use the actual MixerCTL implementation and layout, with recording
            # stand-ins for the bridge, manager lookup and one-shot callback.
            probe = HOST + managers[managers.index("void AudManager::AssignWaveVolume"):] + CHECKS
            subprocess.run(cmd + ["-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                  "-x", "c++", "-", "-o", "probe"], input=probe, **opts)
            subprocess.run([str(stage / "probe")], cwd=tmp, check=True, timeout=5)


HOST = r"""
#include "mmaudio/mixer.cpp"
#include <cassert>
#include <limits>

static_assert(sizeof(MixerCTL) == 0x38);
static int displays, errors;
void Displayf(const char*, ...) { ++displays; }
void Errorf(const char*, ...) { ++errors; }
MetaClass* Base::GetClass() { return nullptr; }
const char* Base::GetTypeNameV() { return "Base"; }
void Base::BeforeSave() {}
void Base::AfterLoad() {}

namespace mm1::audio {
bool online, rejectVolume, rejectPan;
int gain, pan, gainWrites, panWrites;
bool ready() { return online; }
bool setMasterVolume(int value)
{
    assert(online && -10000 <= value && value <= 0);
    ++gainWrites;
    gain = value;
    return !rejectVolume;
}
bool setMasterPan(int value)
{
    assert(online && -10000 <= value && value <= 10000);
    ++panWrites;
    pan = value;
    return !rejectPan;
}
}

struct AudManager {
    MixerCTL* mixer {};
    MixerCTL* GetMixerPtr() { return mixer; }
    void AssignWaveVolume(f32);
    void AssignWaveBalance(f32);
};

struct AudSound {
    int ActiveSound {}, plays {};
    void PlayOnce(f32 volume, f32 pitch)
    {
        assert(ActiveSound == 6 && volume == -1.0f && pitch == -1.0f);
        ++plays;
    }
};
struct MenuManager {
    AudSound* ui_sounds_ {};
    void PlayRecordsSound();
};
"""


CHECKS = r"""
int main()
{
    using namespace mm1::audio;
    AudManager manager;
    manager.AssignWaveVolume(0.1f);
    manager.AssignWaveBalance(1.0f);
    MixerCTL mixer(nullptr);
    manager.mixer = &mixer;
    assert(mixer.GetWaveVolume() == 1 && mixer.GetWaveBalance() == 0);
    mixer.SetDeviceNum(0);
    mixer.SetDeviceNum(32);
    assert(displays == 2);
    manager.AssignWaveVolume(0.25f);
    manager.AssignWaveBalance(-0.5f);
    assert(mixer.Init() != 0 && !gainWrites && !panWrites);

    online = true;
    assert(mixer.Init() == 0 && gain == -1204 && pan == -602);
    assert(gainWrites == 1 && panWrites == 1);
    manager.AssignWaveBalance(0.5f);
    assert(pan == 602 && gainWrites == 1);
    manager.AssignWaveVolume(0.1f);
    assert(gain == -2000 && panWrites == 2);
    manager.AssignWaveVolume(-2);
    manager.AssignWaveBalance(-2);
    assert(gain == -10000 && pan == -10000);
    assert(mixer.GetWaveVolume() == 0 && mixer.GetWaveBalance() == -1);
    manager.AssignWaveVolume(3);
    manager.AssignWaveBalance(2);
    assert(gain == 0 && pan == 10000);
    assert(mixer.GetWaveVolume() == 1 && mixer.GetWaveBalance() == 1);
    manager.AssignWaveVolume(0.000001f);
    manager.AssignWaveBalance(0);
    assert(gain == -10000 && pan == 0);

    // Sweep the full linear slider ranges. The master must preserve the
    // louder channel while attenuating only the other, within dB rounding.
    for (int i = 0; i <= 256; ++i)
    {
        const float level = i / 256.0f;
        const float balance = 2 * level - 1;
        manager.AssignWaveVolume(level);
        manager.AssignWaveBalance(balance);
        auto amplitude = [](int db) { return db == -10000 ? 0.0 : std::pow(10.0, db / 2000.0); };
        const double left = amplitude(gain) * amplitude(-std::max(pan, 0));
        const double right = amplitude(gain) * amplitude(std::min(pan, 0));
        assert(std::abs(left - level * (1 - std::max(balance, 0.0f))) < 0.0012);
        assert(std::abs(right - level * (1 + std::min(balance, 0.0f))) < 0.0012);
    }

    online = false;
    manager.AssignWaveVolume(0.5f);
    manager.AssignWaveBalance(0.75f);
    online = true;
    const int oldGainWrites = gainWrites, oldPanWrites = panWrites;
    manager.AssignWaveVolume(std::numeric_limits<float>::infinity());
    manager.AssignWaveBalance(std::numeric_limits<float>::quiet_NaN());
    assert(gainWrites == oldGainWrites && panWrites == oldPanWrites);
    assert(mixer.GetWaveVolume() == 0.5f && mixer.GetWaveBalance() == 0.75f);
    rejectVolume = true;
    assert(mixer.Init() != 0 && gain == -602 && pan == 1204);
    assert(gainWrites == oldGainWrites + 1 && panWrites == oldPanWrites + 1);
    manager.AssignWaveVolume(1);
    rejectVolume = false;
    rejectPan = true;
    assert(mixer.Init() != 0);
    manager.AssignWaveBalance(0);
    assert(errors == 2);
    rejectPan = false;
    assert(mixer.Init() == 0 && gain == 0 && pan == 0);

    const int beforeGain = gainWrites, beforePan = panWrites;
    assert(mixer.AssignMixerVolume(0.1f, 0x1005) == 6);
    assert(mixer.AssignMixerBalance(-1, 0x1005) == 6);
    assert(mixer.GetMixerBalance(0x1005) == 6);
    assert(mixer.AssignMixerVolume(.25f, 0x1001) == 8);
    assert(mixer.AssignMixerBalance(std::numeric_limits<float>::quiet_NaN(), 0x1008) == 11);
    online = false;
    assert(mixer.AssignMixerVolume(.25f, 0x1008) == 6);
    assert(mixer.AssignMixerBalance(.5f, 0x1008) == 6);
    assert(gainWrites == beforeGain && panWrites == beforePan);
    online = true;
    assert(!mixer.AssignMixerVolume(.25f, 0x1008) && gain == -1204);
    assert(!mixer.AssignMixerBalance(-.5f, 0x1008) && pan == -602);
    rejectVolume = rejectPan = true;
    assert(mixer.AssignMixerVolume(.5f, 0x1008) == 1);
    assert(mixer.AssignMixerBalance(0, 0x1008) == 1);
    assert(mixer.GetMixerBalance(0x1008) == -.5f && mixer.GetWaveVolume() == .25f);
    rejectVolume = rejectPan = false;

    MenuManager menu;
    menu.PlayRecordsSound();
    AudSound bank;
    menu.ui_sounds_ = &bank;
    menu.PlayRecordsSound();
    bank.ActiveSound = 2;
    menu.PlayRecordsSound();
    assert(bank.plays == 2);
}
"""


if __name__ == "__main__":
    unittest.main()
