"""Source-pinned class declarations and memory-only leaderboard contracts."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from open1560_units import registrations, records, single
    from open1560_units.test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from . import registrations, records, single
    from .test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class RegistrationTests(unittest.TestCase):
    def test_source_guards(self):
        with self.assertRaises(ValueError):
            registrations.generate("truncated")

    @unittest.skipUnless(ASM.is_file(), "requires supplied Open1560 checkout")
    def test_order(self):
        assembly = ASM.read_text()
        rows = list(registrations.records(assembly))
        self.assertEqual(len(rows), 58)
        self.assertEqual([row[0] for row in rows], sorted({row[0] for row in rows}))
        self.assertEqual({row[1] for row in rows}, set(registrations.HEADERS))
        self.assertEqual(sum(row[4].count("DeclareNamedTypedField") for row in rows), 50)
        self.assertEqual(sum("->DeclareFields();" in row[4] for row in rows), 51)
        cpp = registrations.generate(assembly)
        for _, name, parent, label, fields in rows:
            self.assertIn(f'{name}MetaClass {{"{label}", sizeof({name}), ', cpp)
            self.assertEqual(cpp.count(f"MetaClass* {name}::GetClass()"), 1)
            self.assertEqual(cpp.count(f"MetaNew<{name}>"), int(name not in registrations.ABSTRACT))
            self.assertIn(f"MetaDelete<{name}>, {name}::DeclareFields, GetMetaClass<{parent}>()", cpp)
        for path, (digest, patch) in registrations.PORTS.items():
            data = (CODE / path).read_bytes()
            self.assertEqual(sha256(data).hexdigest(), digest)
            with self.assertRaises(ValueError):
                patch(patch(data.decode()))
        self.assertNotIn("GameStaticInit", cpp)

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires local engine and C++ compiler")
    def test_race_records(self):
        crc = single.generate(ASM.read_text()).split("ulong UpdateCrc(", 1)[1].split("\n}", 1)[0]
        cpp = PRELUDE + "ulong UpdateCrc(" + crc + "\n}\n" + records.CODE + PROBE
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            program = Path(tmp) / "leaderboard"
            subprocess.run(["c++", "-std=c++17", "-m32", "-Wall", "-Wextra",
                            "-fsanitize=undefined", "-fno-sanitize-recover=all",
                            "-x", "c++", "-", "-o", str(program)], input=cpp,
                           text=True, cwd=tmp, env=dict(os.environ, TMPDIR=tmp), check=True, timeout=25)
            subprocess.run([str(program)], cwd=tmp, check=True, timeout=12)


PRELUDE = r"""
#include <cassert>
#include <algorithm>
#include <memory>
#include <cstdio>
#include <cstring>
#include <cstdint>
#include <string>
#include <vector>
#include <limits>
using f32 = float;
using i32 = int;
using u32 = unsigned;
using u8 = unsigned char;
using usize = size_t;
#define arnew new
template<class T> using Ptr = std::unique_ptr<T>;
static std::vector<u8> bytes;
static usize limit;
static std::string pathOpened;
static int fallback;
struct Stream {
    usize pos {};
    i32 Read(void* to, usize count) {
        count = std::min({count, bytes.size() - pos, limit - pos});
        if (count) std::memcpy(to, bytes.data() + pos, count);
        pos += count;
        return count;
    }
    i32 Write(const void* from, usize count) {
        count = std::min(count, limit - pos);
        auto first = static_cast<const u8*>(from);
        bytes.insert(bytes.end(), first, first + count);
        pos += count;
        return count;
    }
};
Stream* arts_fopen(const char* name, const char* mode) {
    pathOpened = name;
    if (*mode == 'w') bytes.clear();
    return new Stream;
}
struct mmInfoBase {
    i32 Type {1234};
    char FilePath[128] {};
    i32 Load(char* path) { pathOpened = path; return ++fallback; }
    i32 Save(char* path) { pathOpened = path; return ++fallback; }
};
struct mmRecord : mmInfoBase {
    f32 TimeScore;
    char CarName[80], Name[40];
    i32 Passed;
    mmRecord();
    mmRecord(const mmRecord&) = default;
    void operator=(mmRecord&);
    f32 GetTime();
    i32 GetScore();
    char *GetCarName(), *GetName();
    void SetTime(f32);
    void SetScore(i32);
    void SetName(char*);
    void SetCarName(char*);
    void SetPassed(i32);
    u32 ComputeCRC();
    i32 LoadBinary(Stream*);
    i32 SaveBinary(Stream*);
};
struct mmMiscData : mmInfoBase {
    mmRecord records_[6][60];
    mmMiscData();
    mmRecord GetBestRaceTime(i32, i32), GetBestBlitzTime(i32, i32), GetBestCircuitTime(i32, i32);
    mmRecord GetBestRaceScore(i32, i32), GetBestBlitzScore(i32, i32), GetBestCircuitScore(i32, i32);
    i32 CheckCheckpoint(char*, f32, i32, char*, i32, i32);
    i32 CheckBlitz(char*, f32, i32, char*, i32, i32);
    i32 CheckCircuit(char*, f32, i32, char*, i32, i32);
    i32 LoadBinary(char*);
    i32 SaveBinary(char*);
    i32 Load(char*);
    i32 Save(char*, i32);
};
"""

PROBE = r"""
int main() {
    mmMiscData a, b;
    char name[] = "ranks";
    char driver[] = "Tester";
    char car[] = "Yellow";
    mmMiscData board;
    assert(!board.CheckCheckpoint(driver, 2, -1, car, 1, 15));
    assert(!board.CheckBlitz(driver, 2, 12, car, 1, 15));
    for (i32 i : {5, 1, 7, 4, 2, 6, 3})
        assert(board.CheckBlitz(driver, i, 11, car, 1, i));
    for (i32 i = 0; i < 5; ++i) {
        assert(board.GetBestBlitzTime(11, i).GetTime() == i + 1);
        assert(board.GetBestBlitzScore(11, i).GetScore() == 7 - i);
    }
    assert(!board.CheckBlitz(driver, 5, 11, car, 0, 3));
    assert(board.CheckCircuit(driver, 4.25f, 0, car, 1, 50));
    assert(board.CheckCheckpoint(driver, 1.25f, 0, car, 0, 5));
    assert(board.GetBestCircuitTime(0, 0).GetTime() == 4.25f);
    assert(board.GetBestCircuitScore(0, 0).GetScore() == 50);
    assert(board.GetBestRaceTime(0, 0).GetTime() == 1.25f);
    assert(board.GetBestRaceScore(0, 99).GetScore() == 5);
    for (i32 t = 0; t < 6; ++t)
        for (i32 i = 0; i < 60; ++i) {
            auto& r = a.records_[t][i];
            assert(!r.Passed && !r.GetTime() && !*r.Name && !*r.CarName);
            r.SetName(driver);
            r.SetCarName(car);
            r.SetPassed(i);
            r.SetScore(1000 * t + i);
        }
    std::strcpy(a.FilePath, "profile");
    limit = 132;
    assert(!a.SaveBinary(name));
    limit = 50000;
    assert(a.Save(name, 1) && pathOpened == "profile\\ranks.dat");
    assert(bytes.size() == 47536);
    const auto saved = bytes;
    assert(b.Load(name) && !fallback && pathOpened == "ranks.dat");
    for (i32 t = 0; t < 6; ++t)
        for (i32 i = 0; i < 60; ++i) {
            auto& r = b.records_[t][i];
            assert(r.GetScore() == 1000 * t + i && r.Passed == (i != 0));
            assert(!std::strcmp(r.GetName(), driver) && !std::strcmp(r.GetCarName(), car));
        }
    assert(b.SaveBinary(name) && saved == bytes);
    // Independently inspect file table order and alternating time/score rows.
    const int order[] {0, 2, 1};
    for (int group = 0; group < 3; ++group)
        for (int second = 0; second < 2; ++second) {
            float first;
            std::memcpy(&first, bytes.data() + 8 + group * 15844 + second * 132 + 124, 4);
            assert(first == (order[group] + second * 3) * 1000);
        }
    auto& sentinel = b.records_[0][0];
    sentinel.SetTime(471.5f);
    for (auto n : {0, 1, 4, 7, 8, 11, 49, 127, 131, 132, 15848, 31692, 47535}) {
        limit = n;
        assert(!b.LoadBinary(name) && sentinel.GetTime() == 471.5f);
    }
    for (auto n : {0, 1, 4, 12, 13, 100, 127, 131}) {
        limit = n;
        Stream stream;
        assert(!sentinel.LoadBinary(&stream) && sentinel.GetTime() == 471.5f);
    }
    limit = 50000;
    for (auto n : {0, 4, 8, 130, 15848, 31692, 47535}) {
        bytes[n] ^= 0x80;
        assert(!b.LoadBinary(name) && sentinel.GetTime() == 471.5f);
        bytes[n] ^= 0x80;
    }
    bytes[4] = 13;
    assert(!b.LoadBinary(name) && b.Load(name) && fallback == 1);
    assert(b.Save(name, 0) && fallback == 2);
    assert(!a.SaveBinary(nullptr));
    char longName[300]; std::memset(longName, 'A', 299); longName[299] = 0;
    assert(!a.SaveBinary(longName));
    sentinel.SetName(longName);
    sentinel.SetCarName(longName);
    assert(std::strlen(sentinel.Name) == 39 && std::strlen(sentinel.CarName) == 79);
    sentinel.SetTime(std::numeric_limits<f32>::quiet_NaN());
    assert(sentinel.GetScore() == std::numeric_limits<i32>::min());
}
"""

if __name__ == "__main__":
    unittest.main()
