"""Open1560 indexed collision tables and polygon/sphere tests.

The pinned game.asm supplies the exact feature selection for each combination
of outside edges. The existing cells module supplies FullSegment and IsectCount.
"""
from hashlib import sha256
import re


_DIGEST = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _pairs(assembly, start, end, count):
    block = assembly[assembly.index(start + " dd "):assembly.index(end, assembly.index(start + " dd "))]
    indices = []
    for line in block.splitlines():
        if not line or line == "ALIGN 4":
            continue
        match = re.fullmatch(r"(?:dword_[0-9A-F]+|\s+) *dd (?:([0-9]+) dup \(([0-3])\)|([0-3]))", line)
        if not match:
            raise ValueError(f"Unexpected polygon feature table entry {line!r}")
        copies, repeated, single = match.groups()
        indices.extend([int(repeated or single)] * int(copies or 1))
    if len(indices) != count * 2 or max(indices) >= count.bit_length() - 1:
        raise ValueError("Unexpected Open1560 polygon feature table")
    return ", ".join(f"{{{a}, {b}}}" for a, b in zip(indices[::2], indices[1::2]))


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != _DIGEST:
        raise ValueError("Unexpected Open1560 bounds assembly")
    if assembly.count("\n?SphVCPoly@@3HA dd ?\n") != 1:
        raise ValueError("Unexpected Open1560 sphere counter")
    if assembly.count("\n?VertPtr@mmBoundTemplate@@2PAVVector3@@A dd ?\n") != 1:
        raise ValueError("Unexpected Open1560 bound vertex pointer")
    return (_CPP.replace("@TRI@", _pairs(assembly, "dword_64C9E0", "dword_64CA20 dd", 8))
                .replace("@QUAD@", _pairs(assembly, "dword_64CA20", "asc_64CAA0 db", 16)))


_CPP = r'''// Generated from pinned GPL-3.0 Open1560 game.asm.
#include "mmdyna/poly.h"
#include "mmdyna/isect.h"
#include "mmdyna/bndtmpl.h"
#include "dyna7/dyna.h"
#include "vector7/algmath.h"
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>

static_assert(sizeof(mmPolygon) == 0x4c && offsetof(mmPolygon, PlaneEdges) == 0xc);
static_assert(sizeof(mmIntersection) == 0xb0 && offsetof(mmIntersection, field_AC) == 0xac);
static_assert(offsetof(mmBoundTemplate, RowBuckets) == offsetof(mmBoundTemplate, XDim) + 0x14);
static_assert(offsetof(mmBoundTemplate, ZScale) == offsetof(mmBoundTemplate, XDim) + 0x24);

i32 SphVCPoly {};
Vector3* mmBoundTemplate::VertPtr {};

namespace {
struct BoundFeature { u8 a, b; };
constexpr BoundFeature triangleFeatures[8] = {@TRI@};
constexpr BoundFeature quadFeatures[16] = {@QUAD@};

// The x86 conversion truncates towards zero, including around the grid origin.
i32 gridInteger(double coordinate)
{
    if (coordinate >= 2147483648.0)
        return std::numeric_limits<i32>::max();
    if (!(coordinate > -2147483648.0))
        return std::numeric_limits<i32>::min();
    return i32(coordinate);
}

// The high bit marks the final entry, which is also a valid polygon.
template<class Test>
i32 visitBucket(mmBoundTemplate& bound, mmIntersection* hit, i32 x, i32 z, bool sphere, Test test)
{
    const u16 offset = bound.BucketOffsets[u32(z) * u32(bound.XDim) + u32(x)];
    if (!offset)
        return 0;
    const u16* bucket = bound.RowBuckets + (bound.RowOffsets[z] + offset);
    i32 result = 0;
    u16 entry;
    do
    {
        entry = *bucket++;
        const u16 id = entry & 0x7fff;
        u8& flags = bound.field_74[id];
        if ((!sphere && hit->field_4 && !(flags & 1)) ||
            bound.field_70[id] == mmBoundTemplate::IsectCount)
            continue;
        bound.field_70[id] = mmBoundTemplate::IsectCount;
        if (sphere && hit->Type == 6)
            flags &= 0xfe;
        hit->field_AC = &flags;
        result |= test(bound.Polygons[id]);
    } while (!(entry & 0x8000));
    return result;
}

f32 sphereVertexDistance2(const Vector3& a, const Vector3& b)
{
    const double x = double(a.x) - b.x, y = double(a.y) - b.y, z = double(a.z) - b.z;
    return f32((y * f32(y) + z * z) + x * f32(x));
}
}

i32 mmBoundTemplate::SphereTable(mmIntersection* hit)
{
    ++IsectCount;
    const Vector3& p = hit->LocalCenter;
    const double r = hit->Radius;
    const i32 left = std::max(0, gridInteger((p.x - r - BBMin.x) * XScale));
    const i32 right = std::min(XDim - 1, gridInteger((p.x + r - BBMin.x) * XScale));
    const i32 first = std::max(0, gridInteger((p.z - r - BBMin.z) * ZScale));
    const i32 last = std::min(ZDim - 1, gridInteger((p.z + r - BBMin.z) * ZScale));
    const f32 low = f32(p.y - r);
    i32 result = 0;
    for (i32 z = first; z <= last; ++z)
    {
        for (i32 x = left; x <= right; ++x)
        {
            const u32 index = u32(z) * u32(XDim) + u32(x);
            if ((FixedHeights[index] + 1.0) * HeightScale > low)
                result |= visitBucket(*this, hit, x, z, true,
                    [hit](mmPolygon& polygon) { return polygon.FullSphere(hit); });
        }
    }
    return result;
}

i32 mmBoundTemplate::LineSpan(mmIntersection* hit, i32 x0, i32 x1, i32 z)
{
    if (z < 0 || z >= ZDim)
        return 0;
    if (x0 > x1)
        std::swap(x0, x1);
    const i32 left = std::max(0, x0);
    const i32 right = std::min(XDim - 1, x1);
    i32 result = 0;
    for (i32 x = left; x <= right; ++x)
    {
        const u32 index = u32(z) * u32(XDim) + u32(x);
        const double top = (FixedHeights[index] + 1.0) * HeightScale;
        if (top > hit->LocalMin.y || top > hit->LocalMax.y)
            result |= visitBucket(*this, hit, x, z, false,
                [hit](mmPolygon& polygon) { return polygon.FullSegment(hit); });
    }
    return result;
}

i32 mmBoundTemplate::LineTable(mmIntersection* hit)
{
    ++IsectCount;
    double highZ = (double(hit->LocalMin.z) - BBMin.z) * ZScale;
    double lowZ = (double(hit->LocalMax.z) - BBMin.z) * ZScale;
    double highX = (double(hit->LocalMin.x) - BBMin.x) * XScale;
    double lowX = (double(hit->LocalMax.x) - BBMin.x) * XScale;
    if (gridInteger(highZ) == gridInteger(lowZ))
    {
        const i32 z = gridInteger(highZ);
        if (z < 0 || z >= ZDim)
            return 0;
        const i32 a = gridInteger(highX), b = gridInteger(lowX);
        if (a != b)
            return LineSpan(hit, a, b, z);
        if (a < 0 || a >= XDim)
            return 0;
        // Unlike LineSpan, the single-cell fast path permits exact equality.
        const u32 index = u32(z) * u32(XDim) + u32(a);
        const double top = (FixedHeights[index] + 1.0) * HeightScale;
        if (!(top >= hit->LocalMin.y || top >= hit->LocalMax.y))
            return 0;
        return visitBucket(*this, hit, a, z, false,
            [hit](mmPolygon& polygon) { return polygon.FullSegment(hit); });
    }
    if (lowZ > highZ)
    {
        std::swap(lowZ, highZ);
        std::swap(lowX, highX);
    }
    const i32 first = gridInteger(highZ), last = gridInteger(lowZ);
    if (first < 0 || last >= ZDim)
        return 0;
    i32 x = gridInteger(highX);
    const f32 endX = f32(lowX);
    const i32 end = gridInteger(endX);
    i32 result = 0;
    if (x == end)
    {
        for (i32 z = std::min(first, ZDim - 1); z >= std::max(0, last); --z)
            result |= LineSpan(hit, x, x, z);
        return result;
    }
    const f32 step = f32((endX - highX) / (highZ - lowZ));
    f32 next = f32((highZ - first) * step + highX);
    for (i32 z = first; z > last && z >= 0; --z)
    {
        const i32 stop = gridInteger(next);
        result |= LineSpan(hit, x, stop, z);
        x = stop;
        next += step;
    }
    return result | LineSpan(hit, x, end, last);
}

i32 mmPolygon::FullSphere(mmIntersection* hit)
{
    const Vector3& center = hit->LocalCenter;
    const f32 radius = hit->Radius;
    const double signedDistance = ((double(PlaneN.y) * center.y + double(PlaneN.z) * center.z)
        + double(PlaneN.x) * center.x) + PlaneD;
    const f32 distance = f32(signedDistance);
    if (signedDistance > radius || !(distance >= -radius))
        return 0;
    SphVCPoly = i32(u32(SphVCPoly) + 1);

    // Project to the same 2D axes as FullSegment. The original retains
    // projected X in a register but spills the Y and Z products to floats.
    const double x = center.x - double(PlaneN.x) * distance;
    const f32 y = center.y - PlaneN.y * distance;
    const f32 z = center.z - PlaneN.z * distance;
    const double u = (Flags & 3) ? x : y;
    const double v = (Flags & 3) == 1 ? y : z;
    u32 outside = 0;
    for (i32 i = 0; i < GetNumVerts(); ++i)
    {
        const Vector3& edge = PlaneEdges[i];
        const double projection = edge.x * u + edge.y * v;
        if (!(projection >= double(edge.z) - radius))
            return 0;
        if (projection < edge.z)
            outside |= 1u << i;
    }
    if (!outside)
    {
        if (hit->Type == 6)
        {
            *hit->field_AC = 1;
            return 1;
        }
        const double squared = double(distance) * distance;
        if (hit->field_70 && squared >= hit->field_74)
            return 1;
        hit->field_70 = i32(u32(hit->field_70) + 1);
        hit->field_74 = f32(squared);
        hit->field_7C = distance;
        hit->field_78 = radius - distance;
        hit->Position = {f32(x), f32(center.y - double(PlaneN.y) * distance),
            f32(center.z - double(PlaneN.z) * distance)};
        hit->Normal = PlaneN;
        hit->HitPoly = this;
        return 1;
    }

    const BoundFeature feature = IsQuad() ? quadFeatures[outside] : triangleFeatures[outside];
    const Vector3& a = mmBoundTemplate::VertPtr[VertIndices[feature.a]];
    Vector3 closest = a;
    f32 squared;
    if (feature.a == feature.b)
        squared = sphereVertexDistance2(a, center);
    else
    {
        const Vector3& b = mmBoundTemplate::VertPtr[VertIndices[feature.b]];
        const double ex = double(b.x) - a.x, ey = double(b.y) - a.y, ez = double(b.z) - a.z;
        const double cx = double(center.x) - a.x, cy = double(center.y) - a.y, cz = double(center.z) - a.z;
        const f32 length2 = f32(ez * f32(ez) + f32(ey * f32(ey) + ex * f32(ex)));
        const f32 start2 = f32(cz * f32(cz) + f32(cy * cy + cx * f32(cx)));
        const double along = cz * f32(ez) + f32(double(f32(cx)) * f32(ex) + double(f32(cy)) * f32(ey));
        const f32 projection = f32(along);
        if (!(along > 0))
            squared = start2;
        else if (projection >= length2)
        {
            closest = b;
            squared = sphereVertexDistance2(b, center);
        }
        else
        {
            const double fraction = double(projection) / length2;
            const double separation = start2 - fraction * projection;
            if (separation > hit->RadiusSqr)
                return 0;
            squared = f32(separation);
            const double t = f32(fraction);
            closest = {f32(t * f32(ex) + a.x), f32(t * f32(ey) + a.y), f32(t * f32(ez) + a.z)};
        }
    }
    if (squared > hit->RadiusSqr)
        return 0;
    if (hit->Type == 6)
    {
        *hit->field_AC = 1;
        return 1;
    }
    if (hit->field_70 && squared >= hit->field_74)
        return 1;
    const f32 length = invsqrtf_fast(squared) * squared;
    hit->field_70 = i32(u32(hit->field_70) + 1);
    hit->field_74 = squared;
    hit->field_7C = length;
    hit->field_78 = radius - length;
    hit->Position = closest;
    const Vector3 delta = center - closest;
    hit->Normal = delta * delta.InvMag();
    hit->HitPoly = this;
    return 1;
}
'''
