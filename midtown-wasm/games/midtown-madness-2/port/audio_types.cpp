// Adapter for the three upstream registration methods staged by stage_types.py.
// Input and all registration state are private to a single synchronous call.
#include <cstring>
#include <strings.h>
#include <string_view>

using View = std::string_view;
struct Stream {
    View lines[6];
    unsigned at{};
};

// File input stays in the browser. The parser receives an immutable six-line
// record with a bounded copy into its existing 2048-byte working buffer.
static char* fgets(char* buf, int capacity, Stream* src) {
    if (src->at >= 6 || capacity <= 0) return nullptr;
    const auto row = src->lines[src->at++];
    if (row.size() >= static_cast<unsigned>(capacity)) return nullptr;
    std::memcpy(buf, row.data(), row.size());
    buf[row.size()] = '\0';
    return buf;
}

struct Membership {
    View model;
    bool found{};
    void emplace(const char* token) { found |= model == token; }
};

struct vehCarAudioContainer {
    Membership SemiNames;
    Membership PoliceNames;
    bool s_bAlwaysNitro{};
    void RegisterTypes2(Stream*, void*);
    void RegisterSemiNames(Stream*, char*);
    void RegisterPoliceNames(Stream*, char*);
};

#include "types.inc"

static bool modelName(View s) {
    return s.size() >= 3 && s.size() <= 50 && s.substr(0, 2) == "vp" &&
        s.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789_-") == View::npos;
}

static bool validList(View row) {
    for (unsigned n = 0; n <= 128; ++n) {
        if (row == "ENDOFDATA") return true;
        const auto pos = row.find(',');
        if (pos == View::npos || !modelName(row.substr(0,pos))) return false;
        row.remove_prefix(pos+1);
    }
    return false;
}

extern "C" int mm2_register(const char* data, const char* model) {
    if (!data || !model || !modelName(model)) return -1;
    Stream stream{};
    View input(data);
    for (auto& line : stream.lines) {
        auto pos = input.find('\n');
        line = input.substr(0,pos);
        if (!line.empty() && line.back() == '\r') line.remove_suffix(1);
        if (line.empty() || line.size() >= 2048 || line.find('\r') != View::npos) return -1;
        input = pos == View::npos ? View{} : input.substr(pos+1);
    }
    const auto& r = stream.lines;
    if (!input.empty() || r[0] != "Semi or bus,,," || r[2] != "Police Car,,," || r[4] != "Always nitro,,," ||
        (r[5] != "TRUE,,," && r[5] != "FALSE,,,") || !validList(r[1]) || !validList(r[3])) return -1;
    vehCarAudioContainer types{{model},{model}};
    types.RegisterTypes2(&stream, nullptr);
    return int(types.SemiNames.found) | (int(types.PoliceNames.found)<<1) | (int(types.s_bAlwaysNitro)<<2);
}
