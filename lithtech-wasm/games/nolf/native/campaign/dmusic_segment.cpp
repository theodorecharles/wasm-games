#include "dmusic_segment.h"
#include "../lith_rez.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <utility>

namespace nolf {
namespace {
using Bytes = std::string_view;
using Segment = DMusicSegment;
using Guid = std::array<std::uint8_t, 16>;
constexpr std::size_t maxBytes = 256 * 1024;
constexpr std::size_t maxEvents = 8192;

// All offsets below refer to validated fixed-width records. Do not overlay
// native Windows structures on potentially unaligned, little-endian bytes.
std::uint8_t u8(Bytes b, std::size_t i) { return static_cast<std::uint8_t>(b[i]); }
std::uint16_t u16(Bytes b, std::size_t i) { return u8(b, i) | (u8(b, i + 1) << 8); }
std::uint32_t u32(Bytes b, std::size_t i) {
    return u16(b, i) | (std::uint32_t(u16(b, i + 2)) << 16);
}
std::int32_t timeAt(Bytes b, std::size_t i) { return static_cast<std::int32_t>(u32(b, i)); }
std::uint64_t u64(Bytes b, std::size_t i) {
    return u32(b, i) | (std::uint64_t(u32(b, i + 4)) << 32);
}
double tempo(Bytes b) {
    const auto bits = u64(b, 8);
    double value;
    static_assert(sizeof(value) == sizeof(bits));
    std::memcpy(&value, &bits, sizeof(value));
    return value;
}

struct Chunk {
    Bytes tag, id, data;
    std::vector<Chunk> children;

    bool parse(Bytes input, unsigned depth, std::size_t &budget) {
        if (depth > 16)
            return false;
        while (!input.empty()) {
            if (input.size() < 8 || !budget)
                return false;
            --budget;
            const std::size_t size = u32(input, 4);
            Chunk child;
            child.tag = child.id = input.substr(0, 4);
            input.remove_prefix(8);
            if (size > input.size() || (size & 1) > input.size() - size)
                return false;
            child.data = input.substr(0, size);
            if (child.tag == "LIST" || child.tag == "RIFF") {
                if (size < 4)
                    return false;
                child.id = child.data.substr(0, 4);
                child.data.remove_prefix(4);
                if (!child.parse(child.data, depth + 1, budget))
                    return false;
            }
            children.push_back(std::move(child));
            input.remove_prefix(size + (size & 1));
        }
        return true;
    }
    // Reject ambiguous singleton fields and mismatched container types.
    bool get(Bytes key, const Chunk *&out, Bytes kind = {}) const {
        out = nullptr;
        for (const auto &c : children) {
            if (c.id != key)
                continue;
            if (out || c.tag != (kind.empty() ? key : kind))
                return false;
            out = &c;
        }
        return true;
    }
    bool field(Bytes key, Bytes &out, std::size_t size) const {
        const Chunk *c;
        if (!get(key, c) || !c || c->data.size() != size)
            return false;
        out = c->data;
        return true;
    }
};

bool parseRoot(Bytes bytes, Chunk &root) {
    std::size_t budget = maxEvents;
    return !bytes.empty() && bytes.size() <= maxBytes && root.parse(bytes, 0, budget);
}

// The supplied object names and relative filenames use ASCII in UTF-16LE.
// Restrict archive lookups to a sibling file of the requested type.
bool text(Bytes input, std::string &out) {
    if (input.size() < 2 || input.size() % 2 || input.size() > 514 || u16(input, input.size() - 2))
        return false;
    input.remove_suffix(2);
    for (std::size_t i = 0; i < input.size(); i += 2) {
        const auto ch = u16(input, i);
        if (ch < 32 || ch > 126)
            return false;
        out.push_back(static_cast<char>(ch));
    }
    return true;
}
void uppercase(std::string &value) {
    for (char &c : value)
        if (c >= 'a' && c <= 'z')
            c -= 'a' - 'A';
}
bool identity(const Chunk &parent, Guid &guid, std::string &name) {
    const Chunk *id, *info;
    if (!parent.get("guid", id) || !parent.get("UNFO", info, "LIST"))
        return false;
    if (id) {
        if (id->data.size() != guid.size())
            return false;
        std::memcpy(guid.data(), id->data.data(), guid.size());
    }
    if (!info)
        return true;
    const Chunk *label;
    return info->get("UNAM", label) && (!label || text(label->data, name));
}
bool reference(const Chunk &ref, Bytes extension, std::string &file, Guid &guid) {
    Bytes id, header;
    const Chunk *name;
    if (!ref.field("guid", id, guid.size()) || !ref.field("refh", header, 20) ||
        !ref.get("file", name) || !name || !text(name->data, file))
        return false;
    uppercase(file);
    std::memcpy(guid.data(), id.data(), id.size());
    return file.size() > extension.size() && file.find_first_of("/\\:") == file.npos &&
           file.find("..") == file.npos && file.compare(file.size() - extension.size(), extension.size(), extension) == 0;
}

bool readBand(const Chunk &body, DMusicBand &band) {
    const Chunk *list;
    if (!identity(body, band.guid, band.name) || !body.get("lbil", list, "LIST") || !list ||
        list->children.empty() || list->children.size() > 512)
        return false;
    for (const auto &entry : list->children) {
        const Chunk *bins, *ref;
        if (entry.tag != "LIST" || entry.id != "lbin" || !entry.get("bins", bins) || !bins ||
            !entry.get("DMRF", ref, "LIST"))
            return false;
        const auto b = bins->data;
        if (b.size() != 36 && b.size() != 40 && b.size() != 44)
            return false;
        DMusicInstrument inst;
        inst.patch = u32(b, 0);
        inst.assignPatch = u32(b, 4);
        for (std::size_t n = 0; n < inst.noteRanges.size(); ++n)
            inst.noteRanges[n] = u32(b, 8 + n * 4);
        inst.channel = u32(b, 24);
        inst.flags = u32(b, 28);
        inst.pan = u8(b, 32);
        inst.volume = u8(b, 33);
        inst.transpose = static_cast<std::int16_t>(u16(b, 34));
        if (b.size() >= 40)
            inst.priority = u32(b, 36);
        if (b.size() == 44)
            inst.pitchBendRange = static_cast<std::int16_t>(u16(b, 40));
        if (inst.channel > 65535 || ((inst.flags & 32) && inst.pan > 127) ||
            ((inst.flags & 64) && inst.volume > 127) || (ref && !reference(*ref, ".DLS", inst.file, inst.guid)))
            return false;
        band.instruments.push_back(std::move(inst));
    }
    return true;
}

bool readBands(const Chunk &track, std::uint32_t group, Segment &out) {
    const Chunk *list;
    if (!track.get("lbdl", list, "LIST") || !list)
        return false;
    for (const auto &item : list->children) {
        const Chunk *old, *extended, *body;
        if (item.id != "lbnd" || item.tag != "LIST" || !item.get("bdih", old) || !item.get("bd2h", extended) ||
            (bool(old) == bool(extended)) || !item.get("DMBD", body, "RIFF") || !body ||
            (old && old->data.size() != 4) || (extended && extended->data.size() != 8))
            return false;
        DMusicBand band;
        band.group = group;
        band.time = timeAt(old ? old->data : extended->data, 0);
        band.physicalTime = old ? band.time : timeAt(extended->data, 4);
        if (!readBand(*body, band))
            return false;
        out.bands.push_back(std::move(band));
    }
    return true;
}

bool readStyles(const Chunk &track, std::uint32_t group, Segment &out) {
    for (const auto &item : track.children) {
        Bytes time;
        const Chunk *ref;
        if (item.id != "strf" || item.tag != "LIST" || !item.field("stmp", time, 4) || !item.get("DMRF", ref, "LIST"))
            return false;
        Segment::Style style;
        style.time = timeAt(time, 0);
        style.group = group;
        if (ref && !reference(*ref, ".STY", style.file, style.guid))
            return false;
        (ref ? out.styles : out.styleMarkers).push_back(std::move(style));
    }
    return true;
}

bool readChords(const Chunk &track, std::uint32_t group, Segment &out) {
    Bytes header;
    if (!track.field("crdh", header, 4))
        return false;
    for (const auto &item : track.children) {
        if (item.tag == "crdh")
            continue;
        auto b = item.data;
        // 40-byte chord header, followed by count and stride of subchords.
        if (item.tag != "crdb" || b.size() < 52 || u32(b, 0) != 40 ||
            u32(b, 44) > 32 || u32(b, 48) != 20 || b.size() != 52 + 20 * u32(b, 44))
            return false;
        Segment::Chord chord{timeAt(b, 36), u16(b, 40), u8(b, 42), group, u32(header, 0), {}};
        b.remove_prefix(52);
        while (!b.empty()) {
            chord.subChords.push_back({u32(b, 0), u32(b, 4), u32(b, 8), u32(b, 12), u8(b, 16), u8(b, 17)});
            b.remove_prefix(20);
        }
        out.chords.push_back(std::move(chord));
    }
    return true;
}

template <class Callback> bool records(Bytes body, std::size_t stride, Callback consume) {
    if (body.size() < 4 || u32(body, 0) != stride || (body.size() - 4) % stride)
        return false;
    body.remove_prefix(4);
    while (!body.empty()) {
        if (!consume(body.substr(0, stride)))
            return false;
        body.remove_prefix(stride);
    }
    return true;
}

bool readSequence(Bytes bytes, Segment &out) {
    // The sequence-only segment is outside the control-selected set.
    // Validate its two sized arrays and count events without rendering them.
    Chunk root;
    if (!parseRoot(bytes, root))
        return false;
    for (const auto &item : root.children) {
        if (item.tag != "evtl" && item.tag != "curl")
            return false;
        auto &count = item.tag == "evtl" ? out.sequenceEvents : out.sequenceCurves;
        if (!records(item.data, item.tag == "evtl" ? 20 : 28, [&](Bytes) { return ++count <= maxEvents; }))
            return false;
    }
    return true;
}

bool readTrack(const Chunk &track, Segment &out) {
    Bytes h;
    const Chunk *ext;
    if (track.tag != "RIFF" || track.id != "DMTK" || !track.field("trkh", h, 32) ||
        !track.get("trkx", ext) || (ext && ext->data.size() != 8))
        return false;
    const auto group = u32(h, 20);
    const bool container = u32(h, 24) == 0;
    if (!group || container != (u32(h, 28) != 0))
        return false;
    const auto kind = h.substr(container ? 28 : 24, 4);
    const Chunk *payload;
    if (!track.get(kind, payload, !container ? kind : kind == "DMBT" ? "RIFF" : "LIST"))
        return false;
    out.tracks.push_back({std::string(kind), u32(h, 16), group,
                          ext ? u32(ext->data, 0) : 0, ext ? u32(ext->data, 4) : 0});
    // Do not accept stray sibling chunks as the data of an empty mute track.
    if (track.children.size() != 1u + unsigned(ext != nullptr) + unsigned(payload != nullptr))
        return false;
    if (!payload)
        return kind == "mute" && !container;
    if (container != (kind == "DMBT" || kind == "sttr" || kind == "cord" || kind == "TIMS"))
        return false;
    if (kind == "DMBT")
        return readBands(*payload, group, out);
    if (kind == "sttr")
        return readStyles(*payload, group, out);
    if (kind == "cord")
        return readChords(*payload, group, out);
    if (kind == "seqt")
        return readSequence(payload->data, out);
    if (kind == "TIMS") {
        const Chunk *meter;
        if (!payload->get("tims", meter) || !meter)
            return false;
        payload = meter;
    }
    if (kind == "TIMS" || kind == "tims") {
        return records(payload->data, 8, [&](Bytes b) {
            const std::uint16_t beat = u8(b, 5) ? u8(b, 5) : 256;
            if (!u8(b, 4) || (beat & (beat - 1)) || !u16(b, 6) || out.meters.size() >= maxEvents)
                return false;
            out.meters.push_back({timeAt(b, 0), u8(b, 4), beat, u16(b, 6), group});
            return true;
        });
    }
    if (kind == "tetr") {
        return records(payload->data, 16, [&](Bytes b) {
            const double bpm = tempo(b);
            if (!(bpm >= 1 && bpm <= 1000) || out.tempos.size() >= maxEvents)
                return false;
            out.tempos.push_back({timeAt(b, 0), bpm, group});
            return true;
        });
    }
    if (kind == "cmnd") {
        return records(payload->data, 12, [&](Bytes b) {
            if (u8(b, 8) > 100 || u8(b, 9) > 100 || out.commands.size() >= maxEvents)
                return false;
            // On legacy tracks the last two bytes are uninitialized padding.
            const std::uint8_t repeat = ext ? u8(b, 10) : 0;
            out.commands.push_back({timeAt(b, 0), u16(b, 4), u8(b, 6), u8(b, 7),
                                    u8(b, 8), u8(b, 9), repeat, group});
            return true;
        });
    }
    if (kind == "mute") {
        return records(payload->data, 12, [&](Bytes b) {
            if (out.mutes.size() >= maxEvents)
                return false;
            out.mutes.push_back({timeAt(b, 0), u32(b, 4), u32(b, 8), group});
            return true;
        });
    }
    return false;
}

template <class T> void byTime(std::vector<T> &events) {
    std::stable_sort(events.begin(), events.end(), [](const T &a, const T &b) { return a.time < b.time; });
}
} // namespace

bool DMusicBand::parse(std::string_view children) {
    Chunk root;
    DMusicBand band;
    if (!parseRoot(children, root) || !readBand(root, band)) {
        *this = {};
        return false;
    }
    *this = std::move(band);
    return true;
}

namespace {
bool readSegment(Bytes bytes, Segment &parsed) {
    Chunk root;
    if (!parseRoot(bytes, root) || root.children.size() != 1)
        return false;
    const auto &form = root.children.front();
    const Chunk *header, *list;
    if (form.tag != "RIFF" || form.id != "DMSG" || !form.get("segh", header) || !header ||
        !form.get("trkl", list, "LIST") || !list || list->children.empty() || list->children.size() > 128 ||
        !identity(form, parsed.guid, parsed.name))
        return false;
    const auto b = header->data;
    if (b.size() != 24 && b.size() != 40)
        return false;
    parsed.repeats = u32(b, 0);
    parsed.length = timeAt(b, 4);
    parsed.playStart = timeAt(b, 8);
    parsed.loopStart = timeAt(b, 12);
    parsed.loopEnd = timeAt(b, 16);
    parsed.resolution = u32(b, 20);
    if (b.size() == 40) {
        parsed.referenceLength = static_cast<std::int64_t>(u64(b, 24));
        parsed.flags = u32(b, 32);
        parsed.reserved = u32(b, 36);
    }
    if (parsed.length <= 0 || parsed.playStart < 0 || parsed.playStart >= parsed.length ||
        parsed.loopStart < 0 || parsed.loopStart >= parsed.length || parsed.loopEnd > parsed.length ||
        (parsed.loopEnd && parsed.loopEnd <= parsed.loopStart))
        return false;
    for (const auto &track : list->children)
        if (!readTrack(track, parsed))
            return false;
    // Keep authored events beyond length. They are metadata, not an implicit
    // extension of a shorter playable segment or an additional repetition.
    byTime(parsed.tempos);
    byTime(parsed.meters);
    byTime(parsed.commands);
    byTime(parsed.mutes);
    byTime(parsed.bands);
    byTime(parsed.styles);
    byTime(parsed.styleMarkers);
    byTime(parsed.chords);
    return true;
}
} // namespace

bool DMusicSegment::parse(std::string_view bytes) {
    Segment parsed;
    const bool ok = readSegment(bytes, parsed);
    *this = ok ? std::move(parsed) : Segment{};
    return ok;
}

bool DMusicSegment::load(const LithRez &archives, const std::string &path) {
    if (path.size() < 11 || path.size() > 512 || path.find('\0') != path.npos ||
        path.find("..") != path.npos || path.find(':') != path.npos) {
        *this = {};
        return false;
    }
    std::string name = path;
    *this = {};
    uppercase(name);
    std::replace(name.begin(), name.end(), '\\', '/');
    if (name.compare(0, 6, "MUSIC/") || name.compare(name.size() - 4, 4, ".SGT"))
        return false;
    name.resize(name.size() - 4);
    const auto *item = archives.find(name.c_str(), "SGT");
    std::string bytes;
    return item && item->size && item->size <= maxBytes && archives.read(item, &bytes) && parse(bytes);
}

double DMusicSegment::seconds(std::int32_t tick, double fallbackBpm) const {
    if (tick <= 0)
        return 0;
    double bpm = fallbackBpm >= 1 && fallbackBpm <= 1000 ? fallbackBpm : 120;
    double total = 0;
    std::int32_t previous = 0;
    for (const auto &change : tempos) {
        if (change.time >= tick)
            break;
        const auto time = std::max<std::int32_t>(0, change.time);
        total += (time - previous) * (60.0 / ppq) / bpm;
        previous = time;
        bpm = change.bpm;
    }
    return total + (tick - previous) * (60.0 / ppq) / bpm;
}

} // namespace nolf
