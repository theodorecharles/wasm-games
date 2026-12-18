"""Isolated 32-bit host checks for car-side sound logic. No audio backend."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_fields, car_audio, startup
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, section, stage_headers
else:
    import audio_fields, car_audio, startup
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class CarAudioTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            car_audio.generate("")
        for _, transform in car_audio.PORTS.values():
            with self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned checkout and C++")
    def test_car_audio(self):
        source = car_audio.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            impact = "mmcar/opponentimpactaudio.h"
            ports = {**audio_fields.PORTS, **car_audio.PORTS, impact: startup.PORTS[impact]}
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
            subprocess.run(compiler + ["-x", "c++", "-c", "-", "-o", "car.o"], input=source, **options)
            self.assertEqual(source.count("Impact->SetBangerVolumeRange("), 14)
            if shutil.which("nm"):
                symbols = subprocess.check_output(["nm", "-C", "car.o"], cwd=tmp, text=True)
                for name in ("EngineAudio", "EngineAudioOpponent", "mmPlayerCarAudio", "mmOpponentCarAudio"):
                    self.assertIn(f" T {name}::{name}()", symbols)
                    self.assertIn(f" T {name}::~{name}()", symbols)
                for callback in ("PlayHorn", "StopHorn", "StartSiren", "StopSiren", "PlayImpactAudio",
                                 "RemoveNetVehicleAudio"):
                    self.assertIn(f" T mmCarSim::{callback}(", symbols)
                for name in ("AudManager::EAXEnabled()", "AudSound::PlayLoop(float, float)",
                             "AudSound::SetVolume(float, int)", "mmPlayerCarAudio::FluctuateFastSiren()"):
                    self.assertIn(" U " + name, symbols)
            fixture = "\n".join((
                CHECKS,
                method(source, "void playLoop("),
                method(source, "void stopLoop("),
                method(source, "void engineDefaults("),
                method(source, "f32 engineLevel("),
                method(source, "void updateEngineBand("),
                method(source, "void EngineAudio::UpdateRPM("),
                method(source, "void EngineAudio::ResetVolume("),
                method(source, "void mmCarSim::PlayHorn("),
                method(source, "void mmCarSim::StopHorn("),
                method(source, "void mmCarSim::StartSiren("),
                method(source, "void mmCarSim::StopSiren("),
                method(source, "void mmPlayerCarAudio::PlayHorn("),
                method(source, "template <class ImpactAudio>"),
                method(source, "void mmCarSim::PlayImpactAudio("),
                method(source, "void mmOpponentCarAudio::CalculateDistToPlayer2("),
                method(source, "void mmOpponentCarAudio::CalculateDoppler("),
                PROBE,
            ))
            subprocess.run(compiler + ["-x", "c++", "-", "-o", "probe"], input=fixture, **options)
            subprocess.run([str(stage / "probe")], cwd=tmp, timeout=5, check=True)


CHECKS = r"""
#include "vector7/vector3.h"
#include "vector7/matrix34.h"
#include <algorithm>
#include <cmath>
#include <cassert>

bool spatial;
bool use3D() { return spatial; }
bool useReverb() { return spatial; }
struct AudSound
{
    bool active {};
    i32 loops {}, rewinds {}, stops {}, updates {}, pulses {};
    f32 volume {}, pitch {};
    bool IsPlaying(i32 i) { assert(i == 0); return active; }
    void SetPlayPosition(ulong p) { assert(p == 0); ++rewinds; }
    void PlayLoop(f32 f, f32 v) { assert(f == -1 && v == -1); ++loops; active = true; }
    void PlayOnce(f32 f, f32 v) { assert(f == -1 && v == -1); ++pulses; }
    void Stop() { ++stops; active = false; }
    void Update() { ++updates; }
    void SetVolume(f32 v, i32 i) { assert(i == -1); volume = v; }
    void SetFrequency(f32 f, i32 i) { assert(i == -1); pitch = f; }
};

struct EngineAudio
{
    f32 m_fVolumeMultiplier[2], m_fPitchMultiplier[2], m_fMinVolume[2], m_fMaxVolume[2];
    f32 DefaultMinVolume[2], DefaultMaxVolume[2], m_fMinPitch[2], m_fMaxPitch[2];
    f32 MaxRPM {}, PreviousRPM {}, field_38 {}, m_fClutchVolume {};
    i16 Gear {1}, PreviousGear {1};
    i32 Echo {};
    AudSound* RpmSounds[2] {};
    AudSound* Clutch {};
    void UpdateRPM(f32);
    void ResetVolume();
};
struct mmIntersection { Vector3 Normal; };
struct ImpactRecorder
{
    i16 CurrentImpact {}, PreviousImpact {};
    int calls {};
    void Play(f32 speed, i16 material, f32 mass, f32 y)
    {
        assert(speed == 4 && material == 17 && mass == 1000 && y == 1);
        ++calls;
    }
};
struct mmPlayerCarAudio
{
    AudSound* Horn {};
    ImpactRecorder* Impact {};
    void PlayHorn();
    i32 starts {}, stops {};
    void StartSiren() { ++starts; }
    void StopSiren() { ++stops; }
};
struct mmOpponentCarAudio
{
    ImpactRecorder* Impact {};
    Vector3* Position {};
    f32 DistanceToPlayer2 {}, Distance {}, PreviousDistance {-1}, DistanceDelta {}, Doppler {};
    void CalculateDistToPlayer2();
    void CalculateDoppler(f32);
};
struct mmCarSim
{
    int HornPlaying {};
    mmPlayerCarAudio *PlayerCarAudio {}, *NetworkCarAudio {};
    mmOpponentCarAudio *OpponentCarAudio {}, *PoliceCarAudio {};
    void PlayHorn();
    void StopHorn();
    void StartSiren();
    void StopSiren();
    void PlayImpactAudio(i16, mmIntersection*, Vector3*);
};
struct CameraProbe {
    Matrix34 matrix;
    Matrix34* GetCameraMatrix() { return &matrix; }
} listener;
struct { CameraProbe* Camera {&listener}; } city;
auto CullCity() { return &city; }
struct { f32 GetUpdateDelta() { return .02f; } } clockProbe;
auto Sim() { return &clockProbe; }
"""

PROBE = r"""
int main()
{
    AudSound high, low, clutch;
    EngineAudio engine;
    engineDefaults(engine);
    engine.MaxRPM = 6000;
    engine.RpmSounds[0] = &high;
    engine.RpmSounds[1] = &low;
    engine.Clutch = &clutch;
    engine.m_fClutchVolume = .75f;
    for (i32 i = 0; i < 2; ++i)
    {
        engine.m_fMinVolume[i] = 0;
        engine.m_fVolumeMultiplier[i] = 1.f / 6000;
        engine.m_fPitchMultiplier[i] = 1.f / 3000;
    }
    engine.Gear = 0;
    engine.UpdateRPM(0);
    assert(!high.active && low.active && low.loops == 1);
    assert(std::abs(low.pitch - .35f) < 1e-6f && low.volume == 1);
    engine.Gear = 2;
    engine.UpdateRPM(1500);
    assert(high.loops == 1 && high.volume == .25f && high.pitch == .5f);
    assert(low.loops == 1 && low.volume == .75f);
    assert(clutch.pulses == 1 && clutch.volume == .75f);
    engine.UpdateRPM(6200);
    assert(high.pitch == 1 && high.volume == 1 && low.stops == 1);
    assert(clutch.pulses == 1 && engine.PreviousRPM == 6200 && high.updates == 0);
    engine.Echo = 1;
    engine.Gear = 0;
    engine.UpdateRPM(6500);
    assert(high.updates == 1 && low.updates == 1 && clutch.pulses == 2);
    engine.ResetVolume();
    assert(engine.m_fMinVolume[0] == .5f && engine.m_fMaxVolume[1] == 1);

    mmCarSim car;
    mmPlayerCarAudio player, network;
    AudSound local, remote;
    car.StartSiren();
    car.StopSiren();
    car.PlayerCarAudio = &player;
    car.StartSiren();
    assert(player.starts == 1 && network.starts == 0);
    car.NetworkCarAudio = &network;
    car.StartSiren();
    car.StopSiren();
    assert(player.starts == 2 && network.starts == 1 && player.stops == 1 && network.stops == 1);
    car.PlayerCarAudio = nullptr;
    car.StopSiren();
    assert(player.stops == 1 && network.stops == 2);
    car.PlayerCarAudio = &player;
    player.Horn = &local;
    network.Horn = &remote;
    car.PlayHorn();
    car.PlayHorn();
    assert(local.loops == 1 && remote.loops == 1 && remote.rewinds == 1);
    car.StopHorn();
    car.StopHorn();
    assert(local.stops == 1 && remote.stops == 1);
    mmIntersection hit {{0, 1, 0}};
    Vector3 velocity {6, -4, 1};
    ImpactRecorder a, b;
    player.Impact = &a;
    network.Impact = &b;
    b.CurrentImpact = 1;
    car.PlayImpactAudio(17, &hit, &velocity);
    assert(a.calls == 0 && b.calls == 0);
    a.CurrentImpact = 1;
    car.PlayImpactAudio(17, &hit, &velocity);
    assert(a.calls == 1 && b.calls == 0);
    car.PlayerCarAudio = nullptr;
    car.PlayImpactAudio(17, &hit, &velocity);
    assert(a.calls == 1 && b.calls == 1);

    mmOpponentCarAudio opponent;
    listener.matrix.m3 = {2, -1, 8};
    Vector3 position {5, -1, 4};
    opponent.Position = &position;
    opponent.CalculateDistToPlayer2();
    assert(opponent.DistanceToPlayer2 == 25 && opponent.Distance == 7 && opponent.DistanceDelta == 0);
    position.z = 6;
    opponent.CalculateDistToPlayer2();
    opponent.CalculateDoppler(.5f);
    assert(opponent.DistanceDelta == 2 && opponent.DistanceToPlayer2 == 13);
    assert(std::abs(opponent.Doppler - 1.02f) < 1e-6f);
    spatial = true;
    position = listener.matrix.m3;
    opponent.CalculateDistToPlayer2();
    assert(opponent.DistanceToPlayer2 == 0 && opponent.Distance == 5);
}
"""

if __name__ == "__main__":
    unittest.main()
