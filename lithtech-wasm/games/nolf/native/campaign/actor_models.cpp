#include "actor_models.h"
#include "abc_clips.h"
#include "abc_material.h"
#include "abc_mesh.h"
#include "abc_motion.h"
#include "abc_rig.h"
#include "actor_light.h"
#include "actor_routes.h"
#include "../lith_rez.h"
#include <algorithm>
#include <cmath>
#include <map>
#include <strings.h>

namespace nolf {
namespace {
constexpr size_t maxActors = 512, maxModels = 128;
constexpr size_t maxTexturePixels = 16 * 1024 * 1024;
constexpr size_t maxFaces = 500000;
constexpr size_t maxModelBytes = 64 * 1024 * 1024;
struct MotionRef {
    const AbcMotion *motion = nullptr;
    int child = -1, clip = -1;
};
struct Model {
    AbcRig rig;
    AbcMesh mesh;
    AbcMotion *motion = nullptr;
    Vec3 dimensions{};
    std::map<std::string, MotionRef> clips;
    bool ok = false;
};
struct Skin {
    std::vector<LithImage> textures;
    std::vector<uint8_t> cutouts;
    bool ok = false;
};
struct Actor {
    size_t index = 0;
    AbcMaterial material;
    Skin *skin = nullptr;
    Vec3 initial{};
    float adjustment = 0;
    bool lastForced = false;
    Model *model = nullptr;
    std::vector<WorldTri> faces;
    std::string lastClip;
    uint32_t lastMs = 0;
    float lastYaw = 0;
    Vec3 lastPosition{};
    bool animated = false;
    bool shaded = false;
    ActorLight::RGB shade{};
};

bool actorClass(const WorldObject &obj) {
    const auto *t = obj.type.c_str();
    return !strncasecmp(t, "ai_neutral_", 11) || !strncasecmp(t, "ai_good_", 8) ||
           !strncasecmp(t, "ai_bad_", 7);
}

// Conservative sphere in the same eye basis as render_v66. A full-width
// cone covers the software renderer's fixed aspect ratio, including roll.
struct View {
    Vec3 eye;
    float sy, cy, sp, cp;
    explicit View(const Campaign &c)
        : eye(c.cameraPosition()), sy(std::sin(c.yaw())), cy(std::cos(c.yaw())), sp(std::sin(c.pitch())),
          cp(std::cos(c.pitch())) {}
    bool contains(Vec3 position, Vec3 dims) const {
        const float x = position[0] - eye[0], y = position[1] - eye[1], z = position[2] - eye[2];
        const float forward = x * sy + z * cy;
        const float dx = x * cy - z * sy, dy = y * cp - forward * sp, depth = y * sp + forward * cp;
        const float radius = std::max(128.f, 2.f * std::hypot(dims[0], dims[1], dims[2]));
        return depth + radius >= 2 && std::hypot(dx, dy) <= depth + 1.5f * radius;
    }
};

uint32_t sampleMs(const MotionRef &ref, const ActorPose &pose) {
    if (!ref.motion || ref.clip < 0)
        return 0;
    const auto &times = ref.motion->clips()[ref.clip].times;
    if (times.empty() || !times.back() || !(pose.elapsedMs > 0))
        return 0;
    return uint32_t(pose.animation.empty() ? std::fmod(pose.elapsedMs, double(times.back()))
                                           : std::min(pose.elapsedMs, double(times.back())));
}
} // namespace

struct ActorModels::State {
    const LithRez *archives = nullptr;
    std::vector<Actor> actors;
    std::map<std::string, Model> models;
    std::map<std::array<std::string, 2>, Skin> skins;
    std::map<std::string, AbcMotion> motions;
    std::vector<V66Geometry> batches;
    AbcClips clips;
    ActorLight lighting;
    size_t pixels = 0, modelBytes = 0, drawn = 0, animated = 0, loaded = 0;
    std::vector<AbcTransform> local;
    std::vector<AbcRig::Matrix> global;
    std::vector<Vec3> positions;

    bool read(const std::string &path, std::string &bytes) {
        const auto *item = archives->find(path.c_str(), "ABC");
        if (!item || item->size > maxModelBytes - modelBytes || !archives->read(item, &bytes))
            return false;
        modelBytes += bytes.size();
        return true;
    }

    Model *bind(Actor &actor) {
        auto &m = actor.material;
        auto [it, added] = models.try_emplace(m.model);
        auto &model = it->second;
        actor.model = &model;
        if (!added || models.size() > maxModels)
            return &model;
        std::string bytes;
        if (!read(m.model, bytes) || !model.rig.parse(bytes) || !model.mesh.parse(bytes) ||
            !model.mesh.lodCount() || model.mesh.nodeCount() != model.rig.nodes().size() ||
            !m.dimensionsFrom(bytes))
            return &model;
        model.dimensions = m.dimensions;
        auto [entry, fresh] = motions.try_emplace(m.model);
        if (fresh && !entry->second.parse(bytes))
            return &model;
        if (entry->second.nodeCount() != model.mesh.nodeCount())
            return &model;
        model.motion = &entry->second;
        clips.prime(m.model, *model.motion);
        model.ok = true;
        ++loaded;
        return &model;
    }

    Skin *bindSkin(Actor &actor) {
        const auto &m = actor.material;
        auto [it, added] = skins.try_emplace(m.skins);
        auto &skin = it->second;
        actor.skin = &skin;
        if (!added)
            return &skin;
        skin.textures.resize(m.skins.size());
        skin.cutouts.resize(m.skins.size());
        std::string bytes;
        for (size_t slot = 0; slot < m.skins.size(); ++slot) {
            if (!m.skinAvailable[slot])
                continue;
            auto &image = skin.textures[slot];
            if (!archives->read_path(m.skins[slot].c_str(), "DTX", &bytes) ||
                !lith_decode_dtx32(bytes, &image))
                return &skin;
            if (image.rgba.size() > maxTexturePixels - pixels) {
                image = {};
                return &skin;
            }
            pixels += image.rgba.size();
            skin.cutouts[slot] = v66_alpha_ref(bytes);
        }
        skin.ok = true;
        return &skin;
    }

    MotionRef resolve(Model &model, const std::string &name) {
        if (name.empty())
            return {};
        auto [it, added] = model.clips.try_emplace(name);
        auto &ref = it->second;
        if (!added)
            return ref;
        const int direct = model.motion->find(name);
        if (direct >= 0)
            return ref = {model.motion, -1, direct};
        const auto &children = model.motion->children();
        for (size_t i = 0; i < children.size(); ++i) {
            const auto &path = children[i].path;
            auto [entry, fresh] = motions.try_emplace(path);
            auto &motion = entry->second;
            if (fresh) {
                std::string child;
                if (motions.size() > maxModels || !read(path, child) || !motion.parse(child))
                    continue;
                clips.prime(path, motion);
            }
            if (motion.nodeCount() != model.mesh.nodeCount())
                continue;
            const int index = motion.find(name);
            if (index >= 0)
                return ref = {&motion, int(i), index};
        }
        return {};
    }

    bool skin(Model &model, const MotionRef &ref, uint32_t ms) {
        if (!ref.motion) {
            // Only the original authored bind transforms are usable when no
            // active script or recognized generic motion supplies a clip.
            global.clear();
            for (const auto &node : model.rig.nodes())
                global.push_back(node.bind);
        } else {
            const bool sampled = ref.child < 0
                                     ? ref.motion->sample(ref.clip, ms, local)
                                     : model.motion->sampleChild(ref.child, *ref.motion, ref.clip, ms, local);
            if (!sampled || !model.rig.compose(local, global))
                return false;
        }
        return model.mesh.skin(global, positions);
    }

    // Match the world collision pass's upward slope and barycentric tests.
    // Keep the horizontal DAT position and only drop a body to a floor
    // beneath it. No nearest-neighbor fallback or camera displacement.
    static float floorOffset(const Actor &actor, const WorldV66 &world) {
        if (!actor.material.moveToFloor)
            return 0;
        const auto &origin = actor.initial;
        const float half = actor.model->dimensions[1] * actor.material.scale[1];
        float highest = -INFINITY;
        for (const auto &t : world.collision) {
            if (!(t.flags & 1u) || t.skyLayer)
                continue;
            const float ax = t.x[1] - t.x[0], ay = t.y[1] - t.y[0], az = t.z[1] - t.z[0];
            const float bx = t.x[2] - t.x[0], by = t.y[2] - t.y[0], bz = t.z[2] - t.z[0];
            const float nx = ay * bz - az * by, ny = az * bx - ax * bz, nz = ax * by - ay * bx;
            if (!(ny > 0 && ny * ny >= nx * nx + nz * nz))
                continue;
            const float dx = origin[0] - t.x[0], dz = origin[2] - t.z[0];
            const float u = (dz * bx - dx * bz) / ny, v = (dx * az - dz * ax) / ny;
            if (u < -.0001f || v < -.0001f || u + v > 1.0001f)
                continue;
            const float y = t.y[0] + u * ay + v * by;
            if (y <= origin[1])
                highest = std::max(highest, y);
        }
        if (!std::isfinite(highest) || origin[1] - highest > half + 192.f)
            return 0;
        return highest + half - origin[1];
    }

    bool build(Actor &actor, const ActorPose &pose, const WorldV66 &world) {
        using Movement = AbcClips::Movement;
        if (!actor.model) {
            if (!bind(actor)->ok)
                return false;
            actor.adjustment = floorOffset(actor, world);
        }
        auto &model = *actor.model;
        if (!model.ok)
            return false;
        if (!actor.skin)
            bindSkin(actor);
        if (!actor.skin->ok)
            return false;

        const auto move = !pose.moving    ? Movement::Idle
                          : pose.swimming ? Movement::Swim
                          : pose.running  ? Movement::Run
                                          : Movement::Walk;
        std::string name = pose.animation;
        auto sample = pose;
        if (name.empty() && !pose.mood.empty())
            name = clips.resolveTalk(actor.material, pose.mood, pose.seated, pose.speaking);
        if (name.empty() && pose.seated && pose.mood.empty() && !pose.moving) {
            using Seated = AbcClips::Seated;
            name = clips.resolveSeated(actor.material, !pose.drowsy  ? Seated::Idle
                                                       : pose.asleep ? Seated::Asleep
                                                                     : Seated::Awake);
        }
        if (name.empty())
            name = clips.resolve(actor.material, move);
        if (pose.animation.empty() && pose.postureMs >= 0) {
            const auto transition =
                clips.resolvePostureTransition(actor.material, !pose.seated, pose.seated, pose.swimming);
            const auto step = resolve(model, transition);
            if (step.motion) {
                const auto &keys = step.motion->clips()[step.clip].times;
                if (!keys.empty() && pose.postureMs < keys.back()) {
                    name = transition;
                    sample.elapsedMs = pose.postureMs;
                } else if (!keys.empty())
                    sample.elapsedMs = std::min(pose.elapsedMs, pose.postureMs - keys.back());
            }
        }
        const auto ref = resolve(model, name);
        const auto ms = sampleMs(ref, sample);
        if (!actor.faces.empty() && actor.lastClip == name && actor.lastMs == ms &&
            actor.lastForced == pose.forceGround && actor.lastPosition == pose.position &&
            actor.lastYaw == pose.yaw)
            return true;
        if (!skin(model, ref, ms))
            return false;
        size_t faceCount = 0;
        for (const auto &piece : model.mesh.pieces()) {
            if (piece.texture >= actor.skin->textures.size() ||
                actor.skin->textures[piece.texture].rgba.empty())
                return false;
            faceCount += piece.lods.front().triangles.size();
        }
        if (!faceCount || faceCount > maxFaces - drawn)
            return false;
        actor.faces.resize(faceCount);
        const auto &scale = actor.material.scale;
        Vec3 position = pose.position;
        if (position == actor.initial && !pose.forceGround)
            position[1] += actor.adjustment;
        if (!actor.shaded || actor.lastPosition != pose.position || actor.lastForced != pose.forceGround) {
            actor.shade = lighting.sample(world, position);
            actor.shaded = true;
        }
        const float sy = std::sin(pose.yaw), cy = std::cos(pose.yaw);
        for (auto &point : positions) {
            const float x = point[0] * scale[0], y = point[1] * scale[1], z = point[2] * scale[2];
            point = {position[0] + x * cy + z * sy, position[1] + y, position[2] - x * sy + z * cy};
        }
        size_t base = 0, index = 0;
        for (const auto &piece : model.mesh.pieces()) {
            const auto &image = actor.skin->textures[piece.texture];
            const auto &lod = piece.lods.front();
            if (lod.vertices.size() > positions.size() - base)
                return false;
            for (const auto &tri : lod.triangles) {
                auto &face = actor.faces[index++];
                face.texture = piece.texture;
                face.flags = 0;
                for (int i = 0; i < 3; ++i) {
                    const auto &pt = positions[base + tri.indices[i]];
                    face.x[i] = pt[0];
                    face.y[i] = pt[1];
                    face.z[i] = pt[2];
                    face.u[i] = tri.uv[i][0] * image.w;
                    face.v[i] = tri.uv[i][1] * image.h;
                    std::copy(actor.shade.begin(), actor.shade.end(), face.rgb[i]);
                }
            }
            base += lod.vertices.size();
        }
        actor.lastClip = name;
        actor.lastMs = ms;
        actor.lastYaw = pose.yaw;
        actor.lastPosition = pose.position;
        actor.lastForced = pose.forceGround;
        actor.animated = ref.motion && ref.motion->clips()[ref.clip].times.size() > 1;
        return true;
    }
};

ActorModels::ActorModels() : state(std::make_unique<State>()) {}
ActorModels::~ActorModels() = default;
void ActorModels::reset() { state = std::make_unique<State>(); }
bool ActorModels::load(const LithRez &archives, const std::string &world) {
    reset();
    std::vector<WorldObject> objects;
    if (!readObjects(world, objects))
        return false;
    state->archives = &archives;
    state->clips.load(archives);
    state->lighting.load(objects);
    size_t index = 0;
    for (const auto &obj : objects) {
        if (!actorClass(obj) || obj.text("Name").empty())
            continue;
        if (index >= maxActors) {
            reset();
            return false;
        }
        Actor a;
        a.index = index++;
        a.initial = obj.vector("Pos");
        if (a.material.load(obj, archives))
            state->actors.push_back(std::move(a));
    }
    return true;
}

const std::vector<V66Geometry> &ActorModels::geometry(const Campaign &campaign) {
    auto &s = *state;
    s.batches.clear();
    s.drawn = s.animated = 0;
    const View view(campaign);
    ActorPose pose;
    for (auto &actor : s.actors) {
        if (!campaign.actorPose(actor.index, pose) || !pose.visible || !actor.material.visible ||
            !view.contains(pose.position, actor.material.dimensions) ||
            !s.build(actor, pose, campaign.world()) || actor.faces.size() > maxFaces - s.drawn)
            continue;
        s.batches.push_back(
            {actor.faces.data(), actor.faces.size(), &actor.skin->textures, &actor.skin->cutouts});
        s.drawn += actor.faces.size();
        if (actor.animated)
            ++s.animated;
    }
    return s.batches;
}
size_t ActorModels::modelCount() const { return state->loaded; }
size_t ActorModels::actorCount() const { return state->actors.size(); }
size_t ActorModels::movingCount() const { return state->animated; }
size_t ActorModels::triangleCount() const { return state->drawn; }
} // namespace nolf
