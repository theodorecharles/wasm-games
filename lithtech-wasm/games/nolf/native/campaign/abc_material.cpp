#include "abc_material.h"
#include "../lith_rez.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <utility>

namespace nolf {
namespace {
using View = std::string_view;

char fold(char c) {
    return c >= 'a' && c <= 'z' ? char(c - 'a' + 'A') : c;
}

bool same(View a, View b) {
    return a.size() == b.size() && std::equal(a.begin(), a.end(), b.begin(),
                                            [](char x, char y) { return fold(x) == fold(y); });
}

std::string upper(std::string s) {
    std::transform(s.begin(), s.end(), s.begin(), fold);
    return s;
}

// These properties are filename components. In particular, an extension is
// a suffix on a basename and cannot refer to another archive directory.
bool component(View value) {
    return !value.empty() && value.size() <= 128 &&
           value.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_ -") == value.npos;
}

bool field(const WorldObject &object, const char *name, std::string &out) {
    auto *p = object.find(name);
    if (!p)
        return true;
    out = object.text(name);
    return out.empty() ? p->type == 0 && p->bytes == std::string(2, '\0') : component(out);
}

bool positive(const Vec3 &v) {
    return std::all_of(v.begin(), v.end(), [](float n) { return std::isfinite(n) && n > 0; });
}

View trim(View s) {
    const auto first = s.find_first_not_of(" \t\r");
    if (first == s.npos)
        return {};
    return s.substr(first, s.find_last_not_of(" \t\r") - first + 1);
}

// GetModelStyleFromProperty uses Style0 for an omitted or unrecognized
// style. Only consult the table when the direct lookup fails. A recognized
// style with a missing file must not silently become a different style.
bool resolveStyle(const LithRez &archives, std::string &style) {
    auto *item = archives.find("ATTRIBUTES/MODELBUTES", "TXT");
    std::string raw;
    if (!item || item->size > 1024 * 1024 || !archives.read(item, &raw))
        return false;
    View rest(raw);
    std::string first;
    unsigned index = 0;
    bool active = false;
    while (!rest.empty()) {
        auto end = rest.find('\n');
        auto line = trim(rest.substr(0, end));
        rest.remove_prefix(end == rest.npos ? rest.size() : end + 1);
        if (line.empty())
            continue;
        if (line.front() == '[') {
            active = index < 255 && line == "[Style" + std::to_string(index) + "]";
            continue;
        }
        const auto split = line.find('=');
        if (!active || split == line.npos || trim(line.substr(0, split)) != "Name")
            continue;
        auto name = trim(line.substr(split + 1));
        if (name.size() >= 2 && name.front() == '"' && name.back() == '"')
            name = name.substr(1, name.size() - 2);
        if (!component(name))
            return false;
        if (!index)
            first = name;
        if (same(name, style)) {
            style = name;
            return true;
        }
        ++index;
        active = false;
    }
    if (first.empty())
        return false;
    style = std::move(first);
    return true;
}

struct Reader {
    View rest;
    template <class T> bool get(T &value) {
        if (rest.size() < sizeof(value))
            return false;
        std::memcpy(&value, rest.data(), sizeof(value));
        rest.remove_prefix(sizeof(value));
        return true;
    }
    bool string(View &name) {
        uint16_t length;
        if (!get(length) || !length || length > 255 || length > rest.size())
            return false;
        name = rest.substr(0, length);
        rest.remove_prefix(length);
        return name.find('\0') == name.npos;
    }
};

// v11/v12 sections carry an absolute next-header offset. Bindings include
// child models and can be read without scanning any node or keyframe data.
bool sections(View file, Reader &header, Reader &bindings) {
    if (file.size() > 32 * 1024 * 1024)
        return false;
    size_t offset = 0;
    for (unsigned i = 0; i < 32; ++i) {
        Reader r{file.substr(offset)};
        View name;
        uint32_t next;
        if (!r.string(name) || !r.get(next) || (!i && name != "Header"))
            return false;
        const auto start = file.size() - r.rest.size();
        const auto end = next == UINT32_MAX ? file.size() : next;
        if (end < start || end > file.size())
            return false;
        if (name == "Header" || name == "AnimBindings") {
            Reader &target = name == "Header" ? header : bindings;
            if (start == end || !target.rest.empty())
                return false;
            target.rest = file.substr(start, end - start);
        }
        if (next == UINT32_MAX)
            return !bindings.rest.empty();
        offset = next;
    }
    return false;
}
} // namespace

bool AbcMaterial::load(const WorldObject &object, const LithRez &archives) {
    const View type(object.type);
    AbcMaterial next;
    for (const View prefix : {"AI_NEUTRAL_", "AI_GOOD_", "AI_BAD_"})
        if (same(type.substr(0, prefix.size()), prefix)) {
            next.modelName = type.substr(prefix.size());
            break;
        }
    std::string cinematic, body, head;
    if (!component(next.modelName) || !field(object, "ModelStyle", next.style) ||
        !field(object, "CinematicExtension", cinematic) || !field(object, "BodySkinExtension", body) ||
        !field(object, "HeadExtension", head))
        return false;

    std::string base;
    const auto resolve = [&] {
        base = upper(next.modelName + "_" + next.style);
        next.model = "CHARS/MODELS/" + base + upper(cinematic);
        return archives.find(next.model.c_str(), "ABC") != nullptr;
    };
    if (next.style.empty() || !resolve()) {
        if (!resolveStyle(archives, next.style) || !resolve())
            return false;
    }
    const std::string root = "CHARS/SKINS/" + base;
    next.skins = {root + upper(body), root + (head.empty() ? "_HEAD" : upper(head))};
    for (size_t i = 0; i < next.skins.size(); ++i)
        next.skinAvailable[i] = archives.find(next.skins[i].c_str(), "DTX") != nullptr;

    next.visible = object.flag("Visible", true) && !object.flag("Hidden") && object.number("Alpha", 1) > 0;
    next.moveToFloor = object.flag("MoveToFloor", true);
    if (object.find("Dims")) {
        next.dimensions = object.vector("Dims");
        if (!positive(next.dimensions))
            return false;
    }
    if (const auto *scale = object.find("Scale")) {
        if (scale->type == 3 || scale->type == 6)
            next.scale.fill(object.number("Scale"));
        else
            next.scale = object.vector("Scale");
        if (!positive(next.scale))
            return false;
    }
    *this = std::move(next);
    return true;
}

bool AbcMaterial::dimensionsFrom(View abc, View clip) {
    Reader header{}, bindings{};
    if (clip.size() > 255 || clip.find('\0') != clip.npos || !sections(abc, header, bindings))
        return false;
    uint32_t format, keys, clips, nodes, pieces, children;
    if (!header.get(format) || (format != 11 && format != 12) || !header.get(keys) || keys > 1000000 ||
        !header.get(clips) || clips > 8192 || !header.get(nodes) || !nodes || nodes > 1024 ||
        !header.get(pieces) || !header.get(children) || !children || children > 64)
        return false;

    Vec3 result{};
    bool found = false;
    for (uint32_t i = 0; i < children; ++i) {
        uint32_t count;
        if (!bindings.get(count) || count > 8192 || (!i && count != clips))
            return false;
        for (uint32_t j = 0; j < count; ++j) {
            View name;
            Vec3 dims, translation;
            if (!bindings.string(name) || !bindings.get(dims) || !bindings.get(translation))
                return false;
            if (!found && (clip.empty() || same(name, clip))) {
                result = dims;
                found = true;
            }
        }
    }
    if (!found || !bindings.rest.empty() || !positive(result))
        return false;
    dimensions = result;
    version = format;
    return true;
}
} // namespace nolf
