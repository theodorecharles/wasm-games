"""Open1560 chase steering around ambient vehicles on roads and bends."""

from hashlib import sha256


_ASSEMBLY = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != _ASSEMBLY:
        raise ValueError("Expected pinned Open1560 game.asm for chase collisions")
    return _HEADERS + _DETECTION + _AVOIDANCE


_HEADERS = r"""// Translated from supplied GPL-3.0 Open1560 game.asm.
#include "mmai/aiGoalChase.h"
#include "mmai/aiPath.h"
#include "mmai/aiRailSet.h"
#include "mmai/aiVehicleSpline.h"
#include "mmcar/car.h"
#include <algorithm>
#include <cmath>
#include <cstddef>

extern f32 CopSteerBoost1;

static_assert(offsetof(aiGoalChase, TargetOffset) == offsetof(aiGoalChase, TargetPos) + 0x2C);
static_assert(offsetof(aiGoalChase, DistToSide) == offsetof(aiGoalChase, TargetPos) + 0x5C);
static_assert(offsetof(aiGoalChase, NearObstacles) == offsetof(aiGoalChase, TargetPos) + 0x78);
static_assert(offsetof(aiGoalChase, FarObstacles) == offsetof(aiGoalChase, NearObstacles) + 0x60);
static_assert(sizeof(aiGoalChase::FarObstacles) == 12 * 2 * sizeof(f32));
static_assert(offsetof(aiPath, Splines) == 0xA0 && offsetof(aiPath, Vehicles) == 0xB0);
static_assert(offsetof(aiVehicleSpline, Next) == 0x94 && offsetof(aiVehicleSpline, Prev) == 0xA4);
"""


_DETECTION = r"""
namespace
{
constexpr f32 turnThreshold = 0.65f;

bool ChaseRoadValid(const aiPath* road)
{
    return road && road->VertexCount >= 3 && road->CenterOffsets && road->CenterVerts && road->VertXDirs &&
        road->VertZDirs && road->NumLanes >= 1 && road->NumLanes <= 4;
}

f32 ChaseTurnAngle(const aiRailSet& rail)
{
    const i32 end = rail.CurLink->VertexCount - 2;
    const Vector3 heading = rail.NextLink->CenterVerts[2] - rail.NextLink->CenterVerts[1];
    const f32 lateral = -rail.CurLink->VertXDirs[end] ^ heading;
    const f32 forward = -rail.CurLink->VertZDirs[end] ^ heading;
    return std::atan2(lateral, forward);
}

f32 ChaseRoadEdge(const aiPath& road)
{
    return road.LaneLengths[2 * road.NumLanes - 1];
}

// During a sharp turn only the first vehicle before the end of each
// lane is relevant. The opposite carriageway reverses the side offset.
bool ChaseTurnBlocked(aiRailSet& rail, bool positive)
{
    aiPath* road = positive ? rail.CurLink : rail.NextLink;
    aiPath* lanes = positive ? road : road->OncomingPath;
    if (!ChaseRoadValid(lanes) || (!positive && lanes == road))
        return false;
    for (i32 lane = 0; lane < lanes->NumLanes; ++lane)
    {
        auto* car = lanes->Splines[lane];
        for (i32 i = 0; i < lanes->NumVehicles[lane] && car; ++i, car = car->Next[lane])
        {
            if (!car->Matrix)
                continue;
            const f32 end = road->CenterLength(1, road->VertexCount - 2);
            f32 along, side, low, high;
            lanes->AmbientCenterDistance(car, &along, &side, &low, &high);
            if (along >= end)
                continue;
            if (along > end - 15.0f)
            {
                const f32 extent = car->RailSet.LSideDist;
                rail.TurnCenterPtOffset = ChaseRoadEdge(*road) - (positive ? side - extent : side + extent);
                return true;
            }
            break;
        }
    }
    return false;
}
}

// game.asm 124426-125909.
i32 aiGoalChase::DetectAmbientCollision(i32* collision)
{
    NumCloseObs = NumFarObs = 0;
    if (!collision)
        return 0;
    *collision = 0;
    if (!RailSet || !ChaseRoadValid(RailSet->CurLink) ||
        (RailSet->NextLink && !ChaseRoadValid(RailSet->NextLink)))
        return 0;
    const i32 state = RailSet->CalcRailState(RailSet->RoadDist);
    const f32 length = RailSet->CalcRailLength();
    auto* road = RailSet->CurLink;
    auto* next = RailSet->NextLink;
    if (!ChaseRoadValid(road))
        return 0;
    const bool hasNext = ChaseRoadValid(next);
    const f32 angle = hasNext ? ChaseTurnAngle(*RailSet) : 0.0f;
    const f32 left = DistToSide - RailSet->LSideDist - CopSteerBoost1;
    const f32 right = DistToSide + RailSet->RSideDist + 0.5f;

    auto scan = [&](aiPath* section, f32 start) {
        auto visit = [&](aiPath* lanes, i32 lane, bool opposing) {
            auto* car = opposing ? lanes->Splines[lane] : lanes->Vehicles[lane];
            for (i32 i = 0; i < lanes->NumVehicles[lane] && car;
                 ++i, car = opposing ? car->Prev[lane] : car->Next[lane])
            {
                if (!car->Matrix)
                    continue;
                f32 along, side, low, high;
                section->AmbientCenterDistance(car, &along, &side, &low, &high);
                const f32 distance = (along + start) - RailSet->RoadDist;
                if (distance <= 1.0f || distance >= 70.0f)
                    continue;
                AddToBlockedRange(low, high, distance);
                if ((low < left && high > left) || (low < right && high > right) ||
                    (low > left && high < right))
                {
                    if (distance < 35.0f)
                        *collision = 1;
                    else if (!*collision)
                        *collision = 2;
                }
            }
        };
        auto* opposite = section->OncomingPath;
        if (opposite && opposite != section && opposite->NumLanes <= 4)
            for (i32 i = opposite->NumLanes - 1; i >= 0; --i)
                visit(opposite, i, true);
        for (i32 i = 0; i < section->NumLanes; ++i)
            visit(section, i, false);
    };

    if (!hasNext || state == 1)
        scan(road, 0.0f);
    if (hasNext && std::fabs(angle) < turnThreshold)
        scan(next, length);

    if (*collision)
    {
        const i32 count = *collision == 1 ? NumCloseObs : NumFarObs;
        auto* ranges = *collision == 1 ? NearObstacles : FarObstacles;
        // Both original sort loops stop before the final occupied slot.
        for (i32 i = 0; i < count - 2; ++i)
            for (i32 j = i + 1; j < count - 1; ++j)
                if (ranges[j][0] < ranges[i][0])
                {
                    std::swap(ranges[i][0], ranges[j][0]);
                    std::swap(ranges[i][1], ranges[j][1]);
                }
        if (!hasNext)
            return 1;
    }
    if (hasNext && std::fabs(angle) > turnThreshold && ChaseTurnBlocked(*RailSet, angle > 0.0f))
        return 1;
    RailSet->TurnCenterPtOffset = 0.0f;
    return *collision != 0;
}

// game.asm 125912-126066. A partial overlap extends the crossed edge.
// Touching, contained and enclosing intervals retain separate slots.
void aiGoalChase::AddToBlockedRange(f32 low, f32 high, f32 distance)
{
    const bool near = distance < 35.0f;
    auto& count = near ? NumCloseObs : NumFarObs;
    auto* ranges = near ? NearObstacles : FarObstacles;
    bool extended = false;
    for (i32 i = 0; i < count && i < 12; ++i)
    {
        auto& range = ranges[i];
        if (low > range[0] && low < range[1] && high > range[1])
        {
            range[1] = high;
            extended = true;
        }
        if (high > range[0] && high < range[1] && low < range[0])
        {
            range[0] = low;
            extended = true;
        }
    }
    if (!extended && count >= 0 && count < 12)
    {
        ranges[count][0] = low;
        ranges[count][1] = high;
        ++count;
    }
}
"""


_AVOIDANCE = r"""
// game.asm 126069-126319.
void aiGoalChase::AvoidAmbientCollision(i32 collision)
{
    if (!RailSet || !ChaseRoadValid(RailSet->CurLink) || !PoliceCar || !TargetPos ||
        (RailSet->NextLink && !ChaseRoadValid(RailSet->NextLink)))
        return;
    const i32 state = RailSet->CalcRailState(RailSet->RoadDist);
    if (state != 1 && ChaseRoadValid(RailSet->NextLink) && std::fabs(ChaseTurnAngle(*RailSet)) >= turnThreshold)
        Follow();
    else
        ProcessCollision(collision);
}

// game.asm 126322-126611.
void aiGoalChase::ProcessCollision(i32 collision)
{
    if (!RailSet || !ChaseRoadValid(RailSet->CurLink) || !PoliceCar || !TargetPos ||
        (RailSet->NextLink && !ChaseRoadValid(RailSet->NextLink)))
        return;
    const auto& road = *RailSet->CurLink;
    const bool close = collision == 1;
    const i32 count = close ? NumCloseObs : NumFarObs;
    f32 lower = DistToSide, upper = DistToSide;
    if ((close || !NumCloseObs) && count > 0 && count <= 12)
    {
        const auto* ranges = close ? NearObstacles : FarObstacles;
        const f32 clearance = RailSet->RSideDist + RailSet->LSideDist + 2.0f;
        const f32 margin = close ? 1.0f : 0.0f;
        // Twelve separated obstacles can expose thirteen steering targets.
        f32 choices[13];
        choices[0] = ranges[0][0] - clearance * CopSteerBoost1 - margin;
        i32 used = 1;
        for (i32 i = 1; i < count; ++i)
        {
            const f32 gap = ranges[i][0] - ranges[i - 1][1];
            if (gap > clearance)
                choices[used++] = ranges[i - 1][1] + gap * 0.5f;
        }
        choices[used++] = ranges[count - 1][1] + clearance * 0.5f + margin;
        for (i32 i = 0; i < used; ++i)
            if (choices[i] > DistToSide)
            {
                upper = choices[i];
                break;
            }
        for (i32 i = used - 1; i >= 0; --i)
            if (choices[i] < DistToSide)
            {
                lower = choices[i];
                break;
            }
    }

    const f32 edge = ChaseRoadEdge(road);
    const bool preferLower = upper - DistToSide > DistToSide - lower;
    const bool takeLower = road.NumLanes == 1 || (preferLower ? lower > -edge : upper >= edge);
    RailSet->CalcCopRailPosition(*TargetPos, PoliceCar->Sim.ICS.Matrix.m3,
        TargetOffset + RailSet->RoadDist, takeLower ? lower : upper);
    CalcSpeed(99999.0f);
}
"""
