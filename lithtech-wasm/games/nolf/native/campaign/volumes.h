#pragma once
#include "objects_v66.h"
#include "../world_v66.h"
#include <cmath>
#include <utility>

namespace nolf {
// The v66 packer subdivides even rectangular water faces. A box is safe
// only if its triangles tile all six outer faces without gaps or overlap.
inline bool isWaterBox(const Vec3 &low, const Vec3 &high, const std::vector<WorldTri> &mesh) {
    constexpr double tolerance = .02; // Model bounds rounding in level units.
    for (int i = 0; i < 3; ++i)
        if (!std::isfinite(low[i]) || !std::isfinite(high[i]) || high[i] - low[i] <= 2 * tolerance)
            return false;
    struct Point {
        double x, y;
    };
    using Triangle = std::array<Point, 3>;
    auto cross = [](Point a, Point b, Point p) {
        return (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x);
    };
    std::array<std::vector<Triangle>, 6> faces;
    std::array<double, 6> area{};
    for (const auto &t : mesh) {
        double p[3][3]{};
        const float *axis[] = {t.x, t.y, t.z};
        int face = -1;
        for (int i = 0; i < 3; ++i) {
            for (int j = 0; j < 3; ++j) {
                double v = axis[i][j];
                if (!std::isfinite(v) || v < low[i] - tolerance || v > high[i] + tolerance)
                    return false;
                if (std::abs(v - low[i]) <= tolerance)
                    v = low[i];
                if (std::abs(v - high[i]) <= tolerance)
                    v = high[i];
                p[i][j] = v;
            }
            if (p[i][0] == p[i][1] && p[i][0] == p[i][2]) {
                if (p[i][0] == low[i])
                    face = 2 * i;
                if (p[i][0] == high[i])
                    face = 2 * i + 1;
            }
        }
        if (face < 0)
            return false;
        const int u = (face / 2 + 1) % 3, v = (face / 2 + 2) % 3;
        Triangle triangle;
        for (int j = 0; j < 3; ++j)
            triangle[j] = {p[u][j], p[v][j]};
        const double twice = cross(triangle[0], triangle[1], triangle[2]);
        if (!twice)
            continue; // A triangulated polygon may have collinear vertices.
        if (twice < 0)
            std::swap(triangle[1], triangle[2]);
        area[face] += std::abs(twice) * .5;
        faces[face].push_back(triangle);
    }
    // Equal total area alone could hide a hole behind a duplicated patch.
    // Touching edges and T junctions are fine. Require a separating edge
    // between every pair of projected triangles after fixing their winding.
    auto separated = [&](const Triangle &a, const Triangle &b) {
        for (int i = 0; i < 3; ++i) {
            const Point x = a[i], y = a[(i + 1) % 3];
            if (cross(x, y, b[0]) <= 0 && cross(x, y, b[1]) <= 0 && cross(x, y, b[2]) <= 0)
                return true;
        }
        return false;
    };
    for (int i = 0; i < 6; ++i) {
        const int u = (i / 2 + 1) % 3, v = (i / 2 + 2) % 3;
        const double expected = (double(high[u]) - low[u]) * (double(high[v]) - low[v]);
        if (std::abs(area[i] - expected) > expected * 1.e-6)
            return false;
        const auto &tiles = faces[i];
        for (size_t a = 0; a < tiles.size(); ++a)
            for (size_t b = 0; b < a; ++b)
                if (!separated(tiles[a], tiles[b]) && !separated(tiles[b], tiles[a]))
                    return false;
    }
    return true;
}

struct VolumeSample {
    bool water = false;
    Vec3 current{};                // World-space acceleration, in level units per second squared.
    float bottom = 0, surface = 0; // Y extents at this point, valid only in water.
};

class Volumes {
  public:
    bool load(const std::vector<WorldObject> &objects, const std::string &dat);
    // Sample the body center for motion and the eye independently for submersion.
    // This class classifies water only. Solid clearance still belongs to Movers.
    VolumeSample sample(Vec3 point) const;

  private:
    struct Box {
        Vec3 low, high, current;
    };
    std::vector<Box> water_;
};
} // namespace nolf
