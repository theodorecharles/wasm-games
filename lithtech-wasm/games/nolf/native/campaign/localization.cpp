#include "localization.h"

#include "../lith_rez.h"

#include <string_view>

namespace nolf {
namespace {
using View = std::string_view;
using Strings = std::unordered_map<uint32_t, std::string>;

bool contains(View bytes, size_t offset, size_t count) {
    return offset <= bytes.size() && count <= bytes.size() - offset;
}

// All reads below are relative to a checked header, directory or string block.
uint32_t word(View bytes, size_t offset) {
    return uint8_t(bytes[offset]) | (uint32_t(uint8_t(bytes[offset + 1])) << 8);
}

uint32_t dword(View bytes, size_t offset) {
    return word(bytes, offset) | (word(bytes, offset + 2) << 16);
}

// CRES is a PE32 image. Resolve the resource directory's RVA through the
// section table. Its children use relative offsets, but leaf data uses RVAs.
View resources(View file, uint32_t &rva) {
    if (file.size() < 64 || file.substr(0, 2) != "MZ") return {};
    const size_t pe = dword(file, 60);
    if (!contains(file, pe, 24) || dword(file, pe) != 0x4550) return {};
    const size_t sections = word(file, pe + 6);
    const size_t optional = pe + 24;
    const size_t length = word(file, pe + 20);
    if (length < 120 || !contains(file, optional, length) ||
        word(file, optional) != 0x10b || dword(file, optional + 92) < 3) return {};

    rva = dword(file, optional + 112);
    const size_t size = dword(file, optional + 116);
    const size_t first = optional + length;
    if (!rva || !contains(file, first, sections * 40)) return {};
    for (size_t i = 0; i < sections; ++i) {
        const size_t at = first + i * 40;
        const uint32_t address = dword(file, at + 12);
        const size_t rawSize = dword(file, at + 16);
        const size_t raw = dword(file, at + 20);
        if (rva < address || rva - address >= rawSize) continue;
        const size_t delta = rva - address;
        if (!contains(file, raw, rawSize) || size > rawSize - delta) return {};
        return file.substr(raw + delta, size);
    }
    return {};
}

View numericEntries(View data, size_t offset) {
    if (!contains(data, offset, 16)) return {};
    const size_t start = offset + 16 + 8 * word(data, offset + 12);
    const size_t length = 8 * word(data, offset + 14);
    if (!contains(data, start, length)) return {};
    return data.substr(start, length);
}

constexpr uint32_t directory = 0x80000000u;
constexpr uint32_t rtString = 6;

View stringBlocks(View data) {
    const View types = numericEntries(data, 0);
    for (size_t p = 0; p < types.size(); p += 8) {
        if (dword(types, p) != rtString) continue;
        const uint32_t child = dword(types, p + 4);
        if (child & directory) return numericEntries(data, child ^ directory);
    }
    return {};
}

View blockData(View data, uint32_t rva, View languages, uint32_t *codePage = nullptr) {
    // The mounted v66 client uses US English. Also accept a neutral resource
    // or the first language in a single-language localized client.
    if (languages.empty()) return {};
    size_t selected = 0;
    for (size_t p = 0; p < languages.size(); p += 8) {
        const uint32_t id = dword(languages, p);
        if (id == 0 || id == 0x409) selected = p;
        if (id == 0x409) break;
    }
    const uint32_t leaf = dword(languages, selected + 4);
    if ((leaf & directory) || !contains(data, leaf, 16)) return {};
    const uint32_t address = dword(data, leaf);
    const size_t length = dword(data, leaf + 4);
    if (address < rva || !contains(data, address - rva, length)) return {};
    if (codePage) *codePage = dword(data, leaf + 8);
    return data.substr(address - rva, length);
}

bool utf8(View utf16, std::string &out) {
    for (size_t i = 0; i < utf16.size(); i += 2) {
        uint32_t c = word(utf16, i);
        if (c >= 0xd800 && c <= 0xdfff) {
            if (c > 0xdbff || i + 4 > utf16.size()) return false;
            i += 2;
            const uint32_t low = word(utf16, i);
            if (low < 0xdc00 || low > 0xdfff) return false;
            c = 0x10000 + ((c - 0xd800) << 10) + low - 0xdc00;
        }
        if (c < 0x80) {
            out += char(c);
            continue;
        }
        if (c < 0x800) {
            out += char(0xc0 | (c >> 6));
        } else {
            if (c < 0x10000) {
                out += char(0xe0 | (c >> 12));
            } else {
                out += char(0xf0 | (c >> 18));
                out += char(0x80 | ((c >> 12) & 63));
            }
            out += char(0x80 | ((c >> 6) & 63));
        }
        out += char(0x80 | (c & 63));
    }
    return true;
}

// TEXT and its resource names are length-prefixed UTF-16LE strings in
// the named part of a PE directory. Only ASCII identifiers are requested.
uint32_t namedDirectory(View data, size_t at, View name) {
    if (!contains(data, at, 16)) return 0;
    const size_t count = word(data, at + 12);
    if (!contains(data, at + 16, count * 8)) return 0;
    uint32_t result = 0;
    for (size_t i = 0; i < count; ++i) {
        const size_t entry = at + 16 + 8 * i;
        const uint32_t key = dword(data, entry);
        const size_t pos = key ^ directory;
        if (!(key & directory) || !contains(data, pos, 2)) return 0;
        const size_t length = word(data, pos);
        if (!contains(data, pos + 2, 2 * length)) return 0;
        if (length != name.size()) continue;
        size_t j = 0;
        while (j < length && word(data, pos + 2 + 2 * j) == uint8_t(name[j])) ++j;
        if (j != length) continue;
        const uint32_t child = dword(data, entry + 4);
        if (result || !(child & directory) || child == directory) return 0;
        result = child ^ directory;
    }
    return result;
}

// Credits.cpp consumes one card at each ## and skips CR/LF between cards.
// The shipped files end with a separate >END line without a final delimiter.
bool validCredits(View text) {
    for (size_t cards = 0; cards <= 256; ++cards) {
        if (cards && text.substr(0, 4) == ">END") {
            text.remove_prefix(4);
            if (text.substr(0, 2) == "##") text.remove_prefix(2);
            return text.find_first_not_of("\r\n") == View::npos;
        }
        const size_t end = text.find("##");
        if (!end || end >= 1024) return false;
        size_t line = 0;
        for (char c : text.substr(0, end)) {
            if (c == '\r' || c == '\n') line = 0;
            else if (++line >= 256) return false;
        }
        text.remove_prefix(end + 2);
        while (!text.empty() && (text.front() == '\r' || text.front() == '\n'))
            text.remove_prefix(1);
    }
    return false;
}

std::string creditResource(View data, uint32_t rva, uint32_t type, View name) {
    if (!type) return {};
    const uint32_t child = namedDirectory(data, type, name);
    if (!child) return {};
    uint32_t codePage = 0;
    const View text = blockData(data, rva, numericEntries(data, child), &codePage);
    if ((codePage && codePage != 1252) || text.size() > 256 * 1024 || !validCredits(text))
        return {};

    // The English v66 TEXT leaves are Windows ANSI with code page field 0.
    // Preserve all line endings and directives. Reject undefined byte values.
    static constexpr uint16_t cp1252[] = {
        0x20ac, 0, 0x201a, 0x192, 0x201e, 0x2026, 0x2020, 0x2021,
        0x2c6, 0x2030, 0x160, 0x2039, 0x152, 0, 0x17d, 0,
        0, 0x2018, 0x2019, 0x201c, 0x201d, 0x2022, 0x2013, 0x2014,
        0x2dc, 0x2122, 0x161, 0x203a, 0x153, 0, 0x17e, 0x178
    };
    std::string out;
    out.reserve(text.size());
    for (uint8_t byte : text) {
        if (byte < 0x80) {
            if ((byte < 32 && byte != '\r' && byte != '\n' && byte != '\t') || byte == 127)
                return {};
            out += char(byte);
        } else {
            const uint16_t c = byte < 0xa0 ? cp1252[byte - 0x80] : byte;
            const char pair[] = {char(c & 255), char(c >> 8)};
            if (!c || !utf8(View(pair, 2), out)) return {};
        }
    }
    return out;
}

// Every RT_STRING block has exactly 16 length-prefixed UTF-16LE entries,
// including the empty slots. Block numbers start at one, string IDs at zero.
bool decodeBlock(View block, uint32_t number, Strings &strings) {
    for (uint32_t slot = 0; slot < 16; ++slot) {
        if (block.size() < 2) return false;
        const size_t length = 2 * word(block, 0);
        block.remove_prefix(2);
        if (length > block.size()) return false;
        if (!length) continue;
        const uint32_t id = 16 * (number - 1) + slot;
        if (!utf8(block.substr(0, length), strings[id])) return false;
        block.remove_prefix(length);
    }
    return block.empty();
}
} // namespace

bool Localization::load(LithRez &archives) {
    const auto *item = archives.find("CRES", "DLL");
    std::string file;
    if (!item || !item->size || item->size > 16 * 1024 * 1024 ||
        !archives.read(item, &file)) return false;
    uint32_t rva = 0;
    const View data = resources(file, rva);
    const View blocks = stringBlocks(data);
    Strings next;
    // Numeric IDs in PE resource directories are sorted. Bound total work
    // even when multiple entries refer to the same payload.
    uint32_t previous = 0;
    size_t remaining = data.size();
    for (size_t p = 0; p < blocks.size(); p += 8) {
        const uint32_t number = dword(blocks, p);
        const uint32_t child = dword(blocks, p + 4);
        if (number <= previous || number > 4096 || !(child & directory)) return false;
        previous = number;
        const View languages = numericEntries(data, child ^ directory);
        const View block = blockData(data, rva, languages);
        if (block.size() > remaining || !decodeBlock(block, number, next)) return false;
        remaining -= block.size();
    }
    if (next.empty()) return false;
    const uint32_t type = namedDirectory(data, 0, "TEXT");
    intro_ = creditResource(data, rva, type, "INTRO");
    credits_ = creditResource(data, rva, type, "CREDITS");
    strings_.swap(next);
    return true;
}

std::string Localization::text(uint32_t id) const {
    const auto it = strings_.find(id);
    return it == strings_.end() ? std::string{} : it->second;
}

std::string Localization::creditText(std::string_view name) const {
    if (name == "INTRO") return intro_;
    if (name == "CREDITS") return credits_;
    return {};
}
} // namespace nolf
