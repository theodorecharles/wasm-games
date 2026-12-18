"""Isolated 32-bit host checks for surface and collision sounds. No audio backend."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_fields, car_audio, startup, surface_audio, weather_audio
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import audio_fields, car_audio, startup, surface_audio, weather_audio
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class SurfaceAudioTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            surface_audio.generate("")
        for _, transform in car_audio.PORTS.values():
            with self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned checkout and C++")
    def test_surface_audio(self):
        source = surface_audio.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            impact = "mmcar/opponentimpactaudio.h"
            ports = {**audio_fields.PORTS, **car_audio.PORTS, impact: startup.PORTS[impact],
                     "mmcar/surfaceaudioinfo.h": weather_audio.PORTS["mmcar/surfaceaudioinfo.h"]}
            ports["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;"))
            for path, (digest, transform) in ports.items():
                data = (CODE / path).read_bytes()
                self.assertEqual(sha256(data).hexdigest(), digest)
                target = stage / path
                private = target.with_suffix(".private")
                with private.open("x") as handle:
                    handle.write(transform(data.decode()))
                private.replace(target)
            compiler = ["c++", "-std=c++17", "-m32", "-Wno-invalid-offsetof", "-ffp-contract=off",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem")]
            options = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=25)
            subprocess.run(compiler + ["-x", "c++", "-c", "-", "-o", "surface.o"], input=source, **options)
            self.assertEqual(source.count("static char wave"), 20)
            if shutil.which("nm"):
                symbols = subprocess.check_output(["nm", "-C", "surface.o"], cwd=tmp, text=True)
                for name in ("mmImpactAudio", "mmOpponentImpactAudio", "mmOpponentSurfaceAudio"):
                    self.assertIn(f" T {name}::{name}(", symbols)
                self.assertIn(" T mmWheel::GetSurfaceSound()", symbols)
                self.assertIn(" U AudSound::SetVolume(float, int)", symbols)
                self.assertIn(" U mmImpactAudio::PlayCar(float)", symbols)
            fixture = "\n".join((
                RECORDER, weather_audio.SURFACES,
                "void mmImpactAudio::PlayCar(" + (CODE / "mmcar/impactaudio.cpp").read_text().split(
                    "void mmImpactAudio::PlayCar(", 1)[1],
                source[source.index("namespace\n{"):],
                CHECKS,
            ))
            subprocess.run(compiler + ["-x", "c++", "-", "-o", "probe"], input=fixture, **options)
            subprocess.run([str(stage / "probe")], cwd=tmp, check=True, timeout=5)


RECORDER = r"""
#include "vector7/vector3.h"
#include "mmcar/surfaceaudioinfo.h"
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstring>
enum class mmWeather { Sun, Fog, Rain, Snow };
struct { int AudFlags {}; mmWeather Weather {}; } MMSTATE;

struct AudManager {
    static i32 GetDSound3DMask() {return 1;}
    bool IsStereo() const {return true;}
} manager;
AudManager* AudMgr() {return &manager;}
struct AudSoundTrace {
    int live {}, released {}, pulses {};
    const char* last {};
} trace;
class AudSound {
public:
    explicit AudSound(ulong flags = 1, int count = 1, int layer = -1) : flags(flags)
    {
        assert(count == 1 && layer == -1);
        ++trace.live;
    }
    ~AudSound() { --trace.live; ++trace.released; }
    ulong flags;
    char* name {};
    i32 priority {}, effect {}, updates {}, plays {}, loops {}, stops {}, Position {}, field_28 {}, ActiveSound {};
    bool active {}, ready {true}, enabled {};
    f32 volume {}, pan {}, pitch {};
    static ulong Get2DFlags() {return 1;}
    static ulong Get3DFlags() {return 2;}
    static ulong GetFreqChange2DFlags() {return 3;}
    void Load(char* n, i32 index) {assert(index == 0); name = n;}
    void SetVolume(f32 value, i32 i) {assert(i == -1); volume = value;}
    void SetPan(f32 value, i32 i) {assert(i == -1); pan = value;}
    void SetFrequency(f32 value, i32 i) {assert(i == -1); pitch = value;}
    void SetPriority(i32 value) {priority = value;}
    void SetRamp(f32 a, f32 b) {assert(a == 500000 && b == 10000000);}
    i32 GetEffect() {return effect;}
    bool ReadyOneShotLayerBuf() {return ready;}
    bool IsPlaying(i32 index) {assert(index == 0); return active;}
    void PlayOnce(f32 a, f32 b)
    {
        assert(a == -1 && b == -1);
        ++plays;
        ++trace.pulses;
        trace.last = name;
    }
    void PlayLoop(f32 a, f32 b) {assert(a == -1 && b == -1); ++loops; active = true;}
    void Stop() {++stops; active = false;}
    void Enable3DMode() {enabled = true;}
    void Disable3DMode() {enabled = false;}
    void Update() {++updates;}
};

#include "mmcar/impactaudio.h"
#include "mmcar/opponentimpactaudio.h"
#include "mmcar/opponentsurfaceaudio.h"

class mmWheel {
public:
    struct Material { i32 Sound; } *Phys {};
    bool OnGround {};
    f32 LatSlipPercent {}, LongSlipPercent {};
    int GetSurfaceSound();
};

// The production startup sequence supplies these six values.
f32 mmOpponentImpactAudio::m_fBareMinimum = 3;
f32 mmOpponentImpactAudio::m_fSoft = 5;
f32 mmOpponentImpactAudio::m_fMedium = 15;
f32 mmOpponentImpactAudio::m_fSoftVolumeMultiplier = 1.f / 3;
f32 mmOpponentImpactAudio::m_fMedVolumeMultiplier = 5;
f32 mmOpponentImpactAudio::m_fHugeVolumeMultiplier = 1.f / 15;
"""

CHECKS = r"""
int main()
{
    {
        mmImpactAudio player(nullptr, nullptr);
        assert(trace.live == 17 && player.CurrentImpact == player.PreviousImpact);
        player.Update();
        assert(player.CurrentImpact == 1 && player.PreviousImpact == 0);
        for (auto* sound : player.Sounds)
            assert(sound && sound->priority == 22);
        assert(std::strcmp(player.Sounds[16]->name, "Glassbreak") == 0);
        assert(player.Sounds[15]->flags == 3 && player.Sounds[0]->flags == 1);
        player.Play(1, 1, 0, 0);
        player.Play(9, -1, 0, 0);
        assert(trace.pulses == 0);
        player.SetWallSoftVolumeRange(.3f, .75f);
        player.SetWallSoftVolumeMultiplier(10);
        player.Play(2, 0, 0, 0);
        assert(player.Sounds[0]->plays == 1 && std::abs(player.Sounds[0]->volume - .3f) < 1e-6);
        player.Play(5, 1, 0, 0);
        assert(player.Sounds[0]->plays == 2 && player.Sounds[0]->volume == .5f);
        player.Play(15, 2, 0, 0);
        player.Play(16, 0, 0, 0);
        assert(player.Sounds[1]->plays == 1 && player.Sounds[2]->plays == 1);
        player.SetBangerVolumeRange(.2f, 1, 10, -1);
        player.SetBangerVolumeRange(.4f, .8f, -1, 11);
        player.SetBangerVolumeRange(0, 0, 1, 0);
        player.SetBangerVolumeRange(0, 0, 1, 28);
        player.PlayBanger(20, -2);
        player.PlayBanger(20, 28);
        player.PlayBanger(5, 11);
        assert(player.Sounds[9]->volume == .5f && player.Sounds[9]->plays == 1);
        assert(player.Sounds[1]->plays == 2);
        player.Sounds[1]->active = true;
        player.PlayBanger(5, 11);
        assert(player.Sounds[9]->plays == 1);
        player.Sounds[1]->effect = 4;
        player.Sounds[1]->ready = false;
        player.PlayBanger(5, 11);
        assert(player.Sounds[9]->plays == 1);
        player.Sounds[1]->ready = true;
        player.PlayBanger(5, 11);
        assert(player.Sounds[9]->plays == 2);
        player.PlayBanger(9, 26);
        assert(player.field_C == 1 && player.Sounds[15]->plays == 1 && player.Sounds[15]->pitch == .5f);
        player.PlayBanger(9, 27);
        assert(player.Sounds[16]->plays == 1);
        for (int i = 0; i < 11; ++i)
            player.PlayBanger(9, 4);
        assert(player.Sounds[6]->plays == 6 && player.Sounds[7]->plays == 5);
    }
    assert(trace.live == 0 && trace.released == 17);
    {
        mmOpponentImpactAudio opponent;
        const auto count = trace.pulses;
        opponent.Play(4, 10, 0, 0);
        opponent.Play(2, 1, 0, 0);
        assert(trace.pulses == count);
        opponent.Play(3, 1, 0, 0);
        assert(std::strcmp(trace.last, "Carimpactsoft3") == 0);
        opponent.Play(15, 1, 0, 0);
        assert(std::strcmp(trace.last, "Carimpactmed2") == 0);
        opponent.Play(16, 1, 0, 0);
        assert(std::strcmp(trace.last, "Carimpacthuge2") == 0);
        opponent.SetSecondsElapsed(-2);
        opponent.Update();
        assert(opponent.GetSecondsElapsed() == 0);
        opponent.Update();
        assert(opponent.GetSecondsElapsed() == 1 && opponent.CurrentImpact == 2);
    }
    assert(trace.live == 0 && trace.released == 20);
    SetClearSurfaceAudioInfos();
    AudSound skid;
    mmOpponentSurfaceAudio tires;
    mmWheel fl, fr, bl, br;
    tires.SetWheelPointers(&fl, &fr, &bl, &br);
    tires.Update(10); // unassigned sounds
    tires.Skid = &skid;
    fl.LatSlipPercent = -.6f;
    tires.Update(10);
    assert(!skid.active); // no tire contact
    fl.OnGround = true;
    tires.Update(5);
    assert(!skid.active);
    tires.Update(5.01f);
    assert(skid.active && skid.loops == 1);
    mmWheel::Material surface {3};
    bl.Phys = &surface;
    tires.Update(10);
    assert(tires.Surface == 0 && skid.loops == 1);
    br.Phys = &surface;
    tires.Update(10);
    assert(tires.Surface == 3 && skid.ActiveSound == 1 && skid.loops == 2);
    assert(std::abs(skid.volume - .84f) < 1e-6f);
    fl.LatSlipPercent = .5f;
    tires.Update(10);
    assert(!skid.active);
    fl.LongSlipPercent = -.8f;
    MMSTATE.Weather = mmWeather::Snow;
    SetSnowSurfaceAudioInfos();
    surface.Sound = 5;
    tires.Update(1.1f);
    assert(skid.active && std::abs(skid.volume - .88f) < 1e-6f);
    MMSTATE.AudFlags = 1;
    surface.Sound = 99;
    tires.Update(10);
    assert(tires.Surface == 0 && skid.updates == 1);
}
"""

if __name__ == "__main__":
    unittest.main()
