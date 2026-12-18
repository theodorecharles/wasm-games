"""Native isolated checks of Open1560 AudSound, without an audio device."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_manager, sound
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import audio_manager, sound
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "sound"


class SoundTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "sound assembly"):
            sound.generate("")
        for _, patch in sound.PORTS.values():
            with self.assertRaisesRegex(ValueError, "sound field"):
                patch("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and C++")
    def test_sound(self):
        source = sound.generate((CODE / "game.asm").read_text())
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
            subprocess.run([*compiler, "-c", "-o", "sound.o"], input=source, **opts)
            # The real object file above must retain external calls. The
            # behavioral probe below isolates its calls in a private namespace.
            if shutil.which("nm"):
                undefined = subprocess.run(["nm", "-uC", "sound.o"], capture_output=True, **opts).stdout
                for name in ("AudManager::AddSound(", "AudManager::CheckPriority(", "SoundObj::Play(",
                             "SoundObj::Init(", "DSGlobal::Init3DListener(", "CReverbBuffer::SetReverbMix("):
                    self.assertIn(name, undefined)

            declarations = ""
            for name, start in (("head", "class AudHead final"), ("sound", "class AudSound final")):
                body = (stage / f"mmaudio/{name}.h").read_text()
                declarations += body[body.index(start):body.index("check_size(")]
            probe = PRELUDE + declarations + OBSERVERS + source[len(sound._HEAD):] + CHECKS
            subprocess.run([*compiler, "-Wl,--gc-sections", "-o", "check"], input=probe, **opts)
            subprocess.run([str(stage / "check")], cwd=tmp, check=True, timeout=6)


PRELUDE = r"""
#include "vector7/matrix34.h"
#include <algorithm>
#include <cassert>
#include <cctype>
#include <cmath>
#include <cstring>
#include <limits>
#include <string>

namespace Probe {
static i32 errors;
void Errorf(const char*, ...) { ++errors; }
struct asNode
{
    std::string name;
    void SetName(const char* text) { name = text; }
    virtual ~asNode() = default;
    virtual void Update() { assert(false); }
    virtual void Reset() { ++resets; }
    i32 resets {};
};
class CReverbBuffer;
class SoundObj;
"""


OBSERVERS = r"""
struct AudManager
{
    AudHead* Head {};
    i32 MaxSounds {10};
    bool HasDSound {true}, SfxOn {true}, stereo {}, spatial {}, eax {}, allow {true}, full {};
    i32 count {}, priorityChecks {}, removed {}, listRemovals {};
    i32 IsStereo() { return stereo; }
    i32 DSound3DEnabled() { return spatial; }
    i32 EAXEnabled() { return eax; }
    i32 IsAlwaysEAX() { return eax; }
    static u32 GetDSound3DMask() { return 1; }
    static u32 GetUsingEAXMask() { return 2; }
    i32 AddSound(AudSound*) { return full ? -1 : count++; }
    void RemoveSound(AudSound*, i32 index) { assert(index >= 0); ++removed; }
    void RemoveSoundFromPlayList(AudSound*) { ++listRemovals; }
    i32 CheckPriority(i32 index, i32 first, i32 last)
    {
        assert(index >= 0 && first == -1 && last == -1);
        ++priorityChecks;
        return allow;
    }
} manager;
static AudManager* AUDMGRPTR = &manager;

struct Device
{
    isize field_18 {};
    int initAttempts {};
    i32 Init3DListener(f32 x, f32 y, f32 z, f32 pitch, f32 rolloff)
    {
        assert(x == 1 && y == 2 && z == 3 && pitch == 1 && rolloff == 1);
        ++initAttempts;
        return 0;
    }
} device;
auto* DSGlobalPtr = &device;

struct Simulation
{
    Matrix34 matrix {{1,0,0}, {0,1,0}, {0,0,1}, {1,2,3}};
    Matrix34* GetCurrentMatrix() { return &matrix; }
    f32 GetUpdateDelta() const { return 0.5f; }
} simulation;
auto* ARTSPTR = &simulation;

class CReverbBuffer
{
public:
    f32 mix {};
    void SetReverbMix(f32 value) { mix = value; }
};

class SoundObj
{
public:
    static inline i32 live {};
    i32 playing {}, starts {}, cursor {}, echoUpdates {}, seconds {}, mode {}, layers {}, stops {};
    i16 Effects {}, SoundIndex {};
    i32 id {-1};
    std::string name;
    bool loop {}, HasCone {};
    f32 field_3C {}, field_40 {}, field_44 {}, EchoAttenuation {}, delay {}, interval {};
    f32 volume {1}, pan {}, pitch {1}, echoPitch {}, minimum {}, maximum {};
    Vector3 position {}, velocity {}, cone {};
    CReverbBuffer reverb;
    CReverbBuffer* SecondaryEAX {};
    SoundObj() { ++live; }
    ~SoundObj() { --live; }
    int Init(const char* key, ulong, i16 mask) { name = key; Effects = mask; return name != "FAIL"; }
    int Init(u16 key, ulong, i16 mask) { id = key; Effects = mask; return key != 65535; }
    void SetPosition(f32 x, f32 y, f32 z) { position = {x,y,z}; }
    void SetVelocity(f32 x, f32 y, f32 z) { velocity = {x,y,z}; }
    void SetConeOrientation(Vector3* v) { cone = *v; }
    void SetVolume(f32 v) { volume = v; }
    void SetFrequency(f32 v) { pitch = v; }
    void SetEchoFrequency(f32 v) { echoPitch = v; }
    void SetPan(f32 v) { pan = v; }
    void SetPlayPosition(ulong at) { cursor = at; }
    void SetDelayTime(f32 v) { delay = v; }
    void SetRamp(f32 a, f32 b) { minimum = a; maximum = b; }
    int Play(ulong flags, char*) { loop = flags; playing = 1; ++starts; return 0; }
    int IsPlaying(i16) { return playing; }
    void Stop() { playing = 0; ++stops; }
    void StopEchoBuffers() { ++stops; }
    void SetEffect(i16 e, char*) { Effects |= e; }
    void DisableEffect(i16 e) { Effects &= ~e; }
    void UpdateEcho() { ++echoUpdates; }
    void UpdateSeconds() { ++seconds; }
    void Enable3DMode() { ++mode; }
    void Disable3DMode() { --mode; }
    int CreateSecondaryEAXObj() { SecondaryEAX = &reverb; return 1; }
    int ReadyOneShotLayerBuf() { return layers > 0; }
    int AllOneShotLayersPlaying() { return layers && playing; }
    i16 SetupOneShotLayerBuffers(i16 count, f32 step, char*) { layers = count; interval = step; return count; }
};
"""


CHECKS = r"""
static u32 listenerEvents {};
static i32 ARTS_STDCALL orientation(SoundListener*, f32 fx, f32 fy, f32 fz, f32 ux, f32 uy, f32 uz, u32 flags)
{
    assert(fx == 0 && fy == 0 && fz == 1 && ux == 0 && uy == 1 && uz == 0 && flags == 1);
    listenerEvents |= 1;
    return 0;
}
static i32 ARTS_STDCALL triplet(SoundListener*, f32 x, f32 y, f32 z, u32 flags)
{
    assert(x == 0 && y == 0 && z == 0 && flags == 1);
    listenerEvents = listenerEvents * 2;
    return 0;
}
static i32 ARTS_STDCALL rolloff(SoundListener*, f32 value, u32 flags)
{
    assert(value == 10 && flags == 1);
    listenerEvents |= 8;
    return 0;
}
static i32 ARTS_STDCALL doppler(SoundListener*, f32 value, u32 flags)
{
    assert(value == 0 && flags == 1);
    listenerEvents |= 16;
    return 0;
}
static i32 ARTS_STDCALL commit(SoundListener*)
{
    assert(listenerEvents == 4);
    listenerEvents |= 32;
    return 0;
}

void runChecks()
{
    assert(AudSound::Get2DFlags() == 0x82 && AudSound::GetSoft2DFlags() == 0x88);
    assert(AudSound::GetFreqChange2DFlags() == 0xA2 && AudSound::GetFreqChange3DFlags() == 0x200B2);
    manager.stereo = true;
    assert(AudSound::Get2DFlags() == 0xC2 && AudSound::GetSoft2DFlags() == 0xC8);
    assert(AudSound::GetFreqChange2DFlags() == 0xE2 && AudSound::Get3DFlags() == 0x20092);
    char cue[] = "start.11k", failed[] = "fail", huge[101];
    std::memset(huge, 'x', 100);
    huge[100] = 0;
    {
        AudSound sound(AudSound::GetFreqChange3DFlags(), 3, -1);
        assert(!sound.AudMask && sound.field_34 == 0xA2 && sound.SoundIndex == 0);
        assert(!sound.Load(cue, -1) && !sound.Load(42, 3) && !sound.Load(huge, 0));
        assert(!sound.Load(failed, 1) && !SoundObj::live);
        assert(sound.Load(cue, 0) && sound.Load(42, 2));
        assert(!std::strcmp(cue, "start.11k") && !std::strcmp(sound.SoundNames[0], "START.11K"));
        assert(sound.ActiveSound == 2 && sound.SoundObjs[2]->id == 42 && SoundObj::live == 2);
        sound.SetPriority(-1);
        assert(sound.Priority == 1);
        sound.SetVolume(0.25f, 0);
        sound.SetPan(-3.0f, -1);
        sound.SetEchoFrequency(12, 0);
        sound.SetFrequency(100, 0);
        sound.SetRamp(9, 4);
        assert(sound.GetVolume(0) == 0.25f && sound.GetVolume(-2) == 0 && sound.GetVolume(3) == 0);
        assert(sound.SoundObjs[0]->minimum == 4 && sound.SoundObjs[2]->maximum == 4);
        assert(sound.SoundObjs[0]->pitch == 10 && sound.SoundObjs[0]->echoPitch == 10);
        assert(sound.Pans[2] == -1);
        sound.PlayOnce(0.75f, 0.5f);
        assert(sound.IsPlaying(0) && !sound.SoundObjs[2]->loop && manager.priorityChecks == 1);
        sound.Stop();
        manager.allow = false;
        sound.PlayLoop(-1, -1);
        assert(!sound.IsPlaying(0));
        manager.allow = true;
        sound.PlayLoop(-1, -1);
        assert(sound.IsPlaying(0) && sound.SoundObjs[2]->loop && sound.GetVolume(-1) == 0.75f);
        sound.Disable();
        sound.PlayOnce(1, 1);
        assert(!sound.IsPlaying(0) && sound.GetVolume(-1) == 0.75f);
        sound.EnabledAction();
        sound.SetEffect(2);
        sound.SetDelayTime(0.6f);
        sound.SetEchoAttenuation(0.4f);
        sound.Update();
        assert(sound.SoundObjs[0]->echoUpdates == 1 && sound.SoundObjs[2]->echoUpdates == 1);
        sound.DeallocateSoundObjs();
        assert(!SoundObj::live && sound.GetEffect() == 2 && !sound.IsPlaying(0));
        sound.ReallocateSoundObjs();
        assert(SoundObj::live == 2 && sound.ActiveSound == 2 && sound.SoundObjs[2]->id == 42);
        assert(sound.SoundObjs[0]->volume == 0.25f && sound.SoundObjs[2]->pitch == 0.5f);
        assert(std::abs(sound.SoundObjs[2]->EchoAttenuation - 0.4f) < 1e-6f && std::abs(sound.SoundObjs[0]->delay - 0.6f) < 1e-6f);
        sound.SetEffect(4);
        sound.SetupOneShotLayerBuffers(3, 0.2f, -1);
        sound.Update();
        assert(sound.GetEffect() == 4 && sound.ReadyOneShotLayerBuf() && sound.SoundObjs[2]->seconds == 1);
        sound.SetVolume(std::numeric_limits<float>::quiet_NaN(), -1);
        assert(sound.GetVolume(-1) == 0);
        sound.ActiveSound = -1;
        sound.PlayOnce(1, 1);
        assert(!sound.IsPlaying(0) && !sound.GetVolume(-1) && sound.AllOneShotLayersPlaying());
    }
    assert(!SoundObj::live && manager.removed == 1 && manager.listRemovals == 1);
    manager.full = true;
    {
        AudSound sound(0x82, 1, -1);
        assert(!sound.Load(cue, 0) && sound.SoundIndex == -1 && sound.SoundObjs == nullptr);
    }
    assert(manager.removed == 1 && errors == 2);
    manager.full = false;
    manager.eax = true;
    {
        AudHead head(&simulation.matrix);
        assert(head.GetPositionPtr() == &simulation.matrix.m3 && !head.Init() && device.initAttempts == 1);
        SoundListenerMethods methods {{}, doppler, orientation, triplet, rolloff, triplet, commit};
        SoundListener listener {&methods};
        device.field_18 = reinterpret_cast<isize>(&listener);
        assert(head.Init() && device.initAttempts == 1);
        static_cast<asNode&>(head).Update();
        head.SetDoppler(-1);
        head.SetRolloff(11);
        assert(listenerEvents == 60);
        device.field_18 = 0;
        AudSound sound(AudSound::Get3DFlags(), 1, -1);
        assert(sound.Load(cue, 0));
        sound.SetEAXReverbMix(0.25f, -1);
        assert(sound.GetSecondaryEAXObj(-1)->mix == 0.25f && sound.AudMask == 3);
        simulation.matrix.m3.x += 2;
        sound.SoundObjs[0]->HasCone = true;
        sound.Update();
        assert(sound.Velocity.x == 4 && sound.LastPosition.x == 3 && sound.SoundObjs[0]->cone.z == 1);
        sound.Disable3DMode();
        assert(!sound.Position);
    }
    assert(!SoundObj::live && manager.removed == 2 && !manager.Head);
    auto* previous = new AudHead(&simulation.matrix);
    auto* active = new AudHead(&simulation.matrix);
    delete previous;
    assert(manager.Head == active);
    delete active;
    assert(!manager.Head);
}
} // namespace Probe
int main() { Probe::runChecks(); }
"""
