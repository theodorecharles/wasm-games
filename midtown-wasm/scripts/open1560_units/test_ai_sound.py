"""Offline Open1560 sound slot tests with synthetic owners and sound call traces."""

from hashlib import sha256
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import ai_sound, audio_fields, commentary, draw, pedestrian, siren, startup, traffic
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import ai_sound, audio_fields, commentary, draw, pedestrian, siren, startup, traffic
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"


class SoundTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            ai_sound.generate("")
        for _, transform in ai_sound.PORTS.values():
            with self.assertRaisesRegex(ValueError, "layout"):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires the owner source and C++")
    def test_slots(self):
        body = ai_sound.generate((CODE / "game.asm").read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="ai-sound-") as scratch:
            work = Path(scratch)
            stage_headers(work)
            declarations = []
            ports = {**audio_fields.PORTS, **startup.PORTS, **draw.PORTS,
                     **pedestrian.PORTS, **siren.PORTS, **traffic.PORTS, **commentary.PORTS, **ai_sound.PORTS}
            ports["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;"))
            for name, (digest, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                transformed = transform(raw.decode())
                target = work / name
                private = target.with_suffix(".private")
                with private.open("x") as stream:
                    stream.write(transformed)
                private.replace(target)
                if name in ai_sound.PORTS:
                    first = "struct AddOnCarAudio" if name == "mmai/addoncaraudio.h" else "class ai"
                    declarations.append(transformed[transformed.index(first):transformed.index("check_size(")])
                    owner = re.search(r"(?:class|struct) (\w+)(?: final : public asNode)?\n\{", declarations[-1])[1]
                    imports = re.findall(r"    ARTS_IMPORT [^\n(]*?(~?\w+)\(", declarations[-1])
                    definitions = re.findall(rf"^[\w* ]*{owner}::(~?\w+)\(", body, re.M)
                    self.assertCountEqual(definitions, imports, owner)
            run = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), check=True, timeout=30)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off"]
            if os.environ.get("MM1_AI_SOUND_SANITIZE") == "1":
                compiler.extend(["-fsanitize=address,undefined", "-fno-sanitize-recover=all"])
            (work / "audio.cpp").write_text(body + LAYOUT)
            headers = [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-Wno-invalid-offsetof",
                "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-I" + scratch, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                "-I" + str(ENGINE_ROOT / "vendor/mem")]
            subprocess.run(compiler + headers + ["-fsyntax-only", "audio.cpp"], **run)
            code = body[body.index("aiAudioManager* AIAUDMGRPTR"):]
            (work / "checks.cpp").write_text(PRELUDE + "\n".join(declarations) + code + CHECKS)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "checks.cpp", "-o", "checks"], **run)
            subprocess.run([str(work / "checks")], **run)


LAYOUT = r"""
static_assert(sizeof(AddOnCarAudio) == 12);
static_assert(offsetof(AddOnCarAudio, Name) == 4);
static_assert(offsetof(AddOnCarAudio, Capacity) == 8);
static_assert(offsetof(aiAudioManager, Sounds) == sizeof(asNode) - 0x20 + 0x30);
static_assert(offsetof(aiAudioManager, Impacts) == sizeof(asNode) - 0x20 + 0x7C);
static_assert(offsetof(aiAudioManager, Capacity) == sizeof(asNode) - 0x20 + 0x80);
static_assert(offsetof(aiAudioManager, Used) == sizeof(asNode) - 0x20 + 0x8C);
static_assert(offsetof(aiAudioManager, ValueF4) == sizeof(asNode) - 0x20 + 0xF4);
static_assert(offsetof(aiAudioManager, ValueF8) == sizeof(asNode) - 0x20 + 0xF8);
static_assert(offsetof(aiAudioManager, Value104) == sizeof(asNode) - 0x20 + 0x104);
static_assert(offsetof(aiAudioManager, Value10C) == sizeof(asNode) - 0x20 + 0x10C);
static_assert(offsetof(aiAudioManager, Value110) == sizeof(asNode) - 0x20 + 0x110);
static_assert(offsetof(aiAudioManager, PlayerSpeed) == sizeof(asNode) - 0x20 + 0x118);
static_assert(offsetof(aiAudioManager, Rng) == sizeof(asNode) - 0x20 + 0x11C);
static_assert(offsetof(aiPedAudioManager, Capacity) == sizeof(asNode) - 0x20 + 0x110);
static_assert(offsetof(aiPedAudioManager, Elapsed) == sizeof(asNode) - 0x20 + 0x11C);
"""

PRELUDE = r"""
#include <cassert>
#include <cstdlib>
#include <ctime>
#include <string>
#include <cstring>
#include <cstdio>
#define ARTS_IMPORT
using u8 = unsigned char;
using i16 = short;
using i32 = int;
using f32 = float;
struct asNode { virtual ~asNode() = default; virtual void Update() = 0; };
struct Random {
    int seeds = 0;
    void Seed(i32) { ++seeds; }
    float Number() { assert(seeds); return 0.25f; }
};
enum class mmWeather { Sun, Fog, Rain, Snow };
struct { i16 AudNumChannels; i32 GameMode, NetworkStatus, AudFlags; mmWeather Weather; } MMSTATE;
struct Car { struct { float Speed; } Sim; };
struct { Car* PlayerCar; } AIMAP;
struct AudManager { static unsigned GetDSound3DMask() { return 2; } };
static int liveNames;
char* arts_strdup(const char* name) { ++liveNames; return ::strdup(name); }
void arts_free(char* ptr) { assert(ptr && liveNames > 0); --liveNames; std::free(ptr); }
static int errors, created, destroyed, updates, impacts;
static const char __assertFailed[] = "failed";
void Abortf(const char*, ...) { std::abort(); }
void Errorf(const char*, ...) { ++errors; }
struct Clock { float delta; float GetUpdateDelta() { return delta; } } clockSource;
Clock* Sim() { return &clockSource; }
class AudSound {
public:
    int count, loaded = 0, priority = 0;
    static int Get2DFlags() { return 90; }
    float delay = 0;
    int mode, ticks = 0, ActiveSound = -1;
    bool playing = false;
    int IsPlaying(int i) { assert(i == 0); return playing; }
    bool echo = false, ramp = false;
    std::string names[8];
    static int Get3DFlags() { return 91; }
    static int GetFreqChange2DFlags() { return 92; }
    static int GetFreqChange3DFlags() { return 93; }
    AudSound(int flags, int n, int arg) : count(n), mode(flags) { assert(arg == -1); ++created; }
    void SetEffect(int id) { assert(id == 2); echo = true; }
    void DisableEffect(int id) { assert(id == 2); echo = false; }
    void SetDelayTime(float t) { delay = t; }
    void SetEchoAttenuation(float factor) { assert(factor > 0.95999f && factor < 0.96001f); }
    void SetRamp(float min, float max) { assert(min == 5000 && max == 10000000); ramp = true; }
    void Update() { ++ticks; }
    ~AudSound() { ++destroyed; }
    void Load(char* name, int index) { assert(*name && index >= 0 && index < count); ++loaded; names[index] = name; }
    void SetVolume(float volume, int index) { assert(volume == 0 && index == -1); }
    void SetPriority(int value) { priority = value; }
};
struct mmOpponentImpactAudio { ~mmOpponentImpactAudio() { ++impacts; } };
struct Owner {
    AudSound *engine = nullptr, *reverse = nullptr;
    int removed = 0;
    void UpdateAudio() { ++updates; }
    void UnAssignSounds() { ++removed; engine = nullptr; }
};
class aiPedestrian : public Owner {
public:
    float Distance;
    AudSound* voice = nullptr;
    aiPedestrian(float d) : Distance(d) {}
    void SetVoiceSoundPtr(AudSound* sound) { voice = sound; }
    void UpdateAudio() { ++updates; }
};
class aiVehicleAmbient : public Owner {
public:
    float DistToPlayer2 = 2;
    int EngineType = 1, HornType = 3;
    void AssignSounds(AudSound* snd, AudSound* horn, AudSound* voice, mmOpponentImpactAudio* impact)
    {
        assert(impact && horn->ActiveSound == HornType && voice->count == 7);
        engine = snd;
    }
};
class aiVehicleOpponent : public Owner {
public:
    int index = 1, m_bFlags = 0;
    struct { short AddOnIndex; } m_EngineAudio{};
    aiVehicleOpponent* GetCarAudioPtr() { return this; }
    int GetEngineSoundIndex() { return index; }
    void AssignSounds(AudSound* snd, AudSound* skid, mmOpponentImpactAudio* impact, AudSound* beep)
    {
        assert(impact && skid->priority == 14);
        engine = snd;
        reverse = beep;
    }
    float distance = 2;
    float GetDistanceToPlayer2() { return distance; }
};
class aiVehiclePolice : public Owner {
public:
    int played = 0, loop = -1, index = 1;
    int GetEngineSoundIndex() { return index; }
    void SetMainSirenLoop(int n) { loop = n; }
    void AssignSounds(AudSound* siren, AudSound* effect, AudSound* snd, AudSound* skid, mmOpponentImpactAudio* impact, AudSound* voice)
    {
        assert(impact && voice && effect->priority == 19 && siren->ActiveSound == loop && skid->priority == 14);
        engine = snd;
    }
    void PlayVoice() { ++played; }
    bool SirenActive = true;
    float distance = 1;
    aiVehiclePolice* GetAudioPtr() { return this; }
    aiVehiclePolice* GetCarAudioPtr() { return this; }
    float GetDistanceToPlayer2() { return distance; }
};
"""

CHECKS = r"""
int main()
{
    for (i16 level = 0; level <= 4; ++level)
    {
        MMSTATE.AudNumChannels = 4 << level;
        aiAudioManager audio;
        aiPedAudioManager peds;
        assert(AIAUDMGRPTR == &audio && AIPEDAUDMGRPTR == &peds);
        assert(audio.Capacity == (level ? level : 1));
        assert(peds.Capacity == (level ? level - 1 : 0));
        aiPedestrian ped(1);
        if (!peds.Capacity)
            assert(peds.Add(&ped) == -1);
        else
        {
            assert(peds.Voices[0]->loaded == 6);
            assert(peds.Voices[0]->priority == 11);
            assert(peds.Elapsed == 0.5f);
        }
    }
    assert(!AIAUDMGRPTR && !AIPEDAUDMGRPTR && created == destroyed);
    MMSTATE.AudNumChannels = 32;
    MMSTATE.GameMode = 1;
    {
        aiPedAudioManager p;
        assert(p.Voices[0]->loaded == 2);
        aiPedestrian first(6), second(10), nearer(1), equal(10);
        assert(p.Add(&first) == 0 && p.Add(&second) == 1);
        assert(p.Add(&equal) == -1 && p.Count == 2);
        assert(p.Add(&nearer) == 1 && second.removed == 1 && p.Count == 2);
        assert(nearer.voice == p.Voices[1] && first.voice == p.Voices[0]);
        assert(p.FindUnusedSlot() == -1 && errors == 1);
        p.Remove(&first, 1);
        assert(errors == 2 && p.Count == 2);
        p.Remove(&first, 0);
        assert(p.Count == 1 && p.FindUnusedSlot() == 0 && first.removed == 1);
        clockSource.delta = 1.5f;
        p.Update();
        assert(updates == 1 && p.Elapsed == 2.0f);
        p.Update();
        assert(updates == 2 && p.Elapsed == 0.0f);
    }
    {
        aiAudioManager a;
        a.AllocateAmbients();
        a.AllocateOpponents();
        a.AllocateAmbients();
        a.AllocateOpponents();
        assert(a.Sounds[14][0]->count == 4 && a.Sounds[15][0]->mode == 92);
        assert(a.Sounds[16][0]->loaded == 7 && a.Sounds[16][0]->names[6] == "Vbusscream");
        assert(!a.Sounds[15][0]->ramp && a.Sounds[15][0]->names[0] != a.Sounds[15][1]->names[0]);
        assert(!a.QueueInCopVoice(1));
        a.AllocatePolice();
        a.AllocateReverseBeep();
        int banks = created;
        a.AllocatePolice();
        a.AllocateReverseBeep();
        assert(created == banks && a.Sounds[0][0]->mode == 92 && a.Sounds[1][0]->mode == 90);
        assert(a.Sounds[17][0]->mode == 92 && a.Sounds[18][0]->loaded == 0);
        a.LoadCopVoice();
        assert(a.VoiceElapsed == 0 && a.Sounds[18][0]->priority == 20 && !a.Sounds[18][0]->echo);
        assert(a.Sounds[18][0]->names[0] == std::string(a.LastVoice) + ".11K");
        const auto first = a.Sounds[18][0]->names[0];
        a.LoadCopVoice();
        assert(a.Sounds[18][0]->loaded == 1);
        a.VoiceElapsed = 10;
        a.LoadCopVoice();
        assert(a.Sounds[18][0]->names[0] != first && a.Sounds[18][2]->loaded == 2);
        aiVehicleAmbient ambient;
        aiVehicleOpponent opponent;
        aiVehiclePolice police, other;
        a.AllocateEngine(1, 0);
        assert(a.AddVehicle(&ambient) == 0 && ambient.engine == a.Sounds[2][0]);
        assert(a.AddVehicle(&opponent) == 1 && opponent.engine == a.Sounds[2][1]);
        assert(a.AddVehicle(&police) == 2 && police.engine == a.Sounds[2][2] && police.loop == 0);
        other.SirenActive = false;
        other.distance = 2;
        assert(a.AddVehicle(&other) == -1 && a.Count == 3);
        other.SirenActive = true;
        assert(a.FindUnusedSlot() == -1 && errors == 3);
        a.RemoveVehicle(&other, 2);
        assert(errors == 4 && police.removed == 0);
        a.RemoveVehicle(&ambient, 0);
        assert(a.AddVehicle(&other) == 0 && ambient.removed == 1);
        police.SirenActive = false;
        assert(a.GetClosestCop() == -1);
        police.SirenActive = true;
        other.distance = 5000.0f;
        police.distance = 4001.0f;
        assert(a.GetClosestCop() == 2 && !a.QueueInCopVoice(3));
        police.distance = 4000.0f;
        assert(a.QueueInCopVoice(3) && !a.QueueInCopVoice(4) && a.VoiceDelay == 3);
        float speed = 2;
        a.PlayerSpeed = &speed;
        Car car{{6}};
        AIMAP.PlayerCar = &car;
        a.EchoOn(0.8f);
        assert(a.Sounds[0][0]->delay > 0.79f && a.Sounds[0][0]->delay < 0.81f && a.Sounds[0][0]->echo && !a.Sounds[1][0]->echo);
        a.Update();
        a.Update();
        assert(a.VoiceDelay == 0 && !police.played && a.Sounds[17][0]->ticks == 2);
        assert(!a.ValueF4 && !a.Value110 && a.Value100 == 3 && a.Value104 == 3);
        speed = 1;
        car.Sim.Speed = 25;
        a.EchoOff();
        a.Update();
        assert(!a.Sounds[0][0]->echo && a.Sounds[17][0]->ticks == 2 && a.Value104 == 0);
        assert(police.played == 1 && a.VoiceDelay == -1000);
        AIMAP.PlayerCar = nullptr;
        a.RemoveVehicle(&police, 2);
        a.RemoveVehicle(&opponent, 1);
        a.RemoveVehicle(&other, 0);
        assert(a.Count == 0 && a.FindUnusedSlot() == 0);
    }
    {
        aiAudioManager a;
        a.AllocatePolice();
        a.AllocateAmbients();
        a.AllocateOpponents();
        a.AllocateEngine(1, 0);
        aiVehicleAmbient near, far, closer;
        near.DistToPlayer2 = 4;
        far.DistToPlayer2 = 10;
        closer.DistToPlayer2 = 1;
        aiVehicleOpponent rival, other;
        rival.distance = 8;
        other.distance = 20;
        aiVehiclePolice first, second, third;
        assert(a.AddVehicle(&rival) == 0 && a.AddVehicle(&near) == 1 && a.AddVehicle(&far) == 2);
        assert(a.AddVehicle(&closer) == 2 && far.removed == 1);
        assert(a.AddVehicle(&other) == 1 && near.removed == 1);
        assert(a.AddVehicle(&first) == 2 && closer.removed == 1);
        assert(a.AddVehicle(&second) == 1 && other.removed == 1);
        assert(a.AddVehicle(&third) == 0 && rival.removed == 1);
        assert(a.Count == 3 && a.AddVehicle(&other) == -1);
        third.distance = 21;
        assert(a.AddVehicle(&other) == 0 && third.removed == 1);
        assert(a.Count == 3 && a.AddVehicle(&rival) == 0 && other.removed == 2);
    }
    MMSTATE.AudFlags = 2;
    MMSTATE.Weather = mmWeather::Snow;
    {
        aiAudioManager a;
        a.AllocatePolice();
        a.AllocateAmbients();
        a.AllocateReverseBeep();
        assert(a.Sounds[14][0]->count == 2 && a.Sounds[14][0]->mode == 91);
        assert(a.Sounds[15][0]->ramp && a.Sounds[16][0]->ramp && a.Sounds[17][0]->mode == 93);
        a.EchoOn(0.5f);
        a.Update();
        assert(a.Sounds[0][0]->ticks == 0 && a.Sounds[0][0]->mode == 91);
    }
    {
        aiAudioManager a;
        a.AllocateOpponents();
        a.AllocatePolice();
        a.AllocateAmbients();
        for (i16 i = 0; i <= 10; ++i)
            a.AllocateEngine(i, 0);
        const int n = created;
        a.AllocateEngine(6, 1);
        assert(created == n && a.Sounds[3] && a.Sounds[12] && a.Sounds[3] != a.Sounds[12]);
        aiVehicleOpponent opponent;
        aiVehiclePolice police;
        aiVehicleAmbient ambient;
        constexpr int expected[] = {6, 2, 6, 9, 11, 5, 12, 10, 13, 8, 7};
        for (int i = 0; i <= 10; ++i)
        {
            opponent.index = police.index = ambient.EngineType = i;
            a.AssignSounds(&opponent, 2);
            a.AssignSounds(&police, 1);
            a.AssignSounds(&ambient, 0);
            assert(opponent.engine == a.Sounds[expected[i]][2]);
            assert(opponent.reverse == (i == 4 || i == 7 ? a.Sounds[17][2] : nullptr));
            assert(police.engine == a.Sounds[expected[i]][1] && police.loop == 1);
            assert(ambient.engine == a.Sounds[i == 0 ? 4 : i == 4 ? 11 : i == 7 ? 10 : 2][0]);
            assert(opponent.engine->ramp && opponent.engine->mode == 93 && opponent.engine->priority == 13);
        }
        a.Sounds[0][1]->playing = true;
        a.AssignSounds(&police, 1);
        assert(errors == 5);
        a.AllocateEngine(-1, 1);
        assert(errors == 6);
        char one[] = "synthetic-a", two[] = "synthetic-b";
        assert(a.AllocateAddOnEngine(one) == 0 && a.AllocateAddOnEngine(two) == 1);
        assert(a.AllocateAddOnEngine(one) == 0 && a.AddOnCount == 2);
        opponent.index = -1;
        opponent.m_EngineAudio.AddOnIndex = 1;
        opponent.m_bFlags = 2;
        a.AssignSounds(&opponent, 0);
        assert(opponent.engine->names[0] == two && opponent.reverse == a.Sounds[17][0]);
        a.EchoOn(0.5f);
        assert(opponent.engine->echo && opponent.engine->delay == 0.5f);
        a.Update();
        a.EchoOff();
        assert(opponent.engine->ticks == 1 && !opponent.engine->echo);
        auto& custom = a.AddOns[1]->Engines[0];
        auto* saved = custom;
        custom = nullptr;
        a.AssignSounds(&opponent, 0);
        assert(errors == 7 && opponent.engine == a.Sounds[6][0] && !opponent.reverse);
        custom = saved;
    }
    assert(impacts == 12 && created == destroyed && !AIAUDMGRPTR && !AIPEDAUDMGRPTR);
    for (int pass = 0; pass < 16; ++pass)
    {
        MMSTATE.AudNumChannels = 8 << (pass % 4);
        int before = created;
        {
            aiAudioManager audio;
            char names[][8] = {"one", "two", "three", "four"};
            for (i16 i = 0; i < 4; ++i)
            {
                assert(audio.AllocateAddOnEngine(names[i]) == i);
                assert(audio.AllocateAddOnEngine(names[i]) == i);
                assert(audio.AddOns[i]->Name != names[i]);
                assert(audio.AddOns[i]->GetEngineSoundPtr(audio.Capacity - 1)->names[0] == names[i]);
            }
            assert(audio.AddOnCount == 4 && liveNames == 4 && created == before + audio.Capacity * 4);
        }
        assert(!AIAUDMGRPTR && !liveNames && created == destroyed);
    }
}
"""

if __name__ == "__main__":
    unittest.main()
