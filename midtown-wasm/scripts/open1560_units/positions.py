"""Original Open1560 position records, CSV input, recall and dump paths."""


def _ownership(source):
    marker = "    ARTS_IMPORT mmPositions();"
    if source.count(marker) != 1:
        raise ValueError("Expected mmPositions declaration")
    return source.replace(marker, marker + "\n    ~mmPositions();\n    ARTS_NON_COPYABLE(mmPositions);")


PORTS = {
    "mmcity/position.h": ("d2c2c47445060f201f6b8d6f4071503eb1c6647821abf98df0a5cee08c015a9d", _ownership),
}


def generate(assembly):
    for marker in ("?Register@mmPositions@@QAEHAAVVector4@@HHHHPAD@Z PROC PUBLIC",
                   "?Recall@mmPositions@@QAEHHPAVMatrix34@@PAHPAD@Z PROC PUBLIC",
                   "?Load@mmPositions@@QAEHPAD@Z PROC PUBLIC", "?LoadPositions@@YAXPAD@Z PROC PUBLIC",
                   "?DumpPositions@@YAXPAD@Z PROC PUBLIC", "sym_6A8F20 dd 70000 dup (?)",
                   "flt_61CFB0 dd 0BC8EFA35r", "flt_61CFB8 dd 0BC8EFA35r"):
        if marker not in assembly:
            raise ValueError(f"Unknown Open1560 positions source: {marker}")
    result = SOURCE
    for symbol in ("asc_63F548", "asc_63F58C", "asc_63F5AC"):
        begin = assembly.index(symbol + " db '") + len(symbol + " db '")
        result = result.replace("@" + symbol + "@", assembly[begin:assembly.index("'", begin)])
    return result


SOURCE = r'''// Open1560 GPL-3.0 position tables, translated for standalone ownership.
#include "mmcity/position.h"
#include "mmcity/positions.h"
#include "vector7/matrix34.h"
#include "stream/hfsystem.h"
#include "stream/stream.h"
#include "data7/quitf.h"
#include <cerrno>
#include <cmath>
#include <cstring>
#include <cstdlib>

static_assert(sizeof(mmPosition) == 0x24 && sizeof(mmPositions) == 0xc);
namespace {
constexpr i32 globalLimit = 70000;
mmPosition* records[globalLimit] {};
i32 used {};

void clear(mmPosition** items, i32& count)
{
    while (count) {
        delete items[--count];
        items[count] = nullptr;
    }
}

i32 add(mmPosition** items, i32& count, i32 limit, const Vector4& p,
        i32 polys, i32 frames, i32 states, i32 textures, const char* message)
{
    if (count >= limit) return -1;
    const auto index = count;
    items[count++] = new mmPosition {ConstString(message ? message : ""), p, polys, frames, states, textures};
    if (count == limit - 1)
        add(items, count, limit, {}, 0, 0, 0, 0, "@asc_63F5AC@");
    return index;
}

i32 recall(mmPosition** items, i32 count, i32 index, Matrix34* matrix, i32* polys)
{
    if (!matrix || index < 0 || index >= count) return 0;
    const auto& p = items[index]->Position;
    matrix->Identity();
    matrix->m3 = {p.x, p.y, p.z};
    matrix->RotateAbs(matrix->m1, p.w * -ARTS_DEG_TO_RAD);
    if (polys) *polys = items[index]->PolyCount;
    return 1;
}

bool readTable(Stream& input, mmPosition** items, i32& count, i32 limit, bool course)
{
    char line[128];
    if (!input.Gets(line, sizeof(line))) return false; // header
    while (const auto size = input.Gets(line, sizeof(line))) {
        if (size < 0 || size >= isize(sizeof(line) - 1) || std::strlen(line) != usize(size)) return false;
        line[std::strcspn(line, "\r\n")] = '\0';
        if (!*line || !std::strcmp(line, "@asc_63F548@")) continue;
        Vector4 p;
        char* field = line;
        for (auto* value : {&p.x, &p.y, &p.z, &p.w}) {
            char* end;
            errno = 0;
            *value = std::strtof(field, &end);
            if (errno || !std::isfinite(*value) || end == field || *end != ',') return false;
            field = end + 1;
        }
        i32 stats[4] {};
        for (i32 i = 0; i < 4; ++i) {
            char* end;
            errno = 0;
            // Course data uses a decimal radius and leaves the last
            // statistics field blank. Keep driver position dumps strict.
            if (course && i == 3 && !field[std::strspn(field, " \t")]) break;
            const double n = course && i == 0 ? std::strtod(field, &end) : std::strtol(field, &end, 10);
            if (errno || !std::isfinite(n) || n < INT32_MIN || n > INT32_MAX || end == field ||
                (*end != ',' && (*end || i < 3))) return false;
            stats[i] = static_cast<i32>(n);
            field = *end ? end + 1 : end;
        }
        if (add(items, count, limit, p, stats[0], stats[1], stats[2], stats[3], field) < 0) return false;
    }
    return true;
}

bool loadTable(const char* name, mmPosition** items, i32& count, i32 limit)
{
    auto file = arts_fopen(name, "r");
    if (!file) {
        Errorf("Can't open position data file '%s'", name);
        return false;
    }
    const auto previous = count;
    const bool course = std::strstr(name, "waypoints.csv") != nullptr;
    if (readTable(*file, items, count, limit, course)) return true;
    // Never leave a truncated record set visible to respawn logic.
    while (count > previous) {
        delete items[--count];
        items[count] = nullptr;
    }
    return false;
}
}

mmPositions::mmPositions() : Positions(nullptr), NumPositions(0), MaxPositions(0) {}
mmPositions::~mmPositions()
{
    clear(Positions, NumPositions);
    delete[] Positions;
}

void mmPositions::Init(i32 capacity)
{
    clear(Positions, NumPositions);
    delete[] Positions;
    Positions = nullptr;
    MaxPositions = 0;
    if (capacity > 0 && usize(capacity) <= SIZE_MAX / sizeof(mmPosition*)) {
        Positions = new mmPosition*[capacity] {};
        MaxPositions = capacity;
    }
}

i32 mmPositions::Load(aconst char* path) { return loadTable(path, Positions, NumPositions, MaxPositions); }
i32 mmPositions::Recall(i32 index, Matrix34* matrix, i32* polys, char*)
{
    return recall(Positions, NumPositions, index, matrix, polys);
}
i32 mmPositions::Register(Vector4& p, i32 polys, i32 frames, i32 states, i32 textures, char* label)
{
    return add(Positions, NumPositions, MaxPositions, p, polys, frames, states, textures, label);
}

void InitPositions() { clear(records, used); }
void LoadPositions(aconst char* path) { loadTable(path, records, used, globalLimit); }
i32 GetPositionCount() { return used; }
Vector4& GetPositionVector4(i32 index)
{
    if (index < 0 || index >= used) Quitf("Invalid position index %d", index);
    return records[index]->Position;
}

i32 RecallPosition(i32 index, Matrix34* matrix, i32* polys, char*)
{
    return recall(records, used, index, matrix, polys);
}
i32 RegisterPosition(Vector4& p, i32 polys, i32 frames, i32 states, i32 textures, char* label)
{
    return add(records, used, globalLimit, p, polys, frames, states, textures, label);
}

void DumpPositions(aconst char* path)
{
    // arts_fopen("a") in the original C++ checkout truncates the file.
    // Use the actual writable filesystem and seek for append semantics.
    const bool exists = HFS.QueryOn(path);
    auto file = exists ? HFS.OpenOn(path, false, nullptr, 4096) : HFS.CreateOn(path, nullptr, 4096);
    if (!file) return;
    if (exists) {
        const auto size = file->Size();
        if (size < 0 || file->Seek(size) != size) return;
    }
    arts_fprintf(file.get(), "@asc_63F548@\r\n");
    for (i32 i = 0; i < used; ++i) {
        const auto& row = *records[i];
        const auto& p = row.Position;
        arts_fprintf(file.get(), "@asc_63F58C@\r\n", p.x, p.y, p.z, p.w,
                     row.PolyCount, row.FrameCount, row.StateChanges, row.TextureChanges, row.Message.get());
    }
    file.reset();
    if (!DontClearPositions) InitPositions();
}
'''
