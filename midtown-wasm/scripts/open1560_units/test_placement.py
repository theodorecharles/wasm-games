"""Isolated 32-bit host checks for road projections and vehicle placement. No audio backend."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import placement, startup
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import placement, startup
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class PlacementTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaisesRegex(ValueError, "placement"):
            placement.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned checkout and C++")
    def test_placement(self):
        source = placement.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            ports = {p: startup.PORTS[p] for p in ("mmai/aiPath.h", "mmai/aiMap.h")}
            for path, (digest, transform) in ports.items():
                data = (CODE / path).read_bytes()
                self.assertEqual(sha256(data).hexdigest(), digest)
                target = stage / path
                private = target.with_suffix(".private")
                with private.open("x") as handle:
                    handle.write(transform(data.decode()))
                private.replace(target)
            compiler = ["c++", "-std=c++17", "-m32", "-Wno-invalid-offsetof", "-ffp-contract=off",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem")]
            options = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=25)
            subprocess.run(compiler + ["-x", "c++", "-c", "-", "-o", "placement.o"], input=source, **options)
            bodies = "\n".join(method(source, name) for name in (
                "void mmCarModel::Impact(", "i32 aiMap::MapComponent(",
                "f32 aiPath::CenterLength(", "i32 aiPath::Index(", "i32 aiPath::CenterDistance(",
                "void aiPath::RoadDistance(", "void aiRailSet::CalcTurnIntersection(",
                "f32 crossingDistance(", "void aiPath::AmbientCenterDistance(",
                "aiPath* roadById(", "bool validRoad(", "i32 aiMap::DetermineOppRoadPosInfo(",
                "aiPath* aiMap::PredictIntersectionPath(", "i32 aiMap::DetermineRoadPosInfo(",
                "i32 aiMap::DeterminePerpMapComponent(", "f32 outerLaneEdge(", "f32 roadSide(",
                "void projectTurn(", "void projectOffRoad(", "i32 aiMap::DetermineOppMapComponent(",
                "aiPath* ambientExit(", "aiPath* aiMap::PredictAmbIntersectionPath(",
                "aiPath* aiMap::PredictAmbFreewayIntersectionPath("))
            flags = "\n".join(line for line in (CODE / "mmcar/carmodel.h").read_text().splitlines()
                              if line.startswith("#define CAR_FLAG_"))
            code = flags + "\n" + FIXTURE + bodies + PROBE
            subprocess.run(compiler + ["-x", "c++", "-", "-o", "probe"], input=code, **options)
            subprocess.run(["./probe"], **options)


FIXTURE = r"""
#include "vector7/matrix34.h"
#include <algorithm>
#include <cassert>
#include <cmath>
#include <limits>
struct mmWheel { struct { Vector3 m3; } Matrix; };
struct Sim
{
    mmWheel FrontLeft, FrontRight, BackLeft, BackRight;
    f32 SpeedMPH, CurrentDamage, MaxDamageScaled;
};
struct mmCarModel
{
    Sim* CarSim;
    i32 CarFlags, mask;
    void Impact(Vector3*);
    void EjectWheels(i32 value) { mask = value; }
};
struct aiVehicleSpline
{
    struct { f32 BackBumperDist, FrontBumperDist, LSideDist, RSideDist; } RailSet;
    struct Frame { Vector3 m0, m2, m3; } *Matrix;
};
struct aiPath
{
    i16 NumLanes, NumSidewalks, VertexCount;
    f32 RoadLength;
    f32* CenterOffsets;
    Vector3 *CenterVerts, *LaneVertices, *VertZDirs, *VertXDirs, *Boundaries, *LBoundaries;
    void AmbientCenterDistance(aiVehicleSpline*, f32*, f32*, f32*, f32*);
    aiPath* OncomingPath;
    i16 Id;
    f32 LaneLengths[10];
    f32 LaneWidths[5];
    bool IsAlley, IsDivided, stopped, IsBlocked, HasBridge;
    void StopDestinationSources(bool value) { stopped = value; }
    f32 CenterLength(i32, i32);
    i32 Index(Vector3&);
    i32 CenterDistance(Vector3&, i16*, f32*, f32*);
    void RoadDistance(Vector3&, i16*, f32*, i16, f32*);
    f32 SubSectionLength(i32 i, i32 j) { return CenterOffsets[j] - CenterOffsets[i]; }
};
struct aiRailSet
{
    f32 TurnCenterPtOffset;
    aiPath *CurLink, *NextLink;
    f32 RSideDist;
    void CalcTurnIntersection(Vector3&, i32, aiPath*, aiPath*);
};
struct PtlPath { i32 PathId, Type; };
struct Cell { i32 CellIndex, NumPtlPaths; PtlPath** PtlPaths; };
struct City
{
    struct Web
    {
        Cell* cell;
        Cell* GetStartCell(Vector3&, void*, void*) { return cell; }
    } RenderWeb;
    i16 flags;
    i16 GetRoomFlags(i16 room) { assert(room == 13); return flags; }
} city;
City* CullCity() { return &city; }
f32 Clamp(f32 value, f32 low, f32 high) { return std::clamp(value, low, high); }
struct aiIntersection
{
    i32 NumSinkPaths;
    aiPath** SinkPaths;
    aiPath* SinkPath(i32 index) { return SinkPaths[index]; }
};
struct Player
{
    struct { struct { i32 gear; i32 GetCurrentGear() { return gear; } } Trans; } Sim;
};
struct aiMap
{
    i32 NumPaths;
    aiPath** Paths;
    i32 NumIntersections;
    aiIntersection** Intersections;
    Player* PlayerCar;
    aiPath* Path(i32 i) { return Paths[i]; }
    aiIntersection* Intersection(i32 i) { return Intersections[i]; }
    aiPath* PredictIntersectionPath(i32, Matrix34&);
    aiPath* PredictAmbIntersectionPath(i32, Matrix34&);
    aiPath* PredictAmbFreewayIntersectionPath(i32, Matrix34&);
    i32 DetermineOppRoadPosInfo(Vector3&, Vector3&, aiRailSet*, i16*, f32*, f32*, i32);
    i32 DetermineRoadPosInfo(Matrix34&, aiRailSet*, i16*, f32*, i16*, f32*, i32);
    i32 DeterminePerpMapComponent(Matrix34&, aiRailSet*, i16*, i16*, f32*, f32*, i16*);
    i32 DetermineOppMapComponent(Matrix34&, aiRailSet*, i16*, i16*, f32*, f32*, i16*, f32*, f32, i16, i16);
    i32 MapComponent(Vector3&, i16*, i16*, i16);
};
"""

PROBE = r"""
int main()
{
    Sim sim {};
    sim.FrontLeft.Matrix.m3 = {-1,0,-2};
    sim.FrontRight.Matrix.m3 = {1,0,-2};
    sim.BackLeft.Matrix.m3 = {-1,0,2};
    sim.BackRight.Matrix.m3 = {1,0,2};
    sim.CurrentDamage = 101;
    sim.MaxDamageScaled = 100;
    mmCarModel model {&sim, 0x7e00, 0};
    auto impact = [&](f32 mph, Vector3 point) {
        model.mask = 0;
        sim.SpeedMPH = mph;
        model.Impact(&point);
        return model.mask;
    };
    assert(impact(45, {-1,0,-2}) == 0);
    assert(impact(46, {-1,0,-2}) == 0x200);
    assert(impact(65, {1,0,-2}) == 0x400);
    assert(impact(80, {-1,0,2}) == 0x800);
    assert(impact(81, {1,0,2}) == 0x6e00);
    assert(impact(120, {0,0,0}) == 0x7c00);
    assert(impact(121, {1,0,2}) == 0x7e00);
    model.CarFlags &= ~CAR_FLAG_L_FENDER;
    assert(impact(121, {1,0,2}) == 0);
    model.CarFlags = 0x7e00;
    sim.CurrentDamage = sim.MaxDamageScaled;
    assert(impact(121, {1,0,2}) == 0);

    f32 offsets[] {0, 4, 8, 12, 16};
    Vector3 centers[5], xs[5], zs[5], bounds[10] {}, left[5] {};
    for (i32 i=0; i<5; ++i)
    {
        centers[i] = {0,0,offsets[i]};
        xs[i] = {1,0,0};
        zs[i] = {0,0,-1};
    }
    aiPath path {1,1,5,3,offsets,centers,centers,zs,xs,bounds,left};
    Vector3 pos {-2,1,7};
    i16 section = 0;
    f32 distance = 0, side = 0;
    assert(path.Index(pos) == 2);
    assert(path.CenterDistance(pos, &section, &distance, &side) == 1);
    assert(section == 2 && distance == 3 && side == 2);
    pos = {1,0,11};
    path.RoadDistance(pos, &section, &distance, 0, &side);
    assert(section == 3 && distance == 7 && side == -1);
    aiPath noSidewalk = path;
    noSidewalk.NumSidewalks = 0;
    distance = 0;
    noSidewalk.RoadDistance(pos, &section, &distance, 1, &side);
    assert(section == 3 && distance == 7 && side == -1);
    aiPath auxiliary = path;
    auxiliary.LaneVertices = nullptr;
    distance = 0;
    auxiliary.RoadDistance(pos, &section, &distance, 0, &side);
    assert(section == 3 && distance == 7 && side == -1);
    pos.x = -9;
    assert(path.CenterDistance(pos, &section, &distance, &side) == 0);

    aiVehicleSpline::Frame frame {{1,0,0}, {0,0,-1}, {1,0,7}};
    aiVehicleSpline vehicle {{3,2,1,2}, &frame};
    f32 low = 0, high = 0;
    path.AmbientCenterDistance(&vehicle,&distance,&side,&low,&high);
    assert(distance == 3 && side == -1 && low == -3 && high == 0);
    frame.m3.z = 19;
    frame.m0 = {0,0,1};
    frame.m2 = {1,0,0};
    path.AmbientCenterDistance(&vehicle,&distance,&side,&low,&high);
    assert(distance == 15 && side == -1 && low == -4 && high == 1);

    aiPath next = path;
    Vector3 dest[5] {};
    dest[1] = {1,0,0};
    next.VertZDirs = dest;
    bounds[8] = {-2,1,12};
    bounds[6] = {-4,5,20};
    left[3] = {2,1,12};
    left[1] = {-4,7,20};
    aiRailSet rail {1};
    Vector3 hit;
    rail.CalcTurnIntersection(hit, 1, &path, &next);
    assert(hit.x == -1 && hit.y == 5 && hit.z == 20);
    rail.CalcTurnIntersection(hit, -1, &path, &next);
    assert(hit.x == 2 && hit.y == 7 && hit.z == 21);
    dest[1] = {0,0,-1};
    rail.CalcTurnIntersection(hit, -1, &path, &next);
    assert(hit.x == -4 && hit.y == 7 && hit.z == 21);
    assert(crossingDistance(&path, &next, Vector3(0,0,2)) == 14);

    aiPath* paths[] {&path, &next};
    aiMap map {2, paths};
    PtlPath road {0,1}, junction {7,2}, prior {1,1};
    PtlPath* links[] {&road, &junction, &prior};
    Cell cell {13,3,links};
    i16 type = 1, room = 4;
    assert(map.MapComponent(pos,&type,&room,-1) == -1 && type == 0 && room == 4);
    city.RenderWeb.cell = &cell;
    assert(map.MapComponent(pos,&type,&room,1) == 1 && type == 1 && room == 13);
    assert(map.MapComponent(pos,&type,&room,-1) == 7 && type == 2);
    cell.NumPtlPaths = 1;
    assert(map.MapComponent(pos,&type,&room,-1) == 0 && type == 1);
    path.NumSidewalks = 0;
    assert(map.MapComponent(pos,&type,&room,-1) == -1 && type == 0);

    path.NumSidewalks = 1;
    path.Id = 0;
    next.Id = 1;
    path.LaneLengths[1] = next.LaneLengths[1] = 6;
    Vector3 outgoing[5];
    for (i32 i=0; i<5; ++i)
    {
        outgoing[i] = {0,0,-offsets[i]};
        dest[i] = {0,0,1};
    }
    next.CenterVerts = outgoing;
    path.OncomingPath = &next;
    next.OncomingPath = &path;
    rail.CurLink = &path;
    rail.RSideDist = 1;
    Player player {};
    map.PlayerCar = &player;
    aiIntersection cross {2,paths};
    aiIntersection* junctions[] {&cross};
    map.Intersections = junctions;
    map.NumIntersections = 1;
    Matrix34 matrix;
    matrix.m2 = {0,0,-1};
    matrix.m3 = {-2,0,7};
    f32 target = 0;
    i16 lane = -1;
    assert(map.DetermineRoadPosInfo(matrix,&rail,&section,&distance,&lane,&side,0) == 0);
    assert(distance == 3 && lane == 0 && side == 2);
    auto perp = [&] {
        return map.DeterminePerpMapComponent(matrix,&rail,&type,&section,&distance,&side,&room);
    };
    auto opponent = [&](i16 lastType=1, i16 lastId=0, f32 speed=10) {
        return map.DetermineOppMapComponent(matrix,&rail,&type,&section,&distance,&side,&room,
                                             &target,speed,lastType,lastId);
    };
    assert(perp() == 0 && map.PredictIntersectionPath(0,matrix) == &path);
    player.Sim.Trans.gear = -1;
    assert(perp() == 1 && map.PredictIntersectionPath(0,matrix) == &next);
    // Ambient prediction ignores the player's reverse gear. Freeway
    // selection filters the same exits down to exactly four lanes.
    auto ambient = [&] { return map.PredictAmbIntersectionPath(0, matrix); };
    auto freeway = [&] { return map.PredictAmbFreewayIntersectionPath(0, matrix); };
    aiPath oneLane = path, ramp = path, highway = next;
    oneLane.NumSidewalks = 0;
    ramp.NumLanes = 3;
    highway.NumLanes = 4;
    aiPath* exits[] {&ramp, &oneLane, &highway};
    cross = {3,exits};
    assert(ambient() == &ramp && freeway() == &highway);
    ramp.IsBlocked = true;
    assert(ambient() == &oneLane);
    oneLane.HasBridge = true;
    assert(ambient() == &highway);
    highway.IsBlocked = true;
    assert(ambient() == &ramp && freeway() == &ramp);
    highway.IsBlocked = false;
    ramp.NumLanes = 4;
    assert(freeway() == &highway);
    ramp.IsBlocked = false;
    ramp.HasBridge = true;
    assert(freeway() == &highway);
    ramp.HasBridge = false;
    assert(freeway() == &ramp);
    // Missing intersections, empty exits and incomplete roads cannot
    // provide the three centerline points needed by the projection.
    assert(!map.PredictAmbIntersectionPath(-1,matrix));
    assert(!map.PredictAmbFreewayIntersectionPath(1,matrix));
    cross = {0,nullptr};
    assert(!ambient() && !freeway());
    cross = {1,exits};
    ramp.VertexCount = 2;
    assert(!ambient() && !freeway());
    cross = {2,paths};
    player.Sim.Trans.gear = 1;
    assert(opponent() == 0 && target == 20 && distance == 3 && side == 2);

    // Off-road positions are clamped to the previous lane surface, even if
    // they lie outside the usual lateral detection distance.
    cell.NumPtlPaths = 0;
    matrix.m3 = {15,0,15};
    assert(opponent() == 0 && type == 0 && side == -5 && distance == 11 && section == 4);
    assert(opponent(0,-1) == 0 && side == 0);

    // Straight road. A divided highway keeps the vehicle off the median,
    // and the room flags take precedence over any sidewalk allowance.
    cell.NumPtlPaths = 1;
    rail.NextLink = &next;
    next.CenterVerts = centers;
    next.VertZDirs = zs;
    matrix.m3 = {1,0,7};
    assert(opponent(2) == 0 && path.stopped && side == -1 && target == 20);
    path.IsDivided = true;
    assert(opponent() == 0 && side == 2);
    city.flags = 3;
    assert(opponent() == 0 && side == 0);
    path.IsDivided = false;
    city.flags = 0;

    // Junction with and without a selected exit.
    junction.PathId = 0;
    links[0] = &junction;
    matrix.m3 = {0,0,2};
    assert(opponent() == 0 && type == 2 && target == 20 && section == 3 && distance == 14);
    rail.NextLink = nullptr;
    assert(opponent() == 0 && distance == 14);
    assert(perp() == 0 && distance == 14);

    // Right-angle turn, measured on approach and inside the junction.
    rail.NextLink = &next;
    next.CenterVerts = outgoing;
    next.VertZDirs = dest;
    outgoing[1] = {0,0,20};
    outgoing[2] = {-4,0,20};
    dest[1] = {1,0,0};
    links[0] = &road;
    matrix.m3 = {0,0,5};
    side = 0;
    assert(opponent() == 0 && type == 1 && target == 7 && distance == 1);
    matrix.m3.z = 11;
    assert(opponent() == 0 && std::isfinite(distance) && target == 7);
    links[0] = &junction;
    assert(opponent(1,0,150) == 0 && type == 2 && target == 20 && std::isfinite(distance));
}
"""


if __name__ == "__main__":
    unittest.main()
