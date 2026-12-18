"""Offline 32-bit checks of the original route and avoidance decisions."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import ai_route, audio_fields, draw, pedestrian, siren, startup, traffic
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import ai_route, audio_fields, draw, pedestrian, siren, startup, traffic
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"


class RouteTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            ai_route.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires supplied headers and C++")
    def test_routes(self):
        body = ai_route.generate((CODE / "game.asm").read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="ai-route-") as scratch:
            work = Path(scratch)
            stage_headers(work)
            for module in (audio_fields, startup, draw, pedestrian, siren, traffic):
                for name, (digest, transform) in module.PORTS.items():
                    raw = (CODE / name).read_bytes()
                    self.assertEqual(sha256(raw).hexdigest(), digest)
                    target = work / name
                    private = target.with_suffix(".private")
                    with private.open("x") as stream:
                        stream.write(transform(raw.decode()))
                    private.replace(target)
            run = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), check=True, timeout=45)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off"]
            (work / "route.cpp").write_text(body + LAYOUT)
            subprocess.run(compiler + [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-Wno-invalid-offsetof",
                "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-I" + scratch, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                "-I" + str(ENGINE_ROOT / "vendor/mem"), "-fsyntax-only", "route.cpp"], **run)
            (work / "checks.cpp").write_text(PRELUDE + body[body.index("// game.asm:"):] + CHECKS)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "checks.cpp", "-o", "checks"], **run)
            subprocess.run([str(work / "checks")], **run)


LAYOUT = r"""
static_assert(offsetof(aiPath, Sink) == 0x58);
static_assert(offsetof(aiIntersection, Id) == 0x18);
static_assert(offsetof(aiRailSet, NextLink) == 0x38);
static_assert(offsetof(aiRailSet, CurLink) == 0x3c);
static_assert(offsetof(aiGoalFollowWayPts, DamageState) - offsetof(aiGoalFollowWayPts, NumWayPts) == 0xac - 0x98);
static_assert(offsetof(mmCarSim, Steering) - offsetof(mmCarSim, Brakes) == 0x185c - 0x1854);
"""

PRELUDE = r"""
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <string>
#define aconst const
using i32 = int32_t;
using i16 = int16_t;
using f32 = float;
using b16 = bool;
constexpr int CAR_NOT_STUCK = 0;
static int errors;
void Displayf(const char*,...) { ++errors; }
void Quitf(const char*,...) {assert(false);}
struct FakeStream {
    int line=0;
    const char* rows[5]={"header","0,1,0","0,1,-10","0,1,-20","0,1,-40"};
    int Gets(char* buf,int n){ if(line>=5)return 0; assert(n==128); std::strcpy(buf,rows[line++]); return 1; }
    void Seek(int index){line=index;}
    int Tell()const{return line;}
};
bool FindFile(const char* src,const char* folder,const char* ext,int id,char* out,unsigned len){
    assert(!std::strcmp(src,"synthetic")&&!std::strcmp(folder,"race\\fixture"));
    assert(ext==nullptr&&id==0&&len>=8);
    std::strcpy(out,"memory");return true;
}
auto arts_fopen(const char* path,const char* mode){
    assert(!std::strcmp(path,"memory")&&!std::strcmp(mode,"r"));
    return std::make_unique<FakeStream>();
}
struct Vector3 {
    f32 x=0, y=0, z=0;
    Vector3 operator-() const {return {-x,-y,-z};}
    Vector3 operator-(const Vector3& b) const {return {x-b.x,y-b.y,z-b.z};}
    f32 operator^(const Vector3& b) const {return x*b.x+y*b.y+z*b.z;}
    Vector3& operator*=(f32 k){x*=k;y*=k;z*=k;return *this;}
    Vector3 operator+(const Vector3& b) const {return {x+b.x,y+b.y,z+b.z};}
    Vector3 operator*(f32 k) const {return {x*k,y*k,z*k};}
    void Cross(Vector3 a,Vector3 b){*this={a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};}
    f32 InvMag() const {return 1.0f/std::sqrt(*this^*this);}
    f32 Dist2(const Vector3& b) const {auto d=*this-b;return d^d;}
    f32 Dist(const Vector3& b) const {return std::sqrt(Dist2(b));}
};
struct StuckInfo { int State=1; bool Impacted=true; f32 RotAmount=1; void* owner=nullptr; void Init(void* p){owner=p;} };
struct mmCar {
    struct {
        struct {struct { Vector3 m0{1,0,0},m1{0,1,0},m2{0,0,1},m3{}; } Matrix; Vector3 AngularMomentum{},LinearMomentum{}; } ICS;
        StuckInfo Stuck;
        struct { i32 CurrentGear=0; i32 GetCurrentGear() const {return CurrentGear-1;} } Trans;
        struct { f32 Throttle=1,field_60=0; } Engine;
        f32 Brakes=1,Steering=1,Speed=0;
    } Sim;
};

struct aiVehicleSpline {
    aiVehicleSpline *Prev[4]{}, *Next[4]{};
    struct {f32 LSideDist=1;} RailSet;
    f32 along=0,side=0,low=0,high=0;
};
struct aiPath;
struct aiIntersection {
    i16 Id=0; Vector3 Pos{};
    aiPath* sinks[3]{}; i16 NumSinkPaths=0;
    int maps=0;
    aiPath* input=nullptr;
    void CreateRoadMap(){++maps;}
    void AddSinkPath(aiPath* p){sinks[NumSinkPaths++]=p;}
    void AddSourcePath(aiPath* p){input=p;}
    aiPath* SinkPath(i32 i){assert(i>=0&&i<NumSinkPaths);return sinks[i];}
};
struct aiPath {
    i32 Id;
    explicit aiPath(i32 id=0):Id(id){}
    i16 NumSidewalks=0, IntersectionType=0,HasBridge=0,IsFlat=0,IsAlley=0,IsBlocked=0,IsAlwaysBlocked=0,IsPedBlocked=0;
    f32 RoadLength=0,LaneWidths[5]{},*SubSectionOffsets=nullptr,*CenterOffsets=nullptr;
    Vector3 *CenterVerts=nullptr,*Normals=nullptr,*VertZDirs=nullptr,*VertXDirs=nullptr;
    Vector3 *Boundaries=nullptr,*LBoundaries=nullptr,*SubSectionDirs=nullptr;
    void AddPathVerts(Vector3*,i32);
    ~aiPath(){
        delete[] VertXDirs;delete[] VertZDirs;delete[] Normals;delete[] Boundaries;delete[] LBoundaries;
        delete[] CenterVerts;delete[] CenterOffsets;delete[] SubSectionOffsets;delete[] SubSectionDirs;
    }
    aiIntersection *Sink=nullptr, *Source=nullptr;
    aiPath* OncomingPath=nullptr;
    Vector3 centers[8]{}, axis{1,0,0},back{0,0,1}; int distances=0;
    i16 NumLanes=1,VertexCount=0,NumVehicles[4]{};
    i16 IsDivided=0;
    f32 LaneLengths[10]{0,10,0,12,0,15,0,20};
    aiVehicleSpline *Splines[4]{},*Vehicles[4]{};
    Vector3* CenterVertice(int i) {return &centers[i];}
    Vector3* VertXDir(int) {return &axis;}
    Vector3* VertZDir(int) {return &back;}
    void AmbientCenterDistance(aiVehicleSpline* v,f32* along,f32* side,f32* low,f32* high){
        *along=v->along;*side=v->side;*low=v->low;*high=v->high;
    }
    void RoadDistance(Vector3&,i16* vertex,f32* distance,i16 side,f32* offset){
        assert(side==0);++distances;*vertex=3;*distance=13;*offset=4;
    }
    f32 CenterLength(int first,int last){assert((first==0 && last==5)||(first==1 && last==4));return 75.0f;}
};
struct aiRailSet {
    aiPath *CurLink=nullptr,*NextLink=nullptr;
    f32 LSideDist=1,RSideDist=2,RoadDist=0,BackBumperDist=3,FrontBumperDist=2;
    f32 requestDist=0,requestSide=0;
    i32 railState=1;
    f32 TurnCenterPtOffset=0;
    i32 CalcRailState(f32 distance){assert(distance==RoadDist);return railState;}
    aiPath *turnFrom=nullptr,*turnTo=nullptr;
    int direction=0;
    void CalcTurnIntersection(Vector3& output,int sign,aiPath* from,aiPath* to){
        direction=sign; turnFrom=from; turnTo=to; output={0,0,0};
    }
    f32 CalcRailLength(){return 75;}
    int CalcCopRailPosition(Vector3& output,Vector3&,f32 distance,f32 side){
        requestDist=distance; requestSide=side;output={1,55,3};return 23;
    }
};
struct aiGoalFollowWayPts;
struct aiVehicleOpponent { mmCar Car; aiRailSet RailSet; aiGoalFollowWayPts* WayPts=nullptr; };
struct {
    int NumOpponents=0,added=0;
    int MapComponent(const Vector3& p,i16*,i16*,int prev){assert(p.z==-10&&prev==-1);return 1;}
    aiIntersection* AddIntersection(Vector3*){return &nodes[6+added++];}
    aiVehicleOpponent opponents[8];
    aiIntersection nodes[12]; aiPath paths[12];
    aiVehicleOpponent* Opponent(i32 i){assert(i>=0&&i<NumOpponents);return &opponents[i];}
    aiIntersection* Intersection(i32 i){assert(i>=0&&i<12);return &nodes[i];}
    aiPath* Path(i32 i){assert(i>=0&&i<12);return &paths[i];}
} AIMAP;
struct {i32 NumLaps=1;} MMSTATE;
struct PtlPath{int PathId, Type;};
struct TestCell {
    PtlPath skipped{5,1},entry{0,2};
    PtlPath* PtlPaths[2]{&skipped,&entry};
    int NumPtlPaths=2;
};
struct {
    struct {
        TestCell cell;
        TestCell* GetStartCell(Vector3& p,void*,void*) {
            cell.entry.PathId=int(p.z/-10);return &cell;
        }
    } RenderWeb;
} city;
auto* CullCity() {return &city;}
struct aiGoalFollowWayPts {
    aiGoalFollowWayPts()=default;
    aiGoalFollowWayPts(char*,aiRailSet*,aiVehicleOpponent*,b16*,b16*,b16*,const char*,f32);
    ~aiGoalFollowWayPts(){if(WayPtIds){delete[] WayPtIds; delete StartLink; delete LastLink; delete NLastLink;}}
    aiPath* StartLink=nullptr;
    i16* WayPtIds=nullptr;
    aiVehicleOpponent* Vehicle=nullptr;
    b16* BackingUp=nullptr;
    f32 MaxThrottle=0;
    mmCar* Car=nullptr; aiRailSet* Rail=nullptr;
    f32 Steering=1, Offset=0, DistToSide=0, TargetPtOffset=0, Brakes=1,Throttle=0;
    i16 State=0,NumFarObstacles=0,NumCloseObstacles=0;
    Vector3 TargetPt;
    f32 FarObstacles[12][2]{},NearObstacles[12][2]{};
    void CalcSpeed();
    void SolveTargetPoint();
    i32 DetectCollision(i32*);
    void AvoidCollision(i32);
    void AddToBlockedRange(f32,f32,f32);
    void AvoidOpponentCollision(aiVehicleOpponent*);
    aiPath* DetRdSegBetweenInts(aiIntersection* a,aiIntersection* b){
        roadQuery=AIMAP.Path(a->Id);
        return AIMAP.Path(b->Id);
    }
    StuckInfo Stuck;
    i16 NumWayPts=0, WayPtIdx=1, CurMapCompType=0, CurMapCompIdx=0, CurLap=1, CurRdVertIdx=0, DamageState=1;
    aiPath *LastLink=nullptr,*NLastLink=nullptr,*roadQuery=nullptr;
    b16 *IsFinished=nullptr,*IsStopped=nullptr;
    i16 ids[12]{};
    i32 GetWayPtId(i16 i) {assert(i>=0&&i<=NumWayPts);return ids[i];}
    void Reset();
    aiVehicleOpponent* DetectOpponentCollision();
    void PlanRoute();
    i32 LocateWayPtFromInt(aiIntersection*,aiPath**);
    i32 LocateWayPtFromRoad(aiPath*,aiPath**,aiPath**);
};
"""

CHECKS = r"""
int main() {
    aiGoalFollowWayPts goal;
    mmCar car;
    aiRailSet rail;
    goal.Car=&car; goal.Rail=&rail;
    bool finished=false, stopped=false; goal.IsFinished=&finished; goal.IsStopped=&stopped;
    goal.NumWayPts=5;
    for(i16 i=0;i<12;++i){
        goal.ids[i]=i; AIMAP.nodes[i].Id=i;AIMAP.paths[i].VertexCount=6; AIMAP.paths[i].Sink=&AIMAP.nodes[i];
        AIMAP.paths[i].Source=AIMAP.Intersection(0);
        AIMAP.paths[i].OncomingPath=AIMAP.Path(11);
    }
    rail.CurLink=AIMAP.Path(2);
    goal.Reset();
    assert(goal.WayPtIdx==2 && goal.Steering==0 && goal.DamageState==0);
    assert(!car.Sim.Stuck.State && !car.Sim.Stuck.Impacted && !goal.Stuck.State);
    assert(car.Sim.Steering==0 && car.Sim.Engine.Throttle==0 && car.Sim.Brakes==0 && car.Sim.Trans.CurrentGear==2);
    rail.CurLink=AIMAP.Path(5); goal.Reset();
    assert(goal.WayPtIdx==2 && car.Sim.Trans.CurrentGear==2);
    assert(!goal.DetectOpponentCollision());
    AIMAP.NumOpponents=8;
    const Vector3 positions[]={{0,0,0},{0,0,1},{0,0,-20},{2.5f,0,-1},{-3.5f,0,-1},{2.4f,0,-6},{0,0,-5},{0,0,-5}};
    for(int i=0;i<8;++i) AIMAP.Opponent(i)->Car.Sim.ICS.Matrix.m3=positions[i];
    assert(goal.DetectOpponentCollision()==AIMAP.Opponent(6));
    AIMAP.NumOpponents=6;
    assert(goal.DetectOpponentCollision()==AIMAP.Opponent(5));
    AIMAP.NumOpponents=5;
    assert(!goal.DetectOpponentCollision());
    rail.CurLink=AIMAP.Path(2);
    goal.PlanRoute(); assert(rail.NextLink==AIMAP.Path(3)&&goal.roadQuery==AIMAP.Path(2));
    goal.CurMapCompType=1;goal.CurMapCompIdx=7;
    AIMAP.Path(7)->Source=AIMAP.Intersection(2);
    goal.PlanRoute();
    assert(rail.CurLink==AIMAP.Path(11)&&rail.NextLink==AIMAP.Path(3)&&rail.RoadDist==13&&goal.DistToSide==4);
    AIMAP.Path(2)->OncomingPath=AIMAP.Path(3);
    goal.CurMapCompIdx=2;goal.PlanRoute();
    assert(goal.WayPtIdx==3&&rail.CurLink==AIMAP.Path(3)&&rail.NextLink==AIMAP.Path(4));
    MMSTATE.NumLaps=2;goal.CurMapCompIdx=3;goal.PlanRoute();
    assert(rail.NextLink==AIMAP.Path(1)&&rail.CurLink==AIMAP.Path(3));
    goal.WayPtIdx=2;goal.CurMapCompIdx=8;
    AIMAP.nodes[8].sinks[0]=AIMAP.Path(2);AIMAP.nodes[8].NumSinkPaths=1;
    goal.PlanRoute();assert(rail.CurLink==AIMAP.Path(8)&&rail.NextLink==AIMAP.Path(2));
    AIMAP.nodes[8].NumSinkPaths=0;
    AIMAP.nodes[0].sinks[0]=AIMAP.Path(2);AIMAP.nodes[0].NumSinkPaths=1;
    goal.PlanRoute();assert(rail.CurLink==AIMAP.Path(11)&&rail.NextLink==AIMAP.Path(2));
    assert(rail.CurLink->distances==2&&goal.CurRdVertIdx==3);
    AIMAP.nodes[0].NumSinkPaths=0;goal.PlanRoute();assert(errors==1);errors=0;
    goal.LastLink=AIMAP.Path(9);goal.NLastLink=AIMAP.Path(10);
    goal.CurMapCompType=2;goal.CurMapCompIdx=2;
    auto& node=AIMAP.nodes[2];
    node.sinks[0]=AIMAP.Path(7);node.sinks[1]=AIMAP.Path(3);node.NumSinkPaths=2;
    goal.PlanRoute();assert(rail.NextLink==AIMAP.Path(3)&&goal.WayPtIdx==3);
    goal.CurMapCompIdx=3;MMSTATE.NumLaps=2;
    goal.PlanRoute();assert(goal.CurLap==2&&goal.WayPtIdx==1&&errors==1);
    assert(rail.NextLink==goal.NLastLink);
    goal.WayPtIdx=3;car.Sim.ICS.Matrix.m3={10,0,0};
    goal.PlanRoute();
    assert(goal.WayPtIdx==4 && goal.CurRdVertIdx==5 && rail.CurLink==goal.LastLink && rail.NextLink==goal.NLastLink);
    assert(rail.RoadDist==65.0f&&!finished&&!stopped);
    car.Sim.ICS.Matrix.m3.x=9;goal.PlanRoute();
    assert(rail.RoadDist==66.0f&&finished&&stopped);
    aiGoalFollowWayPts other;
    auto* opp=AIMAP.Opponent(1);
    opp->WayPts=&other;other.DistToSide=1;
    car.Sim.ICS.Matrix.m3={0,4,0};
    opp->Car.Sim.ICS.Matrix.m3={1,4,-4};
    goal.AvoidOpponentCollision(opp);
    assert(goal.Offset==-2.5f&&rail.requestDist==70&&rail.requestSide==-2.5f);
    assert(goal.Brakes==0&&std::fabs(goal.Throttle-.9f)<1e-6f&&goal.TargetPt.y==4&&goal.State==23);
    opp->Car.Sim.ICS.Matrix.m3.x=-1;goal.AvoidOpponentCollision(opp);
    assert(goal.Offset==4.5f);
    opp->Car.Sim.Speed=10;opp->Car.Sim.ICS.Matrix.m2.z=-1;
    goal.AvoidOpponentCollision(opp);assert(goal.Offset==-4);
    opp->Car.Sim.ICS.Matrix.m3.x=1;goal.AvoidOpponentCollision(opp);assert(goal.Offset==4);
    goal.TargetPtOffset=9;goal.MaxThrottle=.75f;
    rail.NextLink->centers[2]={0,0,-1};goal.SolveTargetPoint();
    assert(goal.Throttle==.75f&&rail.requestDist==75&&rail.requestSide==4&&goal.TargetPt.y==4);
    goal.AddToBlockedRange(1,4,34);goal.AddToBlockedRange(2,5,34);goal.AddToBlockedRange(-2,3,34);
    assert(goal.NumCloseObstacles==1&&goal.NearObstacles[0][0]==-2&&goal.NearObstacles[0][1]==5);
    goal.AddToBlockedRange(1,4,34);goal.AddToBlockedRange(5,6,34);
    assert(goal.NumCloseObstacles==3);
    for(int i=0;i<15;++i)goal.AddToBlockedRange(1,4,35);
    assert(goal.NumFarObstacles==12&&goal.NumCloseObstacles==3);

    auto& road=*rail.CurLink;
    auto& next=*rail.NextLink;
    auto& opposing=*AIMAP.Path(11);
    road.OncomingPath=&road;
    next.OncomingPath=&next;
    next.centers[2]={0,0,-1};
    rail.RoadDist=5;goal.DistToSide=0;
    i32 collision=8;
    assert(!goal.DetectCollision(&collision)&&collision==0&&!goal.NumCloseObstacles&&!goal.NumFarObstacles);
    aiVehicleSpline a,b,c;
    road.NumVehicles[0]=1;road.Splines[0]=road.Vehicles[0]=&a;
    a.along=6;a.low=-1;a.high=1;
    assert(!goal.DetectCollision(&collision));
    a.along=75;assert(!goal.DetectCollision(&collision));
    a.along=40;assert(goal.DetectCollision(&collision)&&collision==2&&goal.NumFarObstacles==1);
    goal.AvoidCollision(collision);assert(rail.requestSide==3.5f&&rail.requestDist==14);
    road.OncomingPath=&opposing;
    opposing.NumVehicles[0]=2;opposing.Splines[0]=&b;b.Prev[0]=&c;
    b.along=12;b.low=6;b.high=7;
    c.along=20;c.low=-1;c.high=2;
    assert(goal.DetectCollision(&collision)&&collision==1&&goal.NumCloseObstacles==2);
    b.low=-1;b.high=2;opposing.NumVehicles[0]=1;
    assert(goal.DetectCollision(&collision)&&collision==1);
    goal.AvoidCollision(collision);assert(rail.requestSide==-4.5f);
    road.IsDivided=true;goal.AvoidCollision(collision);assert(rail.requestSide==5.5f);
    opposing.NumVehicles[0]=0;
    road.NumVehicles[0]=0;
    rail.RoadDist=65;rail.railState=0;
    next.NumVehicles[0]=1;next.Splines[0]=next.Vehicles[0]=&a;a.along=1;
    assert(goal.DetectCollision(&collision)&&collision==1&&goal.NumCloseObstacles==1);
    next.centers[2]={-1,0,0};
    road.NumVehicles[0]=1;a.along=69;a.side=2;
    assert(!goal.DetectCollision(&collision)&&rail.TurnCenterPtOffset==9);
    goal.State=0;goal.AvoidCollision(1);
    assert(rail.requestSide==0&&goal.State==23&&goal.TargetPt.y==4);
    next.centers[2]={1,0,0};next.OncomingPath=&opposing;next.NumLanes=4;
    assert(!goal.DetectCollision(&collision)&&rail.TurnCenterPtOffset==20);
    next.NumLanes=1;opposing.NumVehicles[0]=1;b.along=70;b.side=3;
    assert(!goal.DetectCollision(&collision)&&rail.TurnCenterPtOffset==-8);
    next.centers[2]={-1,0,0};rail.TurnCenterPtOffset=0;
    car.Sim.Speed=35;car.Sim.ICS.AngularMomentum={1,2,3};car.Sim.ICS.LinearMomentum={1,2,3};
    rail.RoadDist=39;goal.CalcSpeed();
    assert(rail.direction==1&&rail.turnFrom==&road&&rail.turnTo==&next);
    assert(goal.Throttle==0&&goal.Brakes>.75f&&goal.Brakes<.9f);
    assert(std::abs(car.Sim.ICS.AngularMomentum.z-2.55f)<1e-5f&&car.Sim.ICS.LinearMomentum.z==3);
    next.IsAlley=1;car.Sim.Speed=25;rail.RoadDist=45;goal.CalcSpeed();
    assert(goal.Throttle==0&&goal.Brakes==1&&std::abs(car.Sim.ICS.LinearMomentum.z-2.91f)<1e-5f);
    next.IsAlley=0;goal.CalcSpeed();assert(goal.Brakes==0&&goal.Throttle==.75f);
    next.centers[2]={0,0,-1};
    goal.WayPtIdx=2;car.Sim.Speed=60;rail.RoadDist=74;
    auto* following=AIMAP.Path(3);following->centers[2]={1,0,0};
    goal.CalcSpeed();
    assert(rail.direction==-1&&rail.turnFrom==&next&&rail.turnTo==following);
    assert(goal.Brakes==1&&goal.Throttle==0);
    following->centers[2]={0,0,-1};
    goal.CalcSpeed();assert(goal.Brakes==0&&goal.Throttle==.75f);
    road.Sink=AIMAP.Intersection(2);
    AIMAP.Path(4)->centers[2]={-1,0,0};goal.CalcSpeed();
    assert(rail.turnTo==AIMAP.Path(4)&&rail.direction==1&&goal.Brakes==1);
    AIMAP.nodes[2].Pos={0,1,-20};
    AIMAP.nodes[2].NumSinkPaths=0;
    bool backup=false;char source[]="synthetic";
    errors=0;
    aiGoalFollowWayPts route(source,&rail,opp,&backup,&finished,&stopped,"fixture",.75f);
    assert(route.NumWayPts==4&&route.Stuck.owner==&opp->Car.Sim&&route.Car->Sim.Stuck.RotAmount==0);
    assert(route.MaxThrottle==.75f&&route.Car->Sim.Engine.field_60==.75f&&errors==2);
    assert(route.WayPtIds[1]==1&&route.WayPtIds[2]==2&&route.WayPtIds[3]==6&&route.WayPtIds[4]==7);
    assert(route.StartLink->Id==0x2706&&route.LastLink->Id==0x2708&&route.NLastLink->Id==0x2709);
    assert(route.StartLink->Sink->Id==1&&route.LastLink->Sink->Id==6&&route.NLastLink->Sink->Id==7);
    assert(route.LastLink->Sink->input==route.LastLink&&route.LastLink->Sink->sinks[0]==route.NLastLink);
    assert(route.LastLink->Sink->maps==2&&route.NLastLink->Sink->maps==1);
    const auto& path=*route.LastLink;
    assert(path.OncomingPath==&path&&path.VertexCount==6&&path.NumLanes==1&&path.NumSidewalks==1);
    assert(path.IsBlocked&&path.IsAlwaysBlocked&&path.IsPedBlocked&&path.IntersectionType==3);
    assert(path.CenterVerts[0].z==-20&&path.CenterVerts[5].z==-40);
    assert(path.CenterOffsets[0]==0&&path.CenterOffsets[5]==20&&path.SubSectionOffsets[5]==20);
    assert(path.VertZDirs[1].z==1&&path.SubSectionDirs[2].z==-1&&path.VertXDirs[5].x==-1);
    assert(path.Boundaries[1].x==10&&path.Boundaries[7].x==10&&path.LBoundaries[1].x==-10);
    assert(route.NLastLink->CenterVerts[5].z==-45&&route.NLastLink->CenterOffsets[5]==5);
}
"""

if __name__ == "__main__":
    unittest.main()
