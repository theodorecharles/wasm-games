"""Open1560 police chase route selection and the local pursuit end transition."""

from hashlib import sha256


_ASSEMBLY = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != _ASSEMBLY:
        raise ValueError("Expected pinned Open1560 game.asm for chase routing")
    return _HEADERS + _ROUTE


_HEADERS = r"""// Translated from supplied GPL-3.0 Open1560 game.asm.
#include "mmai/aiGoalChase.h"
#include "mmai/aiIntersection.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiPoliceForce.h"
#include "mmai/aiVehiclePolice.h"
#include "mmcar/policecaraudio.h"
#include <cstddef>

static_assert(offsetof(aiGoalChase, PerpMapCompIdx) == offsetof(aiGoalChase, TargetPos) + 8);
static_assert(offsetof(aiGoalChase, CurMapCompIdx) == offsetof(aiGoalChase, TargetPos) + 0x18);
static_assert(offsetof(aiGoalChase, StartedChase) == offsetof(aiGoalChase, TargetPos) + 0x3E);
static_assert(offsetof(aiVehicleSpline, State) == 0xC2 && offsetof(aiVehicleSpline, LastState) == 0xC4);
static_assert(offsetof(mmPoliceCarAudio, SirenFading) == sizeof(mmOpponentCarAudio) + 0x2E);
"""


_ROUTE = r"""
// game.asm 83595-83633. Only the owner's audio calls belong here.
void aiVehiclePolice::PerpEscapes(u8 explosion)
{
    if (auto* audio = Car.Sim.PoliceCarAudio)
    {
        if (explosion)
            audio->PlayExplosion();
        else
            audio->SirenFading = 1;
        audio->StopSiren();
    }
    if (AIMAP.PoliceForce)
        AIMAP.PoliceForce->UnRegisterCop(&Car, TargetCar);
    LastState = State;
    State = 0;
    StopId = true;
}

// game.asm 120280-120339.
i32 aiGoalChase::PlanRoute()
{
    if (!RailSet)
        return 0;
    switch (CurMapCompType)
    {
        case 0:
            return 1;
        case 1:
            if (AIMAP.Paths && CurMapCompIdx >= 0 && CurMapCompIdx < AIMAP.NumPaths &&
                LocatePerpFromRoad(AIMAP.Path(CurMapCompIdx), &RailSet->CurLink, &RailSet->NextLink))
                return 1;
            break;
        case 2:
            if (AIMAP.Intersections && CurMapCompIdx >= 0 && CurMapCompIdx < AIMAP.NumIntersections &&
                LocatePerpFromInt(AIMAP.Intersection(CurMapCompIdx), &RailSet->NextLink))
                return 1;
            break;
        default:
            Displayf("ERROR: Unknown Map Component Type.");
            return 1;
    }
    if (PoliceVehicle)
        PoliceVehicle->PerpEscapes(0);
    StartedChase = false;
    return 0;
}

namespace
{
aiPath* ChaseExit(aiIntersection* junction, bool incoming, i32 slot)
{
    if (incoming)
        return junction->SourcePaths ? junction->SourcePath(slot) : nullptr;
    return junction->SinkPaths ? junction->SinkPath(slot) : nullptr;
}

aiPath* PredictChaseExit(i16 intersection, mmCar** target)
{
    if (!target || !*target || !AIMAP.Intersections || intersection < 0 || intersection >= AIMAP.NumIntersections)
        return nullptr;
    auto* junction = AIMAP.Intersection(intersection);
    if (!junction || !junction->SinkPaths)
        return nullptr;
    return AIMAP.PredictIntersectionPath(intersection, (*target)->Sim.ICS.Matrix);
}
}

// game.asm 120342-121158.
i32 aiGoalChase::LocatePerpFromRoad(aiPath* road, aiPath** current, aiPath** next)
{
    if (PerpMapCompType == 0)
        return 1;
    if (!road || !current || !next || !RailSet || !PoliceCar)
        return 0;
    auto* opposite = road->OncomingPath;
    auto project = [&](aiPath* link) {
        link->RoadDistance(PoliceCar->Sim.ICS.Matrix.m3, &CurRdVertIdx, &RailSet->RoadDist, 0, &DistToSide);
    };
    if (PerpMapCompType == 1)
    {
        if (road->Id == PerpMapCompIdx)
        {
            *current = RailSet->RoadDist > PerpRoadDist && opposite ? opposite : road;
            *next = nullptr;
            return 1;
        }
        if (opposite && opposite->Id == PerpMapCompIdx)
        {
            *current = opposite;
            project(*current);
            if (RailSet->RoadDist > PerpRoadDist)
            {
                *current = road;
                project(*current);
            }
            *next = nullptr;
            return 1;
        }
    }
    if (PerpMapCompType == 2)
    {
        if (road->Sink && road->Sink->Id == PerpMapCompIdx)
        {
            *current = road;
            *next = PredictChaseExit(PerpMapCompIdx, TargetCar);
            return 1;
        }
        if (opposite && opposite->Sink && opposite->Sink->Id == PerpMapCompIdx)
        {
            *current = opposite;
            *next = PredictChaseExit(PerpMapCompIdx, TargetCar);
            project(*current);
            return 1;
        }
    }

    // The order is significant. At each depth check both ends' outgoing
    // links before testing either end's incoming links in reverse.
    for (i32 depth = 1; depth <= 3; ++depth)
    {
        for (i32 incoming = 0; incoming <= 1; ++incoming)
        {
            for (i32 reverse = 0; reverse <= 1; ++reverse)
            {
                auto* approach = reverse ? opposite : road;
                auto* junction = approach ? approach->Sink : nullptr;
                if (!junction)
                    continue;
                const i32 count = incoming ? junction->NumSourcePaths : junction->NumSinkPaths;
                for (i32 i = 0; i < count; ++i)
                {
                    auto* link = ChaseExit(junction, incoming, i);
                    if (!FindPerp(1, depth, link))
                        continue;
                    *current = approach;
                    *next = incoming ? link->OncomingPath : link;
                    if (reverse)
                        project(*current);
                    return 1;
                }
            }
        }
    }
    return 0;
}

// game.asm 121161-121487.
i32 aiGoalChase::LocatePerpFromInt(aiIntersection* junction, aiPath** next)
{
    if (PerpMapCompType == 0)
        return 1;
    if (!junction || !next)
        return 0;
    if (PerpMapCompIdx == CurMapCompIdx)
    {
        *next = PredictChaseExit(PerpMapCompIdx, TargetCar);
        return 1;
    }
    for (i32 depth = 1; depth <= 3; ++depth)
    {
        for (i32 incoming = 0; incoming <= 1; ++incoming)
        {
            const i32 count = incoming ? junction->NumSourcePaths : junction->NumSinkPaths;
            for (i32 i = 0; i < count; ++i)
            {
                auto* link = ChaseExit(junction, incoming, i);
                if (!FindPerp(1, depth, link))
                    continue;
                // A direct match on an incoming link leaves the existing
                // next link intact in the original intersection branch.
                if (!incoming || depth > 1)
                    *next = incoming ? link->OncomingPath : link;
                return 1;
            }
        }
    }
    return 0;
}

// game.asm 121490-121656. Both callers search up to three links out.
i32 aiGoalChase::FindPerp(i32 depth, i32 limit, aiPath* road)
{
    if (!road)
        return 0;
    if (PerpMapCompType == 1 && road->Id == PerpMapCompIdx)
        return 1;
    auto* junction = road->Sink;
    if (!junction)
        return 0;
    if (PerpMapCompType == 2 && junction->Id == PerpMapCompIdx)
        return 1;
    if (depth >= limit)
        return 0;
    for (i32 i = 0; i < junction->NumSinkPaths; ++i)
    {
        auto* link = ChaseExit(junction, false, i);
        if (link && link != road->OncomingPath && FindPerp(depth + 1, limit, link))
            return 1;
    }
    for (i32 i = 0; i < junction->NumSourcePaths; ++i)
    {
        auto* link = ChaseExit(junction, true, i);
        if (link && link != road && FindPerp(depth + 1, limit, link))
            return 1;
    }
    return 0;
}
"""


def _police_roster(source: str) -> str:
    # max_cops_ is unsigned. A negative command-line value used to wrap
    # before Reset(), where it became the bound on a fixed 16-slot array.
    for old, new in (
        ("std::min<i16>(PARAM_maxcops.get_or<i16>(3), MaxCops)",
         "std::clamp<i16>(PARAM_maxcops.get_or<i16>(3), 0, MaxCops)"),
        ("b32 aiPoliceForce::RegisterPerp(mmCar* cop, mmCar* perp)\n{",
         "b32 aiPoliceForce::RegisterPerp(mmCar* cop, mmCar* perp)\n{\n"
         "    if (!cop || !perp || max_cops_ == 0)\n        return false;\n"),
        ("        // TODO: Check if already registered?",
         "        if (FindCop(index, cop) >= 0)\n            return true;\n"),
        ("""    cops_[i][j] = cops_[i][--num_cops_[i]];

    if (num_cops_[i] == 0)
        perps_[i] = perps_[--num_perps_];""",
         """    const i32 lastCop = --num_cops_[i];
    cops_[i][j] = cops_[i][lastCop];
    cops_[i][lastCop] = nullptr;

    if (num_cops_[i] == 0)
    {
        // Move the whole last pursuit into the vacant row.
        const i32 last = --num_perps_;
        if (last != i)
        {
            perps_[i] = perps_[last];
            num_cops_[i] = num_cops_[last];
            for (i32 k = 0; k < num_cops_[i]; ++k)
            {
                cops_[i][k] = cops_[last][k];
                cops_[last][k] = nullptr;
            }
        }
        perps_[last] = nullptr;
        num_cops_[last] = 0;
    }"""),
    ):
        if source.count(old) != 1:
            raise ValueError("Unexpected aiPoliceForce roster source")
        source = source.replace(old, new)
    return source


PORTS = {
    "mmai/aiPoliceForce.cpp": ("77ccd56d263c92060cccb3c0a6aecf60b0c163c9103361ed88e9d47a171eca19", _police_roster),
}
