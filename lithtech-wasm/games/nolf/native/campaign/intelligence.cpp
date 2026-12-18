#include "intelligence.h"
#include "../lith_rez.h"
#include "abc_material.h"
#include <algorithm>
#include <array>
#include <charconv>
#include <cmath>
#include <cstring>
#include <map>
#include <string_view>
#include <utility>

namespace nolf {
namespace {
using View = std::string_view;
constexpr size_t maxCommand = 4096, maxEntries = 4096;
constexpr float worldLimit = 10000000.f;
using Item = Intelligence::Item;

std::string fold(View value) {
    std::string result(value);
    for (auto &ch : result)
        if (ch >= 'A' && ch <= 'Z')
            ch += 'a' - 'A';
    return result;
}
View trim(View v) {
    auto begin = v.find_first_not_of(" \t\r\n");
    if (begin == v.npos)
        return {};
    return v.substr(begin, v.find_last_not_of(" \t\r\n") - begin + 1);
}
bool valid(const Vec3 &v, bool positive = false) {
    return std::all_of(v.begin(), v.end(), [=](float n) {
        return std::isfinite(n) && std::abs(n) <= worldLimit && (!positive || n > 0);
    });
}
bool text(const WorldObject &o, const char *key, std::string &value, size_t limit) {
    if (const auto *p = o.find(key)) {
        value = o.text(key);
        return p->type == 0 && value.size() <= limit && p->bytes.size() == value.size() + 2 &&
               value.find('\0') == value.npos && (!value.empty() || p->bytes == std::string(2, '\0'));
    }
    value.clear();
    return true;
}
bool vectorField(const WorldObject &o, const char *key, Vec3 &out, bool required = false) {
    const auto *p = o.find(key);
    if (!p)
        return !required;
    if ((p->type != 1 && p->type != 7) ||
        (p->bytes.size() != sizeof(out) && !(p->type == 7 && p->bytes.size() == 16)))
        return false;
    std::memcpy(out.data(), p->bytes.data(), sizeof(out));
    return valid(out);
}
bool number(View value, uint32_t &out) {
    if (value.empty())
        return false;
    auto end = value.data() + value.size();
    auto r = std::from_chars(value.data(), end, out);
    return r.ec == std::errc() && r.ptr == end;
}

struct Definition {
    std::string model, skin, effects;
    uint32_t defaultText = 0;
    bool chrome = false, chromakey = false;
    Vec3 dimensions{};
};
using Definitions = std::map<std::string, Definition>;

// CIntelMgr::Init walks contiguous [Intel0], [Intel1], ... records. IntelMgr.h
// allows three optional ScaleName fields. They are popup effects, not sounds.
bool readDefinitions(const LithRez &archives, Definitions &definitions) {
    auto *entry = archives.find("ATTRIBUTES/INTELITEMS", "TXT");
    std::string bytes;
    if (!entry || entry->size > 1024 * 1024 || !archives.read(entry, &bytes) ||
        bytes.find('\0') != bytes.npos)
        return false;
    using Fields = std::map<std::string, std::string>;
    std::vector<Fields> rows;
    View rest(bytes);
    while (!rest.empty()) {
        auto end = rest.find('\n');
        auto line = rest.substr(0, end);
        rest.remove_prefix(end == rest.npos ? rest.size() : end + 1);
        line = trim(line.substr(0, line.find("//")));
        if (line.empty())
            continue;
        if (line.front() == '[') {
            if (rows.size() == 256 || fold(line) != "[intel" + std::to_string(rows.size()) + "]")
                return false;
            rows.emplace_back();
            continue;
        }
        auto eq = line.find('=');
        if (eq == line.npos || rows.empty())
            continue;
        auto value = trim(line.substr(eq + 1));
        if (value.size() >= 2 && value.front() == '"' && value.back() == '"')
            value = value.substr(1, value.size() - 2);
        if (value.size() > 255 || !rows.back().emplace(fold(trim(line.substr(0, eq))), value).second)
            return false;
    }
    for (auto &row : rows) {
        Definition def;
        auto name = fold(row["name"]);
        if (name.empty() || (!row["defaulttextid"].empty() && !number(row["defaulttextid"], def.defaultText)))
            return false;
        def.chrome = row["chrome"] == "1";
        def.chromakey = row["chromakey"] == "1";
        def.model = row["filename"];
        def.skin = row["skin"];
        for (int i = 0; i < 3; ++i) {
            auto &effect = row["scalename" + std::to_string(i)];
            if (effect.empty())
                break;
            if (effect.size() >= 64 || effect.find_first_not_of(
                    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-") != effect.npos)
                return false;
            def.effects += " " + effect;
        }
        if (!definitions.emplace(std::move(name), std::move(def)).second)
            return false;
    }
    return !definitions.empty();
}

// The invisible photo-only volume uses the older ABC v9 single binding.
// Verify that narrow layout independently of the v11/12 character reader.
bool legacyVolume(View bytes, Vec3 &dimensions) {
    bool header = false;
    size_t offset = 0;
    auto read = [&](auto &value) {
        if (offset > bytes.size() || bytes.size() - offset < sizeof(value))
            return false;
        std::memcpy(&value, bytes.data() + offset, sizeof(value));
        offset += sizeof(value);
        return true;
    };
    for (int i = 0; i < 32; ++i) {
        uint16_t length;
        uint32_t next;
        if (!read(length) || length > bytes.size() - offset)
            return false;
        auto section = bytes.substr(offset, length);
        offset += length;
        if (!read(next))
            return false;
        const size_t end = next == UINT32_MAX ? bytes.size() : next;
        if (end < offset || end > bytes.size())
            return false;
        if (!i) {
            std::array<uint32_t, 6> info;
            if (section != "Header" || !read(info) || offset > end || info[0] != 9 ||
                info[2] != 1 || info[5] != 1)
                return false;
            header = true;
        } else if (section == "AnimBindings" && header) {
            uint32_t count;
            if (!read(count) || count != 1 || !read(length) || !length || offset > end ||
                length > end - offset || end - offset - length != sizeof(Vec3) * 2)
                return false;
            offset += length;
            return read(dimensions) && valid(dimensions, true);
        }
        if (next == UINT32_MAX)
            break;
        offset = end;
    }
    return false;
}

bool resolve(Definition &def, const LithRez &archives, bool photoOnly) {
    if (def.dimensions[0] > 0)
        return true;
    auto key = [&](std::string &path, const char *suffix, const char *type) {
        if (path.size() >= 4 && fold(View(path).substr(path.size() - 4)) == suffix)
            path.resize(path.size() - 4);
        auto *entry = archives.find(path.c_str(), type);
        if (entry)
            path = entry->path;
        return entry;
    };
    const auto *model = key(def.model, ".abc", "ABC");
    if (!model || model->size > 32 * 1024 * 1024 || !key(def.skin, ".dtx", "DTX"))
        return false;
    std::string bytes;
    if (!archives.read(model, &bytes))
        return false;
    // Prop::InitialUpdate chooses World when present, else the current clip.
    AbcMaterial material;
    if (material.dimensionsFrom(bytes, "World") || material.dimensionsFrom(bytes))
        def.dimensions = material.dimensions;
    else if (!photoOnly || !legacyVolume(bytes, def.dimensions))
        return false;
    return valid(def.dimensions, true);
}

uint32_t hash(View bytes, uint32_t value = 2166136261u) {
    for (unsigned char c : bytes)
        value = (value ^ c) * 16777619u;
    return value;
}
void append(std::string &out, uint32_t n) {
    for (int i = 0; i < 4; ++i)
        out.push_back(char((n >> (i * 8)) & 255));
}
uint32_t word(View data) {
    uint32_t value = 0;
    for (int i = 0; i < 4; ++i)
        value |= uint32_t(static_cast<unsigned char>(data[i])) << (i * 8);
    return value;
}
bool eligible(const Item &item) {
    return item.visible && item.rayHit && !item.photoOnly && !item.removed;
}
} // namespace

bool Intelligence::load(const std::vector<WorldObject> &objects, const LithRez *archives) {
    Intelligence next;
    Definitions definitions;
    next.bound = archives != nullptr;
    next.identity = hash(next.bound ? "bound" : "unbound");
    for (const auto &o : objects) {
        if (o.type != "Intelligence")
            continue;
        if (next.entries.size() >= maxEntries)
            return false;
        Item item;
        Script script;
        auto bind = [&](View bytes) {
            std::string length;
            append(length, uint32_t(bytes.size()));
            next.identity = hash(bytes, hash(length, next.identity));
        };
        for (const auto &p : o.properties) {
            bind(p.name);
            bind(View(reinterpret_cast<const char *>(&p.type), 1));
            bind(p.bytes);
        }
        if (!archives) {
            // A DAT-only test host has no model extents or type defaults.
            item.name = o.text("Name");
            item.visible = item.rayHit = false;
        } else {
            if (definitions.empty() && !readDefinitions(*archives, definitions))
                return false;
            std::string type;
            if (!text(o, "Name", item.name, 255) || item.name.empty() || !text(o, "Type", type, 255) ||
                !text(o, "PickedUpCommand", script.command, maxCommand) ||
                !vectorField(o, "Pos", item.position, true) || !vectorField(o, "Rotation", item.rotation) ||
                !vectorField(o, "Scale", item.scale) || !valid(item.scale, true))
                return false;
            for (auto key : {"StartHidden", "Visible", "PhotoOnly", "ShowPopup", "MoveToFloor"})
                if (const auto *p = o.find(key); p && (p->type != 5 || p->bytes.size() != 1))
                    return false;
            item.visible = o.flag("Visible", true) && !o.flag("StartHidden");
            item.photoOnly = o.flag("PhotoOnly");
            item.showPopup = o.flag("ShowPopup", true);
            item.moveToFloor = o.flag("MoveToFloor", true);
            // Intelligence::PostPropRead sets RAYHIT even on a non-solid Prop.
            item.rayHit = !o.flag("StartHidden");
            auto row = definitions.find(fold(type));
            if (row == definitions.end() || !resolve(row->second, *archives, item.photoOnly))
                return false;
            const auto &def = row->second;
            item.chrome = def.chrome;
            item.chromakey = def.chromakey;
            item.model = def.model;
            item.skin = def.skin;
            for (int k = 0; k < 3; ++k)
                item.dimensions[k] = def.dimensions[k] * item.scale[k];
            if (!valid(item.dimensions, true))
                return false;
            const float id = o.find("InfoId") ? o.number("InfoId", -1) : 0;
            if (id < 0 || id > 16777215 || std::floor(id) != id)
                return false;
            item.infoId = static_cast<uint32_t>(id);
            if (item.showPopup) {
                if (!item.infoId)
                    item.infoId = def.defaultText;
                if (!item.infoId || item.infoId > 16777215)
                    return false;
                script.popup = "msg player (popup " + std::to_string(item.infoId) + def.effects + ")";
            }
            bind(item.model);
            bind(item.skin);
            bind(View(reinterpret_cast<const char *>(item.dimensions.data()), sizeof(item.dimensions)));
            bind(script.popup);
        }
        next.entries.emplace_back(std::move(item));
        next.scripts.emplace_back(std::move(script));
    }
    *this = std::move(next);
    return true;
}

void Intelligence::placeOnFloor(const FloorHit &hit) {
    if (!bound || placed || !hit)
        return;
    for (auto &item : entries) {
        if (!item.moveToFloor || item.removed)
            continue;
        float y = 0;
        if (!hit(item.position, item.dimensions, y) || !std::isfinite(y))
            continue;
        float drop = item.position[1] - y;
        if (drop > item.dimensions[1] && drop <= 10000.f)
            item.position[1] -= drop - (item.dimensions[1] + .1f);
    }
    placed = true;
}

size_t Intelligence::nearest(const Vec3 &eye, const Vec3 &direction, float &reach) const {
    size_t best = entries.size();
    if (!bound || !valid(eye) || !valid(direction) || !std::isfinite(reach) || reach <= 0)
        return best;
    float mag = 0;
    for (auto v : direction)
        mag += v * v;
    if (std::abs(mag - 1.f) > .001f)
        return best;
    for (size_t i = 0; i < entries.size(); ++i) {
        const auto &item = entries[i];
        if (!eligible(item))
            continue;
        float near = 0, far = reach;
        for (int k = 0; k < 3; ++k) {
            const float offset = item.position[k] - eye[k];
            const float half = item.dimensions[k], d = direction[k];
            if (std::abs(d) < 1.e-7f) {
                if (std::abs(offset) > half) {
                    far = -1;
                    break;
                }
                continue;
            }
            float a = (offset - half) / d, b = (offset + half) / d;
            if (a > b)
                std::swap(a, b);
            near = std::max(near, a);
            far = std::min(far, b);
        }
        if (near <= far && near < reach) {
            best = i;
            reach = near;
        }
    }
    return best;
}

float Intelligence::distance(const Vec3 &eye, const Vec3 &direction, float maxDistance) const {
    nearest(eye, direction, maxDistance);
    return maxDistance;
}
bool Intelligence::activate(const Vec3 &eye, const Vec3 &direction, float maxDistance) {
    return pickup(nearest(eye, direction, maxDistance));
}
bool Intelligence::pickup(size_t index) {
    if (!bound || index >= entries.size() || !eligible(entries[index]))
        return false;
    auto &item = entries[index];
    // Keep the host's checked CommandMgr and PlayerObj popup handling. The
    // authored PickedUpCommand may itself contain multiple commands.
    const auto &script = scripts[index];
    if (!script.popup.empty())
        events.push_back({Event::Message, "", script.popup});
    if (!script.command.empty())
        events.push_back({Event::Message, "", script.command});
    item.visible = item.rayHit = false;
    item.removed = item.collected = true;
    return true;
}

bool Intelligence::send(const std::string &target, const std::string &message) {
    if (!bound || target.empty() || target.size() > 255 || message.empty() || message.size() > maxCommand ||
        message.find('\0') != message.npos)
        return false;
    const auto key = fold(target);
    bool handled = false;
    View rest(message);
    while (!rest.empty()) {
        auto end = rest.find(';');
        auto part = trim(rest.substr(0, end));
        rest.remove_prefix(end == rest.npos ? rest.size() : end + 1);
        auto split = part.find_first_of(" \t\r\n");
        auto verb = fold(part.substr(0, split));
        auto arg = split == part.npos ? std::string{} : fold(trim(part.substr(split)));
        const bool value = arg == "1" || arg == "true";
        if ((verb == "activate" || verb == "remove") ? !arg.empty() :
            ((verb != "hidden" && verb != "visible" && verb != "solid") ||
             (!value && arg != "0" && arg != "false")))
            continue;
        for (size_t i = 0; i < entries.size(); ++i) {
            auto &item = entries[i];
            if (item.removed || fold(item.name) != key)
                continue;
            if (verb == "activate") {
                handled |= pickup(i);
                continue;
            }
            if (verb == "hidden")
                item.visible = item.rayHit = !value;
            else if (verb == "visible")
                item.visible = value;
            else if (verb == "solid")
                item.rayHit = value;
            else {
                item.removed = true;
                item.visible = item.rayHit = false;
            }
            handled = true;
        }
    }
    return handled;
}

uint32_t Intelligence::collected() const {
    return uint32_t(std::count_if(entries.begin(), entries.end(),
                                 [](const Item &item) { return item.collected; }));
}
std::vector<Event> Intelligence::drain() {
    return std::exchange(events, {});
}

std::string Intelligence::save() const {
    std::string out = "NIN1";
    append(out, identity);
    append(out, uint32_t(entries.size()));
    for (auto &item : entries)
        out.push_back(char(item.visible | (item.rayHit << 1) | (item.removed << 2) | (item.collected << 3)));
    append(out, hash(out));
    return out;
}
bool Intelligence::restore(const std::string &bytes) {
    const View data(bytes);
    if (data.size() != 16 + entries.size() || data.substr(0, 4) != "NIN1" ||
        word(data.substr(4)) != identity || word(data.substr(8)) != entries.size() ||
        word(data.substr(data.size() - 4)) != hash(data.substr(0, data.size() - 4)))
        return false;
    for (size_t i = 0; i < entries.size(); ++i) {
        const unsigned char flags = data[12 + i];
        if (flags > 15 || (!bound && flags) || ((flags & 4) && (flags & 3)) ||
            ((flags & 8) && (!(flags & 4) || entries[i].photoOnly)))
            return false;
    }
    for (size_t i = 0; i < entries.size(); ++i) {
        const unsigned char flags = data[12 + i];
        auto &item = entries[i];
        item.visible = flags & 1;
        item.rayHit = flags & 2;
        item.removed = flags & 4;
        item.collected = flags & 8;
    }
    events.clear();
    return true;
}
} // namespace nolf
