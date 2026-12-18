"""Synthetic manager transitions with recorded backend calls and no playback."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_reinit, audio_manager, audio_options, sound, sound_stream
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import audio_reinit, audio_manager, audio_options, sound, sound_stream
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class AudioReinitTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            audio_reinit.generate("")
        with self.assertRaisesRegex(ValueError, "playback state"):
            audio_reinit.PORTS["mmaudio/cd.h"][1]("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned checkout and C++")
    def test_audio_reinit(self):
        source = audio_reinit.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            ports = {**audio_reinit.PORTS, **audio_manager.PORTS, **sound.PORTS, **sound_stream.PORTS,
                     "eventq7/dispatchable.h": audio_options.PORTS["eventq7/dispatchable.h"],
                     "mmaudio/manager.h": (
                         "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                         lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>",
                                             "struct EAX_REVERBPROPERTIES;").replace(
                                                 "AudSound** Streams;", "AudStream** Streams;"))}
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
            subprocess.run(compiler + ["-x", "c++", "-c", "-", "-o", "audio_reinit.o"], input=source, **options)
            body = "\n".join(method(source, name) for name in (
                "void AudManager::DeallocateDSound(", "void AudManager::ReallocateDSound("))
            subprocess.run(compiler + ["-x", "c++", "-", "-o", "probe"], input=FIXTURE + body + PROBE, **options)
            subprocess.run(["./probe"], **options)


FIXTURE = r"""
#include <cassert>
#include <string>
#include <utility>

std::string calls;
struct DupBuffCreator
{
    DupBuffCreator() { calls += '+'; }
    ~DupBuffCreator() { calls += '-'; }
};
DupBuffCreator* DUPBUFCREATORPTR {};
struct AudSound
{
    char id;
    void DeallocateSoundObjs() { calls += id; }
    void ReallocateSoundObjs() { calls += id - 'a' + 'A'; }
};
struct AudStream
{
    void DeallocateStreamObjs() { calls += 't'; }
    void ReallocateStreamObjs() { calls += 'T'; }
};
struct SoundObj { ~SoundObj() { calls += 'l'; } };
struct CDMan
{
    u8 gap0[8] {};
    i16 is_playing_ {};
    u8 gapA[10] {};
    u8 play_mode_ {};
};
struct DSGlobal
{
    CDMan* CDManager {};
    i32 CdManagerLoaded {}, result = 1, eax = 1;
    i16 lastEffects {}, lastMusic {};
    char* lastDevice {};
    void DeInit(i16 effects, i16 music)
    {
        calls += 'd';
        lastEffects = effects;
        lastMusic = music;
        if (music) CdManagerLoaded = 0;
    }
    i32 Init(u32 rate, u8 stereo, u32* flags, char* device, i16 effects, i16 music)
    {
        assert(rate == 22050 && stereo == 1);
        calls += 'i';
        lastEffects = effects;
        lastMusic = music;
        lastDevice = device;
        *flags |= 0x80;
        if (music) CdManagerLoaded = 1;
        return result;
    }
    bool EAXEnabled() { calls += 'e'; return eax != 0; }
};
DSGlobal* DSGlobalPtr {};
struct AudManager
{
    i32 HasDSound = 1, MaxSounds = 3, MaxStreams = 2, NumChannels = 2;
    i32 SampleRate = 22050, SteroOn = 1, AudFlags = 0x10;
    AudSound **Sounds {}, **Channels {};
    AudStream** Streams {};
    SoundObj* Listener {};
    i16 CDIsPlayer {};
    u8 CDTrack {}, CDMinute {}, CDSecond {}, CDFrame {};
    i8 CDPlayMode {};
    // Record the two external calls using in-memory position bytes.
    u32 (*GetCDPosition)(u8*,u8*,u8*,u8*) = [](u8* a,u8* b,u8* c,u8* d) -> u32 {
        calls += 'p';
        *a = 3; *b = 4; *c = 5; *d = 6;
        return 1;
    };
    i32 (*PlayCDTrack)(i32,u8,u8,u8,i32) = [](i32 a,u8 b,u8 c,u8 d,i32 restart) -> i32 {
        assert(a == 3 && b == 4 && c == 5 && d == 6 && restart == 1);
        assert(DSGlobalPtr->CDManager->play_mode_ == 1);
        calls += 'r';
        return 1;
    };
    void CreateListenerSoundObj()
    {
        assert(!Listener);
        calls += 'L';
        Listener = new SoundObj();
    }
    void DeallocateDSound(i16,i16);
    void ReallocateDSound(char*,i16,i16);
};
"""

PROBE = r"""
int main()
{
    DSGlobal backend;
    DSGlobalPtr = &backend;
    AudManager manager;
    AudSound a {'a'}, b {'b'};
    AudStream stream;
    AudSound* sounds[] {&a,nullptr,&b};
    AudSound* channels[] {&a,&b};
    AudStream* streams[] {nullptr,&stream};
    manager.Sounds = sounds;
    manager.Streams = streams;
    manager.Channels = channels;
    manager.Listener = new SoundObj();
    char device[] = "test";
    auto verify = [](const char* expected) {
        assert(calls == expected);
        calls.clear();
    };
    DUPBUFCREATORPTR = new DupBuffCreator();
    manager.DeallocateDSound(0,0);
    verify("+-");
    assert(!DUPBUFCREATORPTR && manager.Listener && channels[0] == &a);

    manager.DeallocateDSound(0,1);
    verify("d");
    assert(backend.lastEffects == 0 && backend.lastMusic == 1);
    assert(manager.Listener && channels[0] == &a && channels[1] == &b);
    manager.ReallocateDSound(device,0,1);
    verify("i");
    assert(backend.lastDevice == device && !DUPBUFCREATORPTR && manager.AudFlags == 0x90);

    // Sparse slots, effect-only restart, then repeated full shutdown
    // and reactivation. Existing slot owners and indexes are retained.
    manager.DeallocateDSound(1,0);
    verify("labtd");
    assert(!manager.Listener && !channels[0] && !channels[1]);
    assert(sounds[0] == &a && sounds[2] == &b && streams[1] == &stream);
    manager.ReallocateDSound(device,1,0);
    verify("+iABTeL");
    assert(manager.Listener && DUPBUFCREATORPTR);
    for (int i=0; i<32; ++i)
    {
        manager.DeallocateDSound(1,1);
        verify("-labtd");
        manager.ReallocateDSound(device,1,1);
        verify("+iABTeL");
    }

    CDMan state;
    backend.CDManager = &state;
    state.is_playing_ = 1;
    state.play_mode_ = 1;
    manager.DeallocateDSound(0,1);
    verify("-pd");
    assert(manager.CDTrack == 3 && manager.CDIsPlayer && manager.CDPlayMode == 1);
    state.play_mode_ = 0;
    manager.ReallocateDSound(device,0,1);
    verify("ir");
    // The backend was already loaded. No second resume.
    manager.ReallocateDSound(device,0,1);
    verify("i");
    manager.CDTrack = 0;
    backend.CdManagerLoaded = 0;
    manager.ReallocateDSound(device,0,1);
    verify("i");
    manager.CDTrack = 3;
    state.is_playing_ = 0;
    manager.DeallocateDSound(1,1);
    verify("labtpd");
    assert(!manager.CDIsPlayer && !manager.Listener);
    backend.eax = 0;
    manager.ReallocateDSound(device,1,1);
    verify("+iABTe");
    assert(!manager.Listener);

    manager.DeallocateDSound(1,0);
    verify("-abtpd");
    backend.result = 0;
    manager.ReallocateDSound(device,1,0);
    verify("+i");
    assert(!manager.HasDSound);
    manager.ReallocateDSound(device,1,1);
    verify("");
    manager.DeallocateDSound(0,0);
    verify("-");
    DSGlobalPtr = nullptr;
    manager.HasDSound = 1;
    manager.Sounds = nullptr;
    manager.Streams = nullptr;
    manager.Channels = nullptr;
    manager.DeallocateDSound(1,1);
    manager.ReallocateDSound(device,1,1);
    verify("");
}
"""


if __name__ == "__main__":
    unittest.main()
