// Connect the pinned OpenMM2 matrix implementation to the PSDL point
// buffer. Keep transforms in separate objects because Matrix34::Dot is
// not alias-safe. Its row-vector convention stores translation in row 3.
#include "matrix44.h"
#include <cmath>
#include <cstring>
#include <type_traits>

static_assert(std::is_trivially_copyable_v<Matrix34> && std::is_trivially_copyable_v<Matrix44>);

extern "C" int mm2_project(const float* input, unsigned count, float* result)
{
    if (!input || !result || !count || count > 65536) return 0;
    for (unsigned i = 0; i < 40 + count * 3; ++i) {
        if (!std::isfinite(input[i])) return 0;
    }
    Matrix34 local, parent, world;
    Matrix44 projection, camera, combined;
    std::memcpy(&local, input, sizeof(local));
    std::memcpy(&parent, input + 12, sizeof(parent));
    std::memcpy(&projection, input + 24, sizeof(projection));
    world.Dot(local, parent);
    camera.FastInverse(Matrix44(world));
    // OpenMM2's 4x4 Dot(lhs,rhs) computes rhs * lhs. The 3x4 Dot above
    // uses the other order. The noncommuting camera test covers both.
    combined.Dot(projection, camera);
    const auto& m = combined;
    const float* point = input + 40;
    for (unsigned i = 0; i < count; ++i, point += 3, result += 4) {
        const float x = point[0], y = point[1], z = point[2];
        result[0] = x * m.m00 + y * m.m10 + z * m.m20 + m.m30;
        result[1] = x * m.m01 + y * m.m11 + z * m.m21 + m.m31;
        result[2] = x * m.m02 + y * m.m12 + z * m.m22 + m.m32;
        result[3] = x * m.m03 + y * m.m13 + z * m.m23 + m.m33;
    }
    return 1;
}
