"""Portable Open1560 vehicle traffic lifecycle and goal dispatch."""

from hashlib import sha256


def _stuck_layout(text):
    # The original aiStuck reads floating-point timing, rotation and
    # threshold fields (game.asm:134463-134808). Match those stack types.
    for old, new in (
        ("class mmCarSim;", "class asInertialCS;\nclass mmCarSim;"),
        ("    i32 field_28;", "    f32 StuckTime;"),
        ("    Vector3 field_2C;", "    Vector3 LastPosition;"),
        ("    i32* ICS;", "    asInertialCS* ICS;"),
        *((f"    i32 {name};", f"    f32 {name};") for name in
          ("TimeThresh", "PosThresh", "MoveThresh", "PosThreshSqr", "MoveThreshSqr", "RotAmount")),
    ):
        if text.count(old) != 1:
            raise ValueError("Unexpected aiStuck layout")
        text = text.replace(old, new)
    return text


def _police_layout(text):
    # The vehicle observes perps_[0] at +0x0c during the pedestrian sequence.
    field = "    mmCar* perps_[MaxPerps] {};"
    if text.count(field) != 1:
        raise ValueError("Unexpected aiPoliceForce layout")
    return text.replace(field, "    friend class aiVehiclePolice;\n" + field)


def _vehicle_police(text):
    # b16 is bool in standalone builds. The stop, backup and chase goals
    # must point to the same flags, including when bool is one byte.
    old = "    i16 StopId;\n    i16 BackupId;"
    if text.count(old) != 1:
        raise ValueError("Unexpected aiVehiclePolice layout")
    return text.replace(old, "    alignas(i16) b16 StopId;\n    alignas(i16) b16 BackupId;")


def _chase_layout(text):
    for old, new in (
        ("mmCar** arg3, i16* arg4, Vector3* arg5, i16* arg6", "mmCar** arg3, b16* arg4, Vector3* arg5, b16* arg6"),
        ("    mmCar* TargetCar;", "    mmCar** TargetCar;"),
        ("    i32* StopId;", "    b16* StopId;"),
        ("    i16* TargetPt;", "    b16* BackupId;"),
        # game.asm:125912-126066. The two blocked ranges use an 8-byte stride.
        ("    i32 field_EC;\n    i32 field_F0;\n    u8 field_F4[0xAC];\n"
         "    i32 field_1A0;\n    i32 field_1A4;\n    i32 field_1A8;",
         "    f32 NearObstacles[12][2] {};\n    f32 FarObstacles[12][2] {};"),
    ):
        if text.count(old) != 1:
            raise ValueError("Unexpected aiGoalChase layout")
        text = text.replace(old, new)
    return text


PORTS = {
    "mmai/aiVehiclePolice.h": ("ed6b51103d862f98e1cb52cf389f1b5cf0017bbf3669453608f6dff239ffa75c", _vehicle_police),
    "mmai/aiGoalChase.h": ("e1b7d4c735d23567628962eebf0dc84bdc29ae178a0b6426770f5793b475a9b1", _chase_layout),
    "mmai/aiPoliceForce.h": ("6c78ef5d43d339b44bdebd4079d507a142246a3f1325a7ba06e2f93acbfbcec2", _police_layout),
    "mmai/aiStuck.h": ("546bb5541dfce7d78fb92476623d7f3f84f126de1e6b846c5f69aa995fe3c58d", _stuck_layout),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 traffic assembly")
    return _SOURCE


_SOURCE = r"""
#include "arts7/sim.h"
#include "dyna7/gfx.h"
#include "mmai/aiData.h"
#include "mmai/aiGoalAvoidPlayer.h"
#include "mmai/aiGoalBackup.h"
#include "mmai/aiGoalChase.h"
#include "mmai/aiGoalCollision.h"
#include "mmai/aiGoalFollowWayPts.h"
#include "mmai/aiGoalRandomDrive.h"
#include "mmai/aiGoalRegainRail.h"
#include "mmai/aiGoalStop.h"
#include "mmai/aiIntersection.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiPoliceForce.h"
#include "mmai/aiVehicleAmbient.h"
#include "mmai/aiVehicleMGR.h"
#include "mmai/aiVehicleOpponent.h"
#include "mmai/aiVehiclePolice.h"
#include "mmai/aiaudiomanager.h"
#include "mmaudio/manager.h"
#include "mmcar/opponentcaraudio.h"
#include "mmcar/policecaraudio.h"
#include "mmcity/cullcity.h"
#include "mmcity/ped.h"
#include "mmcityinfo/state.h"
#include "mmdyna/poly.h"
#include "mmphysics/phys.h"
#include "vector7/const.h"
#include "vector7/matrix44.h"
#include "vector7/randmath.h"
#include <cmath>

#ifndef ARTS_DEV_BUILD
// Implemented in the staged effects unit, declared only for debug in gfx.h.
ARTS_IMPORT void DrawLabelf(Vector3&, aconst char*, ...);
#endif

// game.asm:126614-126692. List::Access uses one-based indexing.
void aiVehicle::Init(i32 id)
{
    OppId = i16(id);
}

void aiVehicle::Reset()
{
    UpdateGroup = 0;
}

void aiVehicle::Update()
{
    if (UpdateGroup != AIMAP.UpdateGroup)
        return;
    for (i32 i = 1; i <= Goals.Size(); ++i)
    {
        auto* goal = static_cast<aiGoal*>(Goals.Access(i));
        if (goal->Context())
        {
            if (!goal->UpdateCount)
                goal->Reset();
            goal->Update();
        }
    }
    UpdateGroup = !UpdateGroup;
}

// game.asm:101518-101572. Shared Hermite coefficients at stru_6A7B58
// are written on each rail construction before sampling the lane offset.
static Matrix44 TrafficHermite;

aiRailSet::aiRailSet()
{
    TrafficHermite.m0 = {2, -2, 1, 1};
    TrafficHermite.m1 = {-3, 3, -2, -1};
    TrafficHermite.m2 = {0, 0, 1, 0};
    TrafficHermite.m3 = {1, 0, 0, 0};
    LaneRandomness = f32(std::sin(double(frand()) * 6.2831f) * 0.5);
}

// game.asm:111057-111125, 111368-111432, 113492-113517.
aiVehicleSpline::aiVehicleSpline() : Inst(nullptr), Matrix(nullptr)
{
    TotReactTicks = i16(8 - i32(double(frand()) * -17.0));
}

aiVehicleSpline::~aiVehicleSpline()
{
    delete Inst;
}

void aiVehicleSpline::Reset()
{
    for (i32 i = 0; i < 4; ++i)
        Next[i] = Prev[i] = nullptr;
    aiVehicle::Reset();
}

void aiVehicleSpline::Update()
{
    const double turn = double(Sim()->GetUpdateDelta()) * CurSpeed * AIMAP.SpeedRacerCheat + TireRotation;
    constexpr f32 period = 6.283185482025146484375f;
    TireRotation = f32(turn > period ? turn - period : turn);
    aiVehicle::Update();
}

void aiVehicleSpline::ResetReactTicks()
{
    // flt_61B9C8 is 0x3c23d70a. Preserve the exact cutoff even on x87.
    for (auto* car = this; car && car->CurSpeed < 0x1.47ae14p-7f; car = car->Prev[car->RailSet.TargetLane])
        car->CurReactTicks = 0;
}

void aiVehicleSpline::DrawId()
{
    Vector3 pos = Matrix->m3;
    pos.y += 4.4f;
    DrawLabelf(pos, "%d"_xconst, i32(OppId));
}

// game.asm:95494-95563, 96135-96179, 96877-97199.
aiVehicleAmbient::~aiVehicleAmbient()
{
    delete Matrix;
    delete CollisionGoal;
    delete RandomDriveGoal;
    delete RegainRailGoal;
    delete AvoidPlayerGoal;
}

void aiVehicleAmbient::Impact(i32 active)
{
    CurSpeed = 0;
    RailSet.TargetVelocity = f32(double(RailSet.CurLink->SpeedLimit) + RailSet.ExheedLimit + 0.0001f);
    RandomDriveGoal->UpdateCount = 0;
    CollisionGoal->UpdateCount = 0;
    RegainRailGoal->UpdateCount = 0;
    AvoidPlayerGoal->UpdateCount = 0;
    LastState = State;
    State = active ? 6 : (Tries == 3 ? 10 : 7);
}

void aiVehicleAmbient::DrawId()
{
    aiVehicleSpline::DrawId();
}

void aiVehicleAmbient::DrawBBox(i16 selected)
{
    auto rear = Matrix->m3 + Matrix->m2 * RailSet.BackBumperDist;
    auto front = Matrix->m3 + Matrix->m2 * -RailSet.FrontBumperDist;
    auto left = Matrix->m0 * RailSet.LSideDist;
    auto right = Matrix->m0 * RailSet.RSideDist;
    Vector3 a = rear - left, b = front - left, c = front + right, d = rear + right;
    a.y += 1;
    b.y += 1;
    c.y += 1;
    d.y += 1;
    DrawColor(selected ? ColBlue : ColRed);
    DrawLine(a, b);
    DrawLine(b, c);
    DrawLine(c, d);
    DrawLine(d, a);
}

// game.asm:99986-100041, 101506-101515. The compiler destroys the owned
// wheel, bound, integration and particle members in reverse declaration order.
aiVehicleActive::~aiVehicleActive() = default;
asBound* aiVehicleActive::GetBound() { return &Bound; }
asInertialCS* aiVehicleActive::GetICS() { return &ICS; }

// game.asm:94858-94975, 95039-95063, 95175-95203.
aiVehicleOpponent::aiVehicleOpponent() = default;

aiVehicleOpponent::~aiVehicleOpponent()
{
    WayPts.reset();
    StopGoal.reset();
    BackupGoal.reset();
}

void aiVehicleOpponent::DrawId()
{
    Vector3 pos = Car.Sim.ICS.Matrix.m3;
    pos.y += 4.4f;
    DrawLabelf(pos, "%d"_xconst, i32(OppId));
}

void aiVehicleOpponent::AddToAiAudMgr()
{
    ArAssert(AudIndexNumber == -1, "m_iIndexNumber == -1");
    auto* audio = Car.Sim.OpponentCarAudio;
    audio->CalculateDistToPlayer2();
    if (audio->DistanceToPlayer2 < MaxAudDist)
        AudIndexNumber = AiAudMgr()->AddVehicle(this);
}

// game.asm:81870-81992, 83840-83864.
aiVehiclePolice::aiVehiclePolice()
    : ChaseGoal(nullptr), BackupGoal(nullptr), StopGoal(nullptr), RandomDriveGoal(nullptr), Ped(nullptr)
{}

aiVehiclePolice::~aiVehiclePolice()
{
    delete ChaseGoal;
    delete BackupGoal;
    delete StopGoal;
    delete RandomDriveGoal;
}

void aiVehiclePolice::DrawId()
{
    Vector3 pos = Car.Sim.ICS.Matrix.m3;
    pos.y += 4.4f;
    DrawLabelf(pos, "%d"_xconst, i32(OppId));
}

// game.asm:118393-118397, 126695-126724, 127532-127592, 127952-127955.
void aiGoalStop::Init()
{
    UpdateCount = 0;
    Reset();
}

aiGoalFollowWayPts::aiGoalFollowWayPts()
    : StartLink(nullptr), LastLink(nullptr), NLastLink(nullptr), WayPtIds(nullptr)
{}

aiGoalFollowWayPts::~aiGoalFollowWayPts()
{
    delete[] WayPtIds;
    delete StartLink;
    delete LastLink;
    delete NLastLink;
}

b32 aiGoalFollowWayPts::Priority() { return true; }

// game.asm:127595-127949, 129454-129537.
aiPath* aiGoalFollowWayPts::DetRdSegBetweenInts(aiIntersection* first, aiIntersection* second)
{
    for (i32 i = 0; i < first->NumSinkPaths; ++i)
        for (i32 j = 0; j < second->NumSourcePaths; ++j)
            if (first->SinkPath(i) == second->SourcePath(j))
                return first->SinkPath(i);
    Displayf("ERROR: Can't determine a path between the two intersections.");
    return nullptr;
}

void aiGoalFollowWayPts::Init()
{
    CurLap = WayPtIdx = 1;
    Rail->CurLink = StartLink;
    auto* first = AIMAP.Intersection(GetWayPtId(WayPtIdx));
    auto* second = AIMAP.Intersection(GetWayPtId(WayPtIdx + 1));
    Rail->NextLink = DetRdSegBetweenInts(first, second);
    if (!Rail->NextLink)
    {
        Warningf("Nextlink was not set.");
        return;
    }
    auto& sim = Car->Sim;
    auto& matrix = sim.ICS.Matrix;
    sim.SetResetPos(*Rail->CurLink->CenterVertice(0));
    matrix.m3 = *Rail->CurLink->CenterVertice(0);
    auto heading = [](aiPath* path, i16 index) {
        const Vector3 to = *path->CenterVertice(index);
        const Vector3 from = *path->CenterVertice(index - 1);
        return std::atan2(double(to.x) - from.x, double(to.z) - from.z);
    };
    const double angle = heading(StartLink, 1);
    // The sine operand was stored as f32 before fsin; fcos used fpatan directly.
    const f32 c = f32(-std::cos(angle)), s = f32(std::sin(double(f32(angle))));
    matrix.m0 = {c, 0, s};
    matrix.m1 = {0, 1, 0};
    matrix.m2 = {-s, 0, c};
    LastMapCompType = -1;
    i16 outIndex = 0;
    CurMapCompIdx = i16(AIMAP.DetermineOppMapComponent(matrix, Rail, &CurMapCompType, &CurRdVertIdx,
        &Rail->RoadDist, &DistToSide, &outIndex, &TargetPtOffset, sim.Speed, LastMapCompType, StartLink->Id));
    double resetAngle = f32(angle);
    if (CurMapCompType == 1)
    {
        Rail->CurLink = AIMAP.Path(CurMapCompIdx);
        resetAngle = heading(Rail->CurLink, CurRdVertIdx);
    }
    sim.ResetRotation = f32(resetAngle + 3.14f);
    Stuck.Reset();
    UpdateCount = 0;
}

// game.asm:118455-118476, 134463-134809. aiStuck has its own thresholds,
// comparison directions and time scaling distinct from the player controller.
aiGoalChase::~aiGoalChase() = default;

aiStuck::aiStuck()
    : State(CAR_NOT_STUCK), Impacted(0), StuckTime(0), TimeThresh(.3f), PosThresh(.6f),
      MoveThresh(1), PosThreshSqr(PosThresh * PosThresh), MoveThreshSqr(MoveThresh * MoveThresh),
      RotAmount(1)
{}

void aiStuck::Init(mmCarSim* sim)
{
    CarSim = sim;
    ICS = &sim->ICS;
}

void aiStuck::Reset()
{
    State = CAR_NOT_STUCK;
    StuckTime = 0;
    Impacted = 0;
}

i32 aiStuck::Pegged()
{
    const auto& engine = CarSim->Engine;
    return engine.Throttle > engine.field_60 * .75 &&
        (State == CAR_STUCK || std::abs(CarSim->Steering) < .5f);
}

void aiStuck::Update()
{
    auto& matrix = ICS->Matrix;
    if (LastPosition.Dist2(matrix.m3) > PosThreshSqr)
        State = CAR_NOT_STUCK;
    if (CarSim->Stuck.Impacted && State == CAR_NOT_STUCK)
    {
        StuckTime = 0;
        LastPosition = matrix.m3;
        State = CAR_MAYBE_STUCK;
    }
    if (State == CAR_MAYBE_STUCK)
    {
        const double elapsed = double(Sim()->GetUpdateDelta()) * AIMAP.SpeedRacerCheat + StuckTime;
        StuckTime = f32(elapsed);
        const auto delta = LastPosition - matrix.m3;
        if (delta.x * delta.x + delta.z * delta.z < PosThreshSqr && elapsed >= TimeThresh && Pegged())
            State = CAR_STUCK;
        else if (LastPosition.Dist2(matrix.m3) > MoveThreshSqr)
            State = CAR_NOT_STUCK;
    }
    else if (State == CAR_STUCK)
    {
        if (LastPosition.Dist2(matrix.m3) > MoveThreshSqr || !Pegged())
        {
            State = CAR_NOT_STUCK;
            return;
        }
        const auto direction = CarSim->Steering < 0 ? -1 : 1;
        matrix.Rotate(YAXIS, f32(-direction * double(Sim()->GetUpdateDelta()) * RotAmount * AIMAP.SpeedRacerCheat));
    }
}

// game.asm:82186-82692. Cruise chooses a free road, while fixed roadblocks
// use the authored transform. A circulating vehicle joins the ambient list.
void aiVehiclePolice::Reset()
{
    Car.ClearDamage();
    aiVehicleSpline::Reset();
    const auto* record = static_cast<PoliceRaceData*>(RaceData->Police.Access(OppId + 1));
    auto& sim = Car.Sim;
    if (record->Type != 2)
    {
        auto& pos = sim.ICS.Matrix.m3;
        i16 roadId = 0;
        if (MMSTATE.GameMode == mmGameMode::Cruise && record->Type == 0)
        {
            const auto candidate = [](i32 id) -> aiPath* {
                auto* path = AIMAP.Path(id);
                if (!path || !path->OncomingPath || path->VertexCount < 3 || !path->LaneVertices || !path->VertZDirs ||
                    path->NumLanes < 0 || path->VertexCount * (path->NumLanes + 1) < 4)
                    return nullptr;
                if (AIMAP.FindAmbAppRoad(path->Id) || path->IsBlocked || path->OncomingPath->IsBlocked ||
                    !AIMAP.GoodRoadForCopStartPos(id))
                    return nullptr;
                return path;
            };
            aiPath* path = nullptr;
            // Preserve random rejection sampling for valid maps. If a full
            // round misses, prove an eligible road exists before retrying.
            i32 attempts = AIMAP.NumPaths;
            while (!path)
            {
                if (attempts <= 0)
                {
                    i32 i = 0;
                    while (i < AIMAP.NumPaths && !candidate(i))
                        ++i;
                    if (i >= AIMAP.NumPaths)
                    {
                        Quitf("No eligible start road for police vehicle %d.", i32(OppId));
                        return;
                    }
                    attempts = AIMAP.NumPaths;
                }
                roadId = i16(i32(double(frand()) * AIMAP.NumPaths));
                path = candidate(roadId);
                --attempts;
            }
            const i32 index = path->VertexCount * (path->NumLanes + 1) - 4;
            const auto& from = path->LaneVertices[index];
            pos = from + (path->LaneVertices[index + 1] - from) * .75f;
            const auto* direction = path->VertZDir(path->VertexCount - 3);
            sim.ResetRotation = f32(std::atan2(double(direction->x), double(direction->z)));
        }
        else
        {
            pos = record->Position;
            sim.ResetRotation = record->Rotation;
        }

        i16 type = 0, vertex = 0, index = 0;
        f32 side = 0;
        // Preserve the original failure diagnostics on exception-enabled targets.
#if defined(__cpp_exceptions)
        try
        {
#endif
            roadId = i16(AIMAP.DeterminePerpMapComponent(sim.ICS.Matrix, &RailSet, &type, &vertex, &RailSet.RoadDist,
                &side, &index));
#if defined(__cpp_exceptions)
        }
        catch (...)
        {
            Displayf("Cop %d biffed.", i32(OppId));
            Displayf("Position - x: %f, y: %f, z: %f", pos.x, pos.y, pos.z);
            Displayf("RoadId: %d", i32(roadId));
            Displayf("StartMode: %d", record->Type);
        }
#endif
        RailSet.NextLink = nullptr;
        RailSet.CurLink = AIMAP.Path(roadId);
        mmIntersection hit;
        hit.InitSegment(pos + Vector3(0, 5, 0), pos - Vector3(0, 5, 0), nullptr, 2, 0);
        PHYS.Collide(&hit, PHYS_COLLIDE_ROOM);
        if (hit.HitPoly)
            pos.y = hit.HitPoly->GetPlaneY(pos.x, pos.z);
        sim.SetResetPos(pos);
        sim.Reset();
        TargetPt = pos;
    }

    if (record->Type == 1)
    {
        RailSet.CurLink->Blocked(true);
        Car.Model.ClearFlags(INST_FLAG_ACTIVE);
        State = 1;
        StopId = 1;
        PHYS.DeclareMover(&Car.Model, MOVER_TYPE_PERM,
            MOVER_FLAG_ACTIVE | MOVER_FLAG_COLLIDE_TERRAIN | MOVER_FLAG_COLLIDE_MOVERS);
    }
    else if (record->Type == 2)
    {
        State = 2;
        StopId = 0;
        Car.Model.ClearFlags(INST_FLAG_ACTIVE);
        AIMAP.AddAmbient(this);
    }
    else
    {
        State = 0;
        StopId = 1;
        Car.Model.SetFlags(INST_FLAG_COLLIDER);
        CullCity()->ReparentObject(&Car.Model);
    }
    ChaseGoal->Init();
    BackupGoal->Init();
    StopGoal->Init();
    RandomDriveGoal->Init();
    Goals.Kill();
    Goals.Append(RandomDriveGoal);
    Goals.Append(ChaseGoal);
    Goals.Append(BackupGoal);
    Goals.Append(StopGoal);
    TargetCar = nullptr;
    BackupId = 0;
    if (AudioIndexNumber != -1)
        AiAudMgr()->RemoveVehicle(this, i16(AudioIndexNumber));
    Car.Reset();
    ResetPed();
    if (sim.PoliceCarAudio)
        sim.PoliceCarAudio->StopSiren();
}

// game.asm:82695-82840. One sequence table, populated by the first cop_init.
namespace {
struct PoliceSequences
{
    i32 Stand = -1;
    i32 StandWaving, WavingStand, Waving;
    i32 RightDive, RightProne, LeftDive, LeftProne;
} PoliceAnim {};

void selectPoliceSequence(mmAnimInstState& state, i32 sequence, bool immediate)
{
    if (sequence < 0 || sequence >= state.Anim->Count)
    {
        Quitf("Sequence %d out of range 0...%d", sequence, state.Anim->Count - 1);
        return;
    }
    if (immediate)
    {
        state.CurrentSequence = u8(sequence);
        state.Frame = 0;
        state.NextSequence = u8(state.Anim->Sequences[sequence].Next);
    }
    else
        state.NextSequence = u8(sequence);
}
}

void aiVehiclePolice::ResetPed()
{
    if (!Ped)
        return;
    const auto& vehicle = Car.Sim.ICS.Matrix;
    Matrix34 matrix;
    matrix.m0 = -vehicle.m2;
    matrix.m1 = vehicle.m1;
    matrix.m2 = vehicle.m0;
    matrix.m3 = vehicle.m3 - vehicle.m0 * 2;
    char name[] = "cop_init";
    Ped->Init(name, matrix.m3);
    Ped->FromMatrix(matrix);

    auto& state = Ped->Animation;
    auto& seq = PoliceAnim;
    if (seq.Stand == -1)
    {
        char names[][14] = {"STAND", "STAND_WAVING", "WAVING_STAND", "WAVING", "RDIVE", "RPRONE", "LDIVE", "LPRONE"};
        seq.Stand = state.Anim->LookupSequence(names[0]);
        seq.StandWaving = state.Anim->LookupSequence(names[1]);
        seq.WavingStand = state.Anim->LookupSequence(names[2]);
        seq.Waving = state.Anim->LookupSequence(names[3]);
        seq.RightDive = state.Anim->LookupSequence(names[4]);
        seq.RightProne = state.Anim->LookupSequence(names[5]);
        seq.LeftDive = state.Anim->LookupSequence(names[6]);
        seq.LeftProne = state.Anim->LookupSequence(names[7]);
    }
    selectPoliceSequence(state, seq.Stand, true);
    CullCity()->ObjectsChain.Unparent(Ped);
}

// game.asm:82843-83393. Only the current alternating update group evaluates
// the pedestrian and mover states. Police state 2 uses the spline update.
void aiVehiclePolice::Update()
{
    if (UpdateGroup != AIMAP.UpdateGroup)
        return;
    if (AudioIndexNumber == -1)
        AddToAiAudMgr();

    const auto& seq = PoliceAnim;
    const auto prone = [&] {
        auto current = Ped->Animation.CurrentSequence;
        return current == seq.RightProne || current == seq.LeftProne;
    };
    if (Ped && !prone())
    {
        f32 approach = 9999;
        TargetCar = AIMAP.PoliceForce->perps_[0];
        if (TargetCar)
        {
            auto& animation = Ped->Animation;
            const auto current = animation.CurrentSequence;
            const auto delta = TargetCar->Sim.ICS.Matrix.m3 - Ped->GetPos();
            if (delta.Mag2() < 2500)
            {
                const auto& vehicle = Car.Sim.ICS.Matrix;
                const auto speed = TargetCar->Sim.Speed;
                approach = (-vehicle.m0) ^ delta;
                const f32 lateral = (-vehicle.m2) ^ delta;
                // The original x87 compare takes both less-than and unordered.
                // Handle a stationary target without dividing by zero.
                const bool imminent = speed == 0 ? (std::signbit(speed) ? approach >= 2 : approach <= 2)
                                                  : (double(approach) - 2.0) / speed < 1.25;
                if (current != seq.LeftDive && current != seq.RightDive && imminent &&
                    lateral < 2 && lateral > -2)
                    selectPoliceSequence(animation, lateral < 0 ? seq.RightDive : seq.LeftDive, true);
                else if (current == seq.Stand && speed >= .5f)
                    selectPoliceSequence(animation, seq.StandWaving, false);
                else if (current == seq.Waving && speed < .5f)
                    selectPoliceSequence(animation, seq.WavingStand, false);

                Matrix34 matrix;
                Ped->ToMatrix(matrix);
                const auto angle = std::atan2(double(delta.x), double(delta.z));
                const f32 c = f32(-std::cos(angle)), s = f32(std::sin(angle));
                matrix.m0 = {c, 0, s};
                matrix.m1 = {0, 1, 0};
                matrix.m2 = {-s, 0, c};
                Ped->FromMatrix(matrix);
            }
            else if (current == seq.Waving)
                selectPoliceSequence(animation, seq.WavingStand, false);
        }
        Ped->Update();
        if (!prone() && approach >= 0 && TargetCar)
            CullCity()->ReparentObject(Ped);
        else
            CullCity()->ObjectsChain.Unparent(Ped);
    }

    constexpr i32 terrain = MOVER_FLAG_ACTIVE | MOVER_FLAG_COLLIDE_TERRAIN;
    constexpr i32 movers = terrain | MOVER_FLAG_COLLIDE_MOVERS;
    switch (State)
    {
        case 0:
            Car.Model.CarFlags &= ~CAR_FLAG_SIREN_ON;
            aiVehicle::Update();
            PHYS.DeclareMover(&Car.Model, MOVER_TYPE_PERM, terrain);
            break;
        case 1:
            if (TargetCar)
            {
                PHYS.DeclareMover(&Car.Model, MOVER_TYPE_PERM, Car.Sim.CurrentLOD ? movers : terrain);
                Car.Model.SetFlags(INST_FLAG_ACTIVE);
            }
            Car.Model.CarFlags &= ~CAR_FLAG_SIREN_ON;
            aiVehicle::Update();
            break;
        case 2:
            if (!RailSet.CurLink)
                return;
            CullCity()->ReparentObject(Inst);
            Car.Model.CarFlags &= ~CAR_FLAG_SIREN_ON;
            aiVehicleSpline::Update();
            if (State == 8)
                State = 2;
            if (Inst->TestFlags(INST_FLAG_COLLIDED_PLAYER))
                Car.Sim.HasCollided = 1;
            break;
        case 3:
            PHYS.DeclareMover(&Car.Model, MOVER_TYPE_PERM, Car.Sim.CurrentLOD ? movers : (terrain | MOVER_FLAG_20));
            aiVehicle::Update();
            break;
        case 10:
            PHYS.DeclareMover(&Car.Model, MOVER_TYPE_PERM, Car.Sim.CurrentLOD ? movers : MOVER_FLAG_COLLIDE_TERRAIN);
            Car.Model.CarFlags &= ~CAR_FLAG_SIREN_ON;
            if (MMSTATE.GameMode == mmGameMode::Cruise && !AIMAP.FindAmbAppRoad(RailSet.CurLink->Id))
                Reset();
            break;
        default:
            Displayf("ERROR: Unknown police state.");
    }
}

// game.asm:84023-84058. Registration depends on both the distance and
// the audio object's own suppression flag. Mixing stays in the audio unit.
void aiVehiclePolice::AddToAiAudMgr()
{
    ArAssert(AudioIndexNumber == -1, "m_iAudioIndexNumber == -1");
    auto* audio = Car.Sim.PoliceCarAudio;
    audio->CalculateDistToPlayer2();
    if (audio->DistanceToPlayer2 < AudioMaxDist && !audio->field_10F)
        AudioIndexNumber = AiAudMgr()->AddVehicle(this);
}

// game.asm:74163-74239. The endpoint samples come from the selected lane,
// the y coordinate from its final vertex, and the scale from lane zero.
void aiPath::IntersectionEntryPt(Vector3& point, i32 lane, f32 setback)
{
    const i32 end = (lane + 1) * VertexCount;
    const auto& a = LaneVertices[end - 3];
    const auto& b = LaneVertices[end - 2];
    const f32 length = SubSectionLength(VertexCount - 3, VertexCount - 2);
    const auto fraction = (double(length) - setback) / length;
    point = {f32(a.x + (double(b.x) - a.x) * fraction), LaneVertices[end - 1].y,
        f32(a.z + (double(b.z) - a.z) * fraction)};
}

static f32 trafficCubic(const Vector4& v, f32 t)
{
    return f32(((double(v.x) * t + v.y) * t + v.z) * t + v.w);
}

// game.asm:110314-110413. The horizontal spline permits extrapolation beyond 1.
void aiRailSet::CalcXZPosition(Vector3& a, Vector3& b, Vector3& from, Vector3& to, Vector3& point, f32 t)
{
    // The x87 status bit is also set for an unordered comparison.
    if (!(t >= 0))
        t = 0;
    Vector4 x, z;
    ComputeXZCurve(a, b, from, to, x, z);
    point = {trafficCubic(x, t), 0, trafficCubic(z, t)};
}

// game.asm:101575-102565. Sample either road, with a distinct Hermite segment
// connecting the front-bumper setback on the current road to the next lane.
void aiRailSet::CalcRailPosition(Vector3& point, f32 distance)
{
    auto* path = CurLink;
    const i32 base = TargetLane * path->VertexCount;
    const auto entryDist = double(path->SubSectionLength(base + 1, base + path->VertexCount - 2)) - FrontBumperDist;
    Vector3 a, b, from, to;
    const auto entryPoint = [&](Vector3& p) {
        CurLink->IntersectionEntryPt(p, TargetLane, FrontBumperDist);
        p += *CurLink->VertXDir(CurLink->VertexCount - 2) * LaneRandomness;
    };

    const bool onCurrentRoad = distance < entryDist;
    if (!onCurrentRoad)
    {
        distance = f32(distance - entryDist);
        // The original intersection uses the current road's lateral axis
        // even at the first vertex of the outgoing lane.
        b = NextLink->LaneVertices[NextLane * NextLink->VertexCount + 1] + *CurLink->VertXDir(1) * LaneRandomness;
        entryPoint(a);
        const f32 turn = std::abs(a.x - b.x) + std::abs(a.z - b.z);
        if (distance < turn)
        {
            CurLink->IntersectionEntryVector(from, turn);
            NextLink->IntersectionExitVector(to, turn);
            CalcXZPosition(a, b, from, to, point, distance / turn);
            return;
        }
        distance -= turn;
        path = NextLink;
    }

    const i32 lane = onCurrentRoad ? TargetLane : NextLane;
    const i32 offset = lane * path->VertexCount;
    const i32 index = path->Index(distance, lane);
    const bool entering = onCurrentRoad && index > path->VertexCount - 3;
    const auto vertex = [&](i32 i) {
        return path->LaneVertices[offset + i] + *path->VertXDir(i) * LaneRandomness;
    };
    f32 length = path->SubSectionLength(offset + index - 1, offset + index);
    a = vertex(index - 1);
    if (entering)
    {
        length -= FrontBumperDist;
        entryPoint(b);
        path->SubSectionDir(from, index - 1, lane, length);
        path->IntersectionEntryVector(to, length);
    }
    else
    {
        b = vertex(index);
        if (index == 2)
            path->IntersectionExitVector(from, length);
        else
            path->SubSectionDir(from, index - 1, lane, length);
        path->SubSectionDir(to, index, lane, length);
    }
    const f32 start = !onCurrentRoad && index == 2 ? 0 : path->SubSectionLength(offset + 1, offset + index - 1);
    CalcXZPosition(a, b, from, to, point, f32((double(distance) - start) / length));
}

// game.asm:110517-110636. Evaluate position and the unnormalized derivative
// without touching the rail's cached curve. This sampler extrapolates at both ends.
void aiRailSet::CalcXZPosOrient(Vector3& a, Vector3& b, Vector3& from, Vector3& to,
    Vector3& point, Vector3& direction, f32 t)
{
    Vector4 x, z;
    ComputeXZCurve(a, b, from, to, x, z);
    // The x87 code spills the first X product but keeps Z on the stack.
    const double xt = f32(double(x.x) * t);
    const double zt = double(z.x) * t;
    point = {f32(((xt + x.y) * t + x.z) * t + x.w), 0, f32(((zt + z.y) * t + z.z) * t + z.w)};
    direction = {f32((3 * xt + 2.0 * x.y) * t + x.z), 0, f32((3 * zt + 2.0 * z.y) * t + z.z)};
}

// game.asm:108979-110122. The regain-rail goal uses this point and tangent
// to build its return curve. Lane offsets and bumper setbacks differ from
// the position-only sampler, especially on the outgoing road.
void aiRailSet::CalcRailPosOrient(Vector3& point, Vector3& direction, f32 distance)
{
    Vector3 a, b, from, to;
    const auto vertex = [&](aiPath* road, i32 lane, i32 index) {
        return road->LaneVertices[lane * road->VertexCount + index] + *road->VertXDir(index) * LaneRandomness;
    };
    const auto entryPoint = [&](aiPath* road, i32 lane, Vector3& result) {
        road->IntersectionEntryPt(result, lane, FrontBumperDist);
        result += *road->VertXDir(road->VertexCount - 2) * LaneRandomness;
    };
    const i32 base = TargetLane * CurLink->VertexCount;
    const auto entry = double(CurLink->SubSectionLength(base + 1, base + CurLink->VertexCount - 2)) - FrontBumperDist;
    // ChooseNextLaneLink can fail at a dead end. Limit that request to
    // the current lane's entry sample instead of reading a missing road.
    const bool outgoing = distance >= entry && NextLink && NextLink->NumLanes > 0 &&
        NextLink->VertexCount >= 3 && NextLane >= 0;
    if (!outgoing && distance >= entry)
        distance = f32(entry);
    if (outgoing)
    {
        distance = f32(distance - entry);
        if (NextLane >= NextLink->NumLanes)
            NextLane = i16(NextLink->NumLanes - 1);
        b = vertex(NextLink, NextLane, 1);
        entryPoint(CurLink, TargetLane, a);
        const f32 turn = std::abs(a.x - b.x) + std::abs(a.z - b.z);
        if (distance < turn)
        {
            CurLink->IntersectionEntryVector(from, turn);
            NextLink->IntersectionExitVector(to, turn);
            CalcXZPosOrient(a, b, from, to, point, direction, distance / turn);
            return;
        }
        distance -= turn;
    }

    auto* road = outgoing ? NextLink : CurLink;
    const i32 lane = outgoing ? NextLane : TargetLane;
    const i32 offset = lane * road->VertexCount;
    const i32 index = road->Index(distance, lane);
    const i32 last = road->VertexCount - 3;
    f32 length = road->SubSectionLength(offset + index - 1, offset + index);
    if (outgoing && index > last)
    {
        // game.asm:109657-109815 samples the start of the final section (t = 0).
        length = road->SubSectionLength(offset + last, offset + last + 1);
        a = vertex(road, lane, last);
        entryPoint(road, lane, b);
        road->SubSectionDir(from, last, lane, length);
        road->SubSectionDir(to, last + 1, lane, length);
        CalcXZPosOrient(a, b, from, to, point, direction, 0);
        return;
    }

    a = vertex(road, lane, index - 1);
    if (index > last)
    {
        length -= FrontBumperDist;
        entryPoint(road, lane, b);
        road->SubSectionDir(from, index - 1, lane, length);
        road->IntersectionEntryVector(to, length);
    }
    else
    {
        if (outgoing)
            length -= FrontBumperDist;
        if (!outgoing && index == 2)
        {
            // 458B49 adds both offsets to the first endpoint.
            a += *road->VertXDir(index) * LaneRandomness;
            b = road->LaneVertices[offset + index];
        }
        else
            b = vertex(road, lane, index);
        if (index == 2)
            road->IntersectionExitVector(from, length);
        else
            road->SubSectionDir(from, index - 1, lane, length);
        road->SubSectionDir(to, index, lane, length);
    }
    const f32 start = outgoing && index == 2 ? 0 : road->SubSectionLength(offset + 1, offset + index - 1);
    CalcXZPosOrient(a, b, from, to, point, direction, f32((double(distance) - start) / length));
}

// game.asm:95021-95036, 95065-95172, 95221-95236. The car stores the squared
// cutoff in both the registration filter and the mixer. Sound calls remain
// delegated to mmOpponentCarAudio and mmPoliceCarAudio.
void aiVehicleOpponent::SetAudioMinDistance(f32 distance)
{
    Car.Sim.OpponentCarAudio->AmpRange2 = distance;
}

void aiVehicleOpponent::SetAudioMaxDistance(f32 distance)
{
    auto* audio = Car.Sim.OpponentCarAudio;
    audio->MaxDistance2 = distance;
    audio->InvMaxDistance2 = 1.0f / distance;
    MaxAudDist = distance;
}

void aiVehicleOpponent::SetAudioCloserMinDistMult(f32 multiplier)
{
    auto* audio = Car.Sim.OpponentCarAudio;
    audio->MaxAmp = multiplier;
    audio->SetMinAmpSpeed(5);
}

mmOpponentCarAudio* aiVehicleOpponent::GetCarAudioPtr()
{
    return Car.Sim.OpponentCarAudio;
}

f32 aiVehicleOpponent::GetDistanceToPlayer2()
{
    return Car.Sim.OpponentCarAudio->DistanceToPlayer2;
}

i32 aiVehicleOpponent::GetEngineSoundIndex()
{
    return Car.Sim.OpponentCarAudio->m_EngineAudio.m_iSoundIndex;
}

void aiVehicleOpponent::AssignSounds(AudSound* engine, AudSound* skid, mmOpponentImpactAudio* impact, AudSound* reverse)
{
    Car.Sim.OpponentCarAudio->AssignSounds(engine, skid, impact, reverse);
}

void aiVehicleOpponent::UnAssignSounds()
{
    Car.Sim.OpponentCarAudio->UnAssignSounds();
    AudIndexNumber = -1;
}

void aiVehicleOpponent::UpdateAudio()
{
    ArAssert(AudIndexNumber != -1, "m_iIndexNumber != -1");
    auto& sim = Car.Sim;
    auto* audio = sim.OpponentCarAudio;
    audio->CalculateDistToPlayer2();
    if (audio->DistanceToPlayer2 >= MaxAudDist)
    {
        AiAudMgr()->RemoveVehicle(this, AudIndexNumber);
        return;
    }
    if (!(MMSTATE.AudFlags & AudManager::GetDSound3DMask()))
        audio->UpdateDoppler();
    audio->Update(sim.Trans.GetCurrentGear(), sim.Engine.RPM, sim.Speed);
}

// game.asm:83867-84021, 84061-84086. Police updates keep a playing siren
// or explosion audible even when outside the usual registration distance.
void aiVehiclePolice::SetAudioMinDistance(f32 distance)
{
    Car.Sim.PoliceCarAudio->AmpRange2 = distance;
}

void aiVehiclePolice::SetAudioMaxDistance(f32 distance)
{
    auto* audio = Car.Sim.PoliceCarAudio;
    audio->MaxDistance2 = distance;
    audio->InvMaxDistance2 = 1.0f / distance;
    AudioMaxDist = distance;
}

void aiVehiclePolice::SetAudioCloserMinDistMult(f32 multiplier)
{
    auto* audio = Car.Sim.PoliceCarAudio;
    audio->MaxAmp = multiplier;
    audio->SetMinAmpSpeed(5);
}

mmPoliceCarAudio* aiVehiclePolice::GetCarAudioPtr()
{
    return Car.Sim.PoliceCarAudio;
}

mmPoliceCarAudio* aiVehiclePolice::GetAudioPtr()
{
    return Car.Sim.PoliceCarAudio;
}

f32 aiVehiclePolice::GetDistanceToPlayer2()
{
    return Car.Sim.PoliceCarAudio->DistanceToPlayer2;
}

i32 aiVehiclePolice::GetEngineSoundIndex()
{
    return Car.Sim.PoliceCarAudio->m_EngineAudio.m_iSoundIndex;
}

void aiVehiclePolice::SetMainSirenLoop(i32 loop)
{
    Car.Sim.PoliceCarAudio->SirenMode = i16(loop);
}

void aiVehiclePolice::PlayVoice()
{
    Car.Sim.PoliceCarAudio->PlayVoice();
}

void aiVehiclePolice::AssignSounds(AudSound* engine, AudSound* skid, AudSound* siren, AudSound* voice,
    mmOpponentImpactAudio* impact, AudSound* reverse)
{
    Car.Sim.PoliceCarAudio->AssignSounds(engine, skid, siren, voice, impact, reverse);
}

void aiVehiclePolice::UnAssignSounds()
{
    Car.Sim.PoliceCarAudio->UnAssignSounds();
    AudioIndexNumber = -1;
}

void aiVehiclePolice::UpdateAudio()
{
    ArAssert(AudioIndexNumber != -1, "m_iAudioIndexNumber != -1");
    auto& sim = Car.Sim;
    auto* audio = sim.PoliceCarAudio;
    audio->CalculateDistToPlayer2();
    if ((audio->DistanceToPlayer2 >= AudioMaxDist || audio->field_10F) &&
        !audio->SirenActive && !audio->ExplosionIsPlaying())
    {
        AiAudMgr()->RemoveVehicle(this, i16(AudioIndexNumber));
        return;
    }
    audio->Update(sim.Trans.GetCurrentGear(), sim.Engine.RPM, sim.Speed);
    if (!(MMSTATE.AudFlags & AudManager::GetDSound3DMask()))
        audio->UpdateDoppler();
}

// game.asm:81995-82183. The pedestrian uses mmInstance's heap allocator
// and is owned by the city. All four goals are owned by the police vehicle.
void aiVehiclePolice::Init(i32 id, aiRaceData* race)
{
    RaceData = race;
    auto* record = static_cast<PoliceRaceData*>(race->Police.Access(id + 1));
    aiVehicleSpline::Init(record->Model, id);
    Matrix = &Car.Sim.ICS.Matrix;
    Car.Init(record->Model, CAR_TYPE_POLICE, 0);
    Car.Sim.ICS.Gravity.y = -40;
    Car.Reset();
    ChaseGoal = new aiGoalChase(this, &RailSet, &TargetCar, &StopId, &TargetPt, &BackupId);
    BackupGoal = new aiGoalBackup(&RailSet, &Car, &BackupId);
    StopGoal = new aiGoalStop(&Car, &StopId);
    RandomDriveGoal = new aiGoalRandomDrive(&RailSet, this);
    if (record->Type == 1)
        Ped = new mmPed;
    PoliceType = record->Type == 2 ? 3 : 1;
    AudioIndexNumber = -1;
}

// game.asm:118400-118452. Observe the active target slot as it changes.
aiGoalChase::aiGoalChase(aiVehiclePolice* vehicle, aiRailSet* rail, mmCar** target, b16* stopped,
    Vector3* point, b16* backup)
    : PoliceVehicle(vehicle), RailSet(rail), PoliceCar(&vehicle->Car), TargetCar(target),
      PoliceForce(AIMAP.PoliceForce), TargetPos(point), StopId(stopped), BackupId(backup)
{
    Stuck.Init(&PoliceCar->Sim);
}

// game.asm:72584-72658. Centerline distances are relative to vertex 1.
i32 aiPath::CenterIndex(f32 distance)
{
    const f32 length = CenterLength(1, VertexCount - 2);
    distance = distance <= 0 ? 0 : distance < length ? distance : length;
    for (i32 i = 2; i < VertexCount; ++i)
        if (distance <= double(CenterOffsets[i]) - CenterOffsets[1] + 1e-5f)
            return i;
    return VertexCount - 2;
}

namespace {
double trafficProjection(const Vector3& axis, const Vector3& delta)
{
    return double(axis.x) * delta.x + double(axis.z) * delta.z + double(axis.y) * delta.y;
}

double trafficTurnAngle(aiPath* current, aiPath* next)
{
    const i32 last = current->VertexCount - 2;
    const auto delta = *next->CenterVertice(2) - *next->CenterVertice(1);
    const f32 lateral = f32(trafficProjection(-*current->VertXDir(last), delta));
    return std::atan2(double(lateral), trafficProjection(-*current->VertZDir(last), delta));
}

// At +0xd4 + NumLanes * 8 the original reads the outer lane boundary.
f32 trafficRoadEdge(const aiPath& road)
{
    return road.NumLanes ? road.LaneLengths[road.NumLanes * 2 - 1] : road.LaneWidths[4];
}

struct TrafficBend
{
    Vector3 crossing;
    f32 sign, width, radius, tangent;
    double approach;
};

TrafficBend trafficBend(aiRailSet& rail, double angle, f32 clearance, bool police)
{
    auto* path = rail.CurLink;
    auto* next = rail.NextLink;
    const double halfAngle = (double(3.14f) - std::abs(angle)) * .5;
    const double space = 2.0 * trafficRoadEdge(*next) - rail.LSideDist - rail.RSideDist;
    TrafficBend bend;
    bend.sign = angle < 0 ? -1.f : 1.f;
    bend.width = clearance <= 0 ? 0 : f32(clearance < space ? clearance : space);
    const double radius = bend.width / (1.0 - std::sin(halfAngle));
    bend.radius = f32(radius);
    // The cop sampler stores the radius to f32 before calculating its tangent.
    bend.tangent = f32(std::cos(halfAngle) * (police ? bend.radius : radius));
    rail.CalcTurnIntersection(bend.crossing, i32(bend.sign), path, next);
    const i32 end = path->VertexCount - 2;
    bend.approach = trafficProjection(-*path->VertZDir(end), bend.crossing - *path->CenterVertice(end));
    return bend;
}

f32 trafficDeparture(const TrafficBend& bend, aiPath* next)
{
    return (bend.crossing - *next->CenterVertice(1)) ^ *next->VertZDir(1);
}
}

// game.asm:106187-106797. State 1 is on a road, state 2 is in the connector.
i32 aiRailSet::CalcRailState(f32 distance)
{
    const i32 end = CurLink->VertexCount - 2;
    const f32 length = CurLink->CenterLength(1, end);
    if (!NextLink)
        return 1;
    const double angle = trafficTurnAngle(CurLink, NextLink);
    if (angle > -0.7f && angle < 0.7f)
    {
        if (distance < length)
            return 1;
        const auto from = *CurLink->CenterVertice(end) - *CurLink->VertXDir(end);
        const auto to = *NextLink->CenterVertice(1) - *NextLink->VertXDir(1);
        return distance - length < from.Dist(to) ? 2 : 1;
    }

    const auto bend = trafficBend(*this, angle, trafficRoadEdge(*CurLink) - RSideDist, false);
    const double start = length + bend.approach - bend.tangent;
    if (distance < start)
        return 1;
    const double along = distance - start;
    const f32 extent = bend.tangent * 2;
    if (along < extent)
        return 2;
    const f32 departure = trafficDeparture(bend, NextLink);
    const auto outgoing = (double(bend.tangent) - departure) + (double(f32(along)) - extent);
    return departure + outgoing < bend.tangent ? 2 : 1;
}

// game.asm:106800-107299. The straight connector length is center to center.
f32 aiRailSet::CalcRailLength()
{
    const i32 end = CurLink->VertexCount - 2;
    const f32 length = CurLink->CenterLength(1, end);
    if (!NextLink)
        return length;
    const double angle = trafficTurnAngle(CurLink, NextLink);
    if (angle > -0.7f && angle < 0.7f)
        return length + CurLink->CenterVertice(end)->Dist(*NextLink->CenterVertice(1));

    const auto bend = trafficBend(*this, angle, trafficRoadEdge(*CurLink) - RSideDist, false);
    const f32 extent = bend.tangent * 2;
    return f32(double(f32(bend.approach)) + length - bend.tangent + extent -
        (double(bend.tangent) - trafficDeparture(bend, NextLink)));
}

// game.asm:68831-68857. Preserve low-first ordering, including reversed bounds.
f32 Clamp(f32 value, f32 low, f32 high)
{
    if (value <= low)
        return low;
    return value < high ? value : high;
}

// game.asm:102568-106184. Police follow the centerline with a lateral offset.
// The second input is the reference position on leaving a curved intersection.
i32 aiRailSet::CalcCopRailPosition(Vector3& point, Vector3& reference, f32 distance, f32 offset)
{
    const i32 end = CurLink->VertexCount - 2;
    const f32 length = CurLink->CenterLength(1, end);
    const auto sample = [&](aiPath* path, i32 i, f32 side) {
        return *path->CenterVertice(i) - *path->VertXDir(i) * side;
    };
    const auto section = [&](aiPath* path, i32 lane, i32 i, f32 d, f32 side, bool incoming) {
        const f32 size = path->CenterLength(i - 1, i);
        const bool entering = incoming && i > path->VertexCount - 3;
        // Both endpoints of the incoming final segment use the final lateral axis.
        auto a = *path->CenterVertice(i - 1) - *path->VertXDir(entering ? i : i - 1) * side;
        auto b = sample(path, i, side);
        Vector3 from, to;
        if (!entering && i == 2)
            path->IntersectionExitVector(from, size);
        else
            path->SubSectionDir(from, i - 1, lane, size);
        if (entering)
            path->IntersectionEntryVector(to, size);
        else
            path->SubSectionDir(to, i, lane, size);
        const f32 start = !incoming && i == 2 ? 0 : path->CenterLength(1, i - 1);
        CalcXZPosition(a, b, from, to, point, f32((double(d) - start) / size));
    };
    const auto current = [&] {
        section(CurLink, TargetLane, CurLink->CenterIndex(distance), distance, offset, true);
    };
    const auto extend = [&](aiPath* path, f32 side, double extra) {
        const i32 last = path->VertexCount - 2;
        const f32 size = path->CenterLength(last - 1, last);
        const auto a = sample(path, last - 1, side);
        const auto b = sample(path, last, side);
        point = a + (b - a) * f32((size + extra) / size);
    };

    if (!NextLink)
    {
        if (distance < length)
            current();
        else
            extend(CurLink, offset, double(distance) - length);
        return 1;
    }
    const f32 angle = f32(trafficTurnAngle(CurLink, NextLink));
    if (angle > -0.7f && angle < 0.7f)
    {
        if (distance < length)
        {
            current();
            return distance < 10 ? 2 : 1;
        }
        distance -= length;
        f32 outer = trafficRoadEdge(*NextLink) - RSideDist - 3;
        if (outer < 0)
            outer = 0;
        f32 inner = NextLink->IsDivided ? RSideDist + 3 : 0;
        if (inner > outer)
            inner = outer;
        const f32 side = offset >= 0 ? Clamp(offset, inner, outer) : Clamp(offset, -outer, -inner);
        auto a = sample(CurLink, end, offset);
        auto b = sample(NextLink, 1, side);
        const f32 gap = a.Dist(b);
        if (distance < gap)
        {
            Vector3 from, to;
            CurLink->IntersectionEntryVector(from, gap);
            NextLink->IntersectionExitVector(to, gap);
            CalcXZPosition(a, b, from, to, point, distance / gap);
            return 2;
        }
        distance -= gap;
        const i32 index = NextLink->CenterIndex(distance);
        if (index >= NextLink->VertexCount - 2)
            extend(NextLink, side, 10);
        else
            section(NextLink, NextLane, index, distance, side, false);
        return 1;
    }

    const f32 clearance = angle < 0 ? trafficRoadEdge(*CurLink) + offset
                                    : trafficRoadEdge(*CurLink) - offset - TurnCenterPtOffset;
    const auto bend = trafficBend(*this, angle, clearance, true);
    const double start = length + bend.approach - bend.tangent;
    if (distance < start)
    {
        current();
        return f32(bend.approach) + distance < bend.tangent ? 2 : 1;
    }
    distance = f32(distance - start);
    const f32 extent = bend.tangent * 2;
    if (distance < extent)
    {
        const auto& lateral = *CurLink->VertXDir(end);
        const auto& backward = *CurLink->VertZDir(end);
        const auto center = bend.crossing + backward * bend.tangent -
            lateral * ((bend.radius - bend.width) * bend.sign);
        const f32 phase = f32(double(distance) / extent * bend.sign * angle);
        point = center - backward * f32(std::sin(double(phase)) * bend.radius) +
            lateral * f32(std::cos(double(phase)) * bend.radius * bend.sign);
        return 2;
    }

    const f32 departure = trafficDeparture(bend, NextLink);
    distance = f32(double(distance) - extent + bend.tangent - departure);
    const auto delta = reference - *NextLink->CenterVertice(1);
    const auto& axis = *NextLink->VertXDir(1);
    const f32 lateral = -(delta.x * axis.x + delta.z * axis.z);
    const f32 bound = trafficRoadEdge(*NextLink) - bend.width;
    section(NextLink, NextLane, NextLink->CenterIndex(distance), distance, Clamp(lateral, -bound, bound), false);
    return departure + distance < bend.tangent ? 2 : 1;
}

// game.asm:110639-110816. Each cached rail carries its own X and Z cubic
// coefficients. The overload with explicit outputs leaves that cache intact.
void aiRailSet::ComputeXZCurve(Vector3& a, Vector3& b, Vector3& from, Vector3& to, Vector4& x, Vector4& z)
{
    const Vector4 horizontal {a.x, b.x, from.x, to.x};
    const Vector4 depth {a.z, b.z, from.z, to.z};
    x = TrafficHermite ^ horizontal;
    z = TrafficHermite ^ depth;
}

void aiRailSet::ComputeXZCurve(Vector3& a, Vector3& b, Vector3& from, Vector3& to)
{
    Vector4 x;
    ComputeXZCurve(a, b, from, to, x, field_70);
    field_60 = x.x;
    field_64 = x.y;
    field_68 = x.z;
    field_6C = x.w;
}

void aiRailSet::SolveXZCurve(Vector3& point, Vector3& direction, f32 t)
{
    const Vector4 x {field_60, field_64, field_68, field_6C};
    const auto derivative = [t](const Vector4& v) {
        return f32((double(v.x) * t * 3 + double(v.y) * 2) * t + v.z);
    };
    point = {trafficCubic(x, t), 0, trafficCubic(field_70, t)};
    direction = {derivative(x), 0, derivative(field_70)};
}
"""

