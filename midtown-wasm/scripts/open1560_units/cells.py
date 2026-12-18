"""Open1560 start-cell search and the cached polygon's segment test.

The pinned source supplies the square-root lookup tables for MathSpeed 2.
The reciprocal root and InvMag are implemented in rotate and views.
"""
from hashlib import sha256
import re


_DIGEST = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"
_COUNTERS = ("SegVSph", "SphVSph", "SphVPoly", "SegVPoly", "SegVCPoly", "CachedFullSegmentTests",
             "CachedFullSegmentHits", "StartCellCollides", "SC_SVP", "SC_SVCP")


def _root_table(assembly, name):
    label = "\n" + name + " "
    start = assembly.index(label) + len(label)
    values = bytearray()
    for line in assembly[start:assembly.index("\n\n", start)].splitlines():
        if line.strip() == "db 2 dup (0)":
            values.extend((0, 0))
            continue
        match = re.fullmatch(r"\s*(db|dd) ([0-9A-F]+)(h?)", line)
        if not match:
            raise ValueError(f"Unexpected Open1560 table entry {line!r}")
        directive, word, suffix = match.groups()
        value = int(word, 16 if suffix else 10)
        values.extend(value.to_bytes(1 if directive == "db" else 4, "little"))
    if len(values) != 256:
        raise ValueError(f"Unexpected Open1560 table size at {name}")
    return "\n".join("        " + ", ".join(map(str, values[i:i+16])) + "," for i in range(0, 256, 16))


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != _DIGEST:
        raise ValueError("Unexpected Open1560 cell assembly")
    for name in _COUNTERS:
        if assembly.count(f"\n?{name}@@3HA dd ?\n") != 1:
            raise ValueError(f"Unexpected Open1560 counter {name}")
    if assembly.count("\n?IsectCount@mmBoundTemplate@@2GA dw ?\n") != 1:
        raise ValueError("Unexpected Open1560 intersection counter")
    source = _CPP.replace("@COUNTERS@", "\n".join(f"i32 {name} {{}};" for name in _COUNTERS))
    return (source.replace("@ROOT_ODD@", _root_table(assembly, "byte_659FF8"))
                  .replace("@ROOT_EVEN@", _root_table(assembly, "byte_65A0F8")))


_CPP = r'''// Generated from the pinned GPL-3.0 Open1560 game.asm.
#include "mmdyna/poly.h"
#include "mmdyna/isect.h"
#include "mmdyna/bndtmpl.h"
#include "dyna7/dyna.h"
#include "mmcity/renderweb.h"
#include "mmphysics/phys.h"
#include "vector7/algmath.h"
#include "vector7/const.h"
#include <cmath>
#include <cstddef>
#include <cstring>

static_assert(sizeof(mmPolygon) == 0x4c && offsetof(mmPolygon, PlaneN) == 0x3c);
static_assert(sizeof(mmIntersection) == 0xb0 && offsetof(mmIntersection, HitPoly) == 0xa4);
// The leading PagerInfo_t differs in standalone builds.
static_assert(offsetof(mmBoundTemplate, Verts) == offsetof(mmBoundTemplate, NumPolys) + 4);
static_assert(offsetof(mmBoundTemplate, RowBuckets) == offsetof(mmBoundTemplate, NumPolys) + 0x48);
static_assert(offsetof(mmBoundTemplate, Flags) == offsetof(mmBoundTemplate, NumPolys) + 0x5c);
// Standalone excludes the development fields in asPortalWeb's base.
static_assert(sizeof(asRenderWeb) == sizeof(asPortalWeb) + 0x12c && PHYS_COLLIDE_HITID == 2);

@COUNTERS@
u16 mmBoundTemplate::IsectCount {};

namespace {
void incrementCounter(i32& counter)
{
    counter = i32(u32(counter) + 1u);
}

double cellDot(const Vector3& a, const Vector3& b)
{
    return (double(a.y) * b.y + double(a.z) * b.z) + double(a.x) * b.x;
}

// The end-point test and sphere/sphere test spill the x and y deltas
// before multiplying, but retain both z operands in the x87 stack.
double endpointDistance2(const Vector3& a, const Vector3& b)
{
    const double x = double(a.x) - b.x, y = double(a.y) - b.y, z = double(a.z) - b.z;
    return (y * f32(y) + z * z) + x * f32(x);
}
}

f32 sqrtf_faster(f32 value)
{
    if (!(value > 0.0f))
        return 0.0f;
    static constexpr u8 odd[256] = {
@ROOT_ODD@
    };
    static constexpr u8 even[256] = {
@ROOT_EVEN@
    };
    u32 bits;
    std::memcpy(&bits, &value, sizeof(bits));
    const u32 exponent = ((bits + 0x3f800000u) >> 1) & 0x7f800000u;
    const auto* table = (bits & 0x00800000u) ? odd : even;
    bits = exponent | (u32(table[(bits >> 15) & 255]) << 15);
    std::memcpy(&value, &bits, sizeof(bits));
    return value;
}

f32 Vector3::Mag() const
{
    const double squared = cellDot(*this, *this);
    if (MathSpeed == 0)
        return f32(std::sqrt(squared));
    const f32 length2 = f32(squared);
    if (MathSpeed == 1)
        return invsqrtf_fast(length2) * length2;
    return sqrtf_faster(length2);
}

i32 mmPolygon::GetCorner(Vector3& p, Vector3& q, Vector3& n, Vector3& m,
    Vector3& contact, Vector3& normal, f32& depth)
{
    const Vector3 delta = q - p;
    if (double(delta.x) * n.x + ((double(q.y) - p.y) * n.y + (double(q.z) - p.z) * n.z) > 0.0 ||
        !(cellDot(n, m) >= -0.99))
        return 0;

    // The x87 code retains some unrounded intermediates across stores.
    const double x = double(n.z) * m.y - double(n.y) * m.z;
    const double y = double(n.x) * m.z - double(m.x) * n.z;
    const double z = double(m.x) * n.y - double(n.x) * m.y;
    const Vector3 cross {f32(x), f32(y), f32(z)};
    const Vector3 first {f32(z * n.y - y * n.z),
        f32(x * n.z - double(n.x) * cross.z),
        f32(double(n.x) * cross.y - double(cross.x) * n.y)};
    const f32 invFirst = first.InvMag();
    const Vector3 second {f32(double(cross.y) * m.z - double(cross.z) * m.y),
        f32(double(m.x) * cross.z - double(cross.x) * m.z),
        f32(double(cross.x) * m.y - double(m.x) * cross.y)};
    const f32 invSecond = second.InvMag();
    const f32 length = delta.Mag();
    const f32 invLength = f32(1.0 / length);
    const f32 alongFirst = f32(cellDot(first, delta) * invLength * invFirst);
    const f32 secondAngle = f32(std::asin(cellDot(second, delta) * invLength * invSecond));
    const double angle = (double(0x1.921fb6p+1f) - std::asin(double(alongFirst))) - secondAngle;
    const double amount = ((double(alongFirst) * length) / angle) * invFirst;
    contact = (p + q) * 0.5f;
    normal = {f32(amount * first.x + p.x) - contact.x,
        f32(double(f32(amount)) * first.y + p.y - contact.y),
        f32(double(f32(amount)) * first.z + p.z - contact.z)};
    depth = normal.Mag();
    const double inverse = 1.0 / depth;
    normal = {f32(normal.x * inverse), f32(normal.y * inverse), f32(normal.z * inverse)};
    return 1;
}

i32 mmPolygon::FullSegment(mmIntersection* hit)
{
    const f32 d0 = f32(cellDot(PlaneN, hit->LocalMin) + PlaneD);
    const f32 d1 = f32(cellDot(PlaneN, hit->LocalMax) + PlaneD);
    const bool twoSided = hit->Type == 3;
    if (twoSided)
    {
        if ((d0 >= 0 && d1 >= 0) || !(d0 > 0 || d1 > 0))
            return 0;
    }
    else if (!(d0 > 0) || d1 >= 0)
        return 0;

    const double fraction = double(d0) / (double(d0) - d1);
    const f32 t = f32(fraction);
    f32 squared = 0;
    if (!twoSided)
    {
        squared = f32(fraction * t * hit->MagnitudeSqr);
        if (hit->field_70 && squared > hit->field_74)
            return 0;
    }

    incrementCounter(SegVCPoly);
    Vector3 point {f32(double(hit->Size.x) * t + hit->LocalMin.x),
        f32(double(hit->Size.y) * t + hit->LocalMin.y),
        f32(double(hit->Size.z) * t + hit->LocalMin.z)};
    const f32 u = (Flags & 3) ? point.x : point.y;
    const f32 v = (Flags & 3) == 1 ? point.y : point.z;
    for (i32 i = 0; i < GetNumVerts(); ++i)
    {
        const Vector3& edge = PlaneEdges[i];
        if (!(double(edge.x) * u + double(edge.y) * v >= edge.z))
            return 0;
    }

    const bool previous = hit->field_70 != 0;
    incrementCounter(hit->field_70);
    if (previous && twoSided)
    {
        Vector3 contact, normal;
        f32 depth;
        if (GetCorner(hit->Position, point, hit->Normal, PlaneN, contact, normal, depth))
        {
            hit->field_78 = depth;
            hit->Position = contact;
            hit->Normal = normal;
        }
        else
        {
            hit->field_78 = 0.75f;
            hit->Position = (hit->Position + point) * 0.5f;
            hit->Normal = (hit->Normal + PlaneN) * 0.5f;
        }
        return 1;
    }
    if (hit->field_6C > 0 || hit->field_6C < 0)
        hit->field_7C = t * hit->field_6C;
    // Only directed tests compute or compare the closest squared distance.
    // Preserve InitSegment's value instead of copying an uninitialized local
    // on the original two-sided first-contact path.
    if (!twoSided)
        hit->field_74 = squared;
    hit->field_78 = -(d0 >= 0 ? d1 : d0);
    hit->Position = point;
    hit->Normal = PlaneN;
    hit->HitPoly = this;
    return 1;
}

i32 mmBoundTemplate::Collide(mmIntersection* hit)
{
    if (hit->Type == 5 || hit->Type == 6)
    {
        if (!NumPolys)
            return SphereSphere(hit);
        VertPtr = Verts;
        if (!RowBuckets)
            return SphereGeometry(hit);
        return QuickSphereBox(hit) ? SphereTable(hit) : 0;
    }
    if (!NumPolys)
        return LineSphere(hit);
    if (!RowBuckets)
        return QuickLineSphere(hit) ? LineGeometry(hit) : 0;
    return QuickLineBox(hit) ? LineTable(hit) : 0;
}

i32 mmBoundTemplate::QuickLineBox(mmIntersection* hit)
{
    Flags |= 4;
    const Vector3& a = hit->LocalMin;
    const Vector3& b = hit->LocalMax;
    if ((a.y > BBMax.y && b.y > BBMax.y) || !(a.y >= BBMin.y || b.y >= BBMin.y) ||
        !(a.x >= BBMin.x || b.x >= BBMin.x) || (a.x > BBMax.x && b.x > BBMax.x) ||
        !(a.z >= BBMin.z || b.z >= BBMin.z) || (a.z > BBMax.z && b.z > BBMax.z))
        return 0;
    Flags |= 8;
    return 1;
}

i32 mmBoundTemplate::QuickSphereBox(mmIntersection* hit)
{
    Flags |= 4;
    const Vector3& p = hit->LocalCenter;
    const double r = hit->Radius;
    if (!(p.x + r >= BBMin.x) || p.x - r > BBMax.x ||
        !(p.z + r >= BBMin.z) || p.z - r > BBMax.z ||
        !(p.y + r >= BBMin.y) || p.y - r > BBMax.y)
        return 0;
    Flags |= 8;
    return 1;
}

i32 mmBoundTemplate::QuickLineSphere(mmIntersection* hit)
{
    Flags |= 1;
    incrementCounter(SegVSph);
    const double x = double(Center.x) - hit->LocalMin.x;
    const double y = double(Center.y) - hit->LocalMin.y;
    const double z = double(Center.z) - hit->LocalMin.z;
    const double projection = (y * hit->Size.y + z * hit->Size.z) + x * hit->Size.x;
    if (projection > hit->MagnitudeSqr)
        return !(endpointDistance2(Center, hit->LocalMax) > RadiusSqr);
    const double start2 = (x * x + y * y) + z * z;
    const f32 dot = f32(projection);
    if (!(dot >= 0.0f))
        return !(start2 > RadiusSqr);
    return double(dot) * dot >= (start2 - RadiusSqr) * hit->MagnitudeSqr;
}

i32 mmBoundTemplate::SphereSphere(mmIntersection* hit)
{
    Flags |= 1;
    incrementCounter(SphVSph);
    const double squared = endpointDistance2(Center, hit->LocalCenter);
    const double radius = double(Radius) + hit->Radius;
    if (squared > radius * f32(radius))
        return 0;
    Flags |= 2;
    const double distance = std::sqrt(squared);
    const double gap = distance - Radius;
    if (hit->field_70 && gap * gap >= hit->field_74)
        return 0;
    incrementCounter(hit->field_70);
    hit->field_74 = f32(gap * gap);
    hit->field_78 = f32(hit->Radius - gap);
    const f32 length = f32(distance);
    const double scale = (length > 0 || length < 0) ? gap / length : gap;
    const Vector3& p = hit->LocalCenter;
    hit->Position = {f32((double(Center.x) - p.x) * scale + p.x),
        f32((double(Center.y) - p.y) * scale + p.y),
        f32((double(Center.z) - p.z) * scale + p.z)};
    const Vector3 offset = hit->Position - Center;
    hit->Normal = offset * offset.InvMag();
    hit->HitPoly = nullptr;
    return 1;
}

i32 mmBoundTemplate::LineGeometry(mmIntersection* hit)
{
    ++IsectCount;
    SegVPoly = i32(u32(SegVPoly) + u32(NumPolys));
    i32 result = 0;
    // Index zero is reserved by the bound format.
    for (i32 index = 1; index <= NumPolys; ++index)
    {
        if ((hit->field_4 && !(field_74[index] & 1)) || field_70[index] == IsectCount)
            continue;
        field_70[index] = IsectCount;
        hit->field_AC = &field_74[index];
        result |= Polygons[index].FullSegment(hit);
    }
    return result;
}

i32 mmBoundTemplate::SphereGeometry(mmIntersection* hit)
{
    ++IsectCount;
    SphVPoly = i32(u32(SphVPoly) + u32(NumPolys));
    i32 result = 0;
    for (i32 index = 1; index <= NumPolys; ++index)
    {
        if (field_70[index] == IsectCount)
            continue;
        field_70[index] = IsectCount;
        if (hit->Type == 6)
            field_74[index] &= 0xfe;
        hit->field_AC = &field_74[index];
        result |= Polygons[index].FullSphere(hit);
    }
    return result;
}

asPortalCell* asRenderWeb::GetStartCell(aconst Vector3& pos, asPortalCell* default_cell, mmPolygon** cached_poly)
{
    HitID = 0;
    Vector3 start = pos;
    start.y += 1.5f;
    const u32 oldV = u32(SegVPoly);
    const u32 oldVC = u32(SegVCPoly);
    if (cached_poly && *cached_poly && EnableCachedPoly)
    {
        mmPolygon* cached = *cached_poly;
        Vector3 end = pos;
        f32 step = 1.0f;
        for (i32 attempt = 0; attempt < 5; ++attempt)
        {
            end.y -= step;
            mmIntersection hit;
            hit.InitSegment(start, end, nullptr, 2, 0);
            incrementCounter(CachedFullSegmentTests);
            step *= 4;
            if (cached->FullSegment(&hit))
            {
                HitID = (*cached_poly)->RoomId;
                incrementCounter(CachedFullSegmentHits);
                break;
            }
        }
    }
    if (!HitID)
    {
        // The pinned Open1560 patch raises the fallback limit to seven.
        Vector3 end = pos;
        f32 step = 1.0f;
        for (i32 attempt = 0; attempt < 7; ++attempt)
        {
            end.y -= step;
            incrementCounter(StartCellCollides);
            mmIntersection hit;
            hit.InitSegment(start, end, nullptr, 2, 0);
            step *= 2;
            if (PHYS.Collide(&hit, PHYS_COLLIDE_HITID, 0, 0))
            {
                HitID = hit.HitPoly->RoomId;
                if (cached_poly)
                    *cached_poly = hit.HitPoly;
                break;
            }
        }
    }
    SC_SVP = i32(u32(SC_SVP) + u32(SegVPoly) - oldV);
    SC_SVCP = i32(u32(SC_SVCP) + u32(SegVCPoly) - oldVC);
    return HitID ? CellArray[HitID] : default_cell;
}
'''
