#include "dmusic_style.h"
#include "../lith_rez.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <map>
#include <utility>

namespace nolf {
namespace {
using Style = DMusicStyle;
using Bytes = std::string_view;
constexpr size_t maxBytes = 4 * 1024 * 1024;
constexpr size_t maxParts = 4096, maxPatterns = 1024, maxBands = 64;

// Read packed little-endian records without relying on host ABI alignment.
uint8_t u8(Bytes b, size_t i) { return uint8_t(b[i]); }
uint16_t u16(Bytes b, size_t i) { return u8(b, i) | (u8(b, i + 1) << 8); }
uint32_t u32(Bytes b, size_t i) { return u16(b, i) | (uint32_t(u16(b, i + 2)) << 16); }
int16_t i16(Bytes b, size_t i) { return static_cast<int16_t>(u16(b, i)); }
int32_t i32(Bytes b, size_t i) { return static_cast<int32_t>(u32(b, i)); }

bool meter(Bytes b, Style::Meter &m) {
    m.beats = u8(b, 0);
    m.beat = u8(b, 1) ? u8(b, 1) : 256;
    m.grids = u16(b, 2);
    return m.beats && !(m.beat & (m.beat - 1)) && m.grids;
}

template <typename Visitor>
bool chunks(Bytes rest, Visitor visit) {
    while (!rest.empty()) {
        if (rest.size() < 8) return false;
        const Bytes tag = rest.substr(0, 4);
        const size_t size = u32(rest, 4);
        rest.remove_prefix(8);
        if (size > rest.size() || (size & 1) > rest.size() - size) return false;
        const Bytes data = rest.substr(0, size);
        if (tag == "LIST" || tag == "RIFF") {
            if (size < 4 || !visit(tag, data.substr(0, 4), data.substr(4))) return false;
        } else if (!visit(tag, Bytes{}, data)) {
            return false;
        }
        rest.remove_prefix(size + (size & 1));
    }
    return true;
}

bool validate(Bytes b, unsigned depth, size_t &budget) {
    if (depth > 16) return false;
    return chunks(b, [&](Bytes, Bytes group, Bytes body) {
        if (!budget) return false;
        --budget;
        return group.empty() || validate(body, depth + 1, budget);
    });
}

bool name(Bytes info, std::string &out) {
    // These score identifiers are ASCII encoded as terminated UTF-16LE.
    bool found = false;
    return chunks(info, [&](Bytes id, Bytes, Bytes b) {
        if (id != "UNAM") return true;
        if (found || b.size() < 2 || b.size() > 514 || b.size() % 2 || u16(b, b.size() - 2))
            return false;
        found = true;
        for (size_t i = 0; i + 2 < b.size(); i += 2) {
            const auto c = u16(b, i);
            if (c < 32 || c > 126) return false;
            out.push_back(char(c >= 'a' && c <= 'z' ? c - 32 : c));
        }
        return true;
    });
}

struct Reader {
    Style style;
    size_t events = 131072, references = 16384;
    std::map<Style::Guid, size_t> indices;

    bool readEvents(Bytes b, Style::Part &part, bool notes) {
        if (b.size() < 4) return false;
        const size_t stride = u32(b, 0);
        if (notes ? (stride != 22 && stride != 24) : (stride != 28 && stride != 32))
            return false;
        b.remove_prefix(4);
        const size_t count = b.size() / stride;
        if (b.size() % stride || count > events) return false;
        events -= count;
        if (notes) part.notes.reserve(count);
        else part.curves.reserve(count);
        for (; !b.empty(); b.remove_prefix(stride)) {
            if (notes) {
                Style::Note n;
                n.gridStart = i32(b, 0);
                n.variation = u32(b, 4);
                n.duration = i32(b, 8);
                n.timeOffset = i16(b, 12);
                n.musicValue = u16(b, 14);
                n.velocity = u8(b, 16);
                n.timeRange = u8(b, 17);
                n.durationRange = u8(b, 18);
                n.velocityRange = u8(b, 19);
                n.inversion = u8(b, 20);
                n.playMode = u8(b, 21);
                if (stride == 24) n.flags = u8(b, 22);
                if (n.velocity > 127 || n.duration <= 0) return false;
                part.notes.push_back(n);
            } else {
                // Signed curve lengths and offsets occur in the original files.
                Style::Curve c;
                c.gridStart = i32(b, 0);
                c.variation = u32(b, 4);
                c.duration = i32(b, 8);
                c.resetDuration = i32(b, 12);
                c.timeOffset = i16(b, 16);
                c.startValue = i16(b, 18);
                c.endValue = i16(b, 20);
                c.resetValue = i16(b, 22);
                c.type = u8(b, 24);
                c.shape = u8(b, 25);
                c.controller = u8(b, 26);
                c.flags = u8(b, 27);
                if (stride == 32) {
                    c.paramType = u16(b, 28);
                    c.mergeIndex = u16(b, 30);
                }
                part.curves.push_back(c);
            }
        }
        return true;
    }

    bool readPart(Bytes data) {
        if (style.parts.size() >= maxParts) return false;
        auto &p = style.parts.emplace_back();
        bool header = false, notes = false, curves = false;
        return chunks(data, [&](Bytes tag, Bytes, Bytes b) {
            if (tag == "prth") {
                if (header || (b.size() != 154 && b.size() != 160) || !meter(b, p.meter)) return false;
                header = true;
                for (size_t i = 0; i < p.variationChoices.size(); ++i)
                    p.variationChoices[i] = u32(b, 4 + 4 * i);
                std::memcpy(p.guid.data(), b.data() + 132, 16);
                p.measures = u16(b, 148);
                p.playMode = u8(b, 150);
                p.invertUpper = u8(b, 151);
                p.invertLower = u8(b, 152);
                if (b.size() == 160) p.flags = u32(b, 156);
                return p.measures && indices.emplace(p.guid, style.parts.size() - 1).second;
            }
            if (tag == "note") return !std::exchange(notes, true) && readEvents(b, p, true);
            if (tag == "crve") return !std::exchange(curves, true) && readEvents(b, p, false);
            return true;
        }) && header;
    }

    bool readRef(Bytes data, Style::Ref &r) {
        bool header = false, info = false;
        return chunks(data, [&](Bytes tag, Bytes group, Bytes b) {
            if (tag == "LIST" && group == "UNFO")
                return !std::exchange(info, true) && name(b, r.name);
            if (tag != "prfc") return true;
            if (header || (b.size() != 22 && b.size() != 28)) return false;
            header = true;
            std::memcpy(r.guid.data(), b.data(), 16);
            r.logicalPart = u16(b, 16);
            r.variationLock = u8(b, 18);
            r.subChordLevel = u8(b, 19);
            r.priority = u8(b, 20);
            r.randomVariation = u8(b, 21);
            r.channel = b.size() == 28 ? u32(b, 24) : r.logicalPart;
            return true;
        }) && header;
    }

    bool readPattern(Bytes data) {
        if (style.patterns.size() >= maxPatterns) return false;
        auto &p = style.patterns.emplace_back();
        bool header = false, info = false, hasRhythm = false;
        Bytes rhythm;
        if (!chunks(data, [&](Bytes tag, Bytes group, Bytes b) {
            if (tag == "ptnh") {
                if (header || (b.size() != 10 && b.size() != 16) || !meter(b, p.meter)) return false;
                header = true;
                p.grooveBottom = u8(b, 4);
                p.grooveTop = u8(b, 5);
                p.embellishment = u16(b, 6);
                p.measures = u16(b, 8);
                if (b.size() == 16) {
                    p.destGrooveBottom = u8(b, 10);
                    p.destGrooveTop = u8(b, 11);
                    p.flags = u32(b, 12);
                }
                return p.measures && p.grooveBottom <= p.grooveTop && p.grooveTop <= 100;
            }
            if (tag == "rhtm") {
                rhythm = b;
                return !std::exchange(hasRhythm, true);
            }
            if (tag == "mtfs") {
                if (p.motif || b.size() != 20) return false;
                p.motif = true;
                p.repeats = u32(b, 0);
                p.playStart = i32(b, 4);
                p.loopStart = i32(b, 8);
                p.loopEnd = i32(b, 12);
                p.resolution = u32(b, 16);
            }
            if (tag == "LIST" && group == "UNFO")
                return !std::exchange(info, true) && name(b, p.name);
            if (tag == "LIST" && group == "pref") {
                if (!references) return false;
                --references;
                return readRef(b, p.refs.emplace_back());
            }
            return true;
        })) return false;
        if (!header || p.refs.empty() || (hasRhythm && rhythm.size() != 4u * p.measures))
            return false;
        for (size_t i = 0; i < rhythm.size(); i += 4)
            p.rhythm.push_back(u32(rhythm, i));
        return true;
    }

    bool read(Bytes b) {
        if (b.size() < 12 || b.size() > maxBytes || b.substr(0, 4) != "RIFF" ||
            u32(b, 4) != b.size() - 8 || b.substr(8, 4) != "DMST") return false;
        b.remove_prefix(12);
        size_t budget = 131072;
        if (!validate(b, 0, budget)) return false;
        bool header = false, info = false, guid = false;
        if (!chunks(b, [&](Bytes tag, Bytes group, Bytes body) {
            if (tag == "styh") {
                if (header || body.size() != 12 || !meter(body, style.meter)) return false;
                header = true;
                const uint64_t bits = u32(body, 4) | (uint64_t(u32(body, 8)) << 32);
                static_assert(sizeof(double) == sizeof(bits));
                std::memcpy(&style.tempo, &bits, sizeof(bits));
                return std::isfinite(style.tempo) && style.tempo > 0;
            }
            if (tag == "guid") {
                if (guid || body.size() != 16) return false;
                guid = true;
                std::memcpy(style.guid.data(), body.data(), 16);
            }
            if (tag == "LIST" && group == "UNFO")
                return !std::exchange(info, true) && name(body, style.name);
            if (tag == "LIST" && group == "part") return readPart(body);
            if (tag == "LIST" && group == "pttn") return readPattern(body);
            if (tag == "RIFF" && group == "DMBD")
                return style.bands.size() < maxBands && style.bands.emplace_back().parse(body);
            return true;
        })) return false;
        if (!header || !guid || style.patterns.empty()) return false;
        for (auto &pattern : style.patterns) {
            for (auto &ref : pattern.refs) {
                auto it = indices.find(ref.guid);
                if (it == indices.end()) return false;
                ref.part = it->second;
            }
        }
        return true;
    }
};
} // namespace

bool DMusicStyle::parse(std::string_view bytes) {
    Reader reader;
    if (!reader.read(bytes)) {
        *this = {};
        return false;
    }
    *this = std::move(reader.style);
    return true;
}

bool DMusicStyle::load(const LithRez &archives, const std::string &path) {
    *this = {};
    if (path.size() < 11 || path.size() > 512 || path.find_first_of(":\\") != path.npos ||
        path.find('\0') != path.npos || path.find("..") != path.npos) return false;
    std::string key(path);
    for (auto &c : key)
        if (c >= 'a' && c <= 'z') c -= 32;
    if (key.compare(0, 6, "MUSIC/") || key.compare(key.size() - 4, 4, ".STY")) return false;
    key.resize(key.size() - 4);
    const auto *item = archives.find(key.c_str(), "STY");
    std::string bytes;
    return item && item->size <= maxBytes && archives.read(item, &bytes) && parse(bytes);
}
} // namespace nolf
