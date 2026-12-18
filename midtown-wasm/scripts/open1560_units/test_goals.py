"""Synthetic standalone tests for Open1560 pursuit and driving goals."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import goals
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import goals
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"


class GoalTests(unittest.TestCase):
    def test_guard(self):
        with self.assertRaises(ValueError):
            goals.generate("different assembly")
        for name, (digest, transform) in goals.PORTS.items():
            original = (CODE / name).read_bytes()
            self.assertEqual(digest, sha256(original).hexdigest())
            self.assertNotEqual(transform(original.decode()), original.decode())
            with self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless(shutil.which("c++"), "requires a native 32-bit C++ compiler")
    def test_driving(self):
        assembly = (CODE / "game.asm").read_text()
        self.assertIn(goals._DRIVE, goals.generate(assembly))
        scratch = TEST_ROOT / "goals"
        scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
        header = "mmai/aiGoalRandomDrive.h"
        drive = goals.PORTS[header][1]((CODE / header).read_text())
        drive = drive.split('#include "aiGoal.h"', 1)[1].replace("private:", "public:")
        cpp = (PROBES + drive + goals._CHASE + goals._CONTEXT + goals._PATROL + goals._PURSUIT +
               goals._DRIVE + goals._RESET +
               goals._DISTANCE + goals._VELOCITY + FIXTURE)
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            exe = Path(tmp) / "goals"
            subprocess.run(["c++", "-m32", "-msse2", "-std=c++17", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                            "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                            "-I" + str(CODE), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                            "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-", "-o", str(exe)],
                           cwd=tmp, env=dict(os.environ, TMPDIR=tmp), input=cpp, text=True, check=True, timeout=30)
            subprocess.run([str(exe)], cwd=tmp, check=True, timeout=15)


PROBES = r'''
#include <cassert>
#include <algorithm>
#include <cmath>
#include "vector7/matrix34.h"
#include "mmai/aiGoal.h"
class aiPath;
struct SimProbe { f32 dt, elapsed; f32 GetUpdateDelta() { return dt; } f32 GetElapsed() { return elapsed; } } sim;
SimProbe* Sim() { return &sim; }
static int draws, dumps;
struct aiRailSet {
    aiPath* CurLink;
    aiPath* NextLink;
    f32 ExheedLimit, VehicleAccelFactor, SeparationDist, IntersectionReactDist;
    f32 CurAccelFactor, TargetVelocity, RoadDist;
    f32 FrontBumperDist, BackBumperDist, LaneRandomness, SubSectionDist, TurnDist, ResumeDist;
    i16 CurLane, TargetLane, NextLane, EnterInt, WaitCount, SSIdx;
    i32 RailType;
    f32 LSideDist, RSideDist;
    int CalcCopRailPosition(Vector3& goal, Vector3&, f32 d, f32 side) { goal = {side, 12, d}; return 1; }
    i32 SolveTurnType(aiPath*, aiPath*) { return 1; }
    Vector3 a, b;
    void ComputeXZCurve(Vector3& begin, Vector3& end, Vector3&, Vector3&) { a = begin; b = end; }
    void SolveXZCurve(Vector3& p, Vector3& d, f32 t) { d = b-a; p = a+d*t; }
};
f32 Vector3::InvMag() const { return 1.0f / std::sqrt(Mag2()); }
f32 Vector3::Dist(const Vector3& v) const { return std::sqrt(Dist2(v)); }
constexpr int INST_FLAG_80 = 0x80;
struct Entity { int detached; void DetachMe() { ++detached; } } entity;
struct Model {
    int flags, Indicators, ChainId;
    Entity* GetEntity() { return &entity; }
    void ClearFlags(int flag) { flags &= ~flag; }
};
struct City {
    int parented;
    struct View { Matrix34 matrix; Matrix34* GetCameraMatrix() { return &matrix; } } *Camera;
    struct { int removed; void Unparent(Model*) { ++removed; } } ObjectsChain;
    void ReparentObject(Model* model) { assert(model); ++parented; }
} city;
City* CullCity() { return &city; }
f32 CopSteerBoost1 = .5f, CopSpeedBoost = 1.25f;
constexpr int CAR_STUCK = 2, CAR_FLAG_SIREN_ON = 4;
struct Audio {
    int starts;
    void StartSiren() { ++starts; }
};
int cones;
void agiDeclareCone(Vector3& eye, Vector3& origin, Vector3& direction, f32 cutoff, f32 length,
                    Vector3& color, int type)
{
    assert(&eye == &city.Camera->matrix.m3 && std::abs(cutoff-.9f) < 1e-5f && length == 50 && !type);
    assert(origin.x == 3 && origin.y == 6 && origin.z == 5);
    int sign = ++cones%2 ? 1 : -1;
    assert(color.x == sign && color.y == -1 && color.z == -sign);
    assert(std::abs(direction.x - sign * std::cos(2*sim.elapsed)) < .0001f);
    assert(std::abs(direction.z - sign * std::sin(2*sim.elapsed)) < .0001f);
}
struct aiVehicleSpline {
    aiRailSet RailSet;
    aiVehicleSpline* Prev[4], *Next[4];
    f32 CurSpeed, OOTurnDist;
    Matrix34* Matrix;
    Model* Inst;
    bool collision;
    i16 State, LastState, CurReactTicks;
    int updates;
    void SolvePositionAndOrientation() { ++updates; }
    i16 TotReactTicks;
    f32 DistanceToIntersection();
    f32 DistanceToVehicle(aiVehicleSpline*);
    f32 TotLength();
    void ResetReactTicks() { CurReactTicks = 0; }
    bool DetectPlayerZoneCollision() { return collision; }
    i32 IsAmbientBlockingPlayer();
};
enum { AI_INTERSECTION_STOP, AI_INTERSECTION_TRAFFIC_LIGHT, AI_INTERSECTION_YIELD, AI_INTERSECTION_CONTINUE };
struct Light { i16 State; };
struct LightSet { i16 Count; Light** Lights; };
struct aiPath {
    i16 NumLanes = 3, VertexCount = 5;
    aiVehicleSpline* Splines[4] {}, *Vehicles[4] {};
    i16 NumSidewalks {};
    i16 Id {}, IsBlocked {}, HasBridge {};
    aiPath* OncomingPath {};
    i16 NumVehicles[4] {};
    bool blocked = true;
    void Blocked(bool value) { blocked = value; }
    Vector3 CenterVerts[5], VertXDirs[5], Normals[5], VertZDirs[5];
    Vector3 LaneVertices[15];
    struct Intersection {
        Vector3 Pos;
        LightSet* TrafficLights;
        i16 NumSourcePaths;
        aiPath* roads[2];
        aiPath* SourcePath(int index) { return roads[index]; }
    } *Sink {};
    i16 StopLightIndex {}, IntersectionType {}, AlwaysStop {}, AlwaysGo {};
    f32 SpeedLimit {15};
    i32 RoadCapacity(aiVehicleSpline*, i32);
    i32 resets {};
    void ResetVehicleReactTicks() { ++resets; }
    float defaultOffsets[15] {0,0,50,100,125,0,0,50,100,125,0,0,50,100,125};
    f32* SubSectionOffsets = defaultOffsets;
    f32 LaneLengths[10] {};
    i32 NumVehiclesAfterDist(i32, f32);
    f32 CenterLength(i32 a, i32 b) { assert(a == 1 && b == 3); return 100; }
    f32 SubSectionLength(i32 a, i32 b) { return SubSectionOffsets[b]-SubSectionOffsets[a]; }
    f32 SubSectionDist(f32 distance, i32 lane);
    void SubSectionPt(Vector3&, i32, i32, f32);
    void PushVehicle(aiVehicleSpline*, i32);
    void PopVehicle(aiVehicleSpline* v, i32 lane) { assert(v == Splines[lane]); ++pops; }
    i32 RemoveVehicle(aiVehicleSpline*, int lane) { return removed = lane+1; }
    int added {};
    f32 addedPosition {};
    void AddVehicle(aiVehicleSpline*, int lane, f32 position) { added = lane+1; addedPosition = position; }
    int removed {};
    int pops {};
    i32 Index(f32 d, i32) { return d < 50 ? 2 : 3; }
    void IntersectionEntryPt(Vector3& p, i32 lane, f32 d) { SubSectionPt(p, lane, 3, d); }
    void IntersectionEntryVector(Vector3& v, f32 length) { v = {0,0,length}; }
    void IntersectionExitVector(Vector3& v, f32 length) { v = {0,0,length}; }
    void SubSectionDir(Vector3& v, int, int, f32 length) { v = {0,0,length}; }
};
constexpr int INST_FLAG_COLLIDED_PLAYER = 0x4000;
struct mmCar {
    struct {
        int ChainId, Flags, CarFlags;
        bool siren;
        bool TestFlags(int flags) { return Flags & flags; }
        bool HasSiren() { return siren; }
    } Model;
    struct {
        struct { Matrix34 Matrix, World; Vector3 LinearMomentum, AngularMomentum; } ICS;
        f32 Speed, SpeedMPH, CurrentDamage, MaxDamageScaled, Steering, Brakes;
        i16 CurrentLOD;
        struct { f32 Throttle; } Engine;
        struct { f32 FricMultiplier; } BackLeft, BackRight;
        Audio* PoliceCarAudio;
        struct { i32 CurrentGear; i32 GetCurrentGear() { return CurrentGear-1; } } Trans;
        struct { int State; } Stuck;
    } Sim;
};
struct mmIntersection {
    Vector3 start, end;
    void InitSegment(Vector3 a, Vector3 b, void*, int type, int z) {
        assert(type == 2 && !z); start = a; end = b;
    }
};
struct Physics {
    bool blocked;
    bool CollideLOS(mmIntersection* p, int mode, i16 source, i16 target) {
        assert(mode == 4);
        if (source == 1) assert(target == 2 && p->start.y == 3.5f && p->end.y == 3.5f);
        else assert(source == 7 && !target && p->start.y == p->end.y && (p->start.y == 1 || p->start.y == 3.5f));
        return blocked;
    }
} PHYS {};
struct State { bool ChaseOpponents, SuperCops; } MMSTATE {};
struct Opp { mmCar Car; };
struct aiVehiclePolice;
struct MapProbe {
    mmCar* PlayerCar;
    i32 NumPolice;
    aiVehiclePolice* patrol[4];
    aiVehiclePolice* Police(i32 i) { return patrol[i]; }
    int NumOpponents, NumPaths, UpdateCount;
    float SpeedRacerCheat = 1;
    bool ChooseNextLaneLink(aiRailSet* rail) { rail->NextLink = nullptr; return false; }
    bool visible = true;
    int recycled {};
    bool FindAmbAppRoad(i32) { return visible; }
    void AddAmbient(aiVehicleSpline*) { ++recycled; }
    Opp other;
    Opp* Opponent(int i) { assert(!i); return &other; }
    aiPath road;
    aiPath* Path(int i) { assert(!i); return &road; }
    i16 component, currentId = 4;
    f32 lateral;
    int DeterminePerpMapComponent(Matrix34&, aiRailSet*, i16* type, i16*, f32*, f32* side, i16*) {
        *type = component; *side = lateral; return 0;
    }
    int DetermineOppMapComponent(Matrix34&, aiRailSet*, i16* type, i16* vertex, f32* distance, f32* side,
                                 i16* room, f32* offset, f32 speed, i16 prev, i16 path) {
        assert(prev == 1 && !path && speed == 12);
        *type = 1; *vertex = 2; *distance = 10; *side = 21; *room = 7; *offset = 1; return currentId;
    }
} AIMAP {};
struct PoliceRaceData { int BehaviourFlags; };
struct Race {
    struct {
        PoliceRaceData data;
        int Size() { return 2; }
        void* Access(int id) { assert(id == 2); return &data; }
    } Police;
};
struct aiVehiclePolice {
    i16 OppId; Race* RaceData;
    int State, LastState, configs;
    mmCar Car;
    aiRailSet RailSet;
    int escapes;
    void PerpEscapes(u8 explosion) { escapes += 1 + explosion; LastState = State; State = 0; }
    void ConfigCar() { ++configs; }
};
struct Force {
    int registrations;
    bool RegisterPerp(mmCar*, mmCar*) { ++registrations; return true; }
    int state = 1;
    int State(mmCar*, mmCar*, f32 distance) { assert(distance >= 0); return state; }
};
constexpr int CAR_NOT_STUCK = 0;
struct aiGoalChase {
    struct { i32 State, resets, updates; void Reset() { ++resets; } void Update() { ++updates; } } Stuck;
    i16 State, LastState, PrevMapCompType, NumBehaviors, BehaviourStates[4], ApprehendState;
    i16 CurMapCompIdx, CurMapCompType, CurRdVertIdx, CurCullRoom;
    f32 SeparationDist, DistToSide, TargetOffset;
    bool StartedChase;
    int UpdateCount;
    aiVehiclePolice* PoliceVehicle;
    mmCar* PoliceCar;
    aiRailSet* RailSet;
    void Init(); void Reset();
    bool* StopId;
    bool* BackupId;
    mmCar** TargetCar;
    Force* PoliceForce;
    struct { f32 time; f32 Time() { return time; } void Reset() { time = 0; } } WaitTimer;
    f32 WaitTime, PerpRoadDist;
    i16 PerpMapCompIdx, PerpMapCompType, PerpRdVertIdx, PerpCullRoom;
    aiVehiclePolice* DetectCopCollision();
    void AvoidCopCollision(aiVehiclePolice*);
    Vector3* TargetPos;
    f32 Offset, Brake, Throttle, PerpDistToSide, ForwardDist, SideDist, Dist2Perp, Angle;
    i16 PrevMapCompIdx;
    void Update();
    int decision, plans;
    bool route = true, ambient;
    int PlanRoute() { ++plans; return route; }
    int DetectAmbientCollision(i32* collision) { *collision = 0; return ambient; }
    void AvoidAmbientCollision(i32 collision) { assert(!collision); decision = 1; }
    void CloseInOpenArea() { decision = 2; }
    void CloseInRoad() { decision = 3; }
    void Follow() { decision = 4; }
    void Push() { decision = 5; }
    void Block() { decision = 6; }
    void Barricade() { decision = 7; }
    bool Speeding(mmCar* car) { return car->Sim.Speed > 40; }
    bool Stopped(mmCar* car) { return car->Sim.Speed < 1; }
    bool Collision(mmCar*) { return false; }
    b32 Context(); i32 Fov(mmCar*); i32 OffRoad(mmCar*); i32 HitMe(mmCar*); i32 IsPerpACop(mmCar*);
};
f32 frand() { return ++draws % 2 ? 0.25f : 0.5f; }
void Displayf(const char*, ...) { ++dumps; }
'''


FIXTURE = r'''

int main()
{
    aiPath path;
    aiVehicleSpline cars[4] {};
    auto& rail = cars[0].RailSet;
    rail.CurLink = &path;
    aiGoalRandomDrive drive(&rail, cars);
    assert(rail.ExheedLimit == 0 && rail.VehicleAccelFactor == 5.75f && rail.SeparationDist == 1.75f);
    assert(rail.IntersectionReactDist == 25);
    for (int n : {8,6,4,2,0}) {
        aiRailSet other {};
        aiGoalRandomDrive tmp(&other, cars+1);
        assert(other.ExheedLimit == n);
    }
    rail.TargetVelocity = rail.CurAccelFactor = 20;
    drive.UpdateCount = 2;
    drive.Init();
    assert(!rail.TargetVelocity && !rail.CurAccelFactor && !drive.UpdateCount && drive.Priority());
    cars[0].State = 2;
    assert(drive.Context());
    path.Splines[1] = cars+1;
    path.NumVehicles[1] = 3;
    cars[1].Prev[1] = cars+2; cars[2].Prev[1] = cars+3;
    cars[1].RailSet.RoadDist = 50; cars[2].RailSet.RoadDist = 30; cars[3].RailSet.RoadDist = 25;
    assert(path.NumVehiclesAfterDist(1,25) == 2 && !path.NumVehiclesAfterDist(4,0));
    rail.CurLane = rail.TargetLane = 1;
    rail.RoadDist = 25;
    drive.CalcLane = 1;
    drive.Update();
    assert(drive.CalcLane && !path.added && !cars[0].updates && cars[0].CurReactTicks == 1);
    rail.RoadDist = 26;
    drive.Update();
    assert(!drive.CalcLane && path.added == 1 && !rail.TargetLane && drive.UpdateCount == 2);
    assert(rail.RailType == 2 && rail.ResumeDist == 55 && rail.TurnDist == 29 && path.addedPosition == 26);
    path.NumVehicles[0] = 3;
    drive.SolveLane();
    assert(rail.TargetLane == 2);
    Matrix34 pose = IDENTITY;
    mmCar police {};
    AIMAP.PlayerCar = &police;
    cars[0].Matrix = &pose;
    cars[0].CurSpeed = 2;
    cars[0].collision = true;
    pose.m3 = {25, 8, 0};
    drive.Update();
    assert(cars[0].State == 2 && cars[0].updates == 1);
    pose.m3 = {24, 100, 0};
    drive.Update();
    assert(!drive.Context() && !drive.UpdateCount && cars[0].LastState == 2 && cars[0].State == 8);
    assert(cars[0].updates == 2 && cars[0].CurReactTicks == 3);
    drive.Dump();
    assert(dumps == 2);

    Race data {};
    aiVehiclePolice vehicle {1, &data};
    aiGoalChase chase {};
    chase.PoliceVehicle = &vehicle;
    chase.PoliceCar = &police;
    chase.RailSet = &rail;
    for (int mask = 0; mask < 16; ++mask) {
        data.Police.data.BehaviourFlags = mask;
        chase.Init();
        assert(chase.State == 9 && chase.LastState == 9 && chase.PrevMapCompType == 1);
        constexpr int states[] {3,5,1,7};
        int j = 0;
        for (int i = 0; i < 4; ++i)
            if (mask & (1 << i)) assert(chase.BehaviourStates[j++] == states[i]);
        assert(j == chase.NumBehaviors);
    }
    vehicle.OppId = 2;
    chase.Init();
    assert(!chase.NumBehaviors && chase.Stuck.resets == 17);
    police.Sim.Speed = 12;
    police.Sim.ICS.Matrix.m3 = {4,8,-3};
    path.CenterVerts[2] = {1, 2, -1};
    path.VertXDirs[2] = {1, 0, 0};
    chase.Reset();
    assert(!path.blocked && police.Sim.Trans.CurrentGear == 2 && chase.SeparationDist == -10);
    assert(chase.CurMapCompIdx == 4 && chase.DistToSide == -3 && chase.CurCullRoom == 7);
    mmCar player {}, *target = nullptr;
    bool stopped = false, backing = false;
    Force force {};
    chase.PoliceForce = &force;
    chase.StopId = &stopped;
    chase.BackupId = &backing;
    chase.TargetCar = &target;
    police.Sim.ICS.Matrix = IDENTITY;
    police.Model.ChainId = 1;
    player.Sim.ICS.Matrix = IDENTITY;
    player.Model.ChainId = 2;
    player.Sim.Speed = 50;
    AIMAP.PlayerCar = &player;
    AIMAP.NumPaths = 1;
    AIMAP.road.LaneLengths[6] = 10;
    AIMAP.component = 1;
    AIMAP.lateral = 10;
    assert(!chase.OffRoad(&player));
    AIMAP.lateral = 11;
    assert(chase.OffRoad(&player));
    AIMAP.component = 2;
    assert(!chase.OffRoad(&player));
    player.Sim.ICS.Matrix.m3.z = 10;
    assert(!chase.Context() && stopped);
    player.Sim.ICS.Matrix.m3.z = -75;
    assert(!chase.Context());
    player.Sim.ICS.Matrix.m3.z = -74;
    PHYS.blocked = true;
    assert(!chase.Context());
    PHYS.blocked = false;
    player.Model.siren = true;
    assert(!chase.Context());
    player.Model.siren = false;
    assert(chase.Context() && !stopped && target == &player && vehicle.configs == 1);
    assert(vehicle.State == 3 && chase.State == 4 && force.registrations == 1);
    assert(!chase.Context() && stopped);
    chase.WaitTimer.time = 1;
    assert(chase.Context() && !stopped);
    backing = true;
    assert(!chase.Context());
    backing = false;
    vehicle.State = 1;
    AIMAP.PlayerCar = nullptr;
    AIMAP.NumOpponents = 1;
    AIMAP.other.Car = player;
    assert(!chase.Context());
    MMSTATE.ChaseOpponents = true;
    assert(chase.Context() && target == &AIMAP.other.Car && chase.WaitTime == 1.25f);
    assert(force.registrations == 2 && vehicle.configs == 1);

    aiVehiclePolice frontCar {}, secondCar {}, rearCar {}, farCar {};
    AIMAP.NumPolice = 4;
    AIMAP.patrol[0] = &rearCar; AIMAP.patrol[1] = &farCar;
    AIMAP.patrol[2] = &frontCar; AIMAP.patrol[3] = &secondCar;
    rearCar.Car.Sim.ICS.Matrix = IDENTITY;
    rearCar.Car.Sim.ICS.Matrix.m3.z = 1;
    farCar.Car.Sim.ICS.Matrix = IDENTITY;
    farCar.Car.Sim.ICS.Matrix.m3 = {10,0,-10};
    assert(!chase.DetectCopCollision());
    frontCar.Car.Sim.ICS.Matrix = secondCar.Car.Sim.ICS.Matrix = IDENTITY;
    frontCar.Car.Sim.ICS.Matrix.m3 = {2,0,-5};
    secondCar.Car.Sim.ICS.Matrix.m3 = {0,0,-10};
    assert(chase.DetectCopCollision() == &frontCar);
    Vector3 avoidance;
    chase.TargetPos = &avoidance;
    frontCar.RailSet.LSideDist = 2;
    frontCar.RailSet.RSideDist = 1;
    rail.RSideDist = 1; rail.LSideDist = 3;
    chase.AvoidCopCollision(&frontCar);
    assert(avoidance.x == 4.5f && !avoidance.y && avoidance.z == 11);
    assert(!chase.Brake && chase.Throttle == .5f);
    frontCar.Car.Sim.ICS.Matrix.m3.x = -2;
    chase.AvoidCopCollision(&frontCar);
    assert(avoidance.x == -7.5f);
    AIMAP.NumPolice = 0;

    // Pursuit state transitions, driving decisions, and siren activation.
    City::View camera {};
    city.Camera = &camera;
    Audio sound {};
    auto& car = police.Sim;
    car.PoliceCarAudio = &sound;
    car.ICS.World = IDENTITY;
    car.ICS.World.m3 = {3,4,5};
    car.ICS.LinearMomentum = {4,0,0};
    car.ICS.AngularMomentum = {2,0,0};
    path.LaneLengths[6] = 10;
    rail.RSideDist = 1;
    AIMAP.component = 1;
    AIMAP.PlayerCar = target = &player;
    player.Sim.Trans.CurrentGear = 2;
    player.Sim.SpeedMPH = 35;
    player.Sim.ICS.Matrix.m3 = {0,0,-50};
    chase.NumBehaviors = 1;
    chase.BehaviourStates[0] = 7;
    chase.Update();
    assert(chase.StartedChase && chase.LastState == 1 && chase.ApprehendState == 7);
    assert(chase.PrevMapCompIdx == 4 && chase.PrevMapCompType == 1);
    assert(chase.ForwardDist == 50 && chase.Dist2Perp == 50 && !chase.SideDist);
    assert(chase.DistToSide == 7.5f && !car.Steering && car.Engine.Throttle == 1 && !car.Brakes);
    assert(car.BackLeft.FricMultiplier == 1 && car.BackRight.FricMultiplier == 1);
    assert(car.ICS.AngularMomentum.x == 1 && car.ICS.LinearMomentum.x == 5);
    assert(police.Model.CarFlags == CAR_FLAG_SIREN_ON && sound.starts == 1 && cones == 2);
    sim.elapsed = .25f;
    player.Sim.ICS.Matrix.m3 = {50,0,0};
    chase.Update();
    assert(car.Steering == 1 && car.ICS.AngularMomentum.x == 1 && sound.starts == 1 && cones == 4);
    for (int n = 1; n <= 6; ++n) {
        chase.ApprehendState = n;
        chase.Update();
        assert(chase.decision == 5 + (n-1)/2);
    }
    chase.NumBehaviors = 0;
    chase.Update();
    assert(chase.decision == 4);
    chase.ambient = true;
    chase.Update();
    assert(chase.decision == 1);
    chase.ambient = false;
    player.Sim.SpeedMPH = 20;
    chase.Update();
    assert(chase.decision == 3);
    PHYS.blocked = true;
    chase.Update();
    assert(chase.decision == 4);
    AIMAP.component = 0;
    chase.Update();
    assert(!chase.StartedChase && vehicle.escapes == 1);
    PHYS.blocked = false;
    int before = cones;
    car.PoliceCarAudio = nullptr;
    chase.Update();
    assert(chase.decision == 2 && chase.StartedChase && cones == before+2);
    AIMAP.component = 2;
    player.Sim.SpeedMPH = 50;
    chase.Update();
    assert(chase.LastState == 4 && chase.decision == 4);
    before = cones;
    chase.route = false;
    chase.Update();
    assert(cones == before);
    chase.route = true;
    chase.Stuck.State = CAR_STUCK;
    chase.DistToSide = -1;
    chase.Update();
    assert(chase.State == 5 && car.Steering == 1 && !car.Brakes && cones == before);
    car.Stuck.State = CAR_STUCK;
    car.CurrentLOD = 1;
    chase.Update();
    assert(backing && !chase.UpdateCount && !car.ICS.LinearMomentum.Mag2() && !car.ICS.AngularMomentum.Mag2());
    backing = false;
    car.CurrentLOD = 0;
    path.Normals[2] = {0,1,0};
    path.VertZDirs[2] = {0,0,1};
    chase.Update();
    assert(car.ICS.Matrix.m0.x == -1 && car.ICS.Matrix.m1.y == 1 && car.ICS.Matrix.m2.z == 1);
    car.Stuck.State = chase.Stuck.State = CAR_NOT_STUCK;
    AIMAP.currentId = -1;
    chase.Update();
    assert(chase.State == 10 && !chase.StartedChase && vehicle.escapes == 3);
    AIMAP.currentId = 4;
    car.CurrentDamage = 5;
    MMSTATE.SuperCops = true;
    chase.Update();
    assert(chase.State == 4 && chase.StartedChase && vehicle.escapes == 3);
    MMSTATE.SuperCops = false;
    chase.Update();
    assert(vehicle.State == 10 && !chase.StartedChase && vehicle.escapes == 5);
    car.CurrentDamage = 0;
    target = nullptr;
    chase.Update();
    assert(vehicle.escapes == 6);

    aiPath first, next;
    aiPath::Intersection junction {{0,0,110}};
    first.Sink = &junction;
    for (int i = 0; i < 5; ++i)
    {
        first.LaneVertices[i] = {0,0,first.defaultOffsets[i]};
        next.LaneVertices[i] = {0,0,next.defaultOffsets[i]+120};
        first.VertXDirs[i] = next.VertXDirs[i] = {1,0,0};
    }
    Model model {0x81};
    cars[0].Inst = &model;
    rail.CurLink = &first; rail.NextLink = &next;
    rail.CurLane = rail.TargetLane = rail.NextLane = 0;
    first.PushVehicle(cars, 0);
    rail.FrontBumperDist = 5;
    rail.LaneRandomness = .5f;
    rail.RoadDist = 20;
    drive.Reset();
    assert(city.parented == 1 && model.flags == 1 && drive.CalcLane);
    assert(rail.SSIdx == 2 && rail.WaitCount == 9999 && rail.TurnDist == 50);
    assert(rail.a.x == .5f && rail.b.z == 50 && pose.m3.z == 20);
    assert(!cars[0].CurReactTicks && std::abs(cars[0].OOTurnDist - .02f) < 1.e-6f);
    rail.RoadDist = 80;
    drive.Reset();
    assert(!drive.CalcLane && rail.SSIdx == 3 && rail.b.z == 95 && rail.SubSectionDist == 30);
    assert(rail.TurnDist == 45 && std::abs(pose.m3.z - 83.333f) < .001f);
    rail.RoadDist = 102;
    drive.Reset();
    assert(rail.RailType == 1 && pose.m3.z == 110 && rail.TurnDist == 20 && rail.SubSectionDist == 7);
    rail.RoadDist = 130;
    drive.Reset();
    assert(first.pops == 1 && rail.CurLink == &next && !rail.NextLink && next.Splines[0] == cars);
    assert(!rail.RailType && rail.RoadDist == 15 && pose.m3.z == 135 && city.parented == 4);
    next.PushVehicle(cars+1, 0);
    assert(next.NumVehicles[0] == 2 && next.Vehicles[0] == cars+1);
    assert(cars[0].Prev[0] == cars+1 && cars[1].Next[0] == cars);
    assert(next.SubSectionDist(50, 0) == 50 && next.SubSectionDist(150, 0) == 25);
    assert(next.SubSectionDist(20, -1) == -1);
    rail.CurLink = &first;
    rail.NextLink = &next;
    rail.SSIdx = 2;
    rail.SubSectionDist = rail.TurnDist;
    drive.SolveRailType();
    assert(rail.SSIdx == 2);
    rail.SubSectionDist += 8;
    drive.SolveRailType();
    assert(rail.SSIdx == 3 && rail.SubSectionDist == 8 && rail.TurnDist == 45 && !rail.RailType);
    rail.SubSectionDist = 46;
    drive.SolveRailType();
    assert(rail.RailType == 1 && rail.SubSectionDist == 1 && rail.TurnDist == 25);
    next.Vehicles[0] = next.Splines[0] = nullptr;
    next.NumVehicles[0] = 0;
    rail.SubSectionDist = 29;
    model.Indicators = 1;
    drive.SolveRailType();
    assert(rail.CurLink == &next && !rail.RailType && rail.SSIdx == 2 && rail.RoadDist == 4);
    assert(!model.Indicators && next.NumVehicles[0] == 1 && rail.TurnDist == 50);
    rail.RailType = 2;
    rail.CurLane = 1;
    rail.SubSectionDist = 55;
    rail.ResumeDist = 15;
    drive.SolveRailType();
    assert(!rail.RailType && rail.CurLane == 0 && rail.RoadDist == 20 && next.removed == 2);
    rail.RailType = 1;
    rail.SubSectionDist = 60;
    rail.NextLink = &first;
    AIMAP.visible = false;
    next.OncomingPath = &next;
    drive.SolveRailType();
    assert(AIMAP.recycled == 1 && city.ObjectsChain.removed == 1 && entity.detached == 1);
    rail.CurLink = &first;
    rail.CurLane = 0; rail.TargetLane = 1;
    rail.RoadDist = 24;
    rail.SubSectionDist = 24;
    rail.TurnDist = 50;
    rail.a = {0,0,0}; rail.b = {0,0,50};
    cars[0].OOTurnDist = .02f;
    for (int i = 0; i < 5; ++i) first.LaneVertices[5+i] = {4,0,first.defaultOffsets[i]};
    drive.ChangeLanes();
    assert(rail.RailType == 2 && rail.ResumeDist == 53.75f && model.Indicators == 2);
    assert(first.added == 2 && first.addedPosition == 24);
    assert(std::abs(rail.a.z-24)<.001f && rail.b.x == 4.5f && !rail.SubSectionDist);
    first.AlwaysGo = 1;
    assert(drive.OkayToEnterIntersection() && AIMAP.road.resets == 1);
    first.AlwaysGo = 0;
    first.AlwaysStop = 1;
    assert(!drive.OkayToEnterIntersection());
    first.AlwaysStop = 0;
    first.IntersectionType = AI_INTERSECTION_TRAFFIC_LIGHT;
    Light light {1};
    Light* lights[] {&light};
    LightSet set {1, lights};
    junction.TrafficLights = &set;
    assert(!drive.OkayToEnterIntersection());
    light.State = 3;
    assert(drive.OkayToEnterIntersection());
    first.StopLightIndex = 1;
    assert(!drive.OkayToEnterIntersection());
    first.IntersectionType = AI_INTERSECTION_STOP;
    junction.NumSourcePaths = 2;
    junction.roads[0] = &first;
    junction.roads[1] = &next;
    cars[0].CurSpeed = 0;
    rail.RailType = 0;
    rail.RoadDist = 94.5f;
    assert(cars[0].DistanceToIntersection() == .5f);
    next.Splines[0] = cars+1;
    cars[1].RailSet.CurLink = &next;
    cars[1].RailSet.WaitCount = 1;
    AIMAP.UpdateCount = 8;
    drive.Stopped = 0;
    assert(!drive.OkayToEnterIntersection() && drive.Stopped && rail.WaitCount == 8);
    cars[1].RailSet.WaitCount = 9;
    assert(drive.OkayToEnterIntersection());
    rail.NextLink = &next;
    rail.CurLane = rail.NextLane = rail.TargetLane = 0;
    cars[1].RailSet.NextLink = &first;
    cars[1].RailSet.EnterInt = 1;
    pose = IDENTITY;
    next.LaneVertices[3].x = -2;
    first.LaneVertices[1].x = 2;
    assert(drive.AnyVehiclesComingThisWay());
    first.LaneVertices[1].x = -1;
    assert(!drive.AnyVehiclesComingThisWay());
    next.Vehicles[0] = cars+1;
    cars[1].RailSet.BackBumperDist = 2;
    cars[1].RailSet.RoadDist = 8;
    assert(!next.RoadCapacity(cars, 0));
    cars[1].RailSet.RoadDist = 9;
    assert(next.RoadCapacity(cars, 0));
    cars[0].CurSpeed = 10;
    drive.AvoidCollision(cars+1, 4);
    assert(!cars[0].CurSpeed && !rail.TargetVelocity);
    cars[0].CurSpeed = 10;
    cars[1].CurSpeed = 4;
    rail.RailType = 0;
    rail.SeparationDist = 1;
    drive.AvoidCollision(cars+1, 15);
    assert(rail.TargetVelocity == 4 && rail.CurAccelFactor == -6);
    first.AlwaysStop = 1;
    rail.TargetVelocity = 10;
    rail.IntersectionReactDist = 25;
    rail.EnterInt = 0;
    cars[0].CurReactTicks = 10;
    rail.SubSectionDist = 0;
    rail.RoadDist = 89.75f;
    sim.dt = .1f;
    AIMAP.SpeedRacerCheat = 2;
    drive.SolveVelocity();
    assert(!rail.TargetVelocity && rail.CurAccelFactor == -10 && cars[0].CurSpeed == 8);
    assert(std::abs(rail.RoadDist - 91.35f) < 1e-5f && std::abs(rail.SubSectionDist - 1.6f) < 1e-5f);
    first.AlwaysStop = 0;
    first.AlwaysGo = 1;
    drive.SolveVelocity();
    assert(rail.EnterInt && rail.CurAccelFactor > 0 && rail.TargetVelocity > 15 && model.Indicators == 1);
    auto& front = cars[1].RailSet;
    front.CurLink = &first;
    front.CurLane = rail.CurLane = 0;
    rail.RoadDist = 15;
    front.RoadDist = 23;
    front.RailType = 0;
    assert(cars[0].DistanceToVehicle(cars+1) == 8);
    assert(cars[0].TotLength() == 6);
    front.RailType = 2;
    front.SubSectionDist = 4;
    assert(cars[0].DistanceToVehicle(cars+1) == 12.75f);
    rail.RailType = 2;
    rail.TurnDist = 30; rail.SubSectionDist = 12; rail.ResumeDist = 45;
    assert(cars[0].DistanceToVehicle(cars+1) == 8);
    assert(cars[0].DistanceToIntersection() == 68);
    front.RailType = 0;
    assert(cars[0].DistanceToVehicle(cars+1) == -4);
    rail.RailType = 1;
    assert(cars[0].DistanceToIntersection() == 9999);
    assert(cars[0].DistanceToVehicle(cars+1) == 41);
    front.RailType = 1;
    assert(cars[0].DistanceToVehicle(cars+1) == -8);
    front.RailType = 2;
    assert(cars[0].DistanceToVehicle(cars+1) == 9999);
    Matrix34 ahead = IDENTITY;
    ahead.m3 = {3,0,-4};
    cars[1].Matrix = &ahead;
    front.RailType = 3;
    assert(cars[0].DistanceToVehicle(cars+1) == 5);
    cars[0].Next[0] = cars+1;
    AIMAP.PlayerCar = &police;
    police.Sim.ICS.Matrix.m3 = {0,0,-6};
    assert(cars[0].IsAmbientBlockingPlayer());
    police.Sim.ICS.Matrix.m3.z = -2;
    assert(!cars[0].IsAmbientBlockingPlayer());
    rail.TargetLane = -1;
    assert(!cars[0].IsAmbientBlockingPlayer());
}
'''


if __name__ == "__main__":
    unittest.main()
