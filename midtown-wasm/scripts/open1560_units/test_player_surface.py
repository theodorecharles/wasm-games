"""Host-only wheel and surface motion tests. No playback, assets or game."""

from pathlib import Path
import shutil
import tempfile
import unittest

if __package__:
    from . import car_audio, player_surface, weather_audio
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_dof import patch_header, run_fixture
    from .test_render_web import stage_headers
else:
    import car_audio, player_surface, weather_audio
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_dof import patch_header, run_fixture
    from test_render_web import stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "player_surface"


class SurfaceAudioTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "surface assembly"):
            player_surface.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned Open1560 and C++")
    def test_surface_decisions(self):
        asm = (CODE / "game.asm").read_text()
        source = player_surface.generate(asm)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            name = "mmcar/surfaceaudio.h"
            header = patch_header(stage, name, *car_audio.PORTS[name])
            name = "mmcar/surfaceaudioinfo.h"
            info = patch_header(stage, name, *weather_audio.PORTS[name])
            patch_header(stage, "mmaudio/manager.h",
                         "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                         lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;"))
            (stage / "surface.cpp").write_text(source)
            fixture = "\n".join((
                INPUTS, header[header.index("class mmCarSim;"):].replace("private:", "public:"),
                info[info.index("struct tagSurfaceAudioInfo"):], weather_audio.SURFACES,
                source[source.index("namespace {"):], CHECKS,
            ))
            run_fixture(stage, "decisions", fixture, ("surface.cpp",))


INPUTS = r"""
#include <cassert>
#include <cmath>
#include <initializer_list>
#include <string>
#include "vector7/vector3.h"
enum class mmWeather { Sun, Fog, Rain, Snow };
struct { int AudFlags{}; mmWeather Weather{}; } MMSTATE;

struct AudManager
{
    static int GetDSound3DMask() { return 1; }
    static int GetEchoOnMask() { return 2; }
    bool EAXEnabled() const { return true; }
};
AudManager* AudMgr() { static AudManager mgr; return &mgr; }
struct Clock { f32 GetUpdateDelta() const { return .1f; } };
Clock* Sim() { static Clock clock; return &clock; }

struct mmWheel
{
    int material{}, OnGround{1};
    f32 Radius{.5f}, dword1E4{}, LatSlipPercent{}, LongSlipPercent{};
    int GetSurfaceSound() const { return material; }
};

struct AudSound
{
    inline static int live{};
    int ActiveSound{}, slots{}, priority{}, effects{}, loops{}, singles{}, stops{};
    f32 frequency{}, volume{}, delay{}, attenuation{};
    bool playing{}, ready{true}, parent{};
    std::string names[6];
    AudSound(int, int count, int) : slots(count) { ++live; }
    ~AudSound() { --live; }
    static int Get2DFlags() { return 1; }
    static int Get3DFlags() { return 2; }
    static int GetFreqChange2DFlags() { return 4; }
    void Load(char* s, int index) { assert(index >= 0 && index < slots); names[index] = s; }
    void SetPriority(int p) { priority = p; }
    void SetEffect(int value) { effects |= value; }
    void DisableEffect(int value) { effects &= ~value; }
    int GetEffect() const { return effects; }
    void SetDelayTime(f32 d) { delay = d; }
    void SetEchoAttenuation(f32 a) { attenuation = a; }
    bool GetParentNode() const { return parent; }
    void SetupOneShotLayerBuffers(int n, f32 d, int i) { assert(n == 2 && d == .07f && i == -1); }
    bool ReadyOneShotLayerBuf() const { return ready; }
    void SetFrequency(f32 value, int index) { assert(index == -1); frequency = value; }
    void SetVolume(f32 value, int index) { assert(index == -1); volume = value; }
    bool IsPlaying(int index) const { assert(index == 0); return playing; }
    void PlayLoop(f32, f32) { assert(ActiveSound >= 0 && ActiveSound < slots); playing = true; ++loops; }
    void PlayOnce(f32, f32) { assert(ActiveSound >= 0 && ActiveSound < slots); playing = true; ++singles; }
    void Stop() { playing = false; ++stops; }
};

struct mmCarSim
{
    f32 Speed{}, Damage{}, SlipPercentThresh{.4f};
    bool canSkid{};
    bool ShouldSkid() const { return canSkid; }
    void AddChild(AudSound* s) { assert(!s->parent); s->parent = true; }
    void RemoveChild(AudSound* s) { assert(s->parent); s->parent = false; }
};
"""

CHECKS = r"""
void checkWeather(mmWeather weather)
{
    mmCarSim car;
    mmWheel fl, fr, bl, br;
    MMSTATE = {1, weather};
    if (weather == mmWeather::Snow)
        SetSnowSurfaceAudioInfos();
    else if (weather == mmWeather::Rain)
        SetRainSurfaceAudioInfos();
    else
        SetClearSurfaceAudioInfos();

    mmSurfaceAudio s(&car, nullptr);
    s.SetWheelPointers(&fl, &fr, &bl, &br);
    s.EnableTireWobble();
    s.SetWobbleVol(.95f, .97f);
    s.SetWobblePitch(.75f, 1.5f);
    assert(s.EnableSurface(&car) && s.EnableSuspension(&car));
    const auto* first = s.TireWobble;
    s.EnableTireWobble();
    assert(s.TireWobble == first && s.EnableSurface(&car) && s.EnableSuspension(&car));
    assert(AudSound::live == (weather == mmWeather::Snow ? 4 : 5));
    assert(first->names[0] == "TIREWOBBLE1" && first->priority == 22);
    assert(s.Skid->priority == 17 && s.Road->priority == 15 && s.Suspension->priority == 16);
    assert(s.Skid->names[0] == (weather == mmWeather::Snow ? "Snowskid" :
                               weather == mmWeather::Rain ? "Grassskidwet" : "Surfacegrassskid"));
    s.Update(1);
    assert(!s.Road->playing && !s.Skid->playing);
    fl.material = fr.material = 2;
    s.Update(10);
    assert(s.Road->playing && s.Road->loops == 1 && s.Road->frequency == .85f);
    s.Update(10);
    assert(s.Road->loops == 1);
    fr.OnGround = br.OnGround = bl.OnGround = 0;
    s.Update(10);
    assert(!s.Road->playing);
    fr.OnGround = br.OnGround = bl.OnGround = 1;
    if (weather == mmWeather::Snow)
    {
        assert(!s.FastSkid && s.Road->slots == 1 && s.Road->volume == .88f);
        s.Update(80);
        assert(s.Road->frequency == 2);
        MMSTATE.AudFlags |= 2;
        s.Update(80);
        assert(!s.Road->playing);
        MMSTATE.AudFlags &= ~2;
    }
    else
    {
        bl.material = 3;
        s.Road->ready = false;
        s.Update(10);
        assert(s.Road->singles == 0);
        s.Road->ready = true;
        s.Update(10);
        assert(s.Road->singles == 1 && s.Road->ActiveSound == 1);
        s.Update(3);
        assert(s.Road->singles == 1);
        bl.material = 0;
    }

    fl.material = fr.material = 0;
    fl.LatSlipPercent = -.4f;
    s.Update(35);
    assert(!s.Skid->playing);
    fl.LatSlipPercent = -.5f;
    s.Update(35);
    if (weather == mmWeather::Sun || weather == mmWeather::Fog)
        assert(!s.Skid->playing);
    else
        assert(s.Skid->playing);
    car.canSkid = true;
    s.Update(35);
    assert(s.Skid->playing);
    s.Update(36);
    if (s.FastSkid)
    {
        assert(s.FastSkid->playing && !s.Skid->playing);
        fl.LatSlipPercent = 0;
        for (int i = 1; i <= 6; ++i)
        {
            s.Update(36);
            assert(!s.FastSkid->playing);
            assert(s.FastSkid->ActiveSound == i % s.FastSkid->slots);
            fl.LatSlipPercent = .5f;
            s.Update(36);
            fl.LatSlipPercent = 0;
        }
        bl.material = br.material = 2;
        fl.LatSlipPercent = 4;
        s.Update(36);
        assert(s.Skid->playing && s.Skid->volume == .8f && s.Skid->ActiveSound == 0);
    }
    s.EchoOn(&car, .125f);
    assert(s.Skid->delay == .125f && s.Skid->attenuation == .96f && s.Skid->parent);
    s.Update(36);
    if (weather == mmWeather::Snow || weather == mmWeather::Rain)
    {
        assert(s.SkidMaterial == 5);
        assert(s.Skid->ActiveSound == (weather == mmWeather::Snow ? 1 : 5));
    }
    s.EchoOff(&car);
    assert(!s.Skid->effects && !s.Skid->parent);
    if (weather == mmWeather::Snow)
        assert(s.Skid->ActiveSound == 0);
    fl.LatSlipPercent = 0;
    s.Update(36);
    assert(!s.Skid->playing);

    fl.dword1E4 = fr.dword1E4 = bl.dword1E4 = br.dword1E4 = 2;
    s.UpdateSuspension();
    s.UpdateSuspension();
    assert(s.Suspension->singles == 1 && s.Suspension->volume == .75f);
    car.Damage = .05f;
    car.Speed = 20;
    s.UpdateTireWobble();
    assert(s.Travel == 0);
    car.Damage = .2f;
    s.UpdateTireWobble();
    assert(s.Travel == 2);
    s.UpdateTireWobble();
    assert(first->singles == 1 && first->volume == .95f && first->frequency == 1.5f);
    fl.material = fr.material = -1;
    bl.material = br.material = 6;
    s.Update(25);
    assert(!s.Road->playing && !s.Skid->playing);
}

int main()
{
    for (auto weather : {mmWeather::Sun, mmWeather::Fog, mmWeather::Rain, mmWeather::Snow})
    {
        checkWeather(weather);
        assert(AudSound::live == 0);
    }
}
"""

if __name__ == "__main__":
    unittest.main()
