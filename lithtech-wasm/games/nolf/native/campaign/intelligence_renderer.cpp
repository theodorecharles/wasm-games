#include "intelligence_renderer.h"
#include "../lith_rez.h"
#include "abc_mesh.h"
#include "abc_motion.h"
#include "abc_rig.h"
#include "actor_light.h"
#include <algorithm>
#include <cmath>
#include <map>
#include <utility>

namespace nolf {
namespace {
using Item = Intelligence::Item;
using Key = std::pair<std::string, std::string>;
// Bounds for these small, single-skin props, independent of other model budgets.
constexpr size_t maxInstances = 128, maxModels = 32, maxFaces = 512, maxPixels = 256 * 256;
bool valid(const Vec3 &v) {
    return std::all_of(v.begin(), v.end(), [](float f) { return std::isfinite(f); });
}
bool read(const LithRez &archives, const std::string &path, const char *ext, size_t limit,
          std::string &bytes) {
    auto file = archives.find(path.c_str(), ext);
    return file && file->size <= limit && archives.read(file, &bytes);
}

// Reuse the local coordinates from the World clip for every instance
// with the same ABC and DTX. Prop::InitialUpdate sets "World" and the LT2
// model tracker defaults to looping. The bind pose can differ substantially.
struct Model {
    const Key *binding = nullptr; // Stable map key until reset or archive change.
    AbcMesh mesh;
    AbcRig rig;
    AbcMotion motion;
    std::vector<LithImage> textures;
    std::vector<uint8_t> cutouts;
    std::vector<Vec3> points;
    std::vector<AbcTransform> locals;
    std::vector<AbcRig::Matrix> globals;
    size_t faces = 0;
    int clip = -1;
    uint32_t duration = 0, sampled = 0;
    bool ready = false;

    bool load(const LithRez &ar, const Key &key) {
        binding = &key;
        std::string bytes;
        if (!read(ar, key.first, "ABC", 128 * 1024, bytes) || !mesh.parse(bytes) || !mesh.lodCount() ||
            !rig.parse(bytes) || !motion.parse(bytes) || mesh.nodeCount() != rig.nodes().size() ||
            mesh.nodeCount() != motion.nodeCount())
            return false;
        clip = motion.find("World");
        if (clip < 0)
            return false;
        const auto &times = motion.clips()[clip].times;
        if (times.empty())
            return false;
        if (times.size() > 1)
            duration = times.back();
        for (const auto &piece : mesh.pieces()) {
            if (piece.texture || piece.lods.front().triangles.size() > maxFaces - faces)
                return false;
            faces += piece.lods.front().triangles.size();
        }
        LithImage image;
        if (!faces || !read(ar, key.second, "DTX", 512 * 1024, bytes) ||
            !lith_decode_dtx32(bytes, &image) || image.rgba.size() > maxPixels)
            return false;
        textures.push_back(std::move(image));
        cutouts.push_back(v66_alpha_ref(bytes));
        return true;
    }

    bool pose(float seconds) {
        const auto time = duration ? uint32_t(std::fmod(double(seconds) * 1000., duration)) : 0;
        if (!points.empty() && sampled == time)
            return true;
        if (!motion.sample(clip, time, locals) || !rig.compose(locals, globals) ||
            !mesh.skin(globals, points))
            return false;
        sampled = time;
        return !points.empty();
    }
};

struct Instance {
    Model *model = nullptr;
    Vec3 position{}, scale{}, rotation{};
    uint32_t sampled = 0;
    ActorLight::RGB shade{};
    float radius = 0;
    std::vector<WorldTri> faces;
    bool prepare(const Item &item, Model &m, const WorldV66 &world, ActorLight &lighting) {
        if (model == &m && position == item.position && scale == item.scale && rotation == item.rotation &&
            sampled == m.sampled)
            return true;
        if (!model || position != item.position)
            shade = lighting.sample(world, item.position);
        model = nullptr;
        position = item.position;
        scale = item.scale;
        rotation = item.rotation;
        sampled = m.sampled;
        const float sx = std::sin(rotation[0]), cx = std::cos(rotation[0]);
        const float sy = std::sin(rotation[1]), cy = std::cos(rotation[1]);
        const float sz = std::sin(rotation[2]), cz = std::cos(rotation[2]);
        const auto &image = m.textures.front();
        faces.resize(m.faces);
        size_t base = 0, dst = 0;
        float squared = 0;
        for (const auto &piece : m.mesh.pieces()) {
            const auto &lod = piece.lods.front();
            if (lod.vertices.size() > m.points.size() - base)
                return false;
            for (const auto &tri : lod.triangles) {
                WorldTri &face = faces[dst++];
                for (int k = 0; k < 3; ++k) {
                    const auto &pt = m.points[base + tri.indices[k]];
                    const float x = pt[0] * scale[0], y = pt[1] * scale[1], z = pt[2] * scale[2];
                    squared = std::max(squared, x * x + y * y + z * z);
                    // LT2 gr_SetupMatrixEuler uses Y * X * Z, in radians.
                    const float a = x * cz - y * sz, b = x * sz + y * cz, c = b * sx + z * cx;
                    face.x[k] = position[0] + a * cy + c * sy;
                    face.y[k] = position[1] + b * cx - z * sx;
                    face.z[k] = position[2] - a * sy + c * cy;
                    face.u[k] = tri.uv[k][0] * image.w;
                    face.v[k] = tri.uv[k][1] * image.h;
                    if (!valid({face.x[k], face.y[k], face.z[k]}) || !std::isfinite(face.u[k]) ||
                        !std::isfinite(face.v[k]))
                        return false;
                    std::copy(shade.begin(), shade.end(), face.rgb[k]);
                }
            }
            base += lod.vertices.size();
        }
        if (!std::isfinite(squared) || base != m.points.size())
            return false;
        radius = std::sqrt(squared);
        model = &m;
        return true;
    }
};
} // namespace

struct IntelligenceRenderer::State {
    ActorLight lighting;
    const LithRez *source = nullptr;
    std::map<Key, Model> models;
    std::vector<Instance> instances;

    Model *bind(const LithRez &ar, const Item &item, Model *previous) {
        if (previous && previous->binding->first == item.model && previous->binding->second == item.skin)
            return previous;
        if (item.model.empty() || item.skin.empty() || item.model.size() > 255 || item.skin.size() > 255 ||
            item.model.find('\0') != std::string::npos || item.skin.find('\0') != std::string::npos)
            return nullptr;
        Key key(item.model, item.skin);
        auto it = models.find(key);
        if (it == models.end()) {
            if (models.size() >= maxModels)
                return nullptr;
            it = models.try_emplace(std::move(key)).first;
            it->second.ready = it->second.load(ar, it->first);
        }
        return it->second.ready ? &it->second : nullptr;
    }
};

IntelligenceRenderer::IntelligenceRenderer() : state(std::make_unique<State>()) {}
IntelligenceRenderer::~IntelligenceRenderer() = default;
void IntelligenceRenderer::reset() { state = std::make_unique<State>(); }
bool IntelligenceRenderer::load(const std::vector<WorldObject> &objects) {
    reset();
    state->lighting.load(objects);
    return true;
}
std::vector<V66Geometry> IntelligenceRenderer::draw(const LithRez &archives, const std::vector<Item> &items,
                                                    const WorldV66 &world, const Vec3 &eye, float yaw,
                                                    float pitch, float seconds) {
    std::vector<V66Geometry> out;
    if (items.size() > maxInstances || !valid(eye) || !std::isfinite(yaw) || !std::isfinite(pitch) ||
        !std::isfinite(seconds) || seconds < 0)
        return out;
    auto &s = *state;
    if (s.source != &archives) {
        s.instances.clear();
        s.models.clear();
        s.source = &archives;
    }
    s.instances.resize(items.size());
    const float sy = std::sin(yaw), cy = std::cos(yaw), sp = std::sin(pitch), cp = std::cos(pitch);
    for (size_t i = 0; i < items.size(); ++i) {
        const auto &item = items[i];
        if (!item.visible || item.removed || item.collected || !valid(item.position) ||
            !valid(item.rotation) || !valid(item.scale) ||
            *std::min_element(item.scale.begin(), item.scale.end()) <= 0)
            continue;
        auto &obj = s.instances[i];
        Model *model = s.bind(archives, item, obj.model);
        if (!model || !model->pose(seconds) || !obj.prepare(item, *model, world, s.lighting))
            continue;
        // Radial frustum test conservatively covers rolled landscape views.
        const float x = obj.position[0] - eye[0], y = obj.position[1] - eye[1],
                    z = obj.position[2] - eye[2];
        const float forward = x * sy + z * cy, depth = y * sp + forward * cp;
        if (depth + obj.radius >= 2 &&
            std::hypot(x * cy - z * sy, y * cp - forward * sp) <= depth + 1.5f * obj.radius)
            out.push_back({obj.faces.data(), obj.faces.size(), &model->textures, &model->cutouts});
    }
    return out;
}
} // namespace nolf
