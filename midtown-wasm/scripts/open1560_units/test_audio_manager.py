"""Memory-only checks for the supplied AudManager slot and priority logic."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_manager, sound, sound_stream
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import method, stage_headers, PORT
else:
    import audio_manager, sound, sound_stream
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import method, stage_headers, PORT


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class SoundManagerTests(unittest.TestCase):
    def test_source(self):
        with self.assertRaises(ValueError):
            audio_manager.generate("")
        with self.assertRaises(ValueError):
            audio_manager._devices("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires original source and multilib")
    def test_manager(self):
        source = audio_manager.generate(ASM.read_text())
        self.assertNotIn("AudManager::CheckCDFile", source)
        self.assertNotIn("AudManager::PlayCDTrack", source)
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            for path, (digest, transform) in {**audio_manager.PORTS, **sound.PORTS}.items():
                raw = (CODE / path).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                (stage / path).unlink()
                (stage / path).write_text(transform(raw.decode()))
            header = (CODE / "mmaudio/manager.h").read_text().replace(
                "#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;").replace(
                "AudSound** Streams;", "AudStream** Streams;")
            (stage / "mmaudio/manager.h").unlink()
            (stage / "mmaudio/manager.h").write_text(header)
            cmd = ["c++", "-std=c++17", "-m32", "-Wno-invalid-offsetof",
                   "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                   "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                   "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                   "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            opts = dict(cwd=tmp, check=True, timeout=30, text=True, env=dict(os.environ, TMPDIR=tmp))
            subprocess.run(cmd + ["-fsyntax-only"], input=source, **opts)
            body = source[source.index("void AudManager::SetNumChannels"):source.index("void AudManager::Update()")]
            boundary = source[source.index("void AudManager::Enable("):source.index("CReverb* AudManager::")]
            fixture = HOST + body + boundary + CHECKS
            subprocess.run(cmd + ["-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                                  "-o", "manager"], input=fixture, **opts)
            subprocess.run([str(stage / "manager")], cwd=tmp, check=True, timeout=5)

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires original source and multilib")
    def test_shutdown_order(self):
        asm = ASM.read_text()
        manager = audio_manager.generate(asm)
        stream = sound_stream.generate(asm)
        listener = sound.generate(asm)
        fixture = "\n".join((
            LIFETIME,
            method(manager, "AudManager::~AudManager("),
            method(manager, "void AudManager::RemoveSoundFromPlayList(AudSound*"),
            manager[manager.index("namespace {\ntemplate<class T> i32 addSlot"):manager.index("void AudManager::StopAllSounds(")],
            method(stream, "AudStream::AudStream("),
            method(stream, "AudStream::~AudStream("),
            method(stream, "void AudStream::DeallocateStreamObjs("),
            method(listener, "AudHead::AudHead("),
            method(listener, "AudHead::~AudHead("),
            LIFETIME_CHECKS,
        ))
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            compiler = ["c++", "-std=c++17", "-m32", "-fsanitize=address,undefined",
                        "-fno-sanitize-recover=all", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                        "-D__wasm__", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + str(CODE), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-", "-o", "shutdown"]
            subprocess.run(compiler, input=fixture, text=True, cwd=tmp, env=dict(os.environ, TMPDIR=tmp),
                           check=True, timeout=30)
            subprocess.run(["./shutdown"], cwd=tmp, check=True, timeout=5)


LIFETIME = r"""
#include <cassert>
#include <cstdlib>
struct AudManager;
struct AudHead;
struct AudSound;
struct AudStream;
struct Matrix34 {};
AudManager* AUDMGRPTR {};
AudManager* AudMgr() { return AUDMGRPTR; }
static int errors, voices, stops, deletedSounds, closed, freedCache;
void Errorf(const char*, ...) { ++errors; }
struct StreamObj {
    bool playing {true};
    StreamObj() { ++voices; }
    ~StreamObj() { --voices; }
    bool IsPlaying() const { return playing; }
    void SetStopEvent() { assert(playing); playing=false; ++stops; }
};
struct AudStream {
    i32 ManagerIndex {-1}, Count {};
    ulong CtrlFlags {};
    char** Names {};
    f32 *Volumes {}, *Frequencies {}, *Pans {};
    StreamObj** Objects {};
    void SetPriority(i32) {}
    void SetName(const char*) {}
    AudStream(ulong,i32,i16);
    ~AudStream();
    void DeallocateStreamObjs();
};
constexpr int streamNameBytes=80;
struct AudHead {
    Matrix34* Head;
    AudHead(Matrix34*);
    ~AudHead();
};
struct AudSound {
    i32 slot;
    ~AudSound();
};
struct Cache { ~Cache() { ++freedCache; } } *DUPBUFCREATORPTR;
struct Backend {
    ~Backend() { assert(!voices && freedCache==closed+1); ++closed; }
} *DSGlobalPtr;
struct { void RemoveChild(AudManager*) { assert(false); } } scene;
auto* Sim() { return &scene; }
struct AudManager {
    i32 MaxSounds=3, MaxStreams=2, NumChannels=3, NumStreams=0, NumSounds=0;
    bool HasDSound=true, SfxOn=true;
    AudSound** Sounds=new AudSound*[MaxSounds]{};
    AudStream** Streams=new AudStream*[MaxStreams]{};
    AudSound** Channels=new AudSound*[NumChannels]{};
    AudHead* Head {};
    char *DefaultDeviceName {}, *Listener {}, *Reverb {};
    AudManager() {
        assert(!AUDMGRPTR);
        AUDMGRPTR=this;
        DUPBUFCREATORPTR=new Cache;
        DSGlobalPtr=new Backend;
    }
    ~AudManager();
    void arts_free(void* p) { std::free(p); }
    bool GetParentNode() { return false; }
    void RemoveSoundFromPlayList(AudSound*);
    i32 AddStream(AudStream*);
    i32 AddSound(AudSound*);
    void RemoveSound(AudSound*,i32);
    void RemoveStream(AudStream*,i32);
};
AudSound::~AudSound() {
    ++deletedSounds;
    AudMgr()->RemoveSoundFromPlayList(this);
    AudMgr()->RemoveSound(this,slot);
}
"""

LIFETIME_CHECKS = r"""
int main() {
    Matrix34 matrix;
    // Owners destroyed during effects-off and after a failed reopen must
    // leave neither dangling slots nor stale channel pointers.
    {
        AudManager m;
        auto* a=new AudSound{0};
        auto* b=new AudSound{1};
        assert(m.AddSound(a)==0 && m.AddSound(b)==1);
        m.Channels[2]=a;
        m.SfxOn=false;
        { AudStream off(0,1,0); assert(m.Streams[0]==&off); }
        assert(!m.NumStreams && !m.Streams[0]);
        m.HasDSound=false;
        { AudStream failed(0,1,0); assert(m.Streams[0]==&failed); }
        assert(!m.NumStreams && !m.Streams[0]);
        delete a;
        assert(!m.Sounds[0] && !m.Channels[2] && m.NumSounds==1);
        { AudHead head(&matrix); assert(m.Head==&head); }
        assert(!m.Head);
    }
    assert(deletedSounds==2 && closed==1 && !AUDMGRPTR);
    // Manager destruction stops active voices and detaches the borrowed
    // camera without taking ownership of either external wrapper.
    auto* manager=new AudManager;
    auto* head=new AudHead(&matrix);
    auto* stream=new AudStream(0,3,0);
    stream->Objects[1]=new StreamObj;
    assert(voices==1);
    delete manager;
    assert(!stream->Objects[1] && !voices && stops==1 && closed==2 && !AUDMGRPTR);
    delete stream;
    delete head;
    // Reusing a slot in a different manager cannot unregister its new owner.
    auto* old=new AudManager;
    auto* retained=new AudStream(0,1,0);
    auto* previous=new AudHead(&matrix);
    delete old;
    {
        AudManager next;
        AudStream active(0,1,0);
        AudHead current(&matrix);
        delete retained;
        delete previous;
        assert(next.Head==&current && next.NumStreams==1 && next.Streams[0]==&active);
    }
    AudStream offline(0,1,0);
    assert(!offline.Objects && !errors && closed==4 && freedCache==4);
}
"""


HOST = r"""
#include <algorithm>
#include <cassert>
#include <limits>
static i32 errors {};
struct { int checks {}; void SanityCheck() { ++checks; } } ALLOCATOR;
struct DSGlobal {
    int Flags {}, AudFlags {}, BitDepth {};
    void SetBitDepth(i32);
    u32 EAXEnabled();
    u32 IsAlwaysEAX();
    u32 AlwaysEAX(u32);
    u32 DSound3DEnabled();
    void DisableEAXFlag();
};
void Errorf(const char*, ...) { ++errors; }
struct AudSound
{
    i32 Priority, effect {}, playing {1}, layered {1}, stops {}, echoes {}, resets {};
    i32 GetEffect() const { return effect; }
    i32 AllOneShotLayersPlaying() const { return layered; }
    i32 IsPlaying(i32) const { return playing; }
    void Stop() { playing = 0; ++stops; }
    void StopEchoBuffers() { ++echoes; }
    void SetPlayPosition(ulong pos) { assert(!pos); ++resets; }
};
struct AudStream
{
    i32 playing {1};
    i32 IsPlaying() const { return playing; }
    void Stop() { playing = 0; }
};
struct AudManager
{
    i32 SfxOn {1}, HasDSound {1}, NumChannels {}, MaxSounds {4}, MaxStreams {1}, NumSounds {}, NumStreams {};
    AudSound* Sounds[4] {};
    AudStream* Streams[1] {};
    AudSound** Channels {};
    i16 CdMusicOn {}, lastEffects {}, lastMusic {};
    i32 released {}, allocated {};
    char* DefaultDeviceName {};
    char* selected {};
    void Enable(char*, i16, i16);
    void Disable(i16, i16);
    void ReallocateDSound(char* name, i16 effects, i16 music)
    {
        ++allocated;
        selected = name;
        lastEffects = effects;
        lastMusic = music;
    }
    void DeallocateDSound(i16 effects, i16 music)
    {
        ++released;
        lastEffects = effects;
        lastMusic = music;
    }
    void SetNumChannels(i32);
    i32 CheckPriority(i32, i32, i32);
    void RemoveSoundFromPlayList(i32);
    void RemoveSoundFromPlayList(AudSound*);
    void RemoveSound(AudSound*, i32);
    void RemoveStream(AudStream*, i32);
    i32 AddSound(AudSound*);
    i32 AddStream(AudStream*);
    void StopAllSounds();
};
"""

CHECKS = r"""
int main()
{
    AudManager m;
    AudSound a {3}, b {1}, c {7}, d {7};
    AudStream stream, other;
    m.HasDSound = 0;
    m.SetNumChannels(2);
    assert(!m.NumChannels && m.AddSound(&a) == -1);
    m.HasDSound = 1;
    assert(m.AddSound(&a) == 0 && m.AddSound(&b) == 1 && m.AddSound(&c) == 2 && m.AddSound(&d) == 3);
    assert(m.AddSound(&a) == -1 && m.NumSounds == 4);
    assert(!m.CheckPriority(0, -1, -1));
    m.SetNumChannels(2);
    assert(m.CheckPriority(0, -1, -1) && m.CheckPriority(1, -1, -1));
    assert(!m.CheckPriority(-1, -1, 100) && !m.CheckPriority(4, -1, 100));
    assert(!m.CheckPriority(2, -1, 1) && !b.stops);
    assert(m.CheckPriority(2, -1, -1) && b.stops == 1);
    assert(m.Channels[0] == &a && m.Channels[1] == &c);
    assert(m.CheckPriority(2, 0, 100) && !a.stops);
    c.effect = 4;
    c.layered = 0;
    assert(m.CheckPriority(3, -1, 1) && m.Channels[1] == &d);
    assert(!c.stops);
    m.SetNumChannels(4);
    assert(m.Channels[0] == &a && m.Channels[1] == &d && !m.Channels[2] && !m.Channels[3]);
    assert(m.CheckPriority(0, -1, 0));
    m.RemoveSoundFromPlayList(0);
    assert(!m.Channels[0] && !m.Channels[2] && m.Channels[1] == &d);
    m.RemoveSoundFromPlayList(&d);
    assert(!m.Channels[1]);
    m.SetNumChannels(1);
    assert(m.CheckPriority(0, -1, -1) && m.CheckPriority(2, -1, -1));
    assert(a.stops == 1 && m.Channels[0] == &c);
    assert(m.AddStream(&stream) == 0 && m.AddStream(&other) == -1);
    m.StopAllSounds();
    assert(!stream.playing && !d.playing && d.stops == 1 && a.stops == 1);
    assert(a.echoes == 1 && b.echoes == 1 && c.resets == 1 && d.resets == 1);
    m.RemoveStream(&other, 0);
    m.RemoveStream(&stream, -1);
    m.RemoveSound(&c, -1);
    m.RemoveSound(&a, 1);
    assert(errors == 4 && m.NumSounds == 4 && m.NumStreams == 1);
    m.RemoveStream(&stream, 0);
    m.RemoveSound(&a, 0);
    assert(m.NumStreams == 0 && m.NumSounds == 3 && m.AddSound(&a) == 0);
    m.SetNumChannels(-1);
    assert(!m.NumChannels && !m.Channels);
    char name[] = "Default";
    m.DefaultDeviceName = name;
    m.CdMusicOn = 1;
    m.Disable(-1, -1);
    assert(m.released == 1 && !m.SfxOn && !m.CdMusicOn);
    m.Disable(-1, -1);
    assert(m.released == 1);
    m.Enable(nullptr, -1, -1);
    assert(m.selected == name && m.allocated == 1 && m.SfxOn && m.CdMusicOn);
    m.Enable(name, 1, 1);
    assert(m.allocated == 1 && ALLOCATOR.checks == 4);
    m.HasDSound = 0;
    m.Disable(1, 1);
    assert(m.released == 2 && !m.lastEffects && m.lastMusic);
    DSGlobal ds;
    ds.SetBitDepth(16);
    assert(!ds.BitDepth);
    ds.Flags = 2;
    ds.SetBitDepth(16);
    assert(ds.BitDepth == 16);
    ds.AudFlags = 0x90;
    assert(ds.EAXEnabled() == 0x80 && ds.DSound3DEnabled() == 0x10 && !ds.IsAlwaysEAX());
    assert(ds.AlwaysEAX(1) == 0x190 && ds.IsAlwaysEAX() == 0x100);
    ds.DisableEAXFlag();
    assert(!ds.EAXEnabled() && ds.AlwaysEAX(0) == 0x10);
}
"""


if __name__ == "__main__":
    unittest.main()
