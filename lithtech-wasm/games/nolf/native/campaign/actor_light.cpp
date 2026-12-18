#include "actor_light.h"
#include "../world_v66.h"
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <strings.h>

namespace nolf {
namespace {
Vec3 sub(const Vec3 &a, const Vec3 &b) { return {a[0] - b[0], a[1] - b[1], a[2] - b[2]}; }
float dot(const Vec3 &a, const Vec3 &b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
Vec3 cross(const Vec3 &a, const Vec3 &b) {
    return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
}
Vec3 point(const WorldTri &t, int i) { return {t.x[i], t.y[i], t.z[i]}; }
bool finite(const Vec3 &v) { return std::isfinite(v[0]) && std::isfinite(v[1]) && std::isfinite(v[2]); }
bool intersects(const WorldTri &tri, const Vec3 &start, const Vec3 &end) {
    auto outside = [](float a, float b, const float *coords) {
        return std::min(a, b) > std::max({coords[0], coords[1], coords[2]}) ||
               std::max(a, b) < std::min({coords[0], coords[1], coords[2]});
    };
    if (outside(start[0], end[0], tri.x) || outside(start[2], end[2], tri.z) ||
        outside(start[1], end[1], tri.y))
        return false;
    const Vec3 p[] = {point(tri, 0), point(tri, 1), point(tri, 2)};
    const auto n = cross(sub(p[1], p[0]), sub(p[2], p[0]));
    const auto direction = sub(end, start);
    const float denom = dot(n, direction);
    if (std::abs(denom) < 1.e-7f)
        return false;
    const float t = dot(n, sub(p[0], start)) / denom;
    if (!(t > 0 && t < 1))
        return false;
    auto hit = start;
    for (int k = 0; k < 3; k++)
        hit[k] += direction[k] * t;
    for (int i = 0; i < 3; ++i)
        if (dot(cross(sub(p[(i + 1) % 3], p[i]), sub(hit, p[i])), n) < 0)
            return false;
    return true;
}
bool parseAmbient(const std::string &info, Vec3 &out) {
    for (std::size_t pos = 0; pos < info.size();) {
        const auto end = info.find_first_of(";\r\n", pos);
        const auto start = info.find_first_not_of(" \t", pos);
        if (start < end && !strncasecmp(info.c_str() + start, "AmbientLight", 12) &&
            start + 12 < info.size() && (info[start + 12] == ' ' || info[start + 12] == '\t')) {
            const char *p = info.c_str() + start + 12;
            Vec3 rgb{};
            for (float &channel : rgb) {
                char *next;
                const float value = std::strtof(p, &next);
                if (next == p || !std::isfinite(value) || std::size_t(next - info.c_str()) > end)
                    return false;
                channel = std::clamp(value, 0.f, 255.f);
                p = next;
            }
            out = rgb;
            return true;
        }
        if (end == std::string::npos)
            break;
        pos = end + 1;
    }
    return false;
}
} // namespace

void ActorLight::load(const std::vector<WorldObject> &objects) {
    *this = ActorLight{};
    for (const auto &obj : objects) {
        const bool spot = obj.type == "DirLight";
        if ((!spot && obj.type != "Light" && obj.type != "ObjectLight") || !obj.flag("LightObjects", true) ||
            !obj.flag("FastLightObjects", true))
            continue;
        Lamp lamp;
        lamp.center = obj.vector("Pos");
        lamp.color = obj.vector(spot ? "InnerColor" : "LightColor");
        lamp.radius = obj.number("LightRadius");
        const float scale = obj.number("BrightScale", 1);
        // Restrict this static pass to lights with the documented linear
        // falloff to zero. Other light types remain outside this pass.
        if (!(lamp.radius > 0) || !(scale > 0) || obj.vector("OuterColor") != Vec3{} || !obj.find("Pos") ||
            !finite(lamp.center))
            continue;
        for (float &component : lamp.color)
            component *= scale;
        if (!finite(lamp.color) || lamp.color == Vec3{})
            continue;
        lamp.spot = spot;
        lamp.clip = obj.flag("ClipLight", true);
        if (spot) {
            const auto angles = obj.vector("Rotation");
            const float cp = std::cos(angles[0]);
            lamp.forward = {cp * std::sin(angles[1]), -std::sin(angles[0]), cp * std::cos(angles[1])};
            const float fov = obj.number("FOV", 90);
            if (!(fov > 0 && fov <= 360) || !finite(lamp.forward))
                continue;
            lamp.cone = float(std::cos((fov / 360.f) * 6.283185307179586f * .5));
            if (!(lamp.cone < 1))
                continue;
        }
        lamps.push_back(lamp);
    }
}

void ActorLight::Axis::init(float low, float high) {
    const float size = high - low;
    if (!(size > 0) || !std::isfinite(size))
        return;
    origin = low;
    stride = std::max(256.f, size / 128.f);
    count = unsigned(std::clamp(std::ceil(size / stride), 1.f, 128.f));
}
unsigned ActorLight::Axis::cell(float value) const {
    const auto offset = (value - origin) / stride;
    return offset > 0 ? unsigned(std::min(offset, float(count - 1))) : 0;
}

void ActorLight::prepare(const WorldV66 &world) {
    prepared = true;
    authored = parseAmbient(world.info, ambient) || !lamps.empty();
    const auto count = std::min(world.collision.size(), world.staticCollisionFaces);
    if (lamps.empty() || !count || count > UINT32_MAX)
        return;
    // Index opaque static physics faces once per map. Keep broad faces in
    // one list instead of duplicating their references across a whole level.
    x.init(world.minx, world.maxx);
    z.init(world.minz, world.maxz);
    bins.resize(x.count * z.count);
    for (std::size_t i = 0; i < count; ++i) {
        const auto &t = world.collision[i];
        if (!(t.flags & 1u) || (t.flags & (4u | 8u | 16u)) || t.skyLayer)
            continue;
        const auto x0 = x.cell(std::min({t.x[0], t.x[1], t.x[2]})),
                   x1 = x.cell(std::max({t.x[0], t.x[1], t.x[2]}));
        const auto z0 = z.cell(std::min({t.z[0], t.z[1], t.z[2]})),
                   z1 = z.cell(std::max({t.z[0], t.z[1], t.z[2]}));
        if ((x1 - x0 + 1) * (z1 - z0 + 1) > 16) {
            large.push_back(std::uint32_t(i));
            continue;
        }
        for (unsigned j = z0; j <= z1; ++j)
            for (unsigned k = x0; k <= x1; ++k)
                bins[j * x.count + k].push_back(std::uint32_t(i));
    }
}

bool ActorLight::blocked(const WorldV66 &world, const Vec3 &origin, const Vec3 &target) const {
    const auto x0 = x.cell(std::min(origin[0], target[0])), x1 = x.cell(std::max(origin[0], target[0]));
    const auto z0 = z.cell(std::min(origin[2], target[2])), z1 = z.cell(std::max(origin[2], target[2]));
    auto hit = [&](std::uint32_t i) {
        return i < world.collision.size() && intersects(world.collision[i], origin, target);
    };
    if (std::any_of(large.begin(), large.end(), hit))
        return true;
    for (unsigned j = z0; j <= z1; ++j)
        for (unsigned k = x0; k <= x1; ++k) {
            const auto &list = bins[j * x.count + k];
            if (std::any_of(list.begin(), list.end(), hit))
                return true;
        }
    return false;
}

ActorLight::RGB ActorLight::sample(const WorldV66 &world, const Vec3 &position) {
    if (!prepared)
        prepare(world);
    if (!authored || !finite(position))
        return {255, 255, 255};
    Vec3 rgb = ambient;
    for (const auto &light : lamps) {
        const auto d = sub(position, light.center);
        const auto squared = dot(d, d);
        if (!(squared < light.radius * light.radius))
            continue;
        const float distance = std::sqrt(squared);
        float weight = 1.f - distance / light.radius;
        if (light.spot) {
            if (!(distance > 0))
                continue;
            const auto cosine = dot(d, light.forward) / distance;
            if (!(cosine > light.cone))
                continue;
            weight *= (cosine - light.cone) / (1.f - light.cone);
        }
        if (light.clip && !bins.empty() && blocked(world, position, light.center))
            continue;
        for (int k = 0; k < 3; ++k)
            rgb[k] += weight * light.color[k];
    }
    RGB result{};
    for (int k = 0; k < 3; ++k)
        result[k] = std::uint8_t(std::clamp(rgb[k], 0.f, 255.f));
    return result;
}
} // namespace nolf
