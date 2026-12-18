"""Open1560 vehicle placement, road projections and wheel impact selection."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected placement source")
    return SOURCE


SOURCE = r"""
#include "mmai/aiIntersection.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiRailSet.h"
#include "mmai/aiVehicleSpline.h"
#include "mmcar/car.h"
#include "mmcity/cullcity.h"
#include "mmcity/portal.h"
#include <algorithm>
#include <cmath>
#include <limits>

static_assert(offsetof(aiPath, LaneLengths) == 0xD8 && offsetof(aiPath, VertZDirs) == 0x70);
static_assert(offsetof(aiRailSet, CurLink) == 0x3C && offsetof(aiRailSet, NextLink) == 0x38);

// game.asm 140993-141119. The mask includes both fenders.
void mmCarModel::Impact(Vector3* point)
{
    constexpr i32 all = CAR_FLAG_FL_WHEEL | CAR_FLAG_FR_WHEEL | CAR_FLAG_BL_WHEEL |
        CAR_FLAG_BR_WHEEL | CAR_FLAG_L_FENDER | CAR_FLAG_R_FENDER;
    auto& sim = *CarSim;
    if (sim.CurrentDamage <= sim.MaxDamageScaled || (CarFlags & all) != all)
        return;
    const mmWheel* wheels[] {&sim.FrontLeft, &sim.FrontRight, &sim.BackLeft, &sim.BackRight};
    f32 best = std::numeric_limits<f32>::infinity();
    i32 nearest = 0;
    for (i32 i = 0; i < 4; ++i)
    {
        const auto distance = wheels[i]->Matrix.m3.Dist2(*point);
        if (distance < best)
        {
            best = distance;
            nearest = CAR_FLAG_FL_WHEEL << i;
        }
    }
    if (sim.SpeedMPH > 120)
        EjectWheels(all);
    else if (sim.SpeedMPH > 80)
        EjectWheels(all & ~nearest);
    else if (sim.SpeedMPH > 45)
        EjectWheels(nearest);
}

// game.asm 61132-61294. Keep the existing path before preferring an
// intersection, then a path that has a sidewalk.
i32 aiMap::MapComponent(Vector3& position, i16* type, i16* room, i16 previous)
{
    auto* cell = CullCity()->RenderWeb.GetStartCell(position, nullptr, nullptr);
    if (!cell)
    {
        if (previous == -1 && *type == 1)
            *type = 0;
        return previous;
    }
    *room = i16(cell->CellIndex);
    PtlPath *junction = nullptr, *sidewalk = nullptr;
    for (i32 i = 0; cell->PtlPaths && i < cell->NumPtlPaths; ++i)
    {
        auto* candidate = cell->PtlPaths[i];
        if (!candidate)
            continue;
        const i32 id = candidate->PathId;
        if (id == previous)
        {
            *type = i16(candidate->Type);
            return id;
        }
        if (candidate->Type == 2)
        {
            if (!junction)
                junction = candidate;
        }
        else if (!sidewalk && id >= 0 && id < NumPaths && Paths && Paths[id] && Paths[id]->NumSidewalks != 0)
            sidewalk = candidate;
    }
    auto* choice = junction ? junction : sidewalk;
    *type = choice ? i16(choice->Type) : 0;
    return choice ? choice->PathId : -1;
}

// game.asm 72362-72372, 72750-73365.
f32 aiPath::CenterLength(i32 start, i32 end)
{
    return CenterOffsets[end] - CenterOffsets[start];
}

i32 aiPath::Index(Vector3& position)
{
    for (i32 i = 2; i < VertexCount; ++i)
    {
        const auto delta = position - CenterVerts[i];
        if ((delta ^ VertZDirs[i]) > 0 && std::abs(delta ^ VertXDirs[i]) < RoadLength)
            return i;
    }
    return VertexCount - 2;
}

i32 aiPath::CenterDistance(Vector3& position, i16* vertex, f32* distance, f32* side)
{
    *vertex = 2;
    for (i32 i = 2; i < VertexCount; ++i)
    {
        const auto along = (position - CenterVerts[i]) ^ VertZDirs[i];
        if (along < 0)
            continue;
        // At the last vertex use the previous section's horizontal normal.
        const auto j = i == VertexCount - 1 ? i - 1 : i;
        const auto delta = position - CenterVerts[j];
        *side = -(delta.x * VertXDirs[j].x + delta.z * VertXDirs[j].z);
        if (std::abs(*side) < RoadLength + 5)
        {
            *vertex = i16(i);
            *distance = CenterLength(1, i) - along;
            return 1;
        }
    }
    return 0;
}

void aiPath::RoadDistance(Vector3& position, i16* vertex, f32* distance, i16 lane, f32* side)
{
    *vertex = 2;
    if (VertexCount <= 2 || NumLanes < 0)
        return;
    // Auxiliary race routes carry a centerline only. A sidewalk row
    // exists at NumLanes only on roads with an allocated sidewalk.
    if (!LaneVertices)
    {
        CenterDistance(position, vertex, distance, side);
        return;
    }
    const auto lastLane = NumLanes - (NumSidewalks == 0);
    if (lastLane < 0)
        return;
    const auto start = std::clamp<i32>(lane, 0, lastLane) * VertexCount;
    for (i32 i = 2; i < VertexCount; ++i)
    {
        const auto along = (position - LaneVertices[start + i]) ^ VertZDirs[i];
        if (along <= 0)
            continue;
        *side = -((position - CenterVerts[i]) ^ VertXDirs[i]);
        if (std::abs(*side) < RoadLength + 5)
        {
            *vertex = i16(i);
            *distance = SubSectionLength(start + 1, start + i) - along;
            return;
        }
    }
}

namespace
{
aiPath* roadById(aiMap& map, i32 id)
{
    return map.Paths && id >= 0 && id < map.NumPaths ? map.Path(id) : nullptr;
}

bool validRoad(aiPath* road)
{
    return road && road->VertexCount >= 3 && road->CenterOffsets && road->CenterVerts && road->VertXDirs && road->VertZDirs;
}
}

// game.asm 64235-64328, 64411-64623.
i32 aiMap::DetermineOppRoadPosInfo(Vector3& point, Vector3& axis, aiRailSet*, i16* vertex,
    f32* distance, f32* side, i32 pathId)
{
    auto* road = roadById(*this, pathId);
    if (!validRoad(road))
        return -1;
    road->CenterDistance(point, vertex, distance, side);
    if ((axis ^ road->VertZDirs[*vertex]) <= 0 && validRoad(road->OncomingPath))
    {
        pathId = road->OncomingPath->Id;
        road->OncomingPath->CenterDistance(point, vertex, distance, side);
    }
    return pathId;
}

aiPath* aiMap::PredictIntersectionPath(i32 id, Matrix34& matrix)
{
    if (id < 0 || id >= NumIntersections)
        return nullptr;
    auto* intersection = Intersection(id);
    if (!intersection || intersection->NumSinkPaths <= 0)
        return nullptr;
    const bool reverse = PlayerCar && PlayerCar->Sim.Trans.GetCurrentGear() == -1;
    const auto heading = reverse ? matrix.m2 : -matrix.m2;
    auto* best = intersection->SinkPath(0);
    f32 score = -999999;
    for (i32 i = 0; i < intersection->NumSinkPaths; ++i)
    {
        auto* road = intersection->SinkPath(i);
        if (!road || !road->NumSidewalks || road->VertexCount < 3)
            continue;
        const auto candidate = (road->CenterVerts[2] - road->CenterVerts[1]) ^ heading;
        if (candidate > score)
        {
            score = candidate;
            best = road;
        }
    }
    return best;
}

// game.asm 61297-61478.
i32 aiMap::DetermineRoadPosInfo(Matrix34& matrix, aiRailSet* rail, i16* vertex, f32* distance,
    i16* lane, f32* side, i32 pathId)
{
    auto* road = roadById(*this, pathId);
    if (!validRoad(road))
        return -1;
    road->RoadDistance(matrix.m3, vertex, distance, 0, side);
    if ((matrix.m2 ^ road->VertZDirs[*vertex]) <= 0 && validRoad(road->OncomingPath))
    {
        road = road->OncomingPath;
        pathId = road->Id;
        road->RoadDistance(matrix.m3, vertex, distance, 0, side);
    }
    *lane = i16(road->NumLanes - 1);
    if (rail->CurLink)
    {
        const auto* bounds = rail->CurLink->LaneLengths;
        const auto count = std::min<i32>(road->NumLanes + road->NumSidewalks, 5);
        for (i32 i = 0; i < count; ++i)
            if (bounds[i * 2] < *side && *side < bounds[i * 2 + 1])
            {
                *lane = i16(i);
                break;
            }
    }
    road->RoadDistance(matrix.m3, vertex, distance, *lane, side);
    return pathId;
}

// game.asm 107302-107705. Intersect the two lane edges in XZ, taking
// elevation from the outgoing edge. The offset depends on turn direction.
void aiRailSet::CalcTurnIntersection(Vector3& point, i32 direction, aiPath* from, aiPath* to)
{
    const auto last = from->VertexCount - 2;
    const auto forward = -from->VertZDirs[last];
    Vector3 a, b, exit;
    if (direction > 0)
    {
        a = from->Boundaries[from->VertexCount + last] + from->VertXDirs[last] * TurnCenterPtOffset;
        b = to->Boundaries[to->VertexCount + 1];
        exit = to->VertZDirs[1];
    }
    else
    {
        a = from->LBoundaries[last];
        b = to->LBoundaries[1] - from->VertZDirs[last] * TurnCenterPtOffset;
        exit = -to->VertZDirs[1];
    }
    const auto determinant = exit.x * forward.z - exit.z * forward.x;
    point = b;
    if (determinant != 0)
    {
        const auto t = ((a.x - b.x) * forward.z - (a.z - b.z) * forward.x) / determinant;
        point.x += exit.x * t;
        point.z += exit.z * t;
    }
}

namespace
{
f32 crossingDistance(aiPath* from, aiPath* to, const Vector3& position)
{
    const auto last = from->VertexCount - 2;
    const auto delta = from->CenterVerts[last] - to->CenterVerts[1];
    return from->CenterLength(1, last) + std::abs(delta.x) + std::abs(delta.z)
        - ((position - to->CenterVerts[1]) ^ to->VertZDirs[1]);
}
}

// game.asm 61481-61728.
i32 aiMap::DeterminePerpMapComponent(Matrix34& matrix, aiRailSet* rail, i16* type, i16* vertex,
    f32* distance, f32* side, i16* room)
{
    const auto id = MapComponent(matrix.m3, type, room, -1);
    if (*type == 2)
    {
        auto* next = PredictIntersectionPath(id, matrix);
        if (validRoad(rail->CurLink) && validRoad(next))
            *distance = crossingDistance(rail->CurLink, next, matrix.m3);
        return id;
    }
    if (*type == 1)
    {
        const bool reverse = PlayerCar && PlayerCar->Sim.Trans.GetCurrentGear() == -1;
        auto axis = reverse ? -matrix.m2 : matrix.m2;
        return DetermineOppRoadPosInfo(matrix.m3, axis, rail, vertex, distance, side, id);
    }
    return -1;
}

// game.asm 73368-74084. Project all four bumper corners onto one
// horizontal road frame, including vehicles past the last vertex.
void aiPath::AmbientCenterDistance(aiVehicleSpline* vehicle, f32* distance, f32* side, f32* low, f32* high)
{
    const auto& matrix = *vehicle->Matrix;
    const auto& rail = vehicle->RailSet;
    const auto front = matrix.m3 - matrix.m2 * rail.FrontBumperDist;
    const auto rear = matrix.m3 + matrix.m2 * rail.BackBumperDist;
    const auto left = matrix.m0 * rail.LSideDist;
    const auto right = matrix.m0 * rail.RSideDist;
    const Vector3 corners[] {front - left, front + right, rear - left, rear + right};

    const auto last = VertexCount - 2;
    if (last < 1)
        return;
    for (i32 i = std::min<i32>(2, last); i <= last; ++i)
    {
        const auto delta = matrix.m3 - CenterVerts[i];
        const auto along = delta ^ VertZDirs[i];
        if (along < 0 && i != last)
            continue;
        const auto& axis = VertXDirs[i];
        auto lateral = [&](const Vector3& v) { return -(v.x * axis.x + v.z * axis.z); };
        *side = lateral(delta);
        if (std::abs(*side) >= RoadLength + 5 && i != last)
            continue;
        *distance = CenterLength(1, i) - along;
        *low = *high = *side;
        for (const auto& corner : corners)
        {
            const auto value = lateral(corner - CenterVerts[i]);
            *low = std::min(value, *low);
            *high = std::max(value, *high);
        }
        return;
    }
}

namespace
{
// game.asm 61731-64232 accesses the outer lane ending at +0xD4 + 8*NumLanes.
f32 outerLaneEdge(const aiPath* road)
{
    if (!road || road->NumLanes < 0 || road->NumLanes > 5)
        return 0;
    return road->NumLanes ? road->LaneLengths[2 * road->NumLanes - 1] : road->LaneWidths[4];
}

f32 roadSide(aiRailSet& rail, i16 room, f32 offset, bool turning)
{
    const auto* road = rail.CurLink;
    const auto* next = rail.NextLink;
    if (!road->NumSidewalks || (CullCity()->GetRoomFlags(room) & 3))
        return 0;
    const f32 margin = turning && next->IsAlley ? 1 : 3;
    const auto high = std::max(0.0f, outerLaneEdge(road) - rail.RSideDist - margin);
    if (road->IsDivided || next->IsDivided)
        return std::clamp(offset, std::min(rail.RSideDist + 3, high), high);
    return std::clamp(offset, -high, high);
}

// The projected arc is shared by road and intersection branches. Before
// reaching the tangent, keep the road position and adjust the lookahead.
void projectTurn(aiRailSet& rail, const Vector3& position, f32 angle, f32 speed, i16 room,
    bool onRoad, f32 offset, f32* distance, f32* side, f32* target)
{
    auto* from = rail.CurLink;
    auto* to = rail.NextLink;
    const auto last = from->VertexCount - 2;
    const auto sign = angle < 0 ? -1 : 1;
    const auto edge = outerLaneEdge(from);
    const auto limit = 2 * outerLaneEdge(to) - rail.RSideDist;
    if (onRoad && std::max(0.0f, edge - rail.RSideDist) - sign * offset > limit)
        offset += sign * 4;
    const auto available = edge - sign * offset - (onRoad ? 0.0f : rail.RSideDist);
    const auto width = available <= 0.5f ? 0.5f : std::min(available, limit);
    const auto half = std::abs((3.14f - std::abs(angle)) * 0.5f);
    const auto radius = width / (1 - std::sin(half));
    const auto tangent = std::cos(half) * radius;

    Vector3 intersection;
    rail.CalcTurnIntersection(intersection, sign, from, to);
    const auto& x = from->VertXDirs[last];
    const auto& z = from->VertZDirs[last];
    const auto extension = (intersection - from->CenterVerts[last]) ^ -z;
    const auto start = from->CenterLength(1, last) + extension - tangent;
    if (onRoad && *distance <= start)
    {
        const auto remaining = start - *distance;
        *target = remaining < 30 ? std::max(7.0f, remaining) : 20.0f;
        *side = roadSide(rail, room, offset, true);
        return;
    }
    const auto center = intersection + z * tangent - x * ((radius - width) * sign);
    const auto delta = position - center;
    const auto lateral = delta ^ (x * f32(sign));
    const auto forward = delta ^ -z;
    const auto arc = std::atan2(forward, lateral);
    *distance = start + 2 * tangent * (arc / (sign * angle));
    const auto deviation = std::sqrt(lateral * lateral + forward * forward) - radius;
    const auto adjustment = radius != 0 ? speed * speed * 0.488f / (radius * 23.76f) : 0.0f;
    *target = std::clamp(deviation + adjustment, 7.0f, 20.0f);
}

// Without a portal path, keep following the last road. This projection
// accepts off-road points that CenterDistance rejects.
void projectOffRoad(aiPath& road, const Vector3& position, f32 limit,
    i16* vertex, f32* distance, f32* side)
{
    *vertex = 2;
    for (i32 i = 2; i < road.VertexCount; ++i)
    {
        const auto along = (position - road.CenterVerts[i]) ^ road.VertZDirs[i];
        if (along < 0)
            continue;
        const auto j = i == road.VertexCount - 1 ? i - 1 : i;
        const auto delta = position - road.CenterVerts[j];
        const auto& x = road.VertXDirs[j];
        *side = Clamp(-(delta.x * x.x + delta.z * x.z), -limit, limit);
        *vertex = i16(i);
        *distance = road.CenterLength(1, i) - along;
        break;
    }
}
}

// game.asm 61731-64232.
i32 aiMap::DetermineOppMapComponent(Matrix34& matrix, aiRailSet* rail, i16* type, i16* vertex,
    f32* distance, f32* side, i16* room, f32* target, f32 speed, i16 previousType, i16 previousId)
{
    auto id = MapComponent(matrix.m3, type, room, previousId);
    auto* current = rail->CurLink;
    auto* next = rail->NextLink;
    if (!validRoad(current) || *type < 0 || *type > 2)
        return previousId;
    *target = 20;
    if (*type == 0)
    {
        const auto* previous = roadById(*this, previousId);
        const auto limit = previous ? std::max(0.0f, outerLaneEdge(previous) - rail->RSideDist) : 0.0f;
        projectOffRoad(*current, matrix.m3, limit, vertex, distance, side);
        return current->Id;
    }

    const bool onRoad = *type == 1;
    f32 offset = *side;
    if (onRoad)
    {
        id = DetermineOppRoadPosInfo(matrix.m3, matrix.m2, rail, vertex, distance, &offset, id);
        if (!validRoad(next))
        {
            *side = offset;
            return id;
        }
    }
    else if (!validRoad(next))
    {
        next = PredictIntersectionPath(id, matrix);
        if (validRoad(next))
            *distance = crossingDistance(current, next, matrix.m3);
        return id;
    }

    const auto last = current->VertexCount - 2;
    const auto direction = next->CenterVerts[2] - next->CenterVerts[1];
    const auto angle = std::atan2(direction ^ -current->VertXDirs[last], direction ^ -current->VertZDirs[last]);
    if (std::abs(angle) < 0.65f)
    {
        if (onRoad)
            *side = roadSide(*rail, *room, offset, false);
        else
            *distance = crossingDistance(current, next, matrix.m3);
    }
    else
        projectTurn(*rail, matrix.m3, angle, speed, *room, onRoad, offset, distance, side, target);

    if (!onRoad)
        *vertex = i16(last);
    else if (previousType != 1)
    {
        if (auto* selected = roadById(*this, id))
        {
            current->StopDestinationSources(false);
            rail->CurLink = selected;
            selected->StopDestinationSources(true);
        }
    }
    return id;
}

namespace
{
// game.asm 64626-65075. Ambient traffic follows its own forward axis
// regardless of the player's gear. The original default is sink zero
// when every candidate is filtered out.
aiPath* ambientExit(aiMap& map, i32 id, const Matrix34& matrix, bool freeway)
{
    if (id < 0 || id >= map.NumIntersections || !map.Intersections)
        return nullptr;
    auto* junction = map.Intersection(id);
    if (!junction || !junction->SinkPaths || junction->NumSinkPaths <= 0)
        return nullptr;
    auto* best = junction->SinkPath(0);
    if (best && (best->VertexCount < 3 || !best->CenterVerts))
        best = nullptr;
    f32 score = -999999;
    for (i32 i = 0; i < junction->NumSinkPaths; ++i)
    {
        auto* road = junction->SinkPath(i);
        if (!road || road->IsBlocked || road->HasBridge || (freeway && road->NumLanes != 4) ||
            road->VertexCount < 3 || !road->CenterVerts)
            continue;
        const auto candidate = (road->CenterVerts[2] - road->CenterVerts[1]) ^ -matrix.m2;
        if (candidate > score)
        {
            score = candidate;
            best = road;
        }
    }
    return best;
}
}

aiPath* aiMap::PredictAmbIntersectionPath(i32 id, Matrix34& matrix)
{
    return ambientExit(*this, id, matrix, false);
}

aiPath* aiMap::PredictAmbFreewayIntersectionPath(i32 id, Matrix34& matrix)
{
    return ambientExit(*this, id, matrix, true);
}
"""
