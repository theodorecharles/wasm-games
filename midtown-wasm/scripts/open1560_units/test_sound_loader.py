"""Host-only SoundObj loading tests with synthetic files and silent output."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_cache, audio_manager, sound, sound_buffer, sound_loader
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT
else:
    import audio_cache, audio_manager, sound, sound_buffer, sound_loader
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "sound_loader"


class SoundLoaderTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "sound loader assembly"):
            sound_loader.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and multilib")
    def test_loader(self):
        assembly = (CODE / "game.asm").read_text()
        source = sound_loader.generate(assembly)
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            stage = Path(tmp)
            ports = {**sound.PORTS, **audio_manager.PORTS, **audio_cache.PORTS}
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
            compiler = ["c++", "-std=c++17", "-m32", "-DARTS_STANDALONE", "-D__wasm__", "-DARTS_TARGET_BUILD=1560",
                        "-include", "cstring", "-include", "cfloat", "-include", str(CODE / "arts_pch.h"),
                        "-I" + tmp, "-I" + str(CODE), "-I" + str(CODE / "data7"), "-I" + str(PORT),
                        "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                        "-ffunction-sections", "-fdata-sections", "-fno-rtti"]
            opts = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=45)
            subprocess.run([*compiler, "-x", "c++", "-", "-c", "-o", "loader.o"], input=source, **opts)

            # Exercise the real cache, buffer ABI, PCM conversion and parser.
            # Supply only the in-memory file, mixer settings and output hooks.
            obj = sound_buffer.generate(assembly).replace("delete ListenerEAX;", "assert(!ListenerEAX);")
            obj = obj.replace("delete SecondaryEAX;", "assert(!SecondaryEAX);")
            probe = "#include <cassert>\n" + obj + audio_cache.generate(assembly)
            probe += source.replace("namespace {", FIXTURE + "\nnamespace {", 1) + CHECKS
            subprocess.run([*compiler, "-Wl,--gc-sections", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-no-pie", "-o", "loader",
                            str(PORT / "web_sound_buffer.cpp"), str(PORT / "web_wave.cpp"), "-x", "c++", "-"],
                           input=probe, **opts)
            subprocess.run([str(stage / "loader")], cwd=tmp, check=True, timeout=5)


FIXTURE = r"""
#include "web_audio.h"
#include "web_spatial.h"
#include <cstdlib>
#include <string>

DupBuffCreator* DUPBUFCREATORPTR {};
DSGlobal* DSGlobalPtr {};
char* arts_strdup(const char* name) { return ::strdup(name); }
void arts_free(void* ptr) { std::free(ptr); }
void Errorf(const char*, ...) { std::abort(); }
void Displayf(const char*, ...) { std::abort(); }
void Abortf(const char*, ...) { std::abort(); }
static ulong dummyFlags;
const ulong AudSound::Get3DFlags() { return dummyFlags; }

struct TestWave
{
    u8 data[1024] {
        'R','I','F','F',44,0,0,0,'W','A','V','E',
        'f','m','t',' ',16,0,0,0,1,0,1,0,0x22,0x56,0,0,
        0x44,0xac,0,0,2,0,16,0,'d','a','t','a',8,0,0,0,
        0,128,255,255,0,0,255,127
    };
    i32 declared = 52, available = 52, opens = 0, position = 0;
    bool seekError = false;
    bool missing = false;
    std::string key, folder;
    i32 Size() { return declared; }
    i32 Seek(i32 n)
    {
        if (seekError || n < 0 || n > declared) return -1;
        return position = n;
    }
    i32 Read(void* ptr, i32 n)
    {
        n = std::min(n, available - position);
        assert(n >= 0 && position + n <= i32(sizeof(data)));
        std::memcpy(ptr, data + position, n);
        position += n;
        return n;
    }
} fileData, diskBank, diskIndex;

void buildBank(TestWave& bank)
{
    bank.position = bank.declared = 0;
    // Two audible records, zero-sized interior slots. Populate both
    // boundary slots to exercise the resident table and a disk offset.
    for (int i = 0; i < 26; ++i)
    {
        u32 size = (i == 0 || i == 25) ? 8 : 0;
        u8* p = bank.data + bank.declared;
        std::memcpy(p, &size, 4);
        std::memcpy(p + 4, fileData.data + 20, 16);
        p[20] = p[21] = 0;
        if (size)
        {
            std::memcpy(p + 22, fileData.data + 44, size);
            p[22] = i;
        }
        bank.declared += 22 + size;
    }
    bank.available = bank.declared;
}

TestWave* openSynthetic(const char* key, const char* folder, const char* ext, i32 id, const char* desc)
{
    if (!std::strcmp(folder, "aud"))
    {
        assert(!std::strcmp(key, "fixture") && !id && !desc);
        assert(!std::strcmp(ext, ".adf") || !std::strcmp(ext, ".ind"));
        auto& selected = !std::strcmp(ext, ".adf") ? diskBank : diskIndex;
        ++selected.opens;
        selected.position = 0;
        return selected.missing ? nullptr : &selected;
    }
    assert(!std::strcmp(ext, ".wav") && !id && !desc);
    fileData.position = 0;
    fileData.key = key;
    fileData.folder = folder;
    ++fileData.opens;
    return fileData.missing ? nullptr : &fileData;
}

namespace mm1 {
static bool spatialReady;
static IDirectSound3DBuffer spatialSource;
IDirectSound3DBuffer* createSpatialBuffer(IDirectSoundBuffer*, int)
{
    return spatialReady ? &spatialSource : nullptr;
}
namespace audio {
static int live, uploads, handles, lostHandle;
static unsigned size, depth;
static u8 last[8];
static bool failFill, failCreate;
int create(const u8* pcm, unsigned bytes, unsigned channels, unsigned bits, unsigned rate)
{
    assert(pcm == nullptr && channels == 1 && rate == 22050);
    if (failCreate) return 0;
    size = bytes;
    depth = bits;
    ++live;
    return ++handles;
}
int duplicate(int) { ++live; return ++handles; }
bool fill(int, const u8* pcm, unsigned bytes)
{
    assert(pcm && bytes == size && bytes <= sizeof(last));
    ++uploads;
    std::memcpy(last, pcm, bytes);
    return !failFill;
}
bool release(int handle) { assert(handle > 0 && live > 0); --live; return true; }
int status(int handle) { return handle == lostHandle ? -1 : 0; }
int cursor(int) { return 0; }
bool play(int, bool) { std::abort(); }
bool stop(int) { return true; }
bool seek(int, unsigned) { return true; }
bool setVolume(int, int) { return true; }
bool setFrequency(int, unsigned) { return true; }
bool setPan(int, int) { return true; }
} // namespace audio
} // namespace mm1

struct MixerState {
    i32 SampleRate = 22050, NotDsound3D = 0, BitDepth = 1;
    UIWaveData* ui_waves_ {};
    u8 byte90 {};
    i32 field_B4 {};
    char Name[100] {};
};
static MixerState mixer;
#define AUDMGRPTR (&mixer)
#define DSGlobalPtr (&mixer)
#define OpenFile openSynthetic
"""

CHECKS = r"""
int main()
{
    using namespace mm1;
    using namespace mm1::audio;
    {
        SoundObj sound;
        assert(!sound.DSCreateSoundBuffer(nullptr, 1));
        assert(!sound.DSCreateSoundBuffer(&sound.Buffer, 0) && !sound.Buffer);
        assert(!sound.DSFillSoundBuffer(nullptr));
        assert(!sound.DSLoadSoundBuffer(static_cast<const char*>(nullptr), 0));
        for (const char* invalid : {"", ".11K", "sound/path", "..\\s", "C:x"})
            assert(!sound.DSLoadSoundBuffer(invalid, 0));
        assert(!sound.DSLoadSoundBuffer(std::string(76, 's').c_str(), 0));
        mixer.SampleRate = 44100;
        assert(!sound.DSLoadSoundBuffer("beep", 0) && !fileData.opens);
        mixer.SampleRate = 22050;
        fileData.missing = true;
        assert(!sound.DSLoadSoundBuffer("beep", 0));
        assert(fileData.key == "beep.22k" && fileData.folder == "aud\\aud22");
        assert(!sound.DSLoadSoundBuffer("beep.11K", 0));
        assert(fileData.key == "beep.11K" && fileData.folder == "aud\\aud11");
        mixer.SampleRate = 11025;
        assert(!sound.DSLoadSoundBuffer("x", 0));
        assert(fileData.key == "x.11k" && fileData.folder == "aud\\aud11");
        assert(!sound.DSLoadSoundBuffer("bell.22k", 0));
        assert(fileData.key == "bell.22k" && fileData.folder == "aud\\aud22");
        assert(!sound.DSLoadSoundBuffer("bell.44K", 0));
        assert(fileData.key == "bell.44K" && fileData.folder == "aud\\aud11");
        mixer.SampleRate = 22050;

        fileData.missing = false;
        for (int bad : {-1, 0, 11, 0x10000000})
        {
            fileData.declared = bad;
            assert(!sound.DSLoadSoundBuffer("beep", 0));
        }
        fileData.declared = 52;
        for (int n = 0; n < 52; ++n)
        {
            fileData.available = n;
            assert(!sound.DSLoadSoundBuffer("beep", 0));
        }
        fileData.available = 52;
        fileData.data[40] = 9;
        assert(!sound.DSLoadSoundBuffer("beep", 0) && !live && !uploads);
        fileData.data[40] = 8;
        failCreate = true;
        assert(!sound.DSLoadSoundBuffer("beep", 0) && !live && !uploads);
        failCreate = false;
        failFill = true;
        assert(!sound.DSLoadSoundBuffer("beep", 0) && !live && uploads == 1);
        assert(!sound.Info && !sound.Samples && !sound.BaseFrequency);
        failFill = false;
        auto* first = sound.DSLoadSoundBuffer("beep", 0);
        assert(first && live == 1 && depth == 16 && size == 8 && !std::memcmp(last, fileData.data + 44, 8));
        assert(!sound.Buffer && sound.BaseFrequency == 22050 && !sound.Info && !sound.Samples);
        assert(!sound.DSFillSoundBuffer(first));
        assert(!releaseSoundBuffer(first));

        mixer.BitDepth = 0;
        auto* reduced = sound.DSLoadSoundBuffer("beep", 0);
        const u8 expected[] {0,127,128,255};
        assert(reduced && depth == 8 && size == 4 && !std::memcmp(last, expected, 4));
        assert(!releaseSoundBuffer(reduced));
        mixer.BitDepth = 1;
    }
    {
        // A resident descriptor must survive a second, file-backed layer.
        SoundObj sound;
        auto* resident = sound.Info;
        sound.Samples = fileData.data + 44;
        resident->Format = fileData.data + 20;
        resident->Bytes = 8;
        assert(sound.DSCreateSoundBuffer(&sound.Buffer, 1) && sound.Buffer);
        auto* layer = sound.DSLoadSoundBuffer("alt", 0);
        assert(layer && layer != sound.Buffer && sound.Info == resident && sound.Samples == fileData.data + 44);
        assert(!releaseSoundBuffer(layer));
        failFill = true;
        assert(!sound.DSLoadSoundBuffer("alt", 0));
        failFill = false;
        assert(sound.Info == resident && sound.Samples == fileData.data + 44 && live == 1);
        assert(sound.DSFillSoundBuffer(sound.Buffer));
    }
    assert(!live);
    {
        DupBuffCreator cache;
        mixer.NotDsound3D = 1;
        SoundObj sound;
        failFill = true;
        assert(!sound.DSLoadSoundBuffer("bell", 0) && !live);
        failFill = false;
        auto* original = sound.DSLoadSoundBuffer("bell", 0);
        assert(original && sound.ResourceId == -1 && releaseSoundBuffer(original) == 1);
        const int opened = fileData.opens;
        sound.BaseFrequency = 0;
        auto* copy = sound.DSLoadSoundBuffer("bell", 0);
        assert(copy && original != copy && live == 2 && opened == fileData.opens);
        assert(sound.ResourceId == 0 && sound.BaseFrequency == 22050);
        assert(!releaseSoundBuffer(copy) && live == 1);

        // A lost original falls through to a new VFS read and is replaced.
        lostHandle = soundBufferHandle(original);
        copy = sound.DSLoadSoundBuffer("bell", 0);
        assert(copy && sound.ResourceId == -1 && live == 1 && opened + 1 == fileData.opens);
        assert(releaseSoundBuffer(copy) == 1);
        lostHandle = handles + 1; // New clone lost, its reference must be released too.
        copy = sound.DSLoadSoundBuffer("bell", 0);
        assert(copy && sound.ResourceId == -1 && live == 1 && opened + 2 == fileData.opens);
        assert(releaseSoundBuffer(copy) == 1);
        lostHandle = 0;
        mixer.NotDsound3D = 0;
    }
    assert(!live && !DUPBUFCREATORPTR);
    {
        SoundObj silent;
        silent.DSLoadSoundBuffer(u16(0), 0);
        assert(!silent.Buffer && !diskBank.opens);
        std::memset(mixer.Name, 'A', sizeof(mixer.Name));
        silent.DSLoadSoundBuffer(u16(0), 0);
        assert(!silent.Buffer && !diskBank.opens);
        std::strcpy(mixer.Name, "fixture");
        mixer.field_B4 = 1;
        silent.DSLoadSoundBuffer(u16(0), 0);
        assert(!silent.Buffer && !diskBank.opens);
        mixer.field_B4 = 0;
    }
    {
        buildBank(diskBank);
        assert(loadUIWaves(diskBank, mixer.ui_waves_));
        mixer.byte90 = 1;
        mixer.BitDepth = 0;
        SoundObj sound;
        for (u16 bad : {1, 26, 65535})
        {
            sound.DSLoadSoundBuffer(bad, 0);
            assert(!sound.Buffer && !live && !diskBank.opens);
        }
        mixer.ui_waves_[0].format[0] = 3;
        sound.DSLoadSoundBuffer(u16(0), 0);
        assert(!sound.Buffer && !live && !diskBank.opens);
        mixer.ui_waves_[0].format[0] = 1;
        failFill = true;
        sound.DSLoadSoundBuffer(u16(25), 0);
        assert(!sound.Buffer && !sound.Info && !sound.Samples && !live);
        failFill = false;
        sound.DSLoadSoundBuffer(u16(25), 0);
        assert(sound.Buffer && sound.BaseFrequency == 22050 && !sound.OwnRecord);
        assert(depth == 16 && size == 8 && last[0] == 25 && !diskBank.opens);
        assert(!sound.Info && !sound.Samples && mixer.ui_waves_[25].samples[0] == 25);
        diskBank.position = 0;
        assert(loadUIWaves(diskBank, mixer.ui_waves_));
        SoundObj first;
        assert(first.Init(u16(0), 0x20, 0) && first.Initialized && first.Flags == 0x20);
        assert(!first.FromFile && !first.OwnRecord && !first.Init(u16(0), 0x20, 0));
        assert(first.Buffer && last[0] == 0 && live == 2);
        delete[] mixer.ui_waves_;
        mixer.ui_waves_ = nullptr;
        assert(!first.DSFillSoundBuffer(first.Buffer) && !sound.DSFillSoundBuffer(sound.Buffer));
    }
    assert(!live);
    {
        mixer.byte90 = 0;
        SoundObj sound;
        diskIndex.declared = diskIndex.available = 8;
        u32 offset = diskBank.declared - 30;
        std::memset(diskIndex.data, 0, 8);
        std::memcpy(diskIndex.data + 4, &offset, 4);
        diskBank.missing = true;
        sound.DSLoadSoundBuffer(u16(1), 0);
        assert(!sound.Buffer && diskBank.opens == 1 && !diskIndex.opens);
        diskBank.missing = false;
        diskIndex.missing = true;
        sound.DSLoadSoundBuffer(u16(1), 0);
        assert(!sound.Buffer && diskIndex.opens == 1);
        diskIndex.missing = false;
        sound.DSLoadSoundBuffer(u16(2), 0);
        assert(!sound.Buffer && !sound.Samples);
        diskIndex.seekError = true;
        sound.DSLoadSoundBuffer(u16(1), 0);
        assert(!sound.Buffer);
        diskIndex.seekError = false;
        diskBank.seekError = true;
        sound.DSLoadSoundBuffer(u16(1), 0);
        assert(!sound.Buffer);
        diskBank.seekError = false;
        diskIndex.available = 7;
        sound.DSLoadSoundBuffer(u16(1), 0);
        assert(!sound.Buffer);
        diskIndex.available = 8;
        std::memset(diskIndex.data + 4, 255, 4);
        sound.DSLoadSoundBuffer(u16(1), 0);
        assert(!sound.Buffer);
        std::memcpy(diskIndex.data + 4, &offset, 4);
        for (int n = offset; n < diskBank.declared; ++n)
        {
            diskBank.available = n;
            sound.DSLoadSoundBuffer(u16(1), 0);
            assert(!sound.Buffer && !sound.Info && !sound.Samples && !live);
        }
        diskBank.available = diskBank.declared;
        diskBank.data[offset] = 12;
        sound.DSLoadSoundBuffer(u16(1), 0);
        assert(!sound.Buffer && !live);
        diskBank.data[offset] = 8;
        diskBank.data[offset + 4] = 3;
        sound.DSLoadSoundBuffer(u16(1), 0);
        assert(!sound.Buffer && !live);
        diskBank.data[offset + 4] = 1;
        failFill = true;
        sound.DSLoadSoundBuffer(u16(1), 0);
        assert(!live && !sound.Info && !sound.Samples && !sound.Buffer);
        failFill = false;
        assert(sound.Init(u16(1), 0, 0) && sound.Initialized && !sound.FromFile);
        const u8 expected[] {0,127,128,255};
        assert(sound.Buffer && live == 1 && depth == 8 && size == 4 && !std::memcmp(last, expected, 4));
        assert(sound.ResourceId == 1 && sound.OwnRecord && !sound.Samples && !sound.Info);
        mixer.BitDepth = 1;
        SoundObj disk;
        disk.ReadADFRecord(1);
        assert(disk.OwnRecord && disk.Info && disk.Info->Bytes == 8 && disk.Samples && disk.Samples[0] == 25);
    }
    assert(!live);
    {
        SoundObj sound;
        const int before = uploads;
        dummyFlags = 0x10;
        assert(!sound.InitDummy() && !sound.Buffer && !sound.Initialized && !live);
        spatialReady = true;
        assert(sound.InitDummy() && sound.Initialized && sound.Buffer3D == &spatialSource);
        assert(sound.Buffer && sound.FromFile && !sound.OwnRecord && sound.Flags == 0x10);
        assert(!sound.Info && !sound.Samples && size == 4410 && depth == 16 && before == uploads);
        assert(!sound.InitDummy() && live == 1);
        sound.Buffer3D = nullptr; // The test supplies static spatial storage.
    }
    {
        SoundObj sound;
        dummyFlags = 0;
        assert(sound.InitDummy() && sound.Buffer && !sound.Buffer3D && sound.Initialized);
    }
    assert(!live);
}
"""
