"""Open1560 edge-body contact geometry from the pinned original assembly."""
from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 edge assembly")
    return _CPP


_CPP = r'''// Generated from the pinned GPL-3.0 Open1560 game.asm.
#include <cfloat>
#include "mmdyna/bndtmpl.h"
#include "mmdyna/isect.h"
#include "mmdyna/poly.h"
#include "mmphysics/inertia.h"
#include "mmphysics/phys.h"
#include "dyna7/dyna.h"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>

static_assert(sizeof(mmEdgeBodyIsect) == 0xf4 && offsetof(mmEdgeBodyIsect, field_F0) == 0xf0);
static_assert(sizeof(mmPolygon) == 0x4c && offsetof(mmPolygon, PlaneN) == 0x3c);

namespace {
double edgeDot(const Vector3& a, const Vector3& b)
{
    return (double(a.y) * b.y + double(a.z) * b.z) + double(a.x) * b.x;
}

Vector3 edgeCross(const Vector3& a, const Vector3& b)
{
    return {f32(double(a.y) * b.z - double(a.z) * b.y),
            f32(double(a.z) * b.x - double(a.x) * b.z),
            f32(double(a.x) * b.y - double(a.y) * b.x)};
}

Vector3 edgePoint(const Vector3& a, const Vector3& b, f32 first, f32 second)
{
    if (first == 0 && second == 0)
        return (a + b) * 0.5f;
    return (a * second - b * first) / (second - first);
}
}

i32 testNoOverlap(f32 first, f32 second)
{
    return (first < 0) == (second < 0);
}

void SegSegDistNorm(const Vector3& a, const Vector3& b, const Vector3& ab,
    const Vector3& c, const Vector3& d, const Vector3& cd, Vector3* normal, Vector3* first,
    Vector3* second, f32* distance, i32* valid)
{
    *valid = 0;
    *normal = edgeCross(ab, cd);
    const double length2 = edgeDot(*normal, *normal);
    if (!(length2 > 0))
        return;
    const double inverse = 1.0 / std::sqrt(length2);
    *normal = {f32(normal->x * inverse), f32(normal->y * inverse), f32(normal->z * inverse)};
    const double height = edgeDot(a - c, *normal);
    *distance = f32(std::fabs(height));
    if (height < 0)
        *normal = -*normal;

    const Vector3 side = edgeCross(*normal, cd);
    const f32 da = f32(edgeDot(a - c, side));
    const f32 db = f32(edgeDot(b - c, side));
    if (testNoOverlap(da, db))
        return;
    *first = edgePoint(a, b, da, db);
    const Vector3 perpendicular = *normal % ab;
    const f32 dc = (c - a) ^ perpendicular;
    const f32 dd = (d - a) ^ perpendicular;
    if (testNoOverlap(dc, dd))
        return;
    *second = edgePoint(c, d, dc, dd);
    *valid = 1;
}

i32 GetCollidePolyEdge(const Vector3& point, mmPolygon* p, mmBoundTemplate* bound, asInertialCS* body,
    const Vector3& motion, f32 limit, const Vector3& start, const Vector3& end, const Vector3& delta,
    const Vector3& direction, Vector3* normal, Vector3* contact, f32* distance, i32* first, i32* second)
{
    Vector3 localPoint = point, velocity = motion, axis = direction;
    if (body)
    {
        const Matrix34 inverse = body->Matrix.FastInverse();
        velocity.Dot3x3(velocity, inverse);
        axis.Dot3x3(axis, inverse);
        localPoint.Dot(localPoint, inverse);
    }
    const double along = -edgeDot(velocity, axis);
    Vector3 projected {f32(velocity.x + along * axis.x), f32(velocity.y + double(f32(along)) * axis.y),
        velocity.z + f32(along) * axis.z};
    const Vector3 tangent = edgeCross(axis, p->PlaneN);
    const f32 length2 = f32(edgeDot(tangent, tangent));
    const double cosine = std::fabs(edgeDot(axis, p->PlaneN));
    if (cosine != 0 && length2 != 0)
    {
        const double fraction = -edgeDot(projected, tangent) / length2;
        const Vector3 correction {f32(projected.x + fraction * tangent.x),
            f32(projected.y + fraction * tangent.y), f32(projected.z + fraction * tangent.z)};
        projected += correction * f32(1.0 / cosine - 1.0);
    }
    else
        projected = {0,0,0};

    f32 soonest = std::numeric_limits<f32>::infinity(), nearest = soonest;
    i32 moving = -1, closest = -1;
    const i32 count = p->GetNumVerts();
    const f32 x = (p->Flags & 3) ? localPoint.x : localPoint.y;
    const f32 y = (p->Flags & 1) ? localPoint.y : localPoint.z;
    const f32 dx = (p->Flags & 3) ? projected.x : projected.y;
    const f32 dy = (p->Flags & 1) ? projected.y : projected.z;
    for (i32 i = 0; i < count; ++i)
    {
        const Vector3& line = p->PlaneEdges[i];
        const double gap = std::max(0.0, double(x) * line.x + double(y) * line.y - line.z);
        const f32 speed = f32(double(dx) * line.x + double(dy) * line.y);
        if (speed > 0 && gap / speed < soonest)
        {
            soonest = f32(gap / speed);
            moving = i;
        }
        if (gap < nearest)
        {
            closest = i;
            nearest = f32(gap);
        }
    }
    auto test = [&](i32 index) {
        const i32 a = p->VertIndices[index], b = p->VertIndices[(index + 1) % count];
        if (!bound->Verts || u32(a) >= bound->NumVerts || u32(b) >= bound->NumVerts)
            return false;
        Vector3 v = bound->Verts[a], w = bound->Verts[b];
        if (body)
        {
            v.Dot(v, body->Matrix);
            w.Dot(w, body->Matrix);
        }
        i32 hit;
        Vector3 pa, pb;
        SegSegDistNorm(start, end, delta, v, w, w - v, normal, &pa, &pb, distance, &hit);
        if (!hit)
            return false;
        *contact = (pa + pb) * 0.5f;
        *normal = -*normal;
        *first = a;
        *second = b;
        return true;
    };
    if (soonest < limit && moving >= 0)
    {
        if (test(moving))
            return 1;
        if (moving == closest)
            return 0;
    }
    return closest >= 0 && test(closest);
}
'''

_CPP += r'''
mmBoundTemplate* mmBoundTemplate::BoundPtr {};

i32 mmPolygon::FullSegment(mmEdgeBodyIsect* hit)
{
    const double start = edgeDot(hit->Start, PlaneN) + PlaneD;
    const f32 d0 = f32(start), d1 = f32(edgeDot(hit->End, PlaneN) + PlaneD);
    if ((start > 0 && d1 > 0) || !(d0 > 0 || d1 > 0))
        return 0;
    SegVCPoly = i32(u32(SegVCPoly) + 1);
    const f32 t = f32(double(d0) / (double(d0) - d1));
    const Vector3 point {f32(hit->Start.x + double(t) * hit->Delta.x),
                         f32(hit->Start.y + double(t) * hit->Delta.y),
                         f32(hit->Start.z + double(t) * hit->Delta.z)};
    const f32 x = (Flags & 3) ? point.x : point.y;
    const f32 y = (Flags & 3) == 1 ? point.y : point.z;
    for (i32 i = 0; i < GetNumVerts(); ++i)
    {
        const Vector3& line = PlaneEdges[i];
        if (!(double(x) * line.x + double(y) * line.y >= line.z))
            return 0;
    }
    const bool firstInside = !(d0 > 0);
    if (firstInside && (hit->Flags & 0x80))
        return 0;
    const i32 count = hit->Flags & 3;
    auto record = [&](i32 index) {
        hit->Fractions[index] = t;
        hit->Hits[index] = point;
        hit->Normals[index] = PlaneN;
        hit->Dists[index] = firstInside ? -d0 : -d1;
        hit->Polys[index] = this;
        hit->Bounds[index] = mmBoundTemplate::BoundPtr;
    };
    if (!count)
    {
        record(0);
        record(1);
        hit->Flags = (hit->Flags & ~12) | (firstInside ? 4 : 8);
    }
    else if (t < hit->Fractions[0] || (!firstInside && t == hit->Fractions[0]))
    {
        record(0);
        hit->Flags = (hit->Flags & ~4) | (firstInside ? 4 : 0);
    }
    else if (t > hit->Fractions[1] || (firstInside && t == hit->Fractions[1]))
    {
        record(1);
        hit->Flags = (hit->Flags & ~8) | (firstInside ? 0 : 8);
    }
    if (count < 2)
        hit->Flags = (hit->Flags & ~3) | (count + 1);
    return 1;
}

i32 mmBoundTemplate::QuickLineSphere(mmEdgeBodyIsect* hit)
{
    Flags |= 1;
    SegVSph = i32(u32(SegVSph) + 1);
    const double x = double(Center.x) - hit->Start.x;
    const double y = double(Center.y) - hit->Start.y;
    const f32 z = Center.z - hit->Start.z;
    const auto& delta = hit->Delta;
    const double projection = (y * delta.y + double(z) * delta.z) + x * delta.x;
    const f32 length2 = f32(edgeDot(delta, delta));
    if (projection > length2)
    {
        const double ex = double(Center.x) - hit->End.x;
        const double ey = double(Center.y) - hit->End.y;
        const double ez = double(Center.z) - hit->End.z;
        return !((ey * f32(ey) + ez * ez) + ex * f32(ex) > RadiusSqr);
    }
    const double start2 = x * x + y * y + double(z) * z;
    const f32 dot = f32(projection);
    if (!(dot >= 0))
        return !(start2 > RadiusSqr);
    return double(dot) * dot >= (start2 - RadiusSqr) * length2;
}

i32 mmBoundTemplate::QuickLineBox(mmEdgeBodyIsect* hit)
{
    Flags |= 4;
    const auto& a = hit->Start;
    const auto& b = hit->End;
    if ((a.y > BBMax.y && b.y > BBMax.y) || !(a.y >= BBMin.y || b.y >= BBMin.y) ||
        !(a.x >= BBMin.x || b.x >= BBMin.x) || (a.x > BBMax.x && b.x > BBMax.x) ||
        !(a.z >= BBMin.z || b.z >= BBMin.z) || (a.z > BBMax.z && b.z > BBMax.z))
        return 0;
    Flags |= 8;
    return 1;
}

i32 mmBoundTemplate::Collide(mmEdgeBodyIsect* hit, i32 filter)
{
    if (!NumPolys)
        return 0;
    BoundPtr = this;
    if (!RowBuckets)
        return QuickLineSphere(hit) ? LineGeometry(hit, filter) : 0;
    return QuickLineBox(hit) ? LineTable(hit, filter) : 0;
}

i32 mmBoundTemplate::LineGeometry(mmEdgeBodyIsect* hit, i32 filter)
{
    ++IsectCount;
    SegVPoly = i32(u32(SegVPoly) + u32(NumPolys));
    i32 result = 0;
    for (i32 id = 1; id <= NumPolys; ++id)
    {
        if ((filter && !(field_74[id] & 1)) || field_70[id] == IsectCount)
            continue;
        field_70[id] = IsectCount;
        hit->field_F0 = &field_74[id];
        result |= Polygons[id].FullSegment(hit);
    }
    return result;
}

namespace {
i32 edgeCell(double value)
{
    if (value >= 2147483648.0)
        return std::numeric_limits<i32>::max();
    if (!(value > -2147483648.0))
        return std::numeric_limits<i32>::min();
    return i32(value);
}

template <typename Visit>
i32 edgeBucket(mmBoundTemplate& b, mmEdgeBodyIsect* hit, i32 x, i32 z, i32 filter, Visit visit)
{
    const u16 relative = b.BucketOffsets[u32(z) * u32(b.XDim) + u32(x)];
    if (!relative)
        return 0;
    const auto* cursor = b.RowBuckets + b.RowOffsets[z] + relative;
    u16 value;
    i32 result = 0;
    do
    {
        value = *cursor++;
        const i32 id = value & 0x7fff;
        if ((filter && !(b.field_74[id] & 1)) || b.field_70[id] == mmBoundTemplate::IsectCount)
            continue;
        b.field_70[id] = mmBoundTemplate::IsectCount;
        hit->field_F0 = &b.field_74[id];
        result |= visit(b.Polygons[id]);
    } while (!(value & 0x8000));
    return result;
}
}

i32 mmBoundTemplate::LineSpan(mmEdgeBodyIsect* hit, i32 x0, i32 x1, i32 z, i32 filter)
{
    z = std::clamp(z, 0, ZDim - 1);
    if (x0 > x1)
        std::swap(x0, x1);
    const i32 left = std::max(x0, 0), right = std::min(x1, XDim - 1);
    i32 result = 0;
    for (i32 x = left; x <= right; ++x)
    {
        const double top = (FixedHeights[u32(z) * u32(XDim) + u32(x)] + 1.0) * HeightScale;
        if (top > hit->Start.y || top > hit->End.y)
            result |= edgeBucket(*this, hit, x, z, filter, [hit](mmPolygon& p) { return p.FullSegment(hit); });
    }
    return result;
}

i32 mmBoundTemplate::LineTable(mmEdgeBodyIsect* hit, i32 filter)
{
    ++IsectCount;
    double highZ = (double(hit->Start.z) - BBMin.z) * ZScale;
    double lowZ = (double(hit->End.z) - BBMin.z) * ZScale;
    double highX = (double(hit->Start.x) - BBMin.x) * XScale;
    double lowX = (double(hit->End.x) - BBMin.x) * XScale;
    if (edgeCell(highZ) == edgeCell(lowZ))
    {
        const i32 z = edgeCell(highZ);
        if (z < 0 || z >= ZDim)
            return 0;
        const i32 a = edgeCell(highX), b = edgeCell(lowX);
        if (a != b)
            return LineSpan(hit, a, b, z, filter);
        if (a < 0 || a >= XDim)
            return 0;
        const double top = (FixedHeights[u32(z) * u32(XDim) + u32(a)] + 1.0) * HeightScale;
        if (!(top >= hit->Start.y || top >= hit->End.y))
            return 0;
        return edgeBucket(*this, hit, a, z, filter, [hit](mmPolygon& p) { return p.FullSegment(hit); });
    }
    if (lowZ > highZ)
    {
        std::swap(lowZ, highZ);
        std::swap(lowX, highX);
    }
    const i32 first = edgeCell(highZ), last = edgeCell(lowZ);
    i32 x = edgeCell(highX);
    const f32 endX = f32(lowX);
    const i32 end = edgeCell(endX);
    i32 result = 0;
    if (x == end)
    {
        for (i32 row = std::min(first, ZDim - 1); row >= std::max(last, 0); --row)
            result |= LineSpan(hit, x, x, row, filter);
        return result;
    }
    const f32 step = f32((endX - highX) / (highZ - lowZ));
    f32 next = f32((highZ - first) * step + highX);
    for (i32 row = first; row > last; --row)
    {
        const i32 stop = edgeCell(next);
        result |= LineSpan(hit, x, stop, row, filter);
        x = stop;
        next += step;
    }
    return result | LineSpan(hit, x, end, last, filter);
}
'''
