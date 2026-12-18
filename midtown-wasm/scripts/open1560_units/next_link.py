"""Open1560 intersection choices and turn classification for ambient traffic."""

from hashlib import sha256


_ASSEMBLY = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != _ASSEMBLY:
        raise ValueError("Expected pinned Open1560 game.asm for aiMap road choices")
    return _HEADERS + _ROADS


_HEADERS = r"""// Translated from supplied GPL-3.0 Open1560 game.asm.
#include "midtown.h"
#include "mmai/aiIntersection.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiRailSet.h"
#include "vector7/randmath.h"
#include <cmath>
#include <cstddef>

static_assert(offsetof(aiRailSet, CurLane) == 0x2C && offsetof(aiRailSet, NextLane) == 0x2E);
static_assert(offsetof(aiRailSet, NextLink) == 0x38 && offsetof(aiRailSet, CurLink) == 0x3C);
static_assert(offsetof(aiPath, EdgeIndex) == 4 && offsetof(aiPath, VertexCount) == 0x0C);
static_assert(offsetof(aiPath, IsBlocked) == 0x16 && offsetof(aiPath, HasBridge) == 0x22);
static_assert(offsetof(aiPath, Sink) == 0x58 && offsetof(aiPath, LaneVertices) == 0x60);
static_assert(offsetof(aiPath, CenterVerts) == 0x64 && offsetof(aiPath, VertXDirs) == 0x68);
static_assert(offsetof(aiPath, VertZDirs) == 0x70 && offsetof(aiIntersection, PathIds) == 0x10);
static_assert(offsetof(aiMap, CopCount) == sizeof(asNode) + 0x2E && sizeof(aiMap::CopPaths) == 12);
"""


_ROADS = r"""
namespace
{
// aiIntersection::CreateRoadMap orders incoming and outgoing roads by
// bearing. Visit each slot once excluding our approach, wrapping either way.
class RoadChoices
{
    aiIntersection* junction;
    i32 size, slot, direction, remaining;

public:
    RoadChoices(aiPath* current, i32 step)
        : junction(current ? current->Sink : nullptr),
          size(junction ? junction->NumSinkPaths + junction->NumSourcePaths : 0),
          slot(current ? current->EdgeIndex : -1), direction(step), remaining(size - 1)
    {
        if (!junction || !junction->PathIds || junction->NumSinkPaths < 0 || junction->NumSourcePaths < 0 ||
            slot < 0 || slot >= size)
            remaining = 0;
    }

    aiPath* Next()
    {
        while (remaining > 0)
        {
            --remaining;
            slot += direction;
            if (slot < 0)
                slot += size;
            else if (slot == size)
                slot = 0;
            const i32 id = junction->PathIds[slot];
            if (id < 0 || id >= 9990 || id >= AIMAP.NumPaths || !AIMAP.Paths)
                continue;
            aiPath* road = junction->Path(slot);
            if (road && road->Sink != junction && road->NumLanes > 0)
                return road;
        }
        return nullptr;
    }
};

bool ValidLane(const aiRailSet* rail)
{
    return rail && rail->CurLink && rail->CurLane >= 0 && rail->CurLane < rail->CurLink->NumLanes;
}

// Mirror x87's extended intermediate dot products. The vector difference
// was rounded to f32 in a local before either projection.
double RoadProjection(const Vector3& axis, const Vector3& delta)
{
    return double(axis.x) * delta.x + double(axis.y) * delta.y + double(axis.z) * delta.z;
}

bool LateralGap(const aiRailSet& rail, const aiPath& road, i32 lane, double& result)
{
    const auto& current = *rail.CurLink;
    if (lane < 0 || lane >= road.NumLanes || current.VertexCount < 2 || road.VertexCount < 2 ||
        !current.LaneVertices || !current.VertXDirs || !road.LaneVertices)
        return false;
    const i32 end = current.VertexCount - 2;
    const Vector3& from = current.LaneVertices[rail.CurLane * current.VertexCount + end];
    const Vector3& to = road.LaneVertices[lane * road.VertexCount + 1];
    result = RoadProjection(current.VertXDirs[end], to - from);
    return true;
}

// game.asm 66474-66985. The second search tests only the next unblocked
// road for the lateral threshold. A rejected candidate ends that search.
i32 ChooseSideLink(aiRailSet* rail, bool left)
{
    if (!ValidLane(rail))
        return 0;
    RoadChoices roads(rail->CurLink, left ? -1 : 1);
    aiPath* options[2] {};
    i32 count = 0;
    while (aiPath* road = roads.Next())
    {
        if (road->IsBlocked)
            continue;
        if (!count)
        {
            if (road == rail->CurLink->OncomingPath || road->HasBridge)
                continue;
            options[count++] = road;
            continue;
        }
        double gap;
        const i32 lane = left ? rail->CurLane : road->NumLanes - 1;
        if (!road->HasBridge && LateralGap(*rail, *road, lane, gap) && (left ? gap > -2.0 : gap < 0.0))
            options[count++] = road;
        break;
    }
    rail->NextLane = 0;
    if (!count)
    {
        rail->NextLink = nullptr;
        if (left)
            Warningf("NextLink has been set to NULL, ChooseNextLeftStraightLink");
        else
            Warningf("NextLink has been set to NULL, ChooseNextRightStraightLink");
        return 0;
    }
    // frand() is a 15-bit integer scaled by 1/32768. Consume one draw
    // even for a single route, as other AI decisions share its sequence.
    rail->NextLink = options[static_cast<i32>(frand() * count)];
    if (!left)
        rail->NextLane = rail->NextLink->NumLanes - 1;
    return 1;
}

i32 FreewayFallback(aiMap& map, aiRailSet* rail)
{
    if (rail->CurLane == 0)
        return map.ChooseNextLeftStraightLink(rail);
    if (rail->CurLane == rail->CurLink->NumLanes - 1)
        return map.ChooseNextRightStraightLink(rail);
    return map.ChooseNextStraightLink(rail);
}
}

i32 aiMap::ChooseNextLeftStraightLink(aiRailSet* rail)
{
    return ChooseSideLink(rail, true);
}

i32 aiMap::ChooseNextRightStraightLink(aiRailSet* rail)
{
    return ChooseSideLink(rail, false);
}

// game.asm 66988-67305. Compare every wide road without the original
// eight-element stack array. A tie keeps the earliest clockwise exit.
i32 aiMap::ChooseNextStraightLink(aiRailSet* rail)
{
    if (!ValidLane(rail))
        return 0;
    RoadChoices roads(rail->CurLink, 1);
    aiPath* fallback = nullptr;
    aiPath* best = nullptr;
    f32 distance = 999999.0f;
    while (aiPath* road = roads.Next())
    {
        if (road == rail->CurLink->OncomingPath || road->IsBlocked || road->HasBridge)
            continue;
        if (!fallback)
            fallback = road;
        if (road->NumLanes < 3 || rail->CurLane >= road->NumLanes)
            continue;
        if (!best)
            best = road;
        double gap;
        if (LateralGap(*rail, *road, road->NumLanes - 1, gap) && std::fabs(gap) < distance)
        {
            distance = static_cast<f32>(std::fabs(gap));
            best = road;
        }
    }
    if (!fallback)
        return 0;
    rail->NextLink = best ? best : fallback;
    rail->NextLane = best ? rail->CurLane : 0;
    return 1;
}

// game.asm 67308-67628. A four-lane continuation takes priority even
// where an ordinary turn would exclude a bridge or blocked road.
i32 aiMap::ChooseNextFreewayLink(aiRailSet* rail)
{
    if (!ValidLane(rail))
        return 0;
    RoadChoices roads(rail->CurLink, 1);
    while (aiPath* road = roads.Next())
    {
        if (road->NumLanes == 4 && road != rail->CurLink->OncomingPath)
        {
            rail->NextLink = road;
            rail->NextLane = rail->CurLane;
            return 1;
        }
    }
    return FreewayFallback(*this, rail);
}

i32 aiMap::ChooseNextRightStraightFreewayLink(aiRailSet* rail)
{
    if (!ValidLane(rail))
        return 0;
    if (static_cast<i32>(frand() * 2.0f) == 1)
        return ChooseNextFreewayLink(rail);
    RoadChoices roads(rail->CurLink, 1);
    while (aiPath* road = roads.Next())
    {
        if (road != rail->CurLink->OncomingPath && !road->IsBlocked)
        {
            rail->NextLink = road;
            rail->NextLane = road->NumLanes - 1;
            return 1;
        }
    }
    return FreewayFallback(*this, rail);
}

// game.asm 68639-68678. No start road may be reused by a second cop.
i32 aiMap::GoodRoadForCopStartPos(i32 id)
{
    for (i32 i = 0; i < CopCount && i < 6; ++i)
        if (CopPaths[i] == id)
            return 0;
    return 1;
}

// game.asm 110125-110311 uses the active pair on the rail, not the
// two nominal arguments. A short or incomplete road has no turn basis.
i32 aiRailSet::SolveTurnType(aiPath*, aiPath*)
{
    if (!CurLink || !NextLink || CurLink->VertexCount < 2 || NextLink->VertexCount < 3 ||
        !CurLink->VertXDirs || !CurLink->VertZDirs || !NextLink->CenterVerts)
        return 3;
    const Vector3 delta = NextLink->CenterVerts[2] - NextLink->CenterVerts[1];
    const i32 end = CurLink->VertexCount - 2;
    const f32 lateral = static_cast<f32>(RoadProjection(-CurLink->VertXDirs[end], delta));
    const double forward = RoadProjection(-CurLink->VertZDirs[end], delta);
    const double angle = std::atan2(double(lateral), forward);
    if (angle > 0.5)
        return 0;
    return angle < -0.5 ? 1 : 3;
}
"""
