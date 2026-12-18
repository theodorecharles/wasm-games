"""Low-memory 32-bit Open1560 checks using artificial stream records only."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import sound_stream
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import sound_stream
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "sound_stream"


class StreamTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            sound_stream.generate("")
        for path, (_, transform) in sound_stream.PORTS.items():
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "layout"):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_sound_stream(self):
        assembly = (CODE / "game.asm").read_bytes().decode("utf-8")
        source = sound_stream.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            ports = dict(sound_stream.PORTS)
            ports["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;")
                           .replace("    AudSound** Streams;", "    AudStream** Streams;"))
            for name, (digest, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = stage / name
                private = target.with_suffix(".private")
                with private.open("x") as fp:
                    fp.write(transform(raw.decode("utf-8")))
                private.replace(target)
            options = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=45)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + temp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem")]
            (stage / "sound_stream.cpp").write_text(source)
            subprocess.run(compiler + ["-c", "sound_stream.cpp", "-o", "stream.o"], **options)
            if shutil.which("nm"):
                imports = subprocess.run(["nm", "-uC", "stream.o"], text=True, capture_output=True,
                                         **options).stdout
                for symbol in ("StreamObj::DSLoadSoundBuffer(", "StreamObj::SetupNotifications()",
                               "StreamObj::SetStopEvent()", "StreamObj::~StreamObj()"):
                    self.assertIn(symbol, imports)

            # The backend destructor owns device shutdown. Exercise the actual
            # layout and portable methods using placement storage and explicit
            # cleanup of only the fields touched here.
            header = (stage / "mmaudio/streamobj.h").read_text()
            (stage / "records.h").write_text(header.replace("\nprivate:\n", "\npublic:\n"))
            probe = "\n".join((
                '#include "records.h"\n#include <cassert>\n#include <algorithm>\n#include <new>\n#include <vector>',
                method(source, "f32 streamLevel("),
                source[source.index("StreamObj::StreamObj()"):source.index("u32 StreamObj::GetWaveBytesOffset(")],
                source[source.index("struct IDirectSoundNotify;"):source.index("// game.asm 307944-307989.")],
                RECORDERS,
                source[source.index("i32 StreamObj::Init("):]
                    .replace("DSLoadSoundBuffer(name, flags)", "observeLoad(*this, name, flags)")
                    .replace("SetupNotifications()", "observeSetup(*this)")
                    .replace("Errorf(", "recordError("),
                CHECKS,
            ))
            (stage / "checks.cpp").write_text(probe)
            subprocess.run(compiler + ["checks.cpp", "-o", "checks"], **options)
            subprocess.run(["./checks"], **options)


RECORDERS = r"""
// Synthetic observations of the supplied ABI slots. No actual device,
// event handles, loader, worker or OS functions are linked.
struct Observations
{
    u32 status {}, cursor {};
    i32 statusResult {}, cursorResult {};
    bool setup {}, noBuffer {}, noNotify {};
    int stops {}, polls {}, reports {}, cursorReads {}, setups {};
    std::vector<int> releases;
} calls;

void recordError(const char* message)
{
    assert(message && *message);
    ++calls.reports;
}

StreamBufferMethods bufferTable {};
StreamNotifyMethods notifyTable {};
struct { const StreamBufferMethods* methods; } buffer {&bufferTable};
struct { const StreamNotifyMethods* methods; } notify {&notifyTable};

u32 ARTS_STDCALL releaseBuffer(IDirectSoundBuffer* ptr)
{
    assert(static_cast<void*>(ptr) == &buffer);
    calls.releases.push_back(2);
    return 0;
}

u32 ARTS_STDCALL releaseNotify(IDirectSoundNotify* ptr)
{
    assert(static_cast<void*>(ptr) == &notify);
    calls.releases.push_back(1);
    return 0;
}

i32 ARTS_STDCALL statusCall(IDirectSoundBuffer* ptr, u32* flags)
{
    assert(static_cast<void*>(ptr) == &buffer);
    ++calls.polls;
    if (!calls.statusResult) *flags = calls.status;
    return calls.statusResult;
}

i32 ARTS_STDCALL cursorCall(IDirectSoundBuffer* ptr, u32* play, u32* write)
{
    assert(static_cast<void*>(ptr) == &buffer && play && write && play != write);
    ++calls.cursorReads;
    *play = calls.cursor;
    *write = calls.cursor + 4;
    return calls.cursorResult;
}

i32 ARTS_STDCALL stopCall(IDirectSoundBuffer* ptr)
{
    assert(static_cast<void*>(ptr) == &buffer);
    ++calls.stops;
    return 0;
}

IDirectSoundBuffer* observeLoad(StreamObj& object, const char* name, ulong flags)
{
    assert(!std::strcmp(name, "synthetic") && flags == 0x20 && object.Flags == flags);
    return calls.noBuffer ? nullptr : reinterpret_cast<IDirectSoundBuffer*>(&buffer);
}

int observeSetup(StreamObj& object)
{
    assert(static_cast<void*>(object.Buffer) == &buffer);
    ++calls.setups;
    if (!calls.noNotify) object.Notify = &notify;
    return calls.setup;
}
"""


CHECKS = r"""
struct Reader
{
    std::vector<u8> data;
    i32 pos {};
    i32 Size() const { return i32(data.size()); }
    i32 Tell() const { return pos; }
    i32 Seek(i32 next)
    {
        if (next < 0 || next > Size()) return -1;
        return pos = next;
    }
    isize Read(void* out, isize bytes)
    {
        if (bytes < 0 || pos + bytes > Size()) return -1;
        std::memcpy(out, data.data() + pos, bytes);
        pos += bytes;
        return bytes;
    }
};

int main()
{
    assert(streamLevel(-1, 0, 1) == 0 && streamLevel(.5f, 0, 1) == .5f);
    assert(streamLevel(50, 0, 10) == 10 && streamLevel(-2, -1, 1) == -1);

    Reader reader {{
        'R','I','F','F', 50,0,0,0, 'W','A','V','E',
        'J','U','N','K', 1,0,0,0, 7,0,
        'f','m','t',' ', 16,0,0,0, 1,0,2,0, 0x80,0xbb,0,0, 0,0xee,2,0, 4,0,16,0,
        'd','a','t','a', 4,0,0,0, 0,0,0,0
    }};
    WaveRecord record;
    assert(readWaveRecord(reader, record));
    assert(record.bytes == 4 && record.offset == 54 && reader.Tell() == 54);
    assert(record.format[12] == 4 && !record.format[16] && !record.format[17]);
    Reader extended = reader;
    extended.pos = 0;
    extended.data.insert(extended.data.begin() + 46, 24, 0x55);
    extended.data[4] += 24;
    extended.data[26] += 24;
    WaveRecord other;
    assert(readWaveRecord(extended, other) && other.offset == 78 && other.format[17] == 0x55);
    for (i32 missing = 1; missing <= reader.Size(); ++missing)
    {
        Reader truncated = reader;
        truncated.data.resize(reader.Size() - missing);
        truncated.pos = 0;
        WaveRecord temp;
        assert(!readWaveRecord(truncated, temp));
    }
    for (int index : {0, 8, 16, 22, 26, 46, 50})
    {
        Reader malformed = reader;
        malformed.data[index] = 255;
        malformed.pos = 0;
        WaveRecord temp;
        assert(!readWaveRecord(malformed, temp));
    }

    alignas(StreamObj) unsigned char storage[sizeof(StreamObj)];
    auto& object = *new (storage) StreamObj;
    assert(!object.GetFileStreamPtr() && !object.Playing && object.NotificationCount == 16);
    assert(object.Volume == 1 && object.Frequency == 1 && object.Pan == 0);
    object.SetPlayingFlag(1);
    assert(object.Playing == 1);
    object.SetNumLoopIndices(2);
    assert(object.LoopCount == 2 && !object.PreviousLoopCount);
    object.Info->Format = record.format;
    object.Info->Bytes = 128;
    object.NotifyBytes = 8;
    object.DataBytes = 400;
    object.SetLoopPointInfo(4, 20, 5, 1, 0);
    assert(object.Loops[0].Start == 16 && object.Loops[0].End == 80);
    assert(object.Loops[0].Offset == 80 && object.Loops[0].Notification == 8);
    assert(object.Loops[0].Next == 1 && object.Loops[0].Count == 5);
    object.SetLoopPointInfo(6, 0, 9, -1, 1);
    assert(object.CurrentLoop == 1 && object.Loops[1].End == 400);
    assert(object.Loops[1].Offset == 120 && object.Loops[1].Notification == 32);
    object.SetLoopPointInfo(2, 32, 1, -1, -1);
    assert(object.CurrentLoop == 1 && object.Loops[1].End == 128);
    assert(object.Loops[1].Offset == 120 && object.Loops[1].Notification == 16);
    object.SetLoopPointInfo(5, 2, 0, 0, 1);
    object.SetLoopPointInfo(1, 2, 0, 0, -2);
    object.SetLoopPointInfo(1, 2, 0, 0, 2);
    assert(object.Loops[1].End == 128);
    object.SetNumLoopIndices(1);
    assert(object.LoopCount == 1 && object.PreviousLoopCount == 2 && !object.Loops[0].Played);
    object.SetNumLoopIndices(0);
    assert(!object.LoopCount && object.PreviousLoopCount == 1 && !object.Loops);
    bufferTable.Release = releaseBuffer;
    notifyTable.Release = releaseNotify;
    bufferTable.GetStatus = statusCall;
    bufferTable.GetCurrentPosition = cursorCall;
    bufferTable.Stop = stopCall;

    assert(!object.IsPlaying());
    object.Update();
    assert(!calls.polls && !calls.cursorReads);
    object.SetPlayingFlag(0);
    calls.noBuffer = true;
    assert(!object.Init("synthetic", 0x20) && !calls.setups && calls.releases.empty());
    calls.noBuffer = false;
    calls.noNotify = true;
    assert(!object.Init("synthetic", 0x20) && !object.Buffer && !object.Notify);
    assert(calls.releases == std::vector<int>{2});
    calls.noNotify = false;
    calls.releases.clear();
    assert(!object.Init("synthetic", 0x20) && !object.Buffer && !object.Notify && !object.Initialized);
    assert((calls.releases == std::vector<int>{1, 2}));
    calls.setup = true;
    assert(object.Init("synthetic", 0x20) && object.Buffer && object.Notify && object.Initialized);
    assert(calls.setups == 3 && calls.releases.size() == 2 && !object.IsPlaying());

    calls.status = 2;
    assert(!object.IsPlaying() && calls.reports == 1);
    calls.status = 3;
    assert(object.IsPlaying() && calls.reports == 2);
    calls.statusResult = -1;
    assert(!object.IsPlaying() && calls.reports == 3);
    calls.statusResult = 0;
    calls.status = 0;
    object.Update();
    assert(!calls.cursorReads);
    object.SetPlayingFlag(1);
    assert(object.IsPlaying());
    object.Info->Bytes = 128;
    calls.cursor = 120;
    object.Update();
    assert(calls.cursorReads == 1 && object.Progress == 120 && object.LastCursor == 120);
    object.SetPlayingFlag(0);
    calls.status = 1;
    calls.cursor = 8;
    calls.cursorResult = -1;
    object.Update();
    assert(calls.reports == 4 && object.Progress == 120 && object.LastCursor == 120);
    calls.cursorResult = 0;
    object.Update();
    assert(object.Progress == 136 && object.LastCursor == 8);
    object.SetNumLoopIndices(2);
    auto& loop = object.Loops[1];
    loop.End = 140;
    loop.Count = 2;
    loop.Next = -1;
    object.CurrentLoop = 1;
    calls.cursor = 11;
    object.Update();
    assert(object.Progress == 139 && !loop.Played);
    calls.cursor = 12;
    object.Update();
    assert(object.Progress == 140 && loop.Played == 1 && !calls.stops);
    object.Update();
    assert(loop.Played == 0 && calls.stops == 1 && object.CurrentLoop == 1);
    loop.Next = 0;
    loop.Count = 1;
    object.Update();
    assert(!loop.Played && calls.stops == 1 && object.CurrentLoop == 1);
    object.CurrentLoop = -1;
    object.Update();
    object.CurrentLoop = 2;
    object.Update();
    assert(calls.stops == 1);
    object.SetNumLoopIndices(0);
    object.Buffer = nullptr;
    object.Notify = nullptr;
    delete object.Info;
}
"""


if __name__ == "__main__":
    unittest.main()
