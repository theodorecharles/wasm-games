#include "objects_v66.h"
#include <cmath>
#include <cstring>
#include <strings.h>
#include <utility>

namespace nolf {
namespace {
struct Cursor {
    const std::string &dat;
    size_t offset;
    size_t end;
    template <class T> bool load(T &v) {
        if (offset > end || sizeof(v) > end - offset)
            return false;
        std::memcpy(&v, dat.data() + offset, sizeof(v));
        offset += sizeof(v);
        return true;
    }
    bool string(std::string &value) {
        uint16_t length;
        if (!load(length) || length > end - offset)
            return false;
        value.assign(dat, offset, length);
        offset += length;
        return true;
    }
};
} // namespace
const Property *WorldObject::find(const std::string &name) const {
    for (const auto &prop : properties)
        if (!strcasecmp(name.c_str(), prop.name.c_str()))
            return &prop;
    return nullptr;
}
std::string WorldObject::text(const std::string &name) const {
    const auto *p = find(name);
    if (!p || p->type != 0 || p->bytes.size() < 2)
        return {};
    Cursor data{p->bytes, 0, p->bytes.size()};
    std::string text;
    if (!data.string(text) || data.offset != data.end)
        return {};
    return text;
}
Vec3 WorldObject::vector(const std::string &name) const {
    const auto *p = find(name);
    if (!p || (p->type != 1 && p->type != 2 && p->type != 7) || p->bytes.size() < 12)
        return {};
    Vec3 v;
    std::memcpy(v.data(), p->bytes.data(), 12);
    for (float f : v)
        if (!std::isfinite(f))
            return {};
    return v;
}
float WorldObject::number(const std::string &name, float fallback) const {
    const auto *p = find(name);
    // PT_LONGINT values are stored as floats by this world packer.
    if (!p || (p->type != 3 && p->type != 6) || p->bytes.size() != 4)
        return fallback;
    float value;
    std::memcpy(&value, p->bytes.data(), 4);
    return std::isfinite(value) ? value : fallback;
}
bool WorldObject::flag(const std::string &name, bool fallback) const {
    const auto *p = find(name);
    return p && p->type == 5 && p->bytes.size() == 1 ? p->bytes[0] != 0 : fallback;
}

bool readObjects(const std::string &dat, std::vector<WorldObject> &objects) {
    Cursor header{dat, 0, dat.size()};
    uint32_t version, start, end, count;
    if (!header.load(version) || version != 66 || !header.load(start) || !header.load(end) || start < 48 ||
        start >= end || end > dat.size())
        return false;
    Cursor block{dat, start, end};
    if (!block.load(count) || count > 65535 || count > (end - block.offset) / 9)
        return false;
    std::vector<WorldObject> result;
    result.reserve(count);
    for (uint32_t i = 0; i < count; ++i) {
        uint16_t length;
        if (!block.load(length) || length > end - block.offset)
            return false;
        Cursor record{dat, block.offset, block.offset + length};
        WorldObject obj;
        uint32_t n;
        if (!record.string(obj.type) || obj.type.empty() || !record.load(n) ||
            n > (record.end - record.offset) / 9)
            return false;
        obj.properties.reserve(n);
        for (uint32_t j = 0; j < n; ++j) {
            Property prop;
            if (!record.string(prop.name) || !record.load(prop.type) || !record.load(prop.flags) ||
                !record.string(prop.bytes))
                return false;
            obj.properties.emplace_back(std::move(prop));
        }
        if (record.offset != record.end)
            return false;
        result.emplace_back(std::move(obj));
        block.offset = record.end;
    }
    if (block.offset != block.end)
        return false;
    objects.swap(result);
    return true;
}
} // namespace nolf
