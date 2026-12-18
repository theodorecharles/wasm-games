"""32-bit synthetic StreamObj tests with the real wave and voice-buffer modules."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import commentary, sound_stream, web_stream
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import commentary, sound_stream, web_stream
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "web_stream"


class WebStreamTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            web_stream.generate("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires supplied engine and C++")
    def test_browser_stream(self):
        assembly = (CODE / "game.asm").read_text()
        stop_now = method(commentary.generate(assembly), "void mmVoiceCommentary::StopNow()")
        self.assertNotIn("while", stop_now)
        stream = sound_stream.generate(assembly)
        web = web_stream.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            ports = dict(sound_stream.PORTS)
            ports["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;")
                          .replace("    AudSound** Streams;", "    AudStream** Streams;"))
            for name, (pin, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), pin)
                target = stage / name
                private = target.with_suffix(".private")
                with private.open("x") as out:
                    out.write(transform(raw.decode("utf-8")))
                private.replace(target)
            opts = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), check=True, timeout=45)
            common = ["c++", "-m32", "-std=c++17", "-I" + str(PORT)]
            compiler = common + ["-Wall", "-Wno-invalid-offsetof", "-DARTS_STANDALONE",
                                 "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-include", "cfloat",
                                 "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                                 "-I" + tmp, "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                                 "-I" + str(ENGINE_ROOT / "vendor/mem")]
            (stage / "stream.cpp").write_text(web)
            subprocess.run(compiler + ["-c", "stream.cpp", "-o", "stream.o"], **opts)
            if shutil.which("nm"):
                imports = subprocess.run(["nm", "-uC", "stream.o"], text=True, capture_output=True, **opts).stdout
                for symbol in ("mm1::createSoundBuffer(", "mm1::parseWave(", "OpenFile("):
                    self.assertIn(symbol, imports)
                for symbol in ("SetEvent", "WaitFor", "CreateThread", "HandleNotifications", "Sleep"):
                    self.assertNotIn(symbol, imports)
            header = (stage / "mmaudio/streamobj.h").read_text()
            (stage / "records.h").write_text(header.replace("\nprivate:\n", "\npublic:\n"))
            # Use the real staged layout, constructor, Init, IsPlaying and
            # cursor math. Only file I/O and the asynchronous device are synthetic.
            core = (stream[stream.index("StreamObj::StreamObj()"):stream.index("namespace {\n// game.asm 307812")]
                    + stream[stream.index("struct IDirectSoundNotify;"):])
            fixture = (RECORDERS + core + web[web.index("namespace {"):] + COMMENTARY
                       + stop_now + CHECKS).replace("Errorf(", "recordError(")
            (stage / "checks.cpp").write_text(fixture)
            for name in ("web_sound_buffer", "web_wave"):
                subprocess.run(common + ["-c", PORT / (name + ".cpp"), "-o", name + ".o"], **opts)
            subprocess.run(compiler + ["checks.cpp", "web_sound_buffer.o", "web_wave.o", "-o", "checks"], **opts)
            subprocess.run(["./checks"], **opts)


RECORDERS = r'''
#include "records.h"
#include "web_audio.h"
#include "web_sound_buffer.h"
#include "web_spatial.h"
#include "web_wave.h"
#include <cassert>
#include <string>
#include <vector>
#include <memory>
#include <new>

static_assert(sizeof(void*) == 4 && sizeof(StreamObj) == 0x138);
struct Manager { int SampleRate {22050}; } manager;
Manager* AudMgr() { return &manager; }
int errors, opened, closed, created, released, starts, stops, requests;
void recordError(const char*, ...) { ++errors; }
bool badWave, shortRead, tooLarge, noFile, noVoice, badCursor, lost, rejectPlay, rejectSeek, rejectStop;
std::string fileName, directory;

struct Stream
{
    std::vector<u8> body;
    Stream() { ++opened; }
    ~Stream() { ++closed; }
    i32 Size() { return tooLarge ? 0x7fffffff : i32(body.size()); }
    i32 Read(void* out, i32 n)
    {
        assert(n == i32(body.size()));
        std::memcpy(out, body.data(), n);
        return n - int(shortRead);
    }
};
Ptr<Stream> OpenFile(const char* file, const char* folder, const char* ext, i32 id, const char* desc)
{
    ++requests;
    assert(!desc && !id && !std::strcmp(ext, ".wav"));
    fileName = file;
    directory = folder;
    if (noFile) return nullptr;
    auto s = std::make_unique<Stream>();
    s->body = {'R','I','F','F',44,0,0,0,'W','A','V','E','f','m','t',' ',16,0,0,0,
               1,0,1,0,0x22,0x56,0,0,0x44,0xac,0,0,2,0,16,0,'d','a','t','a',8,0,0,0,1,2,3,4,5,6,7,8};
    if (badWave) s->body[20] = 3;
    if (fileName.find("OTHER") == 0)
    {
        s->body[24] = 0x11; s->body[25] = 0x2b;
        s->body[28] = 0x22; s->body[29] = 0x56;
    }
    return s;
}

struct Voice
{
    bool live {}, playing {};
    int pos {}, gain {}, pan {};
    unsigned hz {};
};
Voice voices[40];
Voice& active(int handle)
{
    assert(handle > 0 && handle <= created && voices[handle].live);
    return voices[handle];
}
namespace mm1 {
IDirectSound3DBuffer* createSpatialBuffer(IDirectSoundBuffer*, int) { assert(false); return nullptr; }
namespace audio {
int create(const u8* pcm, unsigned bytes, unsigned channels, unsigned bits, unsigned rate)
{
    assert(bytes == 8 && pcm[0] == 1 && pcm[7] == 8 && channels == 1 && bits == 16);
    if (noVoice) return 0;
    assert(created < 39);
    auto& v = voices[++created];
    v.live = true;
    v.hz = rate;
    return created;
}
int duplicate(int) { assert(false); return 0; }
bool fill(int, const u8*, unsigned) { assert(false); return false; }
bool release(int h)
{
    auto& v = active(h);
    assert(!v.playing);
    v.live = false;
    ++released;
    return true;
}
bool play(int h, bool loop)
{
    auto& v = active(h);
    assert(!loop && !v.playing);
    if (rejectPlay) return false;
    v.playing = true;
    ++starts;
    return true;
}
bool stop(int h)
{
    if (rejectStop) return false;
    active(h).playing = false;
    ++stops;
    return true;
}
bool seek(int h, unsigned pos)
{
    if (rejectSeek) return false;
    active(h).pos = int(pos);
    return true;
}
bool setVolume(int h, int n) { active(h).gain = n; return true; }
bool setPan(int h, int n) { active(h).pan = n; return true; }
bool setFrequency(int h, unsigned n) { active(h).hz = n; return true; }
int cursor(int h) { return badCursor ? -1 : active(h).pos; }
int status(int h) { return lost ? -1 : int(active(h).playing); }
}
}
'''


COMMENTARY = r"""
struct StreamController
{
    StreamObj& object;
    i32 polls {}, stops {};
    i16 IsPlaying()
    {
        assert(++polls <= 2);
        return object.IsPlaying();
    }
    void Stop()
    {
        ++stops;
        object.SetStopEvent();
    }
};
struct mmVoiceCommentary
{
    StreamController* Stream;
    u32 Pending;
    void StopNow();
};
"""


CHECKS = r'''
int main()
{
    constexpr ulong flags = 0x101e0;
    char first[] = "FIRST";
    char other[] = "OTHER.11K";
    {
        StreamObj obj;
        assert(!obj.SetupNotifications());
        assert(obj.Init(first, flags) && obj.Buffer && obj.Initialized);
        assert(obj.GetFileStreamPtr() && obj.DataBytes == 8 && obj.DataOffset == 44);
        assert(obj.Info->Bytes == 8 && obj.Info->Flags == flags && obj.Info->Format[12] == 2);
        assert(obj.SampleRate == 22050 && obj.NotifyBytes == 8268);
        assert(!obj.Worker && !obj.Events && !obj.Notify && !obj.NotificationPositions);
        assert(fileName == "FIRST.22k" && directory == "aud\\aud22\\vcaud");
        int id = mm1::soundBufferHandle(obj.Buffer);
        auto& v = active(id);
        assert(!obj.IsPlaying());
        obj.SetFrequencyEvent(1.5f); obj.SetVolumeEvent(0.5f); obj.SetPanEvent(-0.25f);
        assert(v.hz == 33075 && v.gain == -5000 && v.pan == -2500);
        obj.SetPlayOneShotEvent(first);
        assert(!obj.Playing && obj.IsPlaying() && starts == 1);
        v.pos = 4;
        obj.Update();
        assert(obj.Progress == 4 && obj.LastCursor == 4);
        obj.SetPlayOneShotEvent(other);
        assert(errors == 1 && starts == 1 && requests == 1 && v.playing);
        v.pos = 8; v.playing = false;
        assert(!obj.IsPlaying());
        obj.SetPlayOneShotEvent(first);
        assert(v.playing && v.pos == 0 && obj.Progress == 0 && starts == 2);
        StreamController controller {obj};
        mmVoiceCommentary commentary {&controller, 0xff};
        rejectStop = true;
        const int previousErrors = errors;
        commentary.StopNow();
        assert(controller.polls == 2 && controller.stops == 1 && !commentary.Pending);
        assert(errors > previousErrors && obj.IsPlaying());
        rejectStop = false;
        controller.polls = 0;
        commentary.Pending = 0x80;
        commentary.StopNow();
        assert(controller.polls == 2 && controller.stops == 2 && !commentary.Pending);
        assert(!obj.IsPlaying() && !v.playing);
        controller.polls = 0;
        commentary.StopNow();
        assert(controller.polls == 1 && controller.stops == 2);
        noFile = true;
        assert(obj.Play(other) != 0 && obj.Buffer && !std::strcmp(obj.Name, first));
        noFile = false;
        rejectPlay = true;
        assert(obj.Play(other) != 0 && mm1::soundBufferHandle(obj.Buffer) == id);
        rejectPlay = false;
        assert(obj.Play(other) == 0 && !v.live && obj.IsPlaying());
        assert(directory == "aud\\aud11\\vcaud" && fileName == other);
        auto& second = active(mm1::soundBufferHandle(obj.Buffer));
        assert(second.hz == 16537 && second.gain == -5000 && second.pan == -2500);
        obj.SetVolumeEvent(-1); obj.SetPanEvent(4); obj.SetFrequencyEvent(100);
        assert(second.gain == -10000 && second.pan == 10000 && second.hz == 100000);
        obj.SetFrequencyEvent(-1); assert(second.hz == 100);
        obj.SetStopEvent();
        obj.SetNumLoopIndices(1);
        obj.SetLoopPointInfo(1, 0, 1, -1, 0);
        assert(obj.Play() == 0 && second.pos == 2);
        obj.SetStopEvent();
        obj.SetLoopPointInfo(1, 3, 2, -1, 0);
        assert(obj.Play() != 0 && !obj.IsPlaying());
    }
    for (bool* fail : {&badWave, &noFile, &shortRead, &tooLarge, &noVoice, &badCursor, &lost})
    {
        *fail = true;
        StreamObj bad;
        assert(!bad.Init(first, flags) && !bad.Buffer && !bad.IsPlaying());
        *fail = false;
    }
    manager.SampleRate = 11025;
    {
        StreamObj obj;
        assert(obj.Init("A", flags) && fileName == "A.11k" && directory == "aud\\aud11\\vcaud");
        assert(obj.Init("A.22K", flags) && fileName == "A.22K" && directory == "aud\\aud22\\vcaud");
        assert(obj.Init("A.44K", flags) && fileName == "A.44K" && directory == "aud\\aud11\\vcaud");
        rejectSeek = true;
        assert(obj.Play() != 0 && !obj.IsPlaying());
        rejectSeek = false;
        assert(obj.Play() == 0 && obj.IsPlaying()); // destructor must stop the active source
    }
    for (const char* name : {"", "../A", ".22k", "A\\B",
                             "ABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZABCDEFGHIJKLMNOPQRSTUVWXYZ"})
    {
        StreamObj invalid;
        assert(!invalid.Init(name, flags));
    }
    assert(created == released && opened == closed && stops > 0);
}
'''
