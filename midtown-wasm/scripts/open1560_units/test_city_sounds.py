"""Check Open1560 city emitter control calls with an isolated recorder and no audio backend."""
from pathlib import Path
import shutil
import tempfile
import unittest

if __package__:
    from . import city_sounds, hud_init, startup
    from .test_dof import patch_header, run_fixture
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import stage_headers
else:
    import city_sounds, hud_init, startup
    from test_dof import patch_header, run_fixture
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "city_sounds"


class CitySoundTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            city_sounds.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned sources and C++")
    def test_controls(self):
        source = city_sounds.generate((CODE / "game.asm").read_text())
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            for name in ("mmanim/plane.h", "mmanim/train.h"):
                patch_header(stage, name, *startup.PORTS[name])
            patch_header(stage, "mmgame/hud.h", *hud_init.PORTS["mmgame/hud.h"])
            patch_header(stage, "mmaudio/manager.h",
                         "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                         lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;")
                                    .replace("    AudSound** Streams;", "    AudStream** Streams;"))
            (stage / "controls.cpp").write_text(source)
            fixture = RECORDERS + source[source.index("void mmHUD::PlayNetAlert()"):] + CHECKS
            run_fixture(stage, "controls", fixture, ("controls.cpp",))


RECORDERS = r"""
#include <cassert>
#include <cmath>
#include <string>

struct Vector3
{
    f32 x, y, z;
    void Dot(Vector3 source, const struct Matrix& transform);
};

struct Matrix
{
    Vector3 m3;
    Matrix Inverse() const { return {{-m3.x, -m3.y, -m3.z}}; }
    Matrix* GetCameraMatrix() { return this; }
} camera {{1, 2, 3}};

void Vector3::Dot(Vector3 source, const Matrix& transform)
{
    x = source.x + transform.m3.x;
}

struct { Matrix* Camera; } city{&camera};
auto CullCity() { return &city; }
struct { f32 GetUpdateDelta() const { return .125f; } } clockSource;
auto Sim() { return &clockSource; }

struct { unsigned AudFlags; } MMSTATE {};
struct AudManager
{
    bool stereo = true;
    static unsigned GetEchoOnMask() { return 4; }
    bool IsStereo() const { return stereo; }
} manager;
auto AudMgr() { return &manager; }

struct Recorder
{
    std::string log;
    f32 volume = 0, frequency = 0, pan = 0;
    bool playing = false;
    void SetVolume(f32 value, int slot) { assert(slot == -1); volume = value; log += 'V'; }
    void SetPan(f32 value, int slot) { assert(slot == -1); pan = value; log += 'P'; }
    void SetFrequency(f32 value, int slot) { assert(slot == -1); frequency = value; log += 'F'; }
    bool IsPlaying(int slot) { assert(slot == 0); log += '?'; return playing; }
    void PlayLoop(f32 v, f32 f) { assert(v == -1 && f == -1); playing = true; log += 'L'; }
    void PlayOnce(f32 v, f32 f) { assert(v == -1 && f == -1); log += 'A'; }
    void Stop() { playing = false; log += 'S'; }
};

struct mmHUD { Recorder* AlertSound; void PlayNetAlert(); };
struct Emitter { Matrix PathMatrix; Recorder* Sound; };
#define CONTROLS \
    static f32 s_fAudioMinDistance, s_fCloserMinDistMult, s_fAudioVolume; \
    void CalculateDistToPlayer2(); \
    void CalculateAudioPanning(); \
    f32 CalculateDoppler(f32); \
    void UpdateAudio();

struct mmAnimPlane : Emitter
{
    CONTROLS
    static constexpr f32 s_fAudioMaxDistance = 2000000, s_fAudioAttenuationMult = 1.f / s_fAudioMaxDistance;
    f32 field_60{}, field_64{}, field_6C{}, field_70{}, field_74{}, field_78{-1};
};

struct mmAnimTrain : Emitter
{
    CONTROLS
    static constexpr f32 s_fAudioMaxDistance = 200000, s_fAudioAttenuationMult = 1.f / s_fAudioMaxDistance;
    f32 field_4C{}, field_50{}, field_58{}, field_5C{}, field_60{}, field_64{-1};
};
#undef CONTROLS
f32 dword_705E4C = .5f, dword_705F04 = .25f;
"""

CHECKS = r"""
void closeValue(f32 actual, f32 expected)
{
    assert(std::abs(actual - expected) < 1e-6f);
}

template <class T>
void checkEmitter(T& body, f32& gain, f32& pan, f32& squared, f32& distance, f32& change, f32& previous,
                  f32 coefficient, Vector3 threshold, Vector3 boundary)
{
    Recorder sound;
    body.Sound = &sound;
    manager.stereo = true;
    MMSTATE.AudFlags = 2;
    body.PathMatrix.m3 = {4, -2, 15};
    body.UpdateAudio();
    assert(sound.log == "PVF?L" && sound.frequency == 1 && sound.pan == 0);
    assert(previous == 19 && change == 0 && distance == 19 && squared == 169);
    closeValue(pan, .2f * 3 / 19);
    closeValue(gain, 1 - 169 / T::s_fAudioMaxDistance);
    closeValue(sound.volume, gain);

    sound.log.clear();
    MMSTATE.AudFlags = 6;
    body.PathMatrix.m3 = {-2, 2, 3};
    body.UpdateAudio();
    assert(sound.log == "PVF?" && previous == 19 && change == 16 && distance == 3);
    closeValue(sound.frequency, 1 + coefficient * 2);
    closeValue(sound.pan, .2f * 3 / 19);
    closeValue(pan, -.2f);
    closeValue(sound.volume, .5f * (1 - 9 / T::s_fAudioMaxDistance));

    sound.log.clear();
    MMSTATE.AudFlags = 0;
    manager.stereo = false;
    body.PathMatrix.m3 = threshold;
    body.UpdateAudio();
    assert(sound.log == "VF?" && previous == 3 && change < 0 && squared == T::s_fAudioMinDistance);
    closeValue(sound.frequency, 1 + coefficient * change * .125f);
    closeValue(gain, 1.05f * (1 - squared / T::s_fAudioMaxDistance));
    closeValue(pan, -.2f);

    sound.log.clear();
    body.PathMatrix.m3 = boundary;
    body.UpdateAudio();
    assert(sound.log == "VF?" && squared == T::s_fAudioMaxDistance && sound.volume == 0);
    body.PathMatrix.m3.x += 1;
    sound.log.clear();
    body.UpdateAudio();
    body.UpdateAudio();
    assert(sound.log == "?S?" && !sound.playing);

    manager.stereo = true;
    body.PathMatrix.m3 = camera.m3;
    sound.log.clear();
    T::s_fAudioVolume = 2;
    body.UpdateAudio();
    assert(sound.log == "PVF?L" && pan == 0 && sound.volume == 1 && gain == 1);
    T::s_fAudioVolume = -2;
    body.UpdateAudio();
    assert(sound.pan == 0 && sound.volume == 0);
}

int main()
{
    mmAnimPlane plane {};
    mmAnimTrain train {};
    checkEmitter(plane, plane.field_64, plane.field_60, plane.field_6C, plane.field_74, plane.field_70,
                 plane.field_78, .5f, {101, 202, 3}, {1001, 1002, 3});
    checkEmitter(train, train.field_50, train.field_4C, train.field_58, train.field_60, train.field_5C,
                 train.field_64, .25f, {101, 102, 3}, {401, 202, 3});
    Recorder alert;
    mmHUD hud {};
    hud.PlayNetAlert();
    hud.AlertSound = &alert;
    hud.PlayNetAlert();
    assert(alert.log == "A");
}
"""

if __name__ == "__main__":
    unittest.main()
