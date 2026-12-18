"""Private Open1560 route following and opponent collision control."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 waypoint assembly")
    return _SOURCE


_SOURCE = r"""
#include "mmai/aiGoalFollowWayPts.h"
#include "mmai/aiIntersection.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiRailSet.h"
#include "mmai/aiVehicleOpponent.h"
#include "mmai/aiVehicleSpline.h"
#include "mmcar/car.h"
#include "mmcity/cullcity.h"
#include "stream/fsystem.h"
#include "stream/stream.h"
#include <cstdlib>
#include <cstring>
#include <string>
#include "mmcityinfo/state.h"
#include <algorithm>
#include <cmath>

// game.asm:127958-128043. Reacquire the first matching intermediate
// waypoint without moving a car already between the two final links.
void aiGoalFollowWayPts::Reset()
{
    Steering = 0;
    DamageState = 0;
    auto& sim = Car->Sim;
    sim.Steering = 0;
    sim.Engine.Throttle = 0;
    sim.Brakes = 0;
    Stuck.State = CAR_NOT_STUCK;
    sim.Stuck.Impacted = false;
    sim.Stuck.State = CAR_NOT_STUCK;
    if (sim.Trans.GetCurrentGear() == -1)
        sim.Trans.CurrentGear = sim.Trans.CurrentGear ? 0 : 2;

    for (i16 index = 1; index < NumWayPts; ++index)
    {
        if (Rail->CurLink->Sink->Id == GetWayPtId(index))
        {
            WayPtIdx = index;
            break;
        }
    }
}

// game.asm:128046-128195. The vehicle matrix's third axis points backward.
// The bounds are strict, so the current vehicle never qualifies.
aiVehicleOpponent* aiGoalFollowWayPts::DetectOpponentCollision()
{
    const auto& matrix = Car->Sim.ICS.Matrix;
    f32 nearest = 9999999.0f;
    i32 chosen = -1;
    for (i32 i = 0; i < AIMAP.NumOpponents; ++i)
    {
        const auto& pos = AIMAP.Opponent(i)->Car.Sim.ICS.Matrix.m3;
        const f32 distance = matrix.m3.Dist2(pos);
        if (distance < 400.0f)
        {
            const Vector3 delta = matrix.m3 - AIMAP.Opponent(i)->Car.Sim.ICS.Matrix.m3;
            const f32 side = delta ^ matrix.m0;
            if ((delta ^ matrix.m2) > 0 && distance < nearest &&
                -Rail->LSideDist - 1.5f < side && side < Rail->RSideDist + 1.5f)
            {
                chosen = i;
                nearest = distance;
            }
        }
    }
    return chosen >= 0 ? AIMAP.Opponent(chosen) : nullptr;
}

// game.asm:128585-128766. The supplied end link has five sections.
void aiGoalFollowWayPts::PlanRoute()
{
    if (CurMapCompType == 2 && CurMapCompIdx == GetWayPtId(WayPtIdx))
    {
        if (++WayPtIdx == NumWayPts - 1)
        {
            Rail->NextLink = NLastLink;
            if (MMSTATE.NumLaps > CurLap)
            {
                WayPtIdx = 1;
                ++CurLap;
            }
        }
    }

    if (WayPtIdx == NumWayPts - 1)
    {
        Rail->CurLink = LastLink;
        Rail->NextLink = NLastLink;
        CurRdVertIdx = 5;
        const auto* finish = AIMAP.Intersection(GetWayPtId(WayPtIdx));
        const f32 distance = Car->Sim.ICS.Matrix.m3.Dist(finish->Pos);
        Rail->RoadDist = LastLink->CenterLength(0, 5) - distance;
        if (distance < 10.0f)
        {
            *IsFinished = true;
            *IsStopped = true;
        }
        return;
    }

    switch (CurMapCompType)
    {
        case 0: LocateWayPtFromRoad(Rail->CurLink, &Rail->CurLink, &Rail->NextLink); break;
        case 1: LocateWayPtFromRoad(AIMAP.Path(CurMapCompIdx), &Rail->CurLink, &Rail->NextLink); break;
        case 2: LocateWayPtFromInt(AIMAP.Intersection(CurMapCompIdx), &Rail->NextLink); break;
    }
}

// game.asm:129352-129451.
i32 aiGoalFollowWayPts::LocateWayPtFromInt(aiIntersection* intersection, aiPath** next)
{
    for (i32 i = 0; i < intersection->NumSinkPaths; ++i)
    {
        if (intersection->SinkPath(i)->Sink->Id == GetWayPtId(WayPtIdx))
        {
            *next = intersection->SinkPath(i);
            return 1;
        }
    }
    Displayf("ERROR: I'm Lost!!");
    return 0;
}

// game.asm:128198-128582.
void aiGoalFollowWayPts::AvoidOpponentCollision(aiVehicleOpponent* opponent)
{
    auto& own = Car->Sim.ICS.Matrix;
    const auto& other = opponent->Car.Sim.ICS.Matrix;
    const Vector3 delta = own.m3 - other.m3;
    const aiRailSet& otherRail = opponent->RailSet;
    if (opponent->Car.Sim.Speed >= 10.0f && (own.m2 ^ other.m2) < 0)
    {
        const Vector3 center = *Rail->CurLink->CenterVertice(CurRdVertIdx);
        const Vector3 axis = -*Rail->CurLink->VertXDir(CurRdVertIdx);
        const f32 theirSide = (other.m3 - center) ^ axis;
        const f32 ourSide = (own.m3 - center) ^ axis;
        const f32 gap = (Rail->FrontBumperDist + Rail->BackBumperDist) * 0.5f +
                        (otherRail.BackBumperDist + otherRail.FrontBumperDist) * 0.5f;
        Offset = ourSide > theirSide ? theirSide + gap : theirSide - gap;
    }
    else if ((delta ^ other.m0) < 0)
        Offset = opponent->WayPts->DistToSide - (otherRail.LSideDist + Rail->RSideDist + 0.5f);
    else
        Offset = opponent->WayPts->DistToSide + otherRail.RSideDist + Rail->LSideDist + 0.5f;

    Brakes = 0;
    Throttle = 0.9f;
    State = i16(Rail->CalcCopRailPosition(TargetPt, own.m3, Rail->RoadDist + (delta ^ own.m2), Offset));
    TargetPt.y = own.m3.y;
}

// game.asm:128769-129349. When the current road is reversed, the authored
// routine also recomputes the longitudinal position and lateral distance.
i32 aiGoalFollowWayPts::LocateWayPtFromRoad(aiPath* road, aiPath** current, aiPath** next)
{
    auto connect = [&](i16 destination) {
        auto* from = AIMAP.Intersection(GetWayPtId(WayPtIdx));
        auto* to = AIMAP.Intersection(GetWayPtId(destination));
        *next = DetRdSegBetweenInts(from, to);
    };
    auto reverse = [&] {
        *current = road->OncomingPath;
    };
    if (road->Sink->Id == GetWayPtId(WayPtIdx))
    {
        *current = road;
        const bool lap = WayPtIdx == NumWayPts - 2 && CurLap < MMSTATE.NumLaps;
        connect(lap ? 1 : i16(WayPtIdx + 1));
        if ((*current)->OncomingPath != *next)
            return 1;
        ++WayPtIdx;
        reverse();
        connect(i16(WayPtIdx + 1));
    }
    else if (road->Source->Id == GetWayPtId(WayPtIdx))
    {
        reverse();
        connect(i16(WayPtIdx + 1));
    }
    else
    {
        for (i32 i = 0; i < road->Sink->NumSinkPaths; ++i)
        {
            if (road->Sink->SinkPath(i)->Sink->Id == GetWayPtId(WayPtIdx))
            {
                *current = road;
                *next = road->Sink->SinkPath(i);
                return 1;
            }
        }
        i32 index = 0;
        while (index < road->Source->NumSinkPaths &&
               road->Source->SinkPath(index)->Sink->Id != GetWayPtId(WayPtIdx))
            ++index;
        if (index >= road->Source->NumSinkPaths)
        {
            Displayf("ERROR: I'm Lost!!");
            return 0;
        }
        reverse();
        *next = road->Source->SinkPath(index);
    }
    (*current)->RoadDistance(Car->Sim.ICS.Matrix.m3, &CurRdVertIdx, &Rail->RoadDist, 0, &DistToSide);
    return 1;
}

// game.asm:130735-130889. Only strict edge crossings extend a range.
// Touching or contained ranges still occupy a slot in the original table.
void aiGoalFollowWayPts::AddToBlockedRange(f32 low, f32 high, f32 distance)
{
    const bool close = distance < 35.0f;
    auto& count = close ? NumCloseObstacles : NumFarObstacles;
    auto* ranges = close ? NearObstacles : FarObstacles;
    bool extended = false;
    for (i32 i = 0; i < count; ++i)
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
    if (!extended && count < 12)
    {
        ranges[count][0] = low;
        ranges[count][1] = high;
        ++count;
    }
}

// game.asm:132578-132601.
void aiGoalFollowWayPts::SolveTargetPoint()
{
    CalcSpeed();
    auto& position = Car->Sim.ICS.Matrix.m3;
    State = i16(Rail->CalcCopRailPosition(TargetPt, position, TargetPtOffset + Rail->RoadDist, DistToSide));
    TargetPt.y = position.y;
}

// game.asm:129540-129738,130892-131073. Resolve the angle into the next
// road in the frame of the penultimate vertex of the current road.
namespace {
f32 routeTurnAngle(aiPath* from, aiPath* to)
{
    const i32 vertex = from->VertexCount - 2;
    const Vector3 direction = *to->CenterVertice(2) - *to->CenterVertice(1);
    const f32 x = direction ^ -*from->VertXDir(vertex);
    const f32 z = direction ^ -*from->VertZDir(vertex);
    return std::atan2(x, z);
}

f32 routeLaneEdge(const aiPath* road)
{
    return road->LaneLengths[road->NumLanes * 2 - 1];
}
}

// game.asm:129540-130732.
i32 aiGoalFollowWayPts::DetectCollision(i32* collision)
{
    const i32 railState = Rail->CalcRailState(Rail->RoadDist);
    const f32 length = Rail->CalcRailLength();
    auto* road = Rail->CurLink;
    auto* next = Rail->NextLink;
    const i32 end = road->VertexCount - 2;
    const f32 angle = routeTurnAngle(Rail->CurLink, Rail->NextLink);
    NumFarObstacles = NumCloseObstacles = 0;
    *collision = 0;
    const f32 left = DistToSide - Rail->LSideDist - 0.5f;
    const f32 right = DistToSide + Rail->RSideDist + 0.5f;
    auto scan = [&](aiPath* section, f32 start) {
        auto lane = [&](aiPath* path, i32 index, bool oncoming) {
            auto* car = oncoming ? path->Splines[index] : path->Vehicles[index];
            for (i32 i = 0; i < path->NumVehicles[index] && car; ++i, car = oncoming ? car->Prev[index] : car->Next[index])
            {
                f32 along, side, low, high;
                section->AmbientCenterDistance(car, &along, &side, &low, &high);
                const f32 distance = (along + start) - Rail->RoadDist;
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
        if (section->OncomingPath != section)
            for (i32 n = section->OncomingPath->NumLanes - 1; n >= 0; --n)
                lane(section->OncomingPath, n, true);
        for (i32 n = 0; n < section->NumLanes; ++n)
            lane(section, n, false);
    };

    if (railState == 1)
        scan(road, 0);
    if (angle > -0.65f && angle < 0.65f)
        scan(next, length);

    if (*collision)
    {
        const i32 count = *collision == 1 ? NumCloseObstacles : NumFarObstacles;
        auto* ranges = *collision == 1 ? NearObstacles : FarObstacles;
        // Both original loops stop before the final range.
        for (i32 i = 0; i < count - 2; ++i)
            for (i32 j = i + 1; j < count - 1; ++j)
                if (ranges[j][0] < ranges[i][0])
                {
                    std::swap(ranges[i][0], ranges[j][0]);
                    std::swap(ranges[i][1], ranges[j][1]);
                }
    }

    Rail->TurnCenterPtOffset = 0;
    if (angle > 0.65f)
    {
        const f32 center = road->CenterLength(1, end);
        auto adjust = [&](aiPath* path, i32 lane, bool oncoming) {
            auto* car = path->Splines[lane];
            for (i32 i = 0; i < path->NumVehicles[lane] && car; ++i, car = car->Next[lane])
            {
                f32 along, side, low, high;
                road->AmbientCenterDistance(car, &along, &side, &low, &high);
                const bool blocks = oncoming ?
                    Rail->RoadDist + 2.0f < along && center - 25.0f < along && DistToSide < side :
                    along < center && center - 15.0f < along;
                if (blocks)
                {
                    Rail->TurnCenterPtOffset = routeLaneEdge(road) - (side - car->RailSet.LSideDist);
                    break;
                }
            }
        };
        for (i32 n = road->NumLanes - 1; n >= 0; --n)
            adjust(road, n, false);
        for (i32 n = 0; n < road->OncomingPath->NumLanes; ++n)
            adjust(road->OncomingPath, n, true);
    }
    else if (angle < -0.65f && next->OncomingPath != next)
    {
        if (next->NumLanes == 4)
            Rail->TurnCenterPtOffset = next->LaneLengths[7];
        else
        {
            auto* opposite = next->OncomingPath;
            for (i32 n = opposite->NumLanes - 1; n >= 0; --n)
            {
                auto* car = opposite->Splines[n];
                for (i32 i = 0; i < opposite->NumVehicles[n] && car; ++i, car = car->Next[n])
                {
                    const f32 center = next->CenterLength(1, next->VertexCount - 2);
                    f32 along, side, low, high;
                    opposite->AmbientCenterDistance(car, &along, &side, &low, &high);
                    if (along >= center)
                        continue;
                    if (center - 15.0f < along)
                        Rail->TurnCenterPtOffset = side - car->RailSet.LSideDist - routeLaneEdge(next);
                    break;
                }
            }
        }
    }
    return *collision != 0;
}

// game.asm:130892-131398.
void aiGoalFollowWayPts::AvoidCollision(i32 collision)
{
    const i32 railState = Rail->CalcRailState(Rail->RoadDist);
    const f32 angle = routeTurnAngle(Rail->CurLink, Rail->NextLink);
    if (railState != 1 && (angle <= -0.65f || angle >= 0.65f))
    {
        SolveTargetPoint();
        return;
    }

    const f32 clearance = Rail->RSideDist + Rail->LSideDist + 2.0f;
    f32 lower = DistToSide, upper = DistToSide;
    if (collision == 1 || !NumCloseObstacles)
    {
        const bool close = collision == 1;
        const i32 count = close ? NumCloseObstacles : NumFarObstacles;
        const auto* ranges = close ? NearObstacles : FarObstacles;
        f32 choices[13];
        const f32 margin = clearance * 0.5f + (close ? 1.0f : 0.0f);
        choices[0] = ranges[0][0] - margin;
        i32 used = 1;
        for (i32 i = 1; i < count; ++i)
        {
            const f32 gap = ranges[i][0] - ranges[i-1][1];
            if (gap > clearance)
                choices[used++] = ranges[i-1][1] + gap * 0.5f;
        }
        choices[used++] = ranges[count-1][1] + margin;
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

    const f32 edge = routeLaneEdge(Rail->CurLink);
    const bool divided = Rail->CurLink->IsDivided && lower < 0;
    const bool preferLower = upper - DistToSide > DistToSide - lower;
    const bool takeLower = preferLower ? (lower > -edge && !divided) : (upper >= edge && !divided);
    Rail->CalcCopRailPosition(TargetPt, Car->Sim.ICS.Matrix.m3,
        TargetPtOffset + Rail->RoadDist, takeLower ? lower : upper);
    CalcSpeed();
}

// game.asm:70254-70891. The auxiliary race links are centerline-only,
// with a duplicate right boundary for the sidewalk row.
void aiPath::AddPathVerts(Vector3* points, i32 count)
{
    if (!points || VertexCount || count < 4 || count > INT16_MAX)
        return;
    VertexCount = i16(count);
    NumLanes = NumSidewalks = 1;
    IntersectionType = 3;
    HasBridge = IsDivided = IsFlat = IsAlley = 0;
    VertXDirs = new Vector3[count] {};
    Normals = new Vector3[count];
    VertZDirs = new Vector3[count] {};
    Boundaries = new Vector3[count * 2];
    LBoundaries = new Vector3[count];
    SubSectionOffsets = new f32[count] {};
    CenterOffsets = new f32[count] {};
    CenterVerts = new Vector3[count];
    SubSectionDirs = new Vector3[count] {};
    RoadLength = 10.0f;
    LaneWidths[0] = LaneWidths[1] = 7.0f;
    for (i32 i = 0; i < count; ++i)
    {
        CenterVerts[i] = points[i];
        Normals[i] = {0,1,0};
    }
    auto direction = [](Vector3 v) {
        return v * v.InvMag();
    };
    const i32 last = count - 1;
    for (i32 i = 2; i < last; ++i)
        VertZDirs[i] = direction(CenterVerts[i-1] - CenterVerts[i]);
    VertZDirs[1] = VertZDirs[2];
    for (i32 i = 1; i < last; ++i)
        VertXDirs[i].Cross(VertZDirs[i], Normals[i]);
    VertXDirs[last] = VertXDirs[last-1];
    for (i32 i = 2; i < last; ++i)
        SubSectionDirs[i] = direction(CenterVerts[i+1] - CenterVerts[i-1]);
    Boundaries[0] = Boundaries[count] = LBoundaries[0] = CenterVerts[0];
    Boundaries[last] = Boundaries[count+last] = LBoundaries[last] = CenterVerts[last];
    for (i32 i = 1; i < last; ++i)
    {
        const Vector3 extent = VertXDirs[i] * RoadLength;
        Boundaries[i] = Boundaries[count+i] = CenterVerts[i] - extent;
        LBoundaries[i] = CenterVerts[i] + extent;
    }
    OncomingPath = this;
    IsBlocked = IsAlwaysBlocked = IsPedBlocked = 1;
    for (i32 i = 1; i < count; ++i)
        CenterOffsets[i] = SubSectionOffsets[i] = SubSectionOffsets[i-1] + CenterVerts[i].Dist(CenterVerts[i-1]);
    LaneLengths[0] = 0;
    LaneLengths[1] = RoadLength;
}

// game.asm:126727-127529. Path rows contain x,y,z and optional race fields.
// The first and final points are off-network. Extend the finish line by
// one additional quarter of the final approach to give the car a runout.
aiGoalFollowWayPts::aiGoalFollowWayPts(char* pathfile, aiRailSet* railset, aiVehicleOpponent* opponent,
    b16* backup, b16* finished, b16* stopped, aconst char* race, f32 maxThrottle)
    : aiGoalFollowWayPts()
{
    Rail = railset;
    BackingUp = backup;
    IsFinished = finished;
    IsStopped = stopped;
    Vehicle = opponent;
    Car = &Vehicle->Car;
    Car->Sim.Engine.field_60 = MaxThrottle = maxThrottle;
    NumWayPts = 0;
    const auto folder = std::string("race\\") + race;
    char name[128];
    if (!FindFile(pathfile, folder.c_str(), nullptr, 0, name, sizeof(name)))
        return;
    Stuck.Init(&Car->Sim);
    Car->Sim.Stuck.RotAmount = 0;
    auto file = arts_fopen(name, "r");
    char line[128];
    if (!file || !file->Gets(line, sizeof(line)))
        return;
    while (file->Gets(line, sizeof(line)))
    {
        if (NumWayPts == INT16_MAX)
            return;
        ++NumWayPts;
    }
    if (NumWayPts < 3)
        return;
    WayPtIds = new i16[NumWayPts + 1] {};
    file->Seek(0);
    file->Gets(line, sizeof(line));
    auto read = [&](Vector3& point) {
        if (!file->Gets(line, sizeof(line)))
            return false;
        char* token = line;
        for (auto* component : {&point.x, &point.y, &point.z})
        {
            char* end;
            *component = f32(std::strtod(token, &end));
            if (end == token || !std::isfinite(*component))
                return false;
            if (component != &point.z)
            {
                token = std::strchr(end, ',');
                if (!token) return false;
                ++token;
            }
        }
        return true;
    };
    auto makeLink = [](i32 id, Vector3 start, Vector3 end) {
        const Vector3 span = end - start;
        Vector3 points[] = {start, start + span * 0.2f, start + span * 0.3f,
                            start + span * 0.7f, start + span * 0.8f, end};
        auto* link = new aiPath(id);
        link->AddPathVerts(points, 6);
        return link;
    };

    Vector3 start, second;
    if (!read(start)) return;
    const auto resume = file->Tell();
    if (!read(second)) return;
    file->Seek(resume);
    StartLink = makeLink(0x2706, start, second);
    i16 type = 0, room = 0;
    StartLink->Sink = AIMAP.Intersection(AIMAP.MapComponent(second, &type, &room, -1));

    for (i32 i = 1; i < NumWayPts - 1; ++i)
    {
        Vector3 point;
        if (!read(point)) return;
        auto* cell = CullCity()->RenderWeb.GetStartCell(point, nullptr, nullptr);
        if (!cell)
        {
            Displayf("ERROR: Point - %d, Is not in a cull room.", i);
            return;
        }
        i32 path = 0;
        for (; path < cell->NumPtlPaths; ++path)
        {
            if (cell->PtlPaths[path]->Type == 2)
            {
                WayPtIds[i] = i16(cell->PtlPaths[path]->PathId);
                break;
            }
            Displayf("ERROR: Point - %d, Is not a intersection.", i);
        }
        if (path == cell->NumPtlPaths) return;
    }

    Vector3 finish;
    if (!read(finish)) return;
    auto* from = AIMAP.Intersection(WayPtIds[NumWayPts-2]);
    const Vector3 origin = from->Pos;
    LastLink = makeLink(0x2708, origin, finish);
    auto* end = AIMAP.AddIntersection(&finish);
    end->Pos = finish;
    LastLink->Sink = end;
    from->AddSinkPath(LastLink);
    from->CreateRoadMap();
    end->AddSourcePath(LastLink);
    end->CreateRoadMap();
    WayPtIds[NumWayPts-1] = end->Id;

    Vector3 runout = origin + (finish - origin) * 1.25f;
    NLastLink = makeLink(0x2709, finish, runout);
    end->AddSinkPath(NLastLink);
    end->CreateRoadMap();
    auto* after = AIMAP.AddIntersection(&runout);
    after->Pos = runout;
    NLastLink->Sink = after;
    after->AddSourcePath(NLastLink);
    after->CreateRoadMap();
    WayPtIds[NumWayPts] = after->Id;
    file.reset();

    for (i32 i = 1; i < NumWayPts - 1; ++i)
    {
        auto* first = AIMAP.Intersection(WayPtIds[i]);
        auto* secondNode = AIMAP.Intersection(WayPtIds[i+1]);
        if (!DetRdSegBetweenInts(first, secondNode))
            Quitf("ERROR: No road between intersections %d and %d", i, i+1);
    }
}

// game.asm:131401-132575. On a shallow approach, examine the following
// intersection as well. The original allows less speed entering an alley.
void aiGoalFollowWayPts::CalcSpeed()
{
    aiPath* from = Rail->CurLink;
    aiPath* to = Rail->NextLink;
    f32 angle = routeTurnAngle(from, to);
    Brakes = 0;
    Throttle = MaxThrottle;
    const bool lookAhead = std::abs(angle) <= 0.5f;
    if (lookAhead)
    {
        if (WayPtIdx >= NumWayPts - 1)
            return;
        const i16 first = i16(WayPtIdx + (from->Sink->Id == GetWayPtId(WayPtIdx) ? 1 : 0));
        auto* a = AIMAP.Intersection(GetWayPtId(first));
        auto* b = AIMAP.Intersection(GetWayPtId(i16(first + 1)));
        from = to;
        to = DetRdSegBetweenInts(a, b);
        if (!to)
            return;
        angle = routeTurnAngle(from, to);
        if (std::abs(angle) <= 0.5f)
            return;
    }

    const i32 sign = angle < 0 ? -1 : 1;
    f32 room = routeLaneEdge(from) - sign * DistToSide;
    if (!lookAhead && sign == 1)
        room -= Rail->TurnCenterPtOffset;
    const f32 half = std::abs(3.14f - std::abs(angle)) * 0.5f;
    const f32 radius = std::max(0.5f, room) / (1.0f - std::sin(half));
    const f32 acceleration = 23.76f;
    f32 limit = std::sqrt(radius * acceleration);
    const bool alley = !lookAhead && to->IsAlley;
    if (alley)
        limit *= 0.5f;
    const f32 tangent = std::cos(half) * radius;

    Vector3 turn;
    Rail->CalcTurnIntersection(turn, sign, from, to);
    const i32 end = from->VertexCount - 2;
    const f32 projection = (turn - *from->CenterVertice(end)) ^ -*from->VertZDir(end);
    f32 length;
    if (lookAhead)
    {
        aiPath* current = Rail->CurLink;
        const i32 last = current->VertexCount - 2;
        const f32 join = (*current->CenterVertice(last) - *from->CenterVertice(1)) ^ *from->VertZDir(1);
        length = current->CenterLength(1, last) + from->CenterLength(1, end) + join;
    }
    else
        length = from->CenterLength(1, end);

    auto& sim = Car->Sim;
    if (sim.Speed <= limit)
        return;
    const f32 seconds = (length + projection - tangent - Rail->RoadDist) / sim.Speed;
    const f32 brake = (sim.Speed - limit) / (seconds * acceleration);
    if (brake > 0.7f)
    {
        Throttle = 0;
        Brakes = std::min(brake, 1.0f);
        sim.ICS.AngularMomentum *= 0.85f;
        if (alley)
            sim.ICS.LinearMomentum *= 0.97f;
    }
}
"""
