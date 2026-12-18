// Use Open1560's engine polygon/box height routine. The engine normally
// supplies the current vertex pool and polygon construction via MASM.
#include "mmdyna/bndtmpl.h"
#include "mmdyna/poly.h"

#include <limits>

Vector3* mmBoundTemplate::VertPtr = nullptr;

mmPolygon::mmPolygon()
    : RoomId(0), MtlIndex(0), Flags(0), VertIndices {0, 1, 2, 0},
      PlaneEdges {}, PlaneN {}, PlaneD(0.0f)
{}

struct WasmGroundQuery {
    static float sample(Vector3 (&points)[3], float x, float z, float radius)
    {
        mmPolygon polygon;
        const Vector3 ab = points[1] - points[0];
        const Vector3 ac = points[2] - points[0];
        polygon.PlaneN.Cross(ab, ac);
        if (!std::isfinite(polygon.PlaneN.y) || std::abs(polygon.PlaneN.y) < 1e-6f)
            return -999999.0f;
        polygon.PlaneD = -(polygon.PlaneN.x * points[0].x +
            polygon.PlaneN.y * points[0].y + polygon.PlaneN.z * points[0].z);
        Vector3* previous = mmBoundTemplate::VertPtr;
        mmBoundTemplate::VertPtr = points;
        const float height = polygon.MaxY(x - radius, z - radius, x + radius, z + radius);
        mmBoundTemplate::VertPtr = previous;
        return height;
    }
};

extern "C" float mm1_ground_height(const float* positions, unsigned count,
    float x, float z, float radius, float ceiling)
{
    constexpr float missing = std::numeric_limits<float>::quiet_NaN();
    if (!positions || count > 65536 || !std::isfinite(x) || !std::isfinite(z) ||
        !std::isfinite(radius) || radius < 0 || !std::isfinite(ceiling))
        return missing;
    float best = -999999.0f;
    for (unsigned i = 0; i < count; ++i, positions += 9) {
        Vector3 triangle[3];
        for (unsigned vertex = 0; vertex < 3; ++vertex) {
            const auto* pos = positions + vertex * 3;
            if (!std::isfinite(pos[0]) || !std::isfinite(pos[1]) || !std::isfinite(pos[2]))
                return missing;
            triangle[vertex] = Vector3(pos[0], pos[1], pos[2]);
        }
        const float height = WasmGroundQuery::sample(triangle, x, z, radius);
        if (height <= ceiling && height > best) best = height;
    }
    return best == -999999.0f ? missing : best;
}
