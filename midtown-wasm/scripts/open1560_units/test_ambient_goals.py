"""Offline owner-header and deterministic 32-bit ambient goal checks."""
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import ambient_goals, startup
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import ambient_goals, startup
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class AmbientGoalTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            ambient_goals.generate("")
        for _, transform in ambient_goals.PORTS.values():
            with self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless(ASM.is_file(), "requires the pinned checkout")
    def test_owner_imports(self):
        source = ambient_goals.generate(ASM.read_text())
        for name, (digest, transform) in ambient_goals.PORTS.items():
            original = (CODE / name).read_bytes()
            self.assertEqual(digest, sha256(original).hexdigest())
            self.assertNotIn("gap8", transform(original.decode()))
            methods = re.findall(r"ARTS_IMPORT (?:\w+ )?(\w+)\(", original.decode())
            self.assertCountEqual(methods, re.findall(rf"{Path(name).stem}::(\w+)\(", source))

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_owner_and_transitions(self):
        source = ambient_goals.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            for name, (digest, transform) in {**startup.PORTS, **ambient_goals.PORTS}.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                path = stage / name
                private = path.with_suffix(".private")
                with private.open("x") as handle:
                    handle.write(transform(raw.decode()))
                private.replace(path)
            compiler = ["c++", "-m32", "-std=c++17", "-ffp-contract=off", "-msse2", "-mfpmath=sse",
                        "-Wno-invalid-offsetof", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                        "-D__wasm__", "-include", "cfloat", "-include", "cstring", "-include",
                        str(CODE / "arts_pch.h"), "-I" + tmp, "-I" + str(PORT),
                        "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem")]
            opts = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=25)
            subprocess.run(compiler + ["-c", "-x", "c++", "-", "-o", "goals.o"], input=source, **opts)
            if shutil.which("nm"):
                nm = subprocess.check_output(["nm", "-C", "goals.o"], cwd=tmp, text=True)
                for symbol in ("aiVehicleAmbient::PlayHorn()", "aiMap::DetermineRoadPosInfo(",
                               "aiRailSet::CalcRailPosition(", "mmPhysicsMGR::DeclareMover("):
                    self.assertIn(f" U {symbol}", nm)
                for name in ("SolvePositionAndOrientation", "SolveYPositionAndOrientation",
                             "DetectPlayerZoneCollision", "IsThePlayerInFrontOfMe"):
                    self.assertIn(f" T aiVehicleSpline::{name}()", nm)
            synthetic = PROBES + ambient_goals._COLLISION + ambient_goals._REGAIN + ambient_goals._AVOID + CHECKS
            subprocess.run(compiler + ["-x", "c++", "-", "-o", "checks"], input=synthetic, **opts)
            subprocess.run(["./checks"], **opts)
            subprocess.run(compiler + ["-x", "c++", "-", "-o", "spline"],
                           input=SPLINE + ambient_goals._SPLINE + TERRAIN, **opts)
            subprocess.run(["./spline"], **opts)


PROBES = r'''
#include <algorithm>
#include <cassert>
#include <cmath>
#include "vector7/matrix34.h"
#include "mmai/aiGoalCollision.h"
#include "mmai/aiGoalAvoidPlayer.h"
#include "mmai/aiGoalRegainRail.h"

int prints=0, warnings=0;
void Displayf(const char*, ...) { ++prints; }
void Warningf(const char*, ...) { ++warnings; }
struct Timer { f32 GetUpdateDelta() { return .25f; } } timer;
Timer* Sim() { return &timer; }
Vector3 YAXIS {0,1,0};
f32 angle=0, randomNumber=.75f;
int randomCalls=0;
f32 frand() { ++randomCalls; return randomNumber; }
f32 Vector3::Dist(const Vector3& target) const { return std::sqrt(Dist2(target)); }
f32 Vector3::InvMag() const { return 1.f/std::sqrt(Mag2()); }
void Matrix34::RotateAbs(const Vector3& axis, f32 heading)
{
    assert(&axis == &YAXIS);
    angle = heading;
    m2 = {std::sin(heading),0,std::cos(heading)};
}
constexpr int INST_FLAG_40=64, INST_LOD_HIGH=3;
struct aiVehicleActive { struct { Matrix34 Matrix; } ICS; } active;
struct Instance {
    int Indicators=0, flags=0;
    aiVehicleActive* entity=nullptr;
    aiVehicleActive* GetEntity() { return entity; }
    bool TestFlags(int mask) { return flags & mask; }
} instance;
struct Physics {
    int movers=0,last=0;
    void DeclareMover(Instance* inst, int n, int flags)
    {
        assert(inst==&instance && n==1);
        ++movers;
        last=flags;
    }
} PHYS;

Matrix34 pose;
class aiVehicleSpline {
public:
    Instance* Inst=&instance;
    Matrix34* Matrix=&pose;
    i16 State=6, LastState=2, Tries=5;
    int moves=0, vertical=0;
    bool collision=false, inFront=false;
    f32 OOTurnDist=0, CurSpeed=0;
    bool DetectPlayerZoneCollision() { return collision; }
    bool IsThePlayerInFrontOfMe() { return inFront; }
    void SolvePositionAndOrientation() { ++moves; }
    void SolveYPositionAndOrientation() { ++vertical; }
};
class aiVehicleAmbient : public aiVehicleSpline {
public:
    int horns=0;
    void PlayHorn() { ++horns; }
};
struct aiPath {
    i16 Id=0, NumLanes=2, VertexCount=5, NumSidewalks=1;
    bool IsBlocked=false, HasBridge=false, IsDivided=false;
    aiPath* OncomingPath=nullptr;
    Vector3 LaneVertices[20] {}, VertZDirs[5] {};
    f32 SpeedLimit=8, addedDist=0, length=100;
    int removed=0, added=0, addedLane=-1;
    void RemoveVehicle(aiVehicleSpline*, int i) { assert(i==removed%4); ++removed; }
    void AddVehicle(aiVehicleSpline*, int i, f32 d) { ++added; addedLane=i; addedDist=d; }
    void RoadDistance(Vector3&, i16*, f32* dist, i16 lane, f32*) { assert(lane==1); *dist=21; }
    f32 SubSectionLength(i32 a, i32 b) { assert(a%5==1 && b==a+2); return length; }
} roads[3];
class aiRailSet {
public:
    aiPath *CurLink=roads, *NextLink=&roads[1];
    i16 TargetLane=0, CurLane=0, EnterInt=1;
    i32 RailType=0;
    f32 ExheedLimit=2, TargetVelocity=0, SubSectionDist=0, RoadDist=0, VehicleAccelFactor=4;
    f32 CurAccelFactor=0, FrontBumperDist=2, RSideDist=1, SeparationDist=1, endDist=0;
    Vector3 from, to;
    void CalcRailPosOrient(Vector3& end, Vector3& dir, f32 dist)
    {
        endDist=dist;
        end={0,0,dist};
        dir={4,0,0};
    }
    void ComputeXZCurve(Vector3& start, Vector3& end, Vector3& a, Vector3& b)
    {
        assert(start.Dist2(pose.m3)==0 && end.z==endDist);
        from=a; to=b;
    }
};
struct PtlPath { int Type, PathId; } components[]={{1,1},{2,0},{3,0}};
PtlPath* entries[] = {components,components+1};
struct Cell { int NumPtlPaths=0; PtlPath** PtlPaths=entries; } cell;
struct City {
    struct {
        Cell* selected=&cell;
        Cell* GetStartCell(Vector3&,void*,void*) { return selected; }
    } RenderWeb;
} city;
City* CullCity() { return &city; }
struct Player {
    struct {
        struct { Matrix34 Matrix; } ICS;
        struct { int gear=1; int GetCurrentGear() { return gear; } } Trans;
    } Sim;
    struct {
        f32 Radius=2;
        auto* GetMeshSet(int lod, int slot) { assert(lod==3 && slot==0); return this; }
    } Model;
} player;
struct Map {
    int NumPaths=3, projections=0, nextLane=0, freeways=0, intersections=0, lane=1;
    f32 SpeedRacerCheat=2;
    Player* PlayerCar=&player;
    aiPath* Path(int i) { assert(i>=0 && i<NumPaths); return roads+i; }
    int DetermineRoadPosInfo(Matrix34&,aiRailSet*,i16*,f32* d,i16* l,f32*,int id)
    {
        ++projections; *d=20; *l=lane;
        return id;
    }
    void ChooseNextLaneLink(aiRailSet*) { ++nextLane; }
    aiPath* PredictAmbIntersectionPath(int i, Matrix34&) { assert(!i); ++intersections; return &roads[2]; }
    aiPath* PredictAmbFreewayIntersectionPath(int i, Matrix34&) { assert(!i); ++freeways; return &roads[2]; }
} AIMAP;
'''


CHECKS = r'''
int main()
{
    aiVehicleAmbient car;
    aiRailSet rail;
    aiGoalCollision impact(&rail, &car);
    aiGoalRegainRail regain(&rail, &car);
    aiGoalAvoidPlayer avoid(&rail, &car);
    assert(impact.Priority() && regain.Priority() && avoid.Priority());
    assert(impact.Context() && !regain.Context() && !avoid.Context());
    pose.Identity();
    impact.Init();
    impact.Reset();
    impact.Update();
    assert(instance.Indicators==3 && impact.UpdateCount==1 && PHYS.movers==0);
    active.ICS.Matrix.Identity();
    active.ICS.Matrix.m3={2,0,2};
    instance.entity=&active;
    instance.flags=64;
    impact.Update();
    assert(PHYS.movers==1 && PHYS.last==8 && pose.m3.x==2 && pose.m3.z==2);
    car.State=7;
    regain.Init();
    assert(regain.Context() && car.Tries==1);
    regain.Reset();
    assert(regain.StartPos.x==2 && rail.CurLane==1 && rail.TargetLane==1 && car.Tries==1);
    assert(roads[0].removed==4 && roads[0].addedDist==50 && roads[0].addedLane==1);
    assert(rail.endDist==50 && rail.from.z==-30 && rail.to.x==30 && car.OOTurnDist==1.f/30);
    assert(rail.TargetVelocity==10 && rail.EnterInt==0 && rail.RailType==3);
    regain.Update();
    assert(car.CurSpeed==2 && car.moves==1 && rail.RoadDist==21 && regain.UpdateCount==1);
    assert(PHYS.last==10 && PHYS.movers==2);
    car.CurSpeed=15;
    rail.SubSectionDist=25;
    regain.Update();
    assert(car.CurSpeed==10 && rail.SubSectionDist==30 && car.State==7);
    regain.Update();
    assert(car.State==2 && car.LastState==7 && instance.Indicators==0 && !regain.UpdateCount);
    roads[1].Id=1;
    roads[2].Id=2;
    car.State=7;
    cell.NumPtlPaths=2;
    AIMAP.lane=3;
    regain.Reset();
    assert(car.Tries==2 && rail.CurLink==roads+1 && roads[0].removed==8);
    assert(rail.CurLane==1 && roads[1].addedDist==51 && roads[1].addedLane==1);
    roads[1].IsBlocked=true;
    regain.Reset();
    assert(car.State==10 && car.LastState==7 && roads[1].added==1);
    roads[1].IsBlocked=false;
    roads[1].NumSidewalks=0;
    car.State=7;
    roads[1].LaneVertices[8]={4,0,1};
    roads[2].length=10;
    roads[2].LaneVertices[1]={0,0,1};
    roads[2].VertZDirs[1]={0,0,1};
    regain.Reset();
    assert(AIMAP.intersections==1 && rail.NextLink==roads+2 && regain.RoadDist==103);
    assert(regain.RegainDist==11 && rail.endDist==114 && rail.from.z==-11 && rail.to.x==11);
    roads[1].NumLanes=4;
    roads[1].OncomingPath=roads+2;
    regain.Reset();
    assert(AIMAP.freeways==1 && car.State==10);
    car.State=7;
    city.RenderWeb.selected=nullptr;
    regain.Reset();
    assert(car.State==6);
    city.RenderWeb.selected=&cell;
    car.State=7;
    car.collision=true;
    int movers=PHYS.movers;
    regain.Update();
    assert(PHYS.movers==movers && car.State==8 && car.LastState==7 && !regain.UpdateCount);

    pose.Identity();
    rail.CurLink=roads;
    rail.CurLane=0;
    player.Sim.ICS.Matrix.m2={1,0,0};
    player.Sim.ICS.Matrix.m3={0,0,-20};
    car.CurSpeed=5;
    avoid.Init();
    avoid.Reset();
    assert(car.horns==1 && avoid.Context() && !avoid.UpdateCount);
    assert(std::abs(rail.CurAccelFactor+25.f/30)<.00001f);
    avoid.Update();
    assert(car.vertical==1 && avoid.UpdateCount==1 && std::abs(angle+.01f)<.000001f);
    assert(car.State==8 && rail.RoadDist==20 && PHYS.movers==movers+1);
    pose.Identity();
    player.Sim.Trans.gear=-1;
    car.collision=false;
    car.inFront=true;
    car.CurSpeed=10;
    entries[0]=components+1;
    avoid.Reset();
    assert(rail.CurAccelFactor==4);
    avoid.Update();
    assert(angle==.02f && car.CurSpeed==10 && car.State==8 && rail.RoadDist==130);
    car.inFront=false;
    randomNumber=.2f;
    car.CurSpeed=.7f;
    rail.CurAccelFactor=0;
    roads[0].IsDivided=true;
    entries[0]=components+2;
    avoid.Update();
    assert(randomCalls==1 && car.CurSpeed==0 && car.State==7 && car.LastState==8);
    assert(prints==1 && !warnings && !avoid.UpdateCount);
    avoid.Dump();
    regain.Dump();
    assert(prints==9);
}
'''


SPLINE = r'''
#include <algorithm>
#include <cassert>
#include <cmath>
#include "vector7/matrix34.h"

Vector3 YAXIS {0,1,0};
int warnings=0;
void Warningf(const char*, ...) { ++warnings; }
f32 Vector3::InvMag() const { return 1.f/std::sqrt(Mag2()); }
void Vector3::Scale(const Vector3& v, f32 d) { *this = v * d; }
struct Surface {
    f32 GetPlaneY(f32 x, f32 z) { return 2 + x*.25f - z*.5f; }
} plane;
struct mmIntersection {
    Vector3 from, to;
    Surface* HitPoly=nullptr;
    void InitSegment(const Vector3& a, const Vector3& b, void* bound, int kind, int flags)
    {
        assert(!bound && kind==2 && flags==0 && a.x==b.x && a.z==b.z && std::abs(a.y-b.y-10)<.00001f);
        from=a; to=b;
    }
};
struct {
    int hits=0;
    bool hit=true;
    Vector3 probes[3];
    void Collide(mmIntersection* segment, int mode, int a, int b)
    {
        assert(mode==1 && !a && !b);
        probes[hits++%3]=segment->from;
        segment->HitPoly=hit ? &plane : nullptr;
    }
} PHYS;
struct Road {
    bool IsFlat=true;
    i16 Id=0, VertexCount=1;
    Vector3 CenterVerts[1] {{0,9,0}};
} road, next;
struct aiRailSet {
    Road* CurLink=&road;
    Road* NextLink=nullptr;
    f32 SubSectionDist=5, RoadDist=10, RSideDist=2, LSideDist=1, FrontBumperDist=3, BackBumperDist=1;
    Vector3 target {0,0,-25};
    int samples=0;
    void CalcRailPosition(Vector3& p, f32 d) { assert(d==35); ++samples; p=target; }
    void SolveXZCurve(Vector3& p, Vector3& dir, f32 t)
    {
        assert(t==.5f);
        p={4,0,2}; dir={0,0,-3};
    }
};
Matrix34 matrix;
struct aiVehicleSpline {
    aiRailSet RailSet;
    Matrix34* Matrix=&matrix;
    f32 OOTurnDist=.1f;
    i16 State=7;
    void SolvePositionAndOrientation();
    void SolveYPositionAndOrientation();
    i32 DetectPlayerZoneCollision();
    i32 IsThePlayerInFrontOfMe();
};
struct Car { struct { struct { Matrix34 Matrix; } ICS; } Sim; } player;
struct { Car* PlayerCar=nullptr; } AIMAP;
'''


TERRAIN = r'''
int main()
{
    aiVehicleSpline car;
    matrix.Identity();
    car.SolvePositionAndOrientation();
    assert(matrix.m3.x==4 && matrix.m3.y==9 && matrix.m3.z==2);
    assert(matrix.m0.x==1 && matrix.m1.y==1 && matrix.m2.z==1 && !PHYS.hits);
    car.State=2;
    car.RailSet.NextLink=&next;
    car.SolvePositionAndOrientation();
    assert(matrix.m3.y==9 && !PHYS.hits);
    car.State=7;
    car.SolvePositionAndOrientation();
    assert(PHYS.hits==3 && matrix.m3.x==4 && matrix.m3.y==2 && matrix.m3.z==2);
    assert(PHYS.probes[0].x==3 && PHYS.probes[0].z==-1 && PHYS.probes[1].x==6 && PHYS.probes[2].z==3);
    for (auto& p : PHYS.probes) assert(p.y==14);
    assert(std::abs(matrix.m0.Mag2()-1)<.00001f && std::abs(matrix.m2.Mag2()-1)<.00001f);
    assert(std::abs(matrix.m0 ^ matrix.m1)<.00001f && std::abs(matrix.m1 ^ matrix.m2)<.00001f);
    assert(matrix.m0.y>0 && matrix.m2.y<0 && matrix.m1.y>0);
    auto original=matrix;
    PHYS.hit=false;
    car.SolveYPositionAndOrientation();
    assert(PHYS.hits==6 && PHYS.probes[0].y!=PHYS.probes[1].y && PHYS.probes[0].y!=PHYS.probes[2].y);
    assert(matrix.m3.Dist2(original.m3)<.00001f && matrix.m0.Dist2(original.m0)<.00001f);
    PHYS.hit=true;
    matrix.Identity();
    matrix.m3={8,0,4};
    car.SolveYPositionAndOrientation();
    assert(PHYS.hits==9 && matrix.m3.y==2 && matrix.m3.x==8 && matrix.m3.z==4);
    matrix.Identity();
    assert(!car.DetectPlayerZoneCollision() && !car.IsThePlayerInFrontOfMe() && !car.RailSet.samples);
    AIMAP.PlayerCar=&player;
    auto& position=player.Sim.ICS.Matrix.m3;
    position={0,0,-3};
    assert(!car.DetectPlayerZoneCollision() && !car.IsThePlayerInFrontOfMe());
    position.z=-4;
    assert(car.DetectPlayerZoneCollision() && car.IsThePlayerInFrontOfMe());
    position.z=-25;
    assert(!car.DetectPlayerZoneCollision() && !car.IsThePlayerInFrontOfMe());
    position={3,0,-10};
    assert(!car.DetectPlayerZoneCollision() && car.IsThePlayerInFrontOfMe());
    car.RailSet.target={6,0,-12};
    assert(car.DetectPlayerZoneCollision());
    position.x=-4;
    assert(!car.DetectPlayerZoneCollision());
    car.RailSet.target.x=-5;
    assert(car.DetectPlayerZoneCollision());
    position.z=-12;
    assert(!car.DetectPlayerZoneCollision() && car.IsThePlayerInFrontOfMe());
    position.z=1;
    assert(!car.DetectPlayerZoneCollision() && !car.IsThePlayerInFrontOfMe());
    assert(!warnings);
}
'''

if __name__ == "__main__":
    unittest.main()
