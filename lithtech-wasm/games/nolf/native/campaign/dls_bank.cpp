#include "dls_bank.h"
#include "../lith_rez.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <utility>

namespace nolf {
namespace {
using Bytes = std::string_view;
// Per collection. The supplied files are each below 2 MiB, with at most
// 36 waves and six instruments. Check limits before allocating or reading.
constexpr std::size_t maxBytes = 4 * 1024 * 1024;
constexpr std::size_t maxWaves = 256, maxRegions = 1024, maxConnections = 64;

std::uint16_t u16(Bytes b, std::size_t off) {
    const auto *p = reinterpret_cast<const unsigned char *>(b.data() + off);
    return std::uint16_t(p[0] | (unsigned(p[1]) << 8));
}

std::uint32_t u32(Bytes b, std::size_t off) {
    return u16(b, off) | (std::uint32_t(u16(b, off + 2)) << 16);
}

// Children are views into the current REZ entry and never escape parse().
struct Chunk {
    Bytes id, body;
    std::size_t offset = 0;
    bool list = false;
    std::vector<Chunk> children;

    const Chunk *get(Bytes name, bool group = false) const {
        for (const auto &child : children)
            if (child.id == name && child.list == group) return &child;
        return nullptr;
    }

    bool scan(unsigned depth, unsigned &budget, std::size_t extra = 0) {
        if (depth > 6) return false;
        const bool entries = id == "wvpl" || id == "lins" || id == "lrgn" || id == "INFO";
        for (std::size_t pos = 0; pos < body.size();) {
            if (!budget || body.size() - pos < 8) return false;
            --budget;
            const auto rest = body.substr(pos);
            const auto tag = rest.substr(0, 4);
            const auto size = u32(rest, 4);
            if (size > rest.size() - 8 || (size & 1u) > rest.size() - 8 - size) return false;
            const std::size_t span = 8 + size + (size & 1u);
            Chunk child;
            child.offset = pos;
            child.list = tag == "LIST";
            if (tag == "RIFF" || (child.list && size < 4)) return false;
            child.id = child.list ? rest.substr(8, 4) : tag;
            // Nine shipped collections end in a valid INFO list extending
            // slightly past the RIFF size. No other field may use extra bytes.
            if (extra && pos + span > body.size() - extra &&
                (!child.list || child.id != "INFO" || pos + 12 > body.size() - extra ||
                 pos + 8 + size != body.size())) return false;
            if (!entries && (children.size() >= 32 || get(child.id, child.list))) return false;
            child.body = child.list ? rest.substr(12, size - 4) : rest.substr(8, size);
            if (child.list && !child.scan(depth + 1, budget)) return false;
            children.push_back(std::move(child));
            pos += span;
        }
        return true;
    }
};

bool sampleInfo(const Chunk &wsmp, DlsRegion &out) {
    const Bytes b = wsmp.body;
    if (b.size() < 20 || u32(b, 0) != 20 || u16(b, 4) > 127) return false;
    const auto count = u32(b, 16);
    if (count > 1 || b.size() != 20 + 16 * count) return false;
    out.unityNote = u16(b, 4);
    out.fineTune = static_cast<std::int16_t>(u16(b, 6));
    out.attenuation = static_cast<std::int32_t>(u32(b, 8));
    if (out.fineTune < -100 || out.fineTune > 100 || out.attenuation > 0) return false;
    out.loopStart = out.loopLength = 0;
    if (count) {
        if (u32(b, 20) != 16 || u32(b, 24) != 0) return false;
        out.loopStart = u32(b, 28);
        out.loopLength = u32(b, 32);
        if (!out.loopLength || out.loopStart >= out.frames || out.loopLength > out.frames - out.loopStart)
            return false;
    }
    return true;
}

struct Wave {
    std::size_t offset = 0, first = 0;
    DlsRegion defaults;
};

bool readWave(const Chunk &entry, Wave &wave, std::vector<std::int16_t> &pcm) {
    if (!entry.list || entry.id != "wave") return false;
    const auto *fmt = entry.get("fmt ");
    const auto *data = entry.get("data");
    const auto *sample = entry.get("wsmp");
    if (!fmt || !data || !sample || !data->body.size() || data->body.size() % 2) return false;
    const Bytes b = fmt->body;
    if (b.size() != 16 && (b.size() != 18 || u16(b, 16))) return false;
    const auto rate = u32(b, 4);
    if (u16(b, 0) != 1 || u16(b, 2) != 1 || !rate || rate > 192000 ||
        u32(b, 8) != rate * 2 || u16(b, 12) != 2 || u16(b, 14) != 16) return false;
    wave.offset = entry.offset;
    wave.first = pcm.size();
    wave.defaults.sampleRate = rate;
    wave.defaults.frames = static_cast<std::uint32_t>(data->body.size() / 2);
    if (!sampleInfo(*sample, wave.defaults)) return false;
    // Store each wave once even when many key ranges link to it.
    for (std::size_t i = 0; i < data->body.size(); i += 2)
        pcm.push_back(static_cast<std::int16_t>(u16(data->body, i)));
    return true;
}

bool connections(const Chunk &parent, std::vector<DlsConnection> &out) {
    const auto *list = parent.get("lart", true);
    if (!list) return true;
    const auto *art = list->get("art1");
    if (!art || art->body.size() < 8) return false;
    const Bytes b = art->body;
    const auto n = u32(b, 4);
    if (u32(b, 0) != 8 || n > maxConnections || b.size() != 8 + 12 * n) return false;
    out.clear();
    for (std::size_t i = 8; i < b.size(); i += 12) {
        out.push_back({u16(b, i), u16(b, i + 2), u16(b, i + 4), u16(b, i + 6),
                       static_cast<std::int32_t>(u32(b, i + 8))});
    }
    return true;
}

bool readRegion(const Chunk &entry, const std::vector<const Wave *> &table,
                const std::vector<std::int16_t> &pcm, DlsRegion &region) {
    if (!entry.list || entry.id != "rgn ") return false;
    const auto *head = entry.get("rgnh");
    const auto *link = entry.get("wlnk");
    if (!head || !link || link->body.size() != 12) return false;
    const Bytes h = head->body, l = link->body;
    if (h.size() != 12 && (h.size() != 14 || u16(h, 12))) return false;
    const auto slot = u32(l, 8);
    if (u32(l, 0) || u32(l, 4) != 1 || slot >= table.size()) return false;
    const Wave &wave = *table[slot];
    region = wave.defaults;
    region.samples = pcm.data() + wave.first;
    region.keyLow = u16(h, 0);
    region.keyHigh = u16(h, 2);
    region.velocityLow = u16(h, 4);
    region.velocityHigh = u16(h, 6);
    region.options = u16(h, 8);
    region.keyGroup = u16(h, 10);
    if (region.keyLow > region.keyHigh || region.keyHigh > 127 ||
        region.velocityLow > region.velocityHigh || region.velocityHigh > 127) return false;
    const auto *sample = entry.get("wsmp");
    return !sample || sampleInfo(*sample, region);
}
} // namespace

double DlsRegion::step(double key, unsigned outputRate) const {
    if (!outputRate || !std::isfinite(key)) return 0;
    const double result = double(sampleRate) / outputRate *
                          std::exp2(((key - unityNote) * 100.0 + fineTune) / 1200.0);
    return std::isfinite(result) ? result : 0;
}

double DlsRegion::gain() const {
    return std::pow(10.0, attenuation / (65536.0 * 200.0));
}

double DlsRegion::parameter(std::uint16_t destination, double fallback) const {
    for (const auto &c : connections)
        if (c.destination == destination && !c.source && !c.control && !c.transform)
            return c.scale / 65536.0;
    return fallback;
}

bool DlsBank::load(const LithRez &archives, const std::string &asset) {
    *this = DlsBank{};
    if (asset.empty() || asset.size() > 1024 || asset.find('\0') != std::string::npos) return false;
    std::string path = asset;
    const auto n = path.size();
    if (n >= 4 && path[n - 4] == '.' && (path[n - 3] == 'D' || path[n - 3] == 'd') &&
        (path[n - 2] == 'L' || path[n - 2] == 'l') && (path[n - 1] == 'S' || path[n - 1] == 's'))
        path.resize(n - 4);
    const auto *item = archives.find(path.c_str(), "DLS");
    std::string bytes;
    return item && item->size >= 12 && item->size <= maxBytes &&
           archives.read(item, &bytes) && parse(bytes);
}

bool DlsBank::parse(std::string_view data) {
    *this = DlsBank{};
    if (data.size() < 12 || data.size() > maxBytes || data.substr(0, 4) != "RIFF" ||
        data.substr(8, 4) != "DLS ") return false;
    const auto declared = u32(data, 4);
    if (declared < 4 || declared > data.size() - 8 || data.size() - 8 - declared > 34) return false;
    Chunk root;
    root.id = "DLS ";
    root.body = data.substr(12);
    unsigned budget = 8192;
    if (!root.scan(0, budget, data.size() - 8 - declared)) return false;
    const auto *count = root.get("colh");
    const auto *pool = root.get("wvpl", true);
    const auto *table = root.get("ptbl");
    const auto *instruments = root.get("lins", true);
    if (!count || count->body.size() != 4 || !pool || !table || !instruments ||
        table->body.size() < 8 || instruments->children.empty() || instruments->children.size() > 64 ||
        instruments->children.size() != u32(count->body, 0)) return false;
    const auto offset = u32(table->body, 0), slots = u32(table->body, 4);
    if (offset < 8 || offset > table->body.size() || !slots || slots > maxWaves ||
        slots != pool->children.size() || table->body.size() - offset != 4 * slots) return false;

    DlsBank result;
    if (const auto *id = root.get("dlid")) {
        if (id->body.size() != result.guid_.size()) return false;
        std::memcpy(result.guid_.data(), id->body.data(), result.guid_.size());
        result.hasGuid_ = true;
    }
    std::vector<Wave> waves(slots);
    result.samples_.reserve(pool->body.size() / 2);
    for (std::size_t i = 0; i < slots; ++i)
        if (!readWave(pool->children[i], waves[i], result.samples_)) return false;
    result.waveCount_ = slots;
    std::vector<const Wave *> links;
    for (std::size_t i = 0; i < slots; ++i) {
        const auto target = u32(table->body, offset + 4 * i);
        auto it = std::find_if(waves.begin(), waves.end(), [target](const Wave &w) { return w.offset == target; });
        if (it == waves.end()) return false;
        links.push_back(&*it);
    }
    for (const auto &ins : instruments->children) {
        if (!ins.list || ins.id != "ins ") return false;
        const auto *head = ins.get("insh");
        const auto *ranges = ins.get("lrgn", true);
        if (!head || head->body.size() != 12 || !ranges || ranges->children.empty() ||
            ranges->children.size() != u32(head->body, 0) ||
            ranges->children.size() > maxRegions - result.regions_.size()) return false;
        const auto bank = u32(head->body, 4), program = u32(head->body, 8);
        if ((bank & ~0x80007f7fu) || program > 127) return false;
        const auto id = patch(bank, program);
        for (const auto &prev : result.regions_)
            if (prev.patch == id) return false;
        std::vector<DlsConnection> inherited;
        if (!connections(ins, inherited)) return false;
        for (const auto &entry : ranges->children) {
            DlsRegion region;
            if (!readRegion(entry, links, result.samples_, region)) return false;
            region.patch = id;
            region.connections = inherited;
            if (!connections(entry, region.connections)) return false;
            result.regions_.push_back(std::move(region));
        }
    }
    *this = std::move(result);
    return true;
}

const DlsRegion *DlsBank::find(std::uint32_t id, int key, int velocity) const {
    for (const auto &region : regions_)
        if (region.patch == id && region.keyLow <= key && key <= region.keyHigh &&
            region.velocityLow <= velocity && velocity <= region.velocityHigh)
            return &region;
    return nullptr;
}
} // namespace nolf
