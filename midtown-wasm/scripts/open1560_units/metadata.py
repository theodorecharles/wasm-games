"""Stage the original ordered CINFO and VINFO fields without unbounded scanf."""

import re


def generate(assembly):
    fields = []
    for symbol, count in (("?Load@mmCityInfo@@QAEHPAD@Z", 9), ("?Load@mmVehInfo@@QAEHPAD@Z", 12)):
        method = assembly.split(symbol + " PROC PUBLIC\n", 1)[-1].split(symbol + " ENDP", 1)[0]
        labels = re.findall(r"push offset (asc_\w+)\n    push edi\n    call \?arts_fscanf@@", method)
        if len(labels) != count:
            raise ValueError(f"Missing fields in {symbol}")
        for label in labels:
            marker = re.search(rf"^{label} db '([A-Za-z ]+=)%", assembly, re.M)
            if not marker:
                raise ValueError(f"Missing field name {label}")
            fields.append(marker[1])
    expected = ("LocalizedName", "MapName", "RaceDir", "BlitzCount", "CircuitCount",
                "CheckpointCount", "BlitzNames", "CircuitNames", "CheckpointNames",
                "BaseName", "Description", "Colors", "Flags", "Order", "ScoringBias",
                "UnlockScore", "UnlockFlags", "Horsepower", "Top Speed", "Durability", "Mass")
    if fields != [field + "=" for field in expected] or "asc_6439F0 db 'mtl/%s.tsh',0" not in assembly:
        raise ValueError("Unknown Open1560 metadata schema")
    return SOURCE.replace("@KEYS@", ",\n    ".join(f'"{field}"' for field in fields))


SOURCE = r'''// Open1560 metadata readers, using the pinned game.asm field order.
#include "agiworld/texsheet.h"
#include "mmcityinfo/cityinfo.h"
#include "mmcityinfo/vehinfo.h"
#include "stream/stream.h"
#include <algorithm>
#include <cerrno>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

static_assert(sizeof(mmCityInfo) == 0xa0 && sizeof(mmVehInfo) == 0xf8);

namespace {
constexpr const char* keys[] = {
    @KEYS@
};

// The supplied scanf formats assume CRLF and omit string field widths.
// Consume exactly one nonempty line per field, checking before any copy.
struct InfoReader
{
    Stream& stream;
    unsigned index;
    char line[576] {};

    const char* next()
    {
        const char* value;
        do {
            const auto size = stream.Gets(line, sizeof(line));
            if (size <= 0 || size >= isize(sizeof(line) - 1) || std::strlen(line) != usize(size)) return nullptr;
            line[std::strcspn(line, "\r\n")] = '\0';
            value = line + std::strspn(line, " \t");
        } while (!*value);
        if (index >= sizeof(keys) / sizeof(keys[0])) return nullptr;
        const char* key = keys[index++];
        const auto len = std::strlen(key);
        if (std::strncmp(value, key, len) || !value[len]) return nullptr;
        return value + len;
    }

    template <usize Size>
    bool field(char (&dest)[Size], bool token = false)
    {
        const char* value = next();
        if (!value) return false;
        if (token) value += std::strspn(value, " \t");
        const auto n = token ? std::strcspn(value, " \t") : std::strlen(value);
        if (!n || n >= Size) return false;
        std::memcpy(dest, value, n);
        dest[n] = '\0';
        return true;
    }

    bool number(i32& dest)
    {
        const char* value = next();
        if (!value) return false;
        errno = 0;
        char* end;
        const auto v = std::strtol(value, &end, 10);
        if (value == end || errno || v < INT32_MIN || v > INT32_MAX || end[std::strspn(end, " \t")]) return false;
        dest = static_cast<i32>(v);
        return true;
    }

    bool number(f32& dest)
    {
        const char* value = next();
        if (!value) return false;
        errno = 0;
        char* end;
        const auto v = std::strtof(value, &end);
        if (value == end || errno || !std::isfinite(v) || end[std::strspn(end, " \t")]) return false;
        dest = v;
        return true;
    }
};
}

namespace mm1 {
bool decodeCityInfo(Stream& stream, mmCityInfo& out)
{
    InfoReader in {stream, 0};
    char blitz[512], circuit[512], checkpoints[512];
    out.Loaded = in.field(out.LocalizedName) && in.field(out.MapName, true) && in.field(out.RaceDir, true)
        && in.number(out.BlitzCount) && in.number(out.CircuitCount) && in.number(out.CheckpointCount)
        && in.field(blitz) && in.field(circuit) && in.field(checkpoints);
    if (!out.Loaded) return false;
    auto names = [](i32& count, ConstString& labels, const char* text) {
        // The English string::NumSubStrings counts pipe-delimited names,
        // while a declared zero count suppresses the category entirely.
        if (count) count = 1 + std::count(text, text + std::strlen(text), '|');
        labels.assign(count ? text : nullptr);
    };
    names(out.BlitzCount, out.BlitzNames, blitz);
    names(out.CheckpointCount, out.CheckpointNames, checkpoints);
    names(out.CircuitCount, out.CircuitNames, circuit);
    return true;
}

bool decodeVehicleInfo(Stream& stream, mmVehInfo& out)
{
    InfoReader in {stream, 9};
    out.Valid = in.field(out.BaseName, true) && in.field(out.Description) && in.field(out.Colors)
        && in.number(out.Flags) && in.number(out.Order) && in.number(out.ScoringBias)
        && in.number(out.UnlockScore) && in.number(out.UnlockFlags) && in.number(out.Horsepower)
        && in.number(out.TopSpeed) && in.number(out.Durability) && in.number(out.Mass);
    return out.Valid;
}
}

b32 mmCityInfo::Load(char* path)
{
    auto stream = arts_fopen(path, "r");
    Loaded = stream && mm1::decodeCityInfo(*stream, *this);
    return Loaded;
}

mmVehInfo::mmVehInfo() = default;

i32 mmVehInfo::Load(char* path)
{
    auto stream = arts_fopen(path, "r");
    Valid = stream && mm1::decodeVehicleInfo(*stream, *this);
    if (Valid) {
        stream.reset();
        char sheet[64];
        std::snprintf(sheet, sizeof(sheet), "mtl/%s.tsh", BaseName);
        TEXSHEET.Load(sheet);
    }
    return Valid;
}
'''
