"""Edge-body intersection records and contact generation from the pinned Open1560 sources."""

from hashlib import sha256


def _edge(source):
    marker = "    u8 gap0[0xF4];"
    if source.count(marker) != 1:
        raise ValueError("Unexpected mmEdgeBodyIsect layout")
    return source.replace(marker, """    i32 Flags {};
    Vector3 Start {}, End {};
    i32 FirstIndex {}, SecondIndex {};
    Vector3 Delta {}, EdgeNormal {};
    f32 EdgeD {};
    mmPolygon* Polys[2] {};
    mmBoundTemplate* Bounds[2] {};
    Vector3 Hits[2] {}, Normals[2] {};
    f32 Fractions[2] {}, field_88[2] {}, Dists[2] {};
    Vector3 Velocities[2] {};
    f32 Candidate[2] {};
    i32 OtherIndex[2] {};
    Vector3 Positions[2] {}, ContactNormals[2] {};
    u8* field_F0 {};""")


PORTS = {
    "mmdyna/isect.h": ("de1ef52792b0b59635ad5e5d0ef6c172b01f901f649c0f7f12a774f8d2304942", _edge)
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 contact assembly")
    return _EDGE + _SEARCH + _FIND


_EDGE = r'''// Generated from the pinned GPL-3.0 Open1560 game.asm.
#include "arts7/sim.h"
#include "mmdyna/bndtmpl.h"
#include "mmdyna/isect.h"
#include "mmdyna/poly.h"
#include "mmphysics/bound.h"
#include "mmphysics/inertia.h"
#include "mmphysics/phys.h"
#include <algorithm>
#include <cmath>
#include <limits>
#include <vector>

static_assert(sizeof(mmEdgeBodyIsect) == 0xf4 && sizeof(mmIntersection) == 0xb0);
static_assert(offsetof(mmEdgeBodyIsect, FirstIndex) == 0x1c && offsetof(mmEdgeBodyIsect, Delta) == 0x24);
static_assert(offsetof(mmEdgeBodyIsect, EdgeD) == 0x3c && offsetof(mmEdgeBodyIsect, Polys) == 0x40);
static_assert(offsetof(mmEdgeBodyIsect, Hits) == 0x50 && offsetof(mmEdgeBodyIsect, Normals) == 0x68);
static_assert(offsetof(mmEdgeBodyIsect, Fractions) == 0x80 && offsetof(mmEdgeBodyIsect, Dists) == 0x90);
static_assert(offsetof(mmEdgeBodyIsect, Velocities) == 0x98 && offsetof(mmEdgeBodyIsect, Candidate) == 0xb0);
static_assert(offsetof(mmEdgeBodyIsect, Positions) == 0xc0 && offsetof(mmEdgeBodyIsect, field_F0) == 0xf0);

i32* CollidedLines[30] {};
i32 InsideVerts[30] {};

// The constructor and Reset already come from the low-level math unit.
void mmEdgeBodyIsect::InitSegment(const Vector3& a, const Vector3& b, i32 first, i32 second,
    const Vector3& n, f32 d)
{
    Reset();
    Start = a;
    End = b;
    Delta = b - a;
    FirstIndex = first;
    SecondIndex = second;
    EdgeNormal = n;
    EdgeD = d;
}

namespace {
constexpr i32 firstInside = 4, secondInside = 8, sweptEdge = 0x80;

bool edgeLimit(i32 count, i32 capacity)
{
    if (count < capacity) return false;
    Warningf("mmBoundTemplate::Collide: Reached limit of EdgeBodyIsect table.\n");
    return true;
}

bool validShape(const mmBoundTemplate& shape)
{
    if (shape.NumEdges < 0 || shape.NumHotVerts1 < 0 || shape.NumHotVerts2 < 0 ||
        shape.NumHotVerts1 > 65536 || shape.NumHotVerts2 > 65536) return false;
    if ((shape.NumHotVerts1 || shape.NumHotVerts2) && !shape.HotVerts) return false;
    return !shape.NumEdges || (shape.EdgeVerts1 && shape.EdgeVerts2 && shape.EdgePlaneNs && shape.EdgePlaneDs);
}

bool initEdge(mmEdgeBodyIsect& edge, const mmBoundTemplate& shape, i32 i, const Vector3* vertices)
{
    const u32 a = shape.EdgeVerts1[i], b = shape.EdgeVerts2[i];
    if (a >= u32(shape.NumHotVerts2) || b >= u32(shape.NumHotVerts2)) return false;
    edge.InitSegment(vertices[a], vertices[b], i32(a), i32(b), shape.EdgePlaneNs[i], shape.EdgePlaneDs[i]);
    return true;
}

void worldEdge(mmEdgeBodyIsect& edge, const Matrix34& world)
{
    edge.Start.Dot(edge.Start, world);
    edge.End.Dot(edge.End, world);
    edge.Delta = edge.End - edge.Start;
    for (i32 side = 0; side < 2; ++side)
    {
        edge.Hits[side].Dot(edge.Hits[side], world);
        edge.Normals[side].Dot3x3(edge.Normals[side], world);
    }
}

Vector3 previousPosition(const Vector3& point, const Vector3& velocity, const Vector3& other, f32 delta)
{
    return {f32(double(point.x) - (double(velocity.x) - other.x) * delta),
            point.y - (velocity.y - other.y) * delta, point.z - (velocity.z - other.z) * delta};
}
}

// game.asm 352345-352612. The broad-phase sphere is shared across rooms.
// The segment record likewise accumulates hits from every adjacent room.
i32 mmBoundTemplate::CollideTerrains(mmBoundTemplate** rooms, Matrix34& world, mmEdgeBodyIsect* edges,
    i32 capacity, i32 roomCount)
{
    if (!rooms || roomCount <= 0 || !edges || capacity <= 0 || !validShape(*this)) return 0;
    const bool sphere = Radius > 0;
    if (sphere)
    {
        mmIntersection query;
        Vector3 center;
        center.Dot(Center, world);
        query.InitTransformedSphere(center, Radius, this, 6);
        i32 overlap = 0;
        for (i32 i = 0; i < roomCount; ++i)
            if (rooms[i]) overlap |= rooms[i]->Collide(&query);
        if (!overlap) return 0;
    }

    // Replace the original 120-vertex scratch array with checked storage.
    std::vector<Vector3> vertices(NumHotVerts1 + NumHotVerts2);
    if (vertices.empty()) return 0;
    TransformVertList(vertices.data(), HotVerts, i32(vertices.size()), world);
    i32 count = 0;
    for (i32 i = 0; i < NumEdges; ++i)
    {
        auto& edge = edges[count];
        if (!initEdge(edge, *this, i, vertices.data())) continue;
        bool hit = false;
        for (i32 room = 0; room < roomCount; ++room)
            if (rooms[room] && rooms[room]->Collide(&edge, sphere)) hit = true;
        if (!hit) continue;
        edge.Delta = edge.End - edge.Start;
        edge.EdgeNormal.Dot3x3(edge.EdgeNormal, world);
        if (edgeLimit(++count, capacity)) return count;
    }
    return count;
}

// game.asm 351698-352342. Test actual crossings first, then interior
// edges and finally the optional past-to-present sweep of each vertex.
i32 mmBoundTemplate::Collide(mmBoundTemplate* other, Matrix34& relative, Matrix34& world,
    Matrix34& otherWorld, mmEdgeBodyIsect* edges, i32 capacity, i32 sweep, asInertialCS* ics,
    asInertialCS* otherICS, Vector3* velocity, Vector3* otherVelocity)
{
    if (!other || !edges || capacity <= 0 || !validShape(*this)) return 0;
    const bool sphere = Radius > 0;
    if (sphere)
    {
        mmIntersection query;
        Vector3 center;
        center.Dot(Center, relative);
        query.InitTransformedSphere(center, Radius, this, 6);
        if (!other->Collide(&query)) return 0;
    }
    std::vector<Vector3> vertices(NumHotVerts1 + NumHotVerts2);
    if (vertices.empty()) return 0;
    TransformVertList(vertices.data(), HotVerts, i32(vertices.size()), relative);
    std::fill_n(InsideVerts, ARTS_SIZE(InsideVerts), 0);
    std::fill_n(CollidedLines, ARTS_SIZE(CollidedLines), nullptr);
    // The original 30-entry debug arrays cannot describe larger models.
    // Keep the published prefix and track all crossings separately.
    std::vector<u8> crossed(NumEdges), inside(NumHotVerts2);
    i32 count = 0;
    for (i32 i = 0; i < NumEdges; ++i)
    {
        auto& edge = edges[count];
        if (!initEdge(edge, *this, i, vertices.data()) || !other->Collide(&edge, sphere)) continue;
        worldEdge(edge, otherWorld);
        edge.EdgeNormal.Dot3x3(edge.EdgeNormal, world);
        if (edgeLimit(++count, capacity)) return count;
        auto mark = [&](i32 index) {
            inside[index] = 1;
            if (index < ARTS_SSIZE32(InsideVerts)) InsideVerts[index] = 1;
        };
        if (edge.Flags & firstInside) mark(edge.FirstIndex);
        if (edge.Flags & secondInside) mark(edge.SecondIndex);
        crossed[i] = 1;
        if (count <= ARTS_SSIZE32(CollidedLines))
            CollidedLines[count - 1] = reinterpret_cast<i32*>(EdgeVerts1 + i);
    }
    for (i32 i = 0; i < NumEdges; ++i)
    {
        if (crossed[i]) continue;
        auto& edge = edges[count];
        if (!initEdge(edge, *this, i, vertices.data())) continue;
        if (!inside[edge.FirstIndex] || !inside[edge.SecondIndex]) continue;
        edge.Start.Dot(edge.Start, otherWorld);
        edge.End.Dot(edge.End, otherWorld);
        edge.Polys[0] = edge.Polys[1] = nullptr;
        edge.EdgeNormal.Dot3x3(edge.EdgeNormal, world);
        if (edgeLimit(++count, capacity)) return count;
    }
    if (sweep && (ics || velocity) && (otherICS || otherVelocity))
    {
        const Matrix34 inverse = otherWorld.FastInverse();
        for (i32 i = 0; i < i32(vertices.size()); ++i)
        {
            Vector3 point;
            point.Dot(HotVerts[i], world);
            const auto v1 = ics ? ics->GetVelocity(&point) : *velocity;
            const auto v2 = otherICS ? otherICS->GetVelocity(&point) : *otherVelocity;
            const Vector3 previous = previousPosition(point, v1, v2, Sim()->GetUpdateDelta());
            Vector3 start;
            start.Dot(previous, inverse);
            auto& edge = edges[count];
            edge.InitSegment(start, vertices[i], -1, i, {1, 0, 0}, 2);
            edge.Flags |= sweptEdge;
            if (!other->Collide(&edge, 0)) continue;
            worldEdge(edge, otherWorld);
            if (edgeLimit(++count, capacity)) return count;
        }
    }
    return count;
}

void DoEdgeEdge(mmEdgeBodyIsect* edge, mmIntersection** output, i32* remaining, i32 side)
{
    if (*remaining <= 0) return;
    const i32 index = side != 0;
    auto& hit = **output;
    hit.Position = edge->Positions[index];
    hit.Normal = edge->ContactNormals[index];
    hit.field_78 = edge->Dists[index];
    hit.HitPoly = edge->Polys[index];
    --*remaining;
    ++*output;
}
'''


_SEARCH = r'''
namespace {
constexpr i32 firstSearched = 0x10, secondSearched = 0x20, endpointResolved = 0x40;
constexpr f32 noContact = std::numeric_limits<f32>::infinity();
constexpr f32 alignmentThreshold = 0.258819043636322f;
}

// game.asm 270345-270935. Incident edges share a vertex. Prefer the earliest
// contact within two simulation steps, or the least penetration outside it.
void DoEndPtSearch(i32 index, const Vector3& velocity, mmEdgeBodyIsect* edges, i32 count,
    mmIntersection** output, i32* remaining, i32 reverse)
{
    if (*remaining <= 0) return;
    const f32 step = Sim()->GetUpdateDelta();
    f32 bestTime = noContact, bestDepth = noContact;
    bool found = false;
    auto& hit = **output;
    for (i32 i = 0; i < count; ++i)
    {
        auto& edge = edges[i];
        const i32 side = edge.FirstIndex == index ? 0 : edge.SecondIndex == index ? 1 : -1;
        if (side < 0 || !(edge.Flags & (side ? secondInside : firstInside))) continue;
        edge.Flags |= side ? secondSearched : firstSearched;
        const f32 depth = edge.Dists[side];
        const auto& normal = edge.Normals[side];
        const Vector3 motion = edge.Velocities[side] - velocity;
        const f32 speed = depth == 0 ? 1.0f : (normal ^ motion);
        const f32 time = speed > 0 ? depth / speed : noContact;
        if ((time < bestTime && time <= 2 * step) || (bestTime > 2 * step && depth < bestDepth))
        {
            found = true;
            bestTime = time;
            bestDepth = depth;
            hit.Normal = normal;
            hit.field_78 = depth;
            hit.HitPoly = edge.Polys[side];
            const Vector3 offset = (time > 1e-5 && time < step) ? motion * (0.5f * time) : normal * (0.5f * depth);
            hit.Position = (side ? edge.End : edge.Start) + offset;
        }
        if (time < edge.Candidate[0]) edge.Candidate[0] = time;
    }
    if (!found) return;
    for (i32 i = 0; i < count; ++i)
    {
        auto& edge = edges[i];
        const i32 side = edge.FirstIndex == index ? 0 : edge.SecondIndex == index ? 1 : -1;
        if (side < 0) continue;
        const f32 projection = hit.Normal ^ edge.Delta;
        if (edge.Polys[side] == hit.HitPoly ||
            ((side ? projection < 0 : projection > 0) &&
                edge.Delta.Mag2() * alignmentThreshold < projection * projection))
            edge.Flags |= endpointResolved;
    }
    if (reverse == 1) hit.Normal = -hit.Normal;
    --*remaining;
    ++*output;
}
'''


_FIND = r'''
namespace {
void prepareEdges(mmEdgeBodyIsect* edges, i32 count, asInertialCS* other)
{
    for (i32 i = 0; i < count; ++i)
    {
        auto& edge = edges[i];
        const i32 hits = edge.Flags & 3;
        if (!other) edge.Velocities[0] = edge.Velocities[1] = {};
        else if (hits)
        {
            edge.Velocities[0] = other->GetVelocity(&edge.Hits[0]);
            edge.Velocities[1] = hits > 1 ? other->GetVelocity(&edge.Hits[1]) : edge.Velocities[0];
        }
        edge.Candidate[0] = noContact;
        if (edge.Flags & sweptEdge) edge.Flags |= endpointResolved;
    }
}

void searchVertices(mmEdgeBodyIsect* edges, i32 count, asInertialCS* owner, i32 reverse,
    mmIntersection** output, i32* remaining)
{
    for (i32 i = 0; i < count; ++i)
    {
        auto& edge = edges[i];
        if (!(edge.Flags & (sweptEdge | firstSearched)) && (edge.Flags & firstInside))
        {
            const auto velocity = owner ? owner->GetVelocity(&edge.Start) : Vector3 {};
            DoEndPtSearch(edge.FirstIndex, velocity, &edge, count - i, output, remaining, reverse);
        }
        if (!(edge.Flags & secondSearched) && (edge.Flags & secondInside))
        {
            const auto velocity = owner ? owner->GetVelocity(&edge.End) : Vector3 {};
            DoEndPtSearch(edge.SecondIndex, velocity, &edge, count - i, output, remaining, reverse);
        }
    }
    for (i32 i = 0; i < count; ++i)
    {
        auto& edge = edges[i];
        if ((edge.Flags & firstInside) && (edge.Flags & secondInside)) edge.Flags |= endpointResolved;
        edge.Candidate[1] = edge.Candidate[0];
        edge.OtherIndex[0] = edge.OtherIndex[1] = -1;
    }
}

constexpr i32 alignedPair = 0x100;

void considerPair(mmEdgeBodyIsect& edge, i32 otherIndex, const Vector3& otherPoint, const Vector3& position,
    const Vector3& normal, f32 distance, f32 time, f32 limit, bool aligned, bool distant)
{
    if (edge.Flags & endpointResolved) return;
    for (i32 side = 0; side < 2; ++side)
    {
        if (edge.Flags & (side ? secondInside : firstInside)) continue;
        const bool hasPair = edge.OtherIndex[side] >= 0;
        const f32 projection = (otherPoint - edge.Hits[side]) ^ edge.Normals[side];
        if (time < limit)
        {
            if (hasPair && projection <= edge.Fractions[side] && edge.Candidate[side] <= limit) continue;
        }
        else
        {
            if (distant || edge.Candidate[side] <= limit) continue;
            const f32 previous = edge.Dists[side] * edge.Dists[side] +
                (hasPair ? edge.Fractions[side] * edge.Fractions[side] : 0);
            if (previous <= distance * distance + projection * projection) continue;
        }
        edge.Candidate[side] = time;
        edge.ContactNormals[side] = -normal;
        edge.Dists[side] = distance;
        edge.Positions[side] = position;
        edge.Fractions[side] = projection;
        edge.OtherIndex[side] = otherIndex;
        if (aligned) edge.Flags |= alignedPair << side;
        else edge.Flags &= ~(alignedPair << side);
    }
}

void compareEdges(mmEdgeBodyIsect& a, i32 i, asInertialCS* first,
    mmEdgeBodyIsect& b, i32 j, asInertialCS* second, f32 limit)
{
    if ((a.Flags & sweptEdge) || (a.Flags & b.Flags & endpointResolved)) return;
    Vector3 normal, p, q;
    f32 distance;
    i32 valid;
    SegSegDistNorm(a.Start, a.End, a.Delta, b.Start, b.End, b.Delta, &normal, &p, &q, &distance, &valid);
    if (!valid) return;
    const bool aligned = (b.EdgeNormal ^ normal) <= -(b.EdgeD - alignmentThreshold - 0.1f) &&
                         (a.EdgeNormal ^ normal) >= a.EdgeD - alignmentThreshold - 0.1f;
    const f32 diameter2 = 4 * distance * distance;
    const bool distant = diameter2 > b.Delta.Mag2() || diameter2 > a.Delta.Mag2();
    f32 time = 0;
    if (distance != 0)
    {
        Vector3 velocity = first->GetVelocity(&p);
        if (second) velocity -= second->GetVelocity(&q);
        const f32 speed = velocity ^ normal;
        time = speed > 0 ? distance / speed : noContact;
    }

    const Vector3 position = (p + q) * 0.5f;
    considerPair(a, j, q, position, normal, distance, time, limit, aligned, distant);
    considerPair(b, i, p, position, normal, distance, time, limit, aligned, distant);
}

void emitPairs(mmEdgeBodyIsect* edges, i32 count, mmEdgeBodyIsect* partners, bool reverse,
    mmIntersection** output, i32* remaining)
{
    for (i32 i = 0; i < count; ++i)
    {
        auto& edge = edges[i];
        for (i32 side = 0; side < 2; ++side)
        {
            const i32 index = edge.OtherIndex[side];
            if (index < 0 || !(edge.Flags & (alignedPair << side)) || (side && index == edge.OtherIndex[0]))
                continue;
            const auto& partner = partners[index];
            if (partner.Flags & endpointResolved) continue;
            if (reverse && (partner.OtherIndex[0] == i || partner.OtherIndex[1] == i)) continue;
            DoEdgeEdge(&edge, output, remaining, side);
        }
    }
}

void terrainContacts(mmEdgeBodyIsect& edge, asInertialCS* first, asInertialCS* second, f32 limit,
    mmIntersection*& output, i32& remaining)
{
    if (edge.Flags & (firstSearched | secondSearched) || !(edge.Flags & 2) ||
        edge.OtherIndex[0] != -1 || edge.OtherIndex[1] != -1 || !(edge.Delta.Mag2() > 0)) return;
    const Vector3 direction = ~edge.Delta;
    i32 indices[2][2] {};
    // The original tests remaining < 0, permitting a write one past the table.
    for (i32 side = 0; side < 2 && remaining > 0; ++side)
    {
        if (!edge.Polys[side] || !edge.Bounds[side]) continue;
        const Vector3 motion = first->GetVelocity(&edge.Hits[side]) - edge.Velocities[side];
        Vector3 normal, position;
        f32 distance;
        auto& ids = indices[side];
        if (!GetCollidePolyEdge(edge.Hits[side], edge.Polys[side], edge.Bounds[side], second,
                motion, limit, edge.Start, edge.End, edge.Delta, direction, &normal, &position,
                &distance, &ids[0], &ids[1])) continue;
        if (side && ((indices[0][0] == ids[1] && indices[0][1] == ids[0]) ||
                     (indices[0][0] == ids[0] && indices[0][1] == ids[1]))) continue;
        if ((edge.EdgeNormal ^ normal) > edge.EdgeD + alignmentThreshold + 0.1f)
        {
            ids[0] = ids[1] = 0;
            continue;
        }
        output->Position = position;
        output->field_78 = distance;
        output->Normal = normal;
        output->HitPoly = edge.Polys[side];
        ++output;
        --remaining;
    }
}
}

// game.asm 268472-270342. Shape arguments are unused in the original;
// polygon-specific templates are retained by each edge hit.
i32 FindIntersections(mmIntersection* output, i32 capacity, asBound* body1, asBound* body2,
    mmBoundTemplate*, mmBoundTemplate*, mmEdgeBodyIsect* a, i32 na, mmEdgeBodyIsect* b, i32 nb)
{
    if (!output || capacity <= 0 || !body1 || !body1->ICS || na < 0 || nb < 0 || (na && !a) || (nb && !b))
        return 0;
    auto* first = body1->ICS;
    auto* second = body2 ? body2->ICS : nullptr;
    const f32 limit = 2 * Sim()->GetUpdateDelta();
    i32 remaining = capacity;
    prepareEdges(a, na, second);
    prepareEdges(b, nb, first);
    searchVertices(a, na, first, 0, &output, &remaining);
    searchVertices(b, nb, second, 1, &output, &remaining);

    if (nb)
    {
        for (i32 j = 0; j < nb; ++j)
        {
            if (b[j].Flags & sweptEdge) continue;
            for (i32 i = 0; i < na; ++i)
                compareEdges(a[i], i, first, b[j], j, second, limit);
        }
        emitPairs(a, na, b, false, &output, &remaining);
        emitPairs(b, nb, a, true, &output, &remaining);
    }
    else
    {
        for (i32 i = 0; i < na && remaining > 0; ++i)
            terrainContacts(a[i], first, second, limit, output, remaining);
    }
    if (remaining <= 0) Warningf("FindIntersection: Completely filled intersection table!");
    return capacity - remaining;
}
'''
