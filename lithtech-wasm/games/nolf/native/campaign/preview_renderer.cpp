#include "preview_renderer.h"
#include "../lith_rez.h"
#include "../world_render.h"
#include "../world_v66.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <unordered_map>
#include <utility>

namespace nolf {
void PreviewRenderer::reset() { *this = PreviewRenderer{}; }

void PreviewRenderer::reset(const std::string &dat) {
    reset();
    if (!loadSky(dat))
        reset();
}

namespace {
std::string folded(std::string value) {
    for (char &c : value)
        if (c >= 'A' && c <= 'Z')
            c += 'a' - 'A';
    return value;
}
struct ModelRecord {
    size_t name, end;
};

// Follow the same bounded, absolute record links as Movers. Sky models
// may precede either ordinary BSP, so select by name, never by ordinal.
bool modelDirectory(const std::string &dat, std::unordered_map<std::string, ModelRecord> &records) {
    auto read = [&](size_t offset, auto &value) {
        if (offset > dat.size() || sizeof(value) > dat.size() - offset)
            return false;
        std::memcpy(&value, dat.data() + offset, sizeof(value));
        return true;
    };
    uint32_t stop, info, nodes, count;
    if (!read(4, stop) || stop > dat.size() || !read(44, info) || info > 65535)
        return false;
    const size_t tree = 48 + info + 52;
    if (!read(tree, nodes) || nodes > stop)
        return false;
    size_t offset = tree + 8 + (size_t(nodes) + 7) / 8;
    if (!read(offset, count) || count < 2 || count > 65535)
        return false;
    offset += 4;
    for (uint32_t i = 0; i < count; ++i) {
        uint32_t next;
        uint16_t size;
        if (offset >= stop || stop - offset < 46 || !read(offset, next) || next > stop ||
            next <= offset + 46 || !read(offset + 44, size) || !size || size > 255 ||
            next - offset < 46u + size + 84u)
            return false;
        auto name = folded(dat.substr(offset + 46, size));
        if (name != "visbsp" && name != "physicsbsp")
            records.emplace(std::move(name), ModelRecord{offset + 46, next});
        offset = next;
    }
    return offset == stop;
}
} // namespace

bool PreviewRenderer::loadSky(const std::string &dat) {
    std::vector<WorldObject> objects;
    std::unordered_map<std::string, ModelRecord> records;
    if (!readObjects(dat, objects) || !modelDirectory(dat, records))
        return false;
    std::unordered_map<std::string, const WorldObject *> byName;
    for (const auto &o : objects)
        if (auto name = o.text("Name"); !name.empty())
            byName.emplace(folded(name), &o);
    bool defined = false;
    for (const auto &o : objects) {
        const bool pointer = o.type == "SkyPointer";
        if (!pointer && o.type != "DemoSkyWorldModel")
            continue;
        const float index = o.number("Index");
        if (index < 0 || index >= skyModels_.size() || std::floor(index) != index)
            continue;
        const auto name = folded(o.text(pointer ? "SkyObjectName" : "Name"));
        const auto record = records.find(name);
        const auto target = byName.find(name);
        if (record == records.end() || target == byName.end())
            continue;
        auto &layer = skyModels_[size_t(index)];
        if (!layer.faces.empty())
            continue;
        const auto rec = record->second;
        if (!world_v66_model(dat, rec.name, rec.end, &layer.faces, &layer.names) || layer.faces.empty()) {
            layer = {};
            continue;
        }
        ++skyCount_;
        layer.visible = target->second->flag("Visible", true);
        layer.opacity =
            uint8_t(std::lround(std::clamp(target->second->number("Alpha", 1), 0.f, 1.f) * 255));
        const auto dims = o.vector("SkyDims");
        if (dims[0] <= 0 || dims[1] <= 0 || dims[2] <= 0)
            continue;
        // SkyPointer / DemoSkyWorldModel specify a smaller view box
        // inside the model. A zero-sized pointer registers a layer only.
        skyCenter_ = o.vector("Pos");
        skyHalf_ = {dims[0] * o.number("InnerPercentX", .1f), dims[1] * o.number("InnerPercentY", .1f),
                    dims[2] * o.number("InnerPercentZ", .1f)};
        defined = true;
    }
    if (!defined || !skyCount_)
        return false;
    // WorldInfo string, light grid size, then the authored world extents.
    uint32_t info;
    std::memcpy(&info, dat.data() + 44, sizeof(info));
    std::memcpy(worldMin_.data(), dat.data() + 52 + info, 12);
    std::memcpy(worldMax_.data(), dat.data() + 64 + info, 12);
    for (size_t i = 0; i < 3; ++i)
        if (!std::isfinite(worldMin_[i]) || !std::isfinite(worldMax_[i]) ||
            !(worldMin_[i] < worldMax_[i]) || !std::isfinite(skyHalf_[i]))
            return false;
    return true;
}

void PreviewRenderer::loadTextures(const LithRez &archives, const std::vector<std::string> &names,
                                   uint32_t liveLayers) {
    // Texture indices are shared by the static surfaces and remapped moving
    // models. Keep an empty slot for missing DTX files so later indices stay
    // aligned and render_v66 can use the surface's baked colors.
    decoded_ = 0;
    size_t remaining = 128u * 1024 * 1024;
    std::string bytes;
    auto load = [&](const auto &slots, auto &images, auto &refs) {
        images.clear();
        images.resize(slots.size());
        refs.assign(slots.size(), 0);
        for (size_t i = 0; i < slots.size() && remaining; ++i) {
            const auto *item = archives.find(slots[i].c_str(), "DTX");
            // The decoder accepts at most 1024 x 1024 pixels plus mip levels.
            if (!item || item->size < 164 || item->size > 8u * 1024 * 1024 || !archives.read(item, &bytes))
                continue;
            LithImage image;
            if (!lith_decode_dtx32(bytes, &image) || image.rgba.empty())
                continue;
            const size_t size = image.rgba.size() * sizeof(uint32_t);
            if (size > remaining)
                continue;
            remaining -= size;
            refs[i] = v66_alpha_ref(bytes);
            images[i] = std::move(image);
            ++decoded_;
        }
    };
    load(names, textures_, alphaRefs_);
    for (size_t i = 0; i < skyModels_.size(); ++i) {
        auto &layer = skyModels_[i];
        if (liveLayers & (1u << i)) {
            layer.images.clear();
            layer.alphaRefs.clear();
        } else
            load(layer.names, layer.images, layer.alphaRefs);
    }
    liveLayers_ = liveLayers;
    source_ = &archives;
    names_ = names;
}

bool PreviewRenderer::draw(const LithRez &archives, const WorldV66 &world, Vec3 eye, float yaw, float pitch,
                           int width, int height, float roll, const std::vector<V66Geometry> &extra) {
    const bool validSize = (width == 640 && height == 480) || (width == 320 && height == 240);
    const bool validView = std::isfinite(yaw) && std::isfinite(pitch) && std::isfinite(roll) &&
                           std::isfinite(eye[0]) && std::isfinite(eye[1]) && std::isfinite(eye[2]);

    // Movers can change between frames. The rasterizer looks up each index
    // directly, so validate both lists even when the texture table is cached.
    std::array<V66Geometry, 31> live{};
    uint32_t liveLayers = 0;
    auto validate = [&](const std::vector<WorldTri> &faces) {
        for (const auto &face : faces) {
            if (face.texture >= world.textures.size() || face.skyLayer > live.size())
                return false;
            if (!face.skyLayer)
                continue;
            // Movers::bind appends each model contiguously. Reuse those
            // transformed vertices on every frame and after save restore.
            auto &range = live[face.skyLayer - 1];
            if (!range.count)
                range.faces = &face;
            else if (range.faces + range.count != &face)
                return false;
            ++range.count;
            liveLayers |= 1u << (face.skyLayer - 1);
        }
        return true;
    };
    if (!validSize || !validView || !world.ok || world.version != 66 ||
        (world.tris.empty() && world.collision.empty()) || world.textures.empty() ||
        world.textures.size() > 65536 || !validate(world.tris) || !validate(world.collision)) {
        frame_.clear();
        return false;
    }
    if (source_ != &archives || names_ != world.textures || liveLayers != liveLayers_)
        loadTextures(archives, world.textures, liveLayers);

    V66Sky sky;
    if (skyCount_) {
        // d3d_SetupSkyStuff maps the camera's position within world
        // extents to the same relative position within the sky view box.
        auto position = [&](size_t axis) {
            const float fraction = (eye[axis] - worldMin_[axis]) / (worldMax_[axis] - worldMin_[axis]);
            return skyCenter_[axis] + skyHalf_[axis] * (2 * fraction - 1);
        };
        sky.x = position(0);
        sky.y = position(1);
        sky.z = position(2);
        sky.layers.reserve(skyCount_);
        for (size_t i = 0; i < skyModels_.size(); ++i) {
            const auto &layer = skyModels_[i];
            if (layer.faces.empty())
                continue;
            if (live[i].count)
                sky.layers.push_back({live[i], layer.opacity});
            else if (layer.visible)
                sky.layers.push_back(
                    {{layer.faces.data(), layer.faces.size(), &layer.images, &layer.alphaRefs},
                     layer.opacity});
        }
    }
    frame_.resize(size_t(width) * height);
    render_v66(world, textures_, eye[0], eye[1], eye[2], yaw, pitch, frame_.data(), width, height, roll,
               alphaRefs_, &sky, extra);
    return true;
}
} // namespace nolf
