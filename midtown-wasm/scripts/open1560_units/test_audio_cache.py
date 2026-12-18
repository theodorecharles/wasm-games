"""Exercise duplicate-key ownership without an audio device."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_cache, audio_manager
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT
else:
    import audio_cache, audio_manager
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class BufferTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            audio_cache.generate("")
        with self.assertRaises(ValueError):
            audio_cache._names("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires original source and multilib")
    def test_slots(self):
        cpp = audio_cache.generate(ASM.read_text())
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            (stage / "mmaudio").mkdir()
            for name, (pin, transform) in {**audio_manager.PORTS, **audio_cache.PORTS}.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), pin)
                (stage / name).write_text(transform(raw.decode()))
            compiler = ["c++", "-m32", "-std=c++17", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                        "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + tmp, "-I" + str(CODE), "-I" + str(PORT),
                        "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                        "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-fno-rtti",
                        "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-x", "c++", "-",
                        "-o", "slots"]
            subprocess.run(compiler, input=cpp + CHECKS, text=True, cwd=tmp, check=True,
                           env=dict(os.environ, TMPDIR=tmp), timeout=30)
            subprocess.run([str(stage / "slots")], cwd=tmp, check=True, timeout=5)


CHECKS = r"""
#include <cassert>
#include <cstdlib>
#include <cstdio>
DupBuffCreator* DUPBUFCREATORPTR {};
DSGlobal* DSGlobalPtr {};
static int owned;
char* arts_strdup(const char* p) { ++owned; return ::strdup(p); }
void arts_free(void* p) { --owned; std::free(p); }
void Errorf(const char*, ...) { std::abort(); }
void Abortf(const char*, ...) { std::abort(); }
struct TrackedBuffer : IDirectSoundBuffer { unsigned refs = 1; };
std::uint32_t mm1::retainSoundBuffer(IDirectSoundBuffer* b)
{
    auto* tracked = static_cast<TrackedBuffer*>(b);
    assert(tracked && tracked->refs);
    return ++tracked->refs;
}
std::uint32_t mm1::releaseSoundBuffer(IDirectSoundBuffer* b)
{
    auto* tracked = static_cast<TrackedBuffer*>(b);
    assert(tracked && tracked->refs > 1);
    return --tracked->refs;
}

struct MemoryBank
{
    u8 data[2048] {};
    i32 size {}, available {}, offset {};
    i32 Size() { return size; }
    i32 Read(void* out, i32 count)
    {
        count = std::min(count, available - offset);
        assert(count >= 0);
        std::memcpy(out, data + offset, count);
        offset += count;
        return count;
    }
    void build()
    {
        size = offset = 0;
        for (u32 i = 0; i < 26; ++i)
        {
            std::memcpy(data + size, &i, 4);
            size += 4;
            std::memset(data + size, i + 1, 18);
            size += 18;
            std::memset(data + size, i + 2, i);
            size += i;
        }
        available = size;
    }
};

int main()
{
    MemoryBank bank;
    bank.build();
    UIWaveData* waves = nullptr;
    assert(loadUIWaves(bank, waves));
    UIWaveData* first = waves;
    assert(!waves[0].samples);
    const u8 *format = nullptr, *samples = nullptr;
    u32 length = 0;
    for (u32 i = 1; i < 26; ++i)
    {
        assert(waves[i].length == i && waves[i].format[17] == i + 1 && waves[i].samples[i - 1] == i + 2);
        assert(mm1::readCachedWave(waves, i, format, samples, length));
        assert(format == waves[i].format && samples == waves[i].samples && length == i);
    }
    assert(!mm1::readCachedWave(waves, 0, format, samples, length) && !format && !samples && !length);
    assert(!mm1::readCachedWave(nullptr, 1, format, samples, length));
    assert(!mm1::readCachedWave(waves, 26, format, samples, length));
    assert(!mm1::readCachedWave(waves, 65535, format, samples, length));
    const i32 complete = bank.size;
    for (i32 i = 0; i < complete; ++i)
    {
        bank.offset = 0;
        bank.available = i;
        bank.size = complete;
        assert(!loadUIWaves(bank, waves) && waves == first);
        bank.offset = 0;
        bank.size = i;
        assert(!loadUIWaves(bank, waves) && waves == first);
    }
    bank.build();
    bank.available = ++bank.size;
    assert(!loadUIWaves(bank, waves) && waves == first);
    bank.build();
    std::memset(bank.data, 0xff, 4);
    assert(!loadUIWaves(bank, waves) && waves == first && first[25].samples[24] == 27);
    bank.build();
    assert(loadUIWaves(bank, waves) && waves != first);
    delete[] waves;
    for (int pass = 0; pass < 8; ++pass)
    {
        TrackedBuffer buffers[64] {};
        {
            DupBuffCreator cache;
            assert(DUPBUFCREATORPTR == &cache && !owned);
            i16 index = 1;
            char key[20] = "missing";
            assert(!cache.FindOriginal(key, &index) && index == -1);
            for (i16 i = 0; i < 64; ++i)
            {
                std::snprintf(key, sizeof(key), "item%d", i);
                cache.Add(key, &buffers[i]);
                cache.Add(key, &buffers[i]);
                assert(buffers[i].refs == 2);
            }
            assert(owned == 64);
            for (i16 i = 0; i < 64; ++i)
            {
                std::snprintf(key, sizeof(key), "item%d", i);
                assert(cache.FindOriginal(key, &index) == &buffers[i] && index == i);
                cache.Add(key, nullptr);
                assert(!cache.FindOriginal(key, &index) && index == i);
                cache.Add(key, &buffers[63 - i]);
                assert(cache.FindOriginal(key, &index) == &buffers[63 - i] && index == i);
            }
            assert(owned == 64);
        }
        for (auto& buffer : buffers) assert(buffer.refs == 1);
        assert(!DUPBUFCREATORPTR && !owned);
    }
}
"""


if __name__ == "__main__":
    unittest.main()
