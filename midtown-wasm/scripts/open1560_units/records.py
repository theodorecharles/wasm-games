"""Original Open1560 race leaderboard storage and text metadata fields."""
import re


def _record(source):
    marker = '    u8 gap88[0x80];'
    if source.count(marker) != 1:
        raise ValueError("Unexpected race record layout")
    return source.replace(marker, """    f32 TimeScore;
    char CarName[80];
    char Name[40];
    i32 Passed;""")


PORTS = {"mmcityinfo/racerecord.h": (
    "a427569b8e76ed5a0912b6e3b4d3d8a28d382969911896a5af92bd5530991792", _record)}

HEADERS = {"mmRecord": "mmcityinfo/racerecord.h", "mmMiscData": "mmcityinfo/miscdata.h",
           "mmPlayerRecord": "mmcityinfo/playerdata.h", "mmPlayerData": "mmcityinfo/playerdata.h"}
FIELD_COUNTS = {"mmRecord": 4, "mmMiscData": 6, "mmPlayerRecord": 4, "mmPlayerData": 12}


def declarations(name, declared, labels, size, number):
    field_end = "    call ?DeclareNamedTypedField@MetaClass@@SAXPBDIPAUMetaType@@@Z\n    add esp, 0Ch\n"
    blocks = declared.split(field_end)
    if blocks.pop() != "    retn\n" or len(blocks) != FIELD_COUNTS[name]:
        raise ValueError(f"Invalid field count for {name}")
    lines = [f'    static_assert(sizeof({name}) == {size});']
    for block in blocks:
        m = re.fullmatch(
            r"(?:    push (\w+)\n)?"
            r"    push offset \?(\w+)(?:Inst@@3U\w+Type@@A|MetaClass@@3VMetaClass@@A)\n"
            r"(?:    call \?Struct@@YAPAUMetaType@@PAVMetaClass@@@Z\n    add esp, 4\n    push eax\n)?"
            r"(?:    call \?ArrayOf@@YAPAUMetaType@@PAU1@H@Z\n    add esp, 8\n    push eax\n)?"
            r"    push (\w+)\n    push offset (asc_\w+)\n", block)
        if not m:
            raise ValueError(f"Unsupported field block in {name}")
        kind = {"Char": "char", "SignedInt": "i32", "Float": "f32", "SignedChar": "i8",
                "mmPlayerRecord": "mmPlayerRecord", "mmRecord": "mmRecord"}[m[2]]
        count, off, label = number(m[1]) if m[1] else 1, number(m[3]), labels[m[4]]
        if count not in (1, 12, 40, 60, 80) or m[1] and "call ?ArrayOf@@" not in block:
            raise ValueError("Invalid inline array")
        if name == "mmPlayerRecord":
            field = f"offsetof({name}, gap88) + {off - 0x88}"
        elif name == "mmMiscData":
            i = ("CheckpointTime", "BlitzTime", "CircuitTime",
                 "CheckpointScore", "BlitzScore", "CircuitScore").index(label)
            field = f"offsetof({name}, records_) + sizeof(mmRecord) * 60 * {i}"
        else:
            field = f"offsetof({name}, {label})"
        lines.append(f"    static_assert({field} == {off} && {off} + sizeof({kind}) * {count} <= sizeof({name}));")
        lines.append(f'    MetaClass::DeclareNamedTypedField("{label}", {off}, recordType<{kind}, {count}>());')
    return "\n".join(lines)


LAYOUT = r"""
#include "data7/miniparser.h"
#include "mmcityinfo/crc.h"
#include "stream/stream.h"
#include <cstring>
#include <cstdio>
#include <limits>

namespace {
// Only the in-place scalar, fixed string and record arrays used by these
// four exact declaration lists. The source stores mmPlayerRecord values
// inside a byte buffer. Copy numeric fields to aligned storage for parsing.
template<typename T, isize N>
struct RecordField final : MetaType
{
    usize SizeOf() override { return sizeof(T) * N; }
    static isize elements(isize count)
    {
        return N == 1 ? count : (count ? count : 1) * N;
    }
    void* New(isize count) override
    {
        if (count < 0 || count > std::numeric_limits<isize>::max() / N)
            return nullptr;
        return MetaNew<T>(elements(count));
    }
    void Delete(void* ptr, isize count) override { MetaDelete<T>(ptr, elements(count)); }

    void Save(MiniParser* p, void* ptr) override
    {
        if constexpr (std::is_same_v<T, char>)
        {
            char safe[N + 1] {};
            std::memcpy(safe, ptr, N);
            p->PrintString(safe, N);
        }
        else if constexpr (N == 1)
        {
            T value;
            std::memcpy(&value, ptr, sizeof(value));
            if constexpr (std::is_same_v<T, i8>)
                p->Printf("%d ", int(value));
            else
                const_cast<MetaType*>(CreateMetaType<T>())->Save(p, &value);
        }
        else
        {
            p->Printf("[\n");
            p->Indent(1);
            for (isize i = 0; i < N; ++i)
            {
                GetMetaClass<T>()->Save(p, static_cast<T*>(ptr) + i);
                p->PutCh('\n');
            }
            p->Indent(-1);
            p->Printf("]");
        }
    }

    void Load(MiniParser* p, void* ptr) override
    {
        if constexpr (std::is_same_v<T, char>)
        {
            p->Match(MiniParser::StringToken);
            const usize len = std::strlen(p->GetBuffer());
            if (len >= N)
                p->Errorf("Record string exceeds field capacity");
            else
                std::memcpy(ptr, p->GetBuffer(), len + 1);
        }
        else if constexpr (N == 1)
        {
            T value {};
            if constexpr (std::is_same_v<T, i8>)
                value = static_cast<T>(p->IntVal());
            else
                const_cast<MetaType*>(CreateMetaType<T>())->Load(p, &value);
            std::memcpy(ptr, &value, sizeof(value));
        }
        else
        {
            p->Match('[');
            for (isize i = 0; i < N; ++i)
                GetMetaClass<T>()->Load(p, static_cast<T*>(ptr) + i);
            p->Match(']');
        }
    }
};

template<typename T, isize N>
MetaType* recordType()
{
    static RecordField<T, N> field;
    return &field;
}
}
"""


CODE = r"""
mmRecord::mmRecord() : TimeScore(0), CarName {}, Name {}, Passed(0) {}
mmMiscData::mmMiscData() = default;

f32 mmRecord::GetTime() { return TimeScore; }
i32 mmRecord::GetScore()
{
    return TimeScore >= -0x1p31f && TimeScore < 0x1p31f ?
        static_cast<i32>(TimeScore) : std::numeric_limits<i32>::min();
}
char* mmRecord::GetCarName() { return CarName; }
char* mmRecord::GetName() { return Name; }
void mmRecord::SetTime(f32 value) { TimeScore = value; }
void mmRecord::SetScore(i32 value) { TimeScore = static_cast<f32>(value); }
void mmRecord::SetPassed(i32 value) { Passed = value != 0; }

namespace {
template<usize N>
void recordString(char (&dest)[N], const char* source, bool pad)
{
    usize length = 0;
    if (source)
        while (length < N - 1 && source[length]) ++length;
    if (length)
        std::memmove(dest, source, length);
    std::memset(dest + length, 0, pad ? N - length : 1);
}
}

void mmRecord::SetName(char* value) { recordString(Name, value, false); }
void mmRecord::SetCarName(char* value) { recordString(CarName, value, true); }
void mmRecord::operator=(mmRecord& other)
{
    if (this != &other)
    {
        recordString(Name, other.Name, false);
        recordString(CarName, other.CarName, false);
        TimeScore = other.TimeScore;
        Passed = other.Passed;
    }
}

u32 mmRecord::ComputeCRC()
{
    UpdateCrc(nullptr, 0);
    UpdateCrc(reinterpret_cast<u8*>(Name), sizeof(Name));
    UpdateCrc(reinterpret_cast<u8*>(CarName), sizeof(CarName));
    UpdateCrc(reinterpret_cast<u8*>(&TimeScore), sizeof(TimeScore));
    return UpdateCrc(reinterpret_cast<u8*>(&Passed), sizeof(Passed));
}

i32 mmRecord::SaveBinary(Stream* stream)
{
    const u32 crc = ComputeCRC();
    return stream && stream->Write(&crc, 4) == 4 &&
        stream->Write(Name, 40) == 40 && stream->Write(CarName, 80) == 80 &&
        stream->Write(&TimeScore, 4) == 4 && stream->Write(&Passed, 4) == 4;
}

i32 mmRecord::LoadBinary(Stream* stream)
{
    mmRecord temp;
    u32 crc;
    if (!stream || stream->Read(&crc, 4) != 4 ||
        stream->Read(temp.Name, 40) != 40 || stream->Read(temp.CarName, 80) != 80 ||
        stream->Read(&temp.TimeScore, 4) != 4 || stream->Read(&temp.Passed, 4) != 4 ||
        crc != temp.ComputeCRC() || !std::memchr(temp.Name, 0, 40) || !std::memchr(temp.CarName, 0, 80))
        return 0;
    std::memcpy(Name, temp.Name, 40);
    std::memcpy(CarName, temp.CarName, 80);
    TimeScore = temp.TimeScore;
    Passed = temp.Passed;
    return 1;
}

namespace {
bool racePath(char (&path)[256], const char* dir, const char* name)
{
    if (!name) return false;
    const int n = *dir ? std::snprintf(path, sizeof(path), "%s\\%s.dat", dir, name) :
                         std::snprintf(path, sizeof(path), "%s.dat", name);
    return n > 0 && n < int(sizeof(path));
}

// File order is checkpoint, circuit, blitz. Each block pairs a time
// with a score for all five ranking positions in a race.
constexpr i32 raceTables[] {0, 2, 1};

mmRecord leaderboardResult(mmRecord (&records)[60], i32 race, i32 position)
{
    return records[race >= 0 && race < 12 && position >= 0 && position < 5 ? race * 5 + position : 0];
}

i32 checkResult(mmRecord (&times)[60], mmRecord (&scores)[60],
                char* driver, f32 elapsed, i32 race, char* car, i32 passed, i32 score)
{
    if (race < 0 || race >= 12) return 0;
    const i32 first = race * 5;
    bool updated = false;
    for (i32 i = first; i < first + 5; ++i)
    {
        const f32 previous = times[i].GetTime();
        if (!(previous > elapsed || previous == 0.0f)) continue;
        for (i32 j = first + 4; j > i; --j) times[j] = times[j - 1];
        times[i].SetName(driver);
        times[i].SetTime(elapsed);
        times[i].SetCarName(car);
        times[i].SetPassed(passed);
        updated = true;
        break;
    }
    for (i32 i = first; i < first + 5; ++i)
    {
        if (score <= scores[i].GetScore()) continue;
        for (i32 j = first + 4; j > i; --j) scores[j] = scores[j - 1];
        scores[i].SetName(driver);
        scores[i].SetScore(score);
        scores[i].SetCarName(car);
        scores[i].SetPassed(passed);
        return 1;
    }
    return updated;
}
}

mmRecord mmMiscData::GetBestRaceTime(i32 i, i32 j) { return leaderboardResult(records_[0], i, j); }
mmRecord mmMiscData::GetBestBlitzTime(i32 i, i32 j) { return leaderboardResult(records_[1], i, j); }
mmRecord mmMiscData::GetBestCircuitTime(i32 i, i32 j) { return leaderboardResult(records_[2], i, j); }
mmRecord mmMiscData::GetBestRaceScore(i32 i, i32 j) { return leaderboardResult(records_[3], i, j); }
mmRecord mmMiscData::GetBestBlitzScore(i32 i, i32 j) { return leaderboardResult(records_[4], i, j); }
mmRecord mmMiscData::GetBestCircuitScore(i32 i, i32 j) { return leaderboardResult(records_[5], i, j); }

i32 mmMiscData::CheckCheckpoint(char* d, f32 t, i32 i, char* c, i32 p, i32 s)
{
    return checkResult(records_[0], records_[3], d, t, i, c, p, s);
}
i32 mmMiscData::CheckBlitz(char* d, f32 t, i32 i, char* c, i32 p, i32 s)
{
    return checkResult(records_[1], records_[4], d, t, i, c, p, s);
}
i32 mmMiscData::CheckCircuit(char* d, f32 t, i32 i, char* c, i32 p, i32 s)
{
    return checkResult(records_[2], records_[5], d, t, i, c, p, s);
}

i32 mmMiscData::Load(char* name)
{
    if (LoadBinary(name)) return 1;
    char path[256];
    return racePath(path, FilePath, name) && mmInfoBase::Load(path);
}

i32 mmMiscData::Save(char* name, i32 binary)
{
    if (binary) return SaveBinary(name);
    char path[256];
    return racePath(path, FilePath, name) && mmInfoBase::Save(path);
}

i32 mmMiscData::SaveBinary(char* name)
{
    char path[256];
    if (!racePath(path, FilePath, name)) return 0;
    Ptr<Stream> stream {arts_fopen(path, "w")};
    if (!stream || stream->Write(&Type, 4) != 4) return 0;
    for (i32 table : raceTables)
    {
        const i32 count = 12;
        if (stream->Write(&count, 4) != 4) return 0;
        for (i32 i = 0; i < count * 5; ++i)
            if (!records_[table][i].SaveBinary(stream.get()) ||
                !records_[table + 3][i].SaveBinary(stream.get()))
                return 0;
    }
    return 1;
}

i32 mmMiscData::LoadBinary(char* name)
{
    char path[256];
    if (!racePath(path, FilePath, name)) return 0;
    Ptr<Stream> stream {arts_fopen(path, "r")};
    i32 type;
    if (!stream || stream->Read(&type, 4) != 4 || type != Type) return 0;
    // Commit only complete tables, preserving previously loaded values
    // when a truncated record, bad checksum or oversized count is seen.
    Ptr<mmMiscData> pending {arnew mmMiscData()};
    i32 counts[3] {};
    for (i32 table : raceTables)
    {
        i32& n = counts[table];
        if (stream->Read(&n, 4) != 4 || n < 0 || n > 12) return 0;
        for (i32 i = 0; i < n * 5; ++i)
            if (!pending->records_[table][i].LoadBinary(stream.get()) ||
                !pending->records_[table + 3][i].LoadBinary(stream.get()))
                return 0;
    }
    for (i32 table : raceTables)
        for (i32 kind : {table, table + 3})
            for (i32 i = 0; i < counts[table] * 5; ++i)
            {
                mmRecord& src = pending->records_[kind][i];
                mmRecord& dst = records_[kind][i];
                std::memcpy(dst.Name, src.Name, 40);
                std::memcpy(dst.CarName, src.CarName, 80);
                dst.TimeScore = src.TimeScore;
                dst.Passed = src.Passed;
            }
    return 1;
}
"""
