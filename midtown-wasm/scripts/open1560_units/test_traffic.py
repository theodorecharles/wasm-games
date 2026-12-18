"""Offline Open1560 vehicle goal, dispatch and collision tests."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_fields, cells, city_animation, city_objects, draw, pedestrian, pedestrian_motion, placement, rotate, single, siren, startup, traffic
    from .test_cells import math_source
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import audio_fields, cells, city_animation, city_objects, draw, pedestrian, pedestrian_motion, placement, rotate, single, siren, startup, traffic
    from test_cells import math_source
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers


CODE = ENGINE_ROOT / "code/midtown"


class TrafficTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            traffic.generate("")
        for _, transform in traffic.PORTS.values():
            with self.assertRaisesRegex(ValueError, "layout"):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires the pinned owner source and C++")
    def test_traffic(self):
        assembly = (CODE / "game.asm").read_text()
        body = traffic.generate(assembly)
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="traffic-") as scratch:
            work = Path(scratch)
            stage_headers(work)
            ports = {**audio_fields.PORTS, **startup.PORTS, **draw.PORTS, **pedestrian.PORTS,
                     **siren.PORTS, **traffic.PORTS}
            ports["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda text: text.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;"))
            for name, (digest, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = work / name
                private = target.with_suffix(".private")
                with private.open("x") as stream:
                    stream.write(transform(raw.decode()))
                private.replace(target)
            run = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), check=True, timeout=30)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off"]
            (work / "traffic.cpp").write_text(body + LAYOUT)
            headers = [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-Wno-invalid-offsetof",
                "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-I" + scratch, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                "-I" + str(ENGINE_ROOT / "vendor/mem")]
            subprocess.run(compiler + headers + ["-fsyntax-only", "traffic.cpp"], **run)
            sequences = body[body.index("namespace {\nstruct PoliceSequences"):body.index("void aiVehiclePolice::ResetPed()")]
            subset = sequences + "\n".join(method(body, name) for name in METHODS)
            (work / "checks.cpp").write_text(PRELUDE + subset + CHECKS)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "checks.cpp", "-o", "checks"], **run)
            subprocess.run([str(work / "checks")], **run)
            # Link the rail sampler against the staged owner headers and the real
            # path, matrix and random implementations from the adjacent units.
            paths = startup.generate(assembly)
            motion = pedestrian_motion.generate(assembly)
            matrix = city_animation.generate(assembly)
            rail = "\n".join((
                '#include <cassert>\n#include <algorithm>\n#include <cstdlib>',
                body,
                'i32 gRandSeed = 1;\nvoid (*LogRandomCalls)(void) = nullptr;',
                single._RANDOM,
                paths[paths.index("aiPath::aiPath("):paths.index("void aiPath::Reset(")],
                method(matrix, "Vector4 Matrix44::operator^("),
                math_source(assembly),
                rotate.generate(assembly),
                method(cells.generate(assembly), "f32 sqrtf_faster("),
                method(city_objects.generate(assembly), "f32 Vector3::Dist("),
                method(placement.generate(assembly), "f32 aiPath::CenterLength("),
                method(placement.generate(assembly), "void aiRailSet::CalcTurnIntersection("),
                '#define Warningf(...) std::abort()',
                *(method((CODE / "mmai/aiPath.cpp").read_text(), "Vector3* aiPath::" + key + "(")
                  for key in ("VertXDir", "VertZDir", "CenterVertice")),
                *(method(motion, key) for key in (
                    "f32 aiPath::SubSectionLength(", "i32 aiPath::Index(", "void aiPath::SubSectionDir(",
                    "void aiPath::IntersectionEntryVector(", "void aiPath::IntersectionExitVector(")),
                RAIL_CHECKS,
            ))
            (work / "rail.cpp").write_text(rail)
            subprocess.run(compiler + headers + [
                "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections", "-fno-exceptions",
                "rail.cpp", "-o", "rail"], **run)
            subprocess.run([str(work / "rail")], **run)


LAYOUT = r"""
static_assert(offsetof(aiVehicle, OppId) == 0x10);
static_assert(offsetof(aiVehicle, UpdateGroup) == 0x12);
static_assert(offsetof(aiVehicleSpline, RailSet) + offsetof(aiRailSet, TargetLane) == 0x44);
static_assert(offsetof(aiVehicleSpline, RailSet) + offsetof(aiRailSet, CurLink) == 0x50);
static_assert(offsetof(aiVehicleSpline, RailSet) + offsetof(aiRailSet, ExheedLimit) == 0x5c);
static_assert(offsetof(aiVehicleSpline, RailSet) + offsetof(aiRailSet, TargetVelocity) == 0x60);
static_assert(offsetof(aiVehicleSpline, Prev) == 0xa4);
static_assert(offsetof(aiVehicleSpline, Inst) == 0xb4);
static_assert(offsetof(aiVehicleSpline, TotReactTicks) == 0xc6);
static_assert(offsetof(aiVehicleSpline, CurReactTicks) == 0xc8);
static_assert(offsetof(aiPath, SpeedLimit) == 0x2c);
static_assert(sizeof(aiVehicleAmbient) == 0x138);
// Standalone asNode and car physics types have a different footprint.
// Check the field spacing within each record, independent of base size.
static_assert(offsetof(mmCarSim, CurrentLOD) - offsetof(mmCarSim, HasCollided) == 0x1984 - 0x1914);
static_assert(offsetof(mmCar, Model) + offsetof(mmCarModel, CarFlags) - offsetof(mmCar, Sim)
    - offsetof(mmCarSim, PoliceCarAudio) == 0x20f0 - 0x2044);
static_assert(offsetof(aiVehiclePolice, AudioIndexNumber) - offsetof(aiVehiclePolice, TargetCar) == 0x2414 - 0x23e4);
static_assert(offsetof(aiGoalChase, NumCloseObs) - offsetof(aiGoalChase, TargetPos) == 0xe6 - 0x74);
static_assert(offsetof(aiGoalChase, NearObstacles) - offsetof(aiGoalChase, TargetPos) == 0xec - 0x74);
static_assert(offsetof(aiGoalChase, FarObstacles) - offsetof(aiGoalChase, NearObstacles) == 0x60);
static_assert(offsetof(aiPath, LaneLengths) == 0xd8);
static_assert(offsetof(mmPed, Animation) == 0x2c);
static_assert(offsetof(mmPoliceCarAudio, field_10F) == sizeof(mmOpponentCarAudio) + 0x2f);
static_assert(offsetof(mmOpponentCarAudio, DistanceToPlayer2) == sizeof(asNode));
"""

METHODS = (
    "void aiVehicle::Init(", "void aiVehicle::Reset(", "void aiVehicle::Update(",
    "aiRailSet::aiRailSet(", "aiVehicleSpline::aiVehicleSpline(", "void aiVehicleSpline::Reset(",
    "void aiVehicleSpline::Update(", "void aiVehicleSpline::ResetReactTicks(",
    "void aiVehicleAmbient::Impact(", "void aiVehicleAmbient::DrawBBox(",
    "void aiVehicleOpponent::AddToAiAudMgr(", "void aiGoalStop::Init(",
    "void aiVehiclePolice::Init(", "aiGoalChase::aiGoalChase(",
    "void aiVehiclePolice::Reset(", "void aiVehiclePolice::ResetPed(", "void aiVehiclePolice::Update(",
    "void aiVehiclePolice::AddToAiAudMgr(",
    "void aiVehicleOpponent::SetAudioMinDistance(",
    "void aiVehicleOpponent::SetAudioMaxDistance(",
    "void aiVehicleOpponent::SetAudioCloserMinDistMult(",
    "mmOpponentCarAudio* aiVehicleOpponent::GetCarAudioPtr(",
    "f32 aiVehicleOpponent::GetDistanceToPlayer2(",
    "i32 aiVehicleOpponent::GetEngineSoundIndex(",
    "void aiVehicleOpponent::AssignSounds(",
    "void aiVehicleOpponent::UnAssignSounds(",
    "void aiVehicleOpponent::UpdateAudio(",
    "void aiVehiclePolice::SetAudioMinDistance(",
    "void aiVehiclePolice::SetAudioMaxDistance(",
    "void aiVehiclePolice::SetAudioCloserMinDistMult(",
    "mmPoliceCarAudio* aiVehiclePolice::GetCarAudioPtr(",
    "mmPoliceCarAudio* aiVehiclePolice::GetAudioPtr(",
    "f32 aiVehiclePolice::GetDistanceToPlayer2(",
    "i32 aiVehiclePolice::GetEngineSoundIndex(",
    "void aiVehiclePolice::SetMainSirenLoop(",
    "void aiVehiclePolice::PlayVoice(",
    "void aiVehiclePolice::AssignSounds(",
    "void aiVehiclePolice::UnAssignSounds(",
    "void aiVehiclePolice::UpdateAudio(",
    "void aiStuck::Init(", "void aiStuck::Reset(", "i32 aiStuck::Pegged(", "void aiStuck::Update(",
    "aiPath* aiGoalFollowWayPts::DetRdSegBetweenInts(", "void aiGoalFollowWayPts::Init("
)

PRELUDE = r"""
#include <cassert>
#include <cmath>
#include <vector>
#include <cstring>
using u8 = unsigned char;
using b16 = bool;
using i16 = short;
using i32 = int;
using f32 = float;
#define ArAssert(test, message) assert(test)
struct Vector3 {
    float x{}, y{}, z{};
    Vector3() = default;
    Vector3(float x, float y, float z) : x(x), y(y), z(z) {}
    Vector3 operator-() const { return {-x,-y,-z}; }
    float operator^(Vector3 p) const { return x*p.x+y*p.y+z*p.z; }
    float Mag2() const { return *this ^ *this; }
    float Dist2(Vector3 p) const { return (x-p.x)*(x-p.x)+(y-p.y)*(y-p.y)+(z-p.z)*(z-p.z); }
    Vector3 operator+(Vector3 p) const { return {x+p.x,y+p.y,z+p.z}; }
    Vector3 operator-(Vector3 p) const { return {x-p.x,y-p.y,z-p.z}; }
    Vector3 operator*(float scale) const { return {x*scale,y*scale,z*scale}; }
};
constexpr int YAXIS=1;
struct Matrix34 {
    Vector3 m0,m1,m2,m3;
    float angle{};
    void Rotate(int axis,float a) { assert(axis==YAXIS); angle+=a; }
};
struct Row { float x,y,z,w; };
struct Basis { Row m0,m1,m2,m3; } TrafficHermite;
enum { CAR_NOT_STUCK, CAR_MAYBE_STUCK, CAR_STUCK };
struct AudSound {};
struct mmOpponentImpactAudio {};
struct AudManager { static int GetDSound3DMask() { return 2; } };
struct mmOpponentCarAudio {
    struct { i16 m_iSoundIndex{-3}; } m_EngineAudio;
    int measured{}, cleared{}, assignments{}, calls{};
    float DistanceToPlayer2{}, AmpRange2{}, MaxDistance2{}, InvMaxDistance2{}, MaxAmp{}, MinAmpSpeed{};
    void CalculateDistToPlayer2() { ++measured; }
    void SetMinAmpSpeed(float speed) { MinAmpSpeed=speed; }
    void UpdateDoppler() { calls=calls*10+1; }
    void Update(int gear, float rpm, float speed) {
        assert(gear==2 && rpm==1000 && speed==3);
        calls=calls*10+2;
    }
    void UnAssignSounds() { ++cleared; }
    void AssignSounds(AudSound*,AudSound*,mmOpponentImpactAudio*,AudSound*) { ++assignments; }
};
struct mmPoliceCarAudio : mmOpponentCarAudio {
    int stops{}, voices{};
    i16 SirenMode{};
    bool field_10F{}, SirenActive{}, explosion{};
    void StopSiren() { ++stops; }
    bool ExplosionIsPlaying() { return explosion; }
    void PlayVoice() { ++voices; }
    void AssignSounds(AudSound*,AudSound*,AudSound*,AudSound*,mmOpponentImpactAudio*,AudSound*) { ++assignments; }
};
struct mmCarSim {
    mmPoliceCarAudio* PoliceCarAudio{};
    mmOpponentCarAudio* OpponentCarAudio{};
    struct { int GetCurrentGear() { return 2; } } Trans;
    int resets{}, CurrentLOD{}, HasCollided{};
    void Reset() { ++resets; }
    struct Body { Matrix34 Matrix; Vector3 Gravity; } ICS;
    struct { float Throttle{1}, field_60{1}, RPM{1000}; } Engine;
    struct { bool Impacted{}; } Stuck;
    float Steering{}, Speed{3}, ResetRotation{};
    Vector3 ResetPosition;
    void SetResetPos(Vector3& p) { ResetPosition=p; }
};
struct aiStuck {
    mmCarSim* CarSim{};
    mmCarSim::Body* ICS{};
    int State{}, Impacted{};
    Vector3 LastPosition;
    float StuckTime{}, TimeThresh{.3f}, PosThreshSqr{.36f}, MoveThreshSqr{1}, RotAmount{1};
    void Init(mmCarSim*);
    void Reset();
    i32 Pegged();
    void Update();
};
struct aiPath {
    float SpeedLimit{};
    short Id{7}, VertexCount{4}, NumLanes{1};
    bool IsBlocked{};
    aiPath* OncomingPath{};
    Vector3 lanes[8]{}, heading{1,0,0};
    Vector3 *LaneVertices=lanes, *VertZDirs=&heading;
    Vector3* VertZDir(int index) { assert(index==1); return &heading; }
    void Blocked(bool blocked) { IsBlocked=blocked; }
    Vector3 samples[2]{};
    Vector3* CenterVertice(int index) { assert(index==0 || index==1); return samples+index; }
};
struct aiIntersection {
    aiPath* source{};
    aiPath* sink{};
    short NumSinkPaths{1}, NumSourcePaths{1};
    aiPath* SourcePath(int index) { assert(!index); return source; }
    aiPath* SinkPath(int index) { assert(!index); return sink; }
};
struct aiRailSet;
struct mmCar;
struct aiVehicleSpline;
struct {
    struct { mmCar* perps_[3]{}; } force;
    decltype(force)* PoliceForce=&force;
    aiVehicleSpline* ambient{};
    int NumPaths{10}, located{};
    bool occupied{};
    int DeterminePerpMapComponent(Matrix34&,aiRailSet*,short*,short*,float* dist,float*,short*) {
        *dist=11; ++located; return 9;
    }
    bool GoodRoadForCopStartPos(int index) { assert(index==9); return true; }
    bool FindAmbAppRoad(int id) { assert(id==7); return occupied; }
    void AddAmbient(aiVehicleSpline* vehicle) { ambient=vehicle; }
    short UpdateGroup{}, component{1};
    float SpeedRacerCheat{1};
    aiIntersection first{},second{};
    aiPath roadway{};
    aiIntersection* Intersection(int id) { assert(id==1||id==2); return id==1? &first:&second; }
    int DetermineOppMapComponent(Matrix34&,aiRailSet*,short* type,short* index,float* dist,
        float* side,short*,float* pt,float speed, short previous, short id) {
        assert(speed==3 && previous==-1 && id==7);
        *type=component; *index=1; *dist=13; *side=4; *pt=5; return 9;
    }
    aiPath* Path(int id) { assert(id>=0 && id<10); return id==9 ? &roadway : nullptr; }
} AIMAP;
int warnings{},messages{};
void Warningf(const char*) { ++warnings; }
void Displayf(const char*,...) { ++messages; }
struct Clock { float GetUpdateDelta() { return .25f; } } clockValue;
Clock* Sim() { return &clockValue; }
float randomDraw;
int randomSkips{}, randomCalls{};
float frand() {
    ++randomCalls;
    if (randomSkips>0) { --randomSkips; return .05f; }
    return randomDraw;
}
std::vector<int> order;
struct aiGoal {
    int UpdateCount{}, id{};
    bool ok{true};
    void Init() { UpdateCount=0; }
    bool Context() { order.push_back(id); return ok; }
    void Reset() { order.push_back(10+id); }
    void Update() { order.push_back(20+id); ++UpdateCount; }
};
struct aiGoalStop : aiGoal {
    b16* flag{};
    aiGoalStop() = default;
    aiGoalStop(mmCar*, b16* stop):flag(stop){}
    void Init();
};
struct List {
    std::vector<aiGoal*> values;
    void Kill() { values.clear(); }
    void Append(aiGoal* goal) { values.push_back(goal); }
    int Size() { return int(values.size()); }
    void* Access(int index) { return values.at(index-1); }
};
struct aiVehicle {
    i16 OppId{}, UpdateGroup{};
    List Goals;
    void Init(i32);
    void Reset();
    void Update();
};

struct aiRailSet {
    aiRailSet();
    float LaneRandomness, ExheedLimit{}, TargetVelocity{};
    float BackBumperDist{4}, FrontBumperDist{5}, LSideDist{2}, RSideDist{3};
    int TargetLane{};
    aiPath *CurLink{}, *NextLink{};
    float RoadDist{};
};
struct aiGoalFollowWayPts : aiGoal {
    struct Vehicle { mmCarSim Sim; } vehicle;
    Vehicle* Car=&vehicle;
    aiRailSet data;
    aiRailSet* Rail=&data;
    aiPath start;
    aiPath* StartLink=&start;
    aiStuck Stuck;
    short CurLap{},WayPtIdx{},LastMapCompType{},CurMapCompType{},CurMapCompIdx{},CurRdVertIdx{};
    float DistToSide{}, TargetPtOffset{};
    int GetWayPtId(int i) { return i; }
    aiPath* DetRdSegBetweenInts(aiIntersection*,aiIntersection*);
    void Init();
};
struct ModelInstance {
    int flags{}, CarFlags{};
    bool TestFlags(int mask) { return (flags & mask)!=0; }
    void ClearFlags(int mask) { flags&=~mask; }
    void SetFlags(int mask) { flags|=mask; }
};
struct aiVehicleSpline : aiVehicle {
    aiRailSet RailSet;
    ModelInstance* Inst;
    Matrix34* Matrix;
    aiVehicleSpline* Prev[4]{};
    aiVehicleSpline* Next[4]{};
    float CurSpeed{}, TireRotation{};
    short CurReactTicks{9}, TotReactTicks;
    aiVehicleSpline();
    void Init(char* model, int id) { assert(!std::strcmp(model,"unit")); aiVehicle::Init(id); }
    void Reset();
    void Update();
    void ResetReactTicks();
};
struct aiVehicleAmbient : aiVehicleSpline {
    aiGoal *RandomDriveGoal, *CollisionGoal, *RegainRailGoal, *AvoidPlayerGoal;
    short State{}, LastState{}, Tries{};
    void Impact(i32);
    void DrawBBox(i16);
};
enum Colors { ColBlue, ColRed } selectedColor;
void DrawColor(Colors v) { selectedColor = v; }
std::vector<Vector3> starts, ends;
void DrawLine(Vector3 a, Vector3 b) { starts.push_back(a); ends.push_back(b); }
struct aiVehicleOpponent {
    struct { mmCarSim Sim; } Car;
    short AudIndexNumber{-1};
    float MaxAudDist{25};
    void SetAudioMinDistance(f32 distance);
    void SetAudioMaxDistance(f32 distance);
    void SetAudioCloserMinDistMult(f32 multiplier);
    mmOpponentCarAudio* GetCarAudioPtr();
    f32 GetDistanceToPlayer2();
    i32 GetEngineSoundIndex();
    void AssignSounds(AudSound* engine, AudSound* skid, mmOpponentImpactAudio* impact, AudSound* reverse);
    void UnAssignSounds();
    void UpdateAudio();
    void AddToAiAudMgr();
};
struct aiVehiclePolice;
struct Manager {
    aiVehiclePolice* police{};
    short AddVehicle(aiVehiclePolice* vehicle) { police=vehicle; return 5; }
    void RemoveVehicle(aiVehiclePolice* vehicle, short id) {
        assert(police==vehicle && id==5); police=nullptr;
    }
    aiVehicleOpponent* registered{};
    void RemoveVehicle(aiVehicleOpponent* vehicle, short index) {
        assert(registered==vehicle && index==4); registered=nullptr;
    }
    short AddVehicle(aiVehicleOpponent* vehicle) { registered=vehicle; return 4; }
} manager;
Manager* AiAudMgr() { return &manager; }
enum { INST_FLAG_ACTIVE = 0x20, INST_FLAG_COLLIDER = 4, INST_FLAG_COLLIDED_PLAYER = 0x4000,
       CAR_FLAG_SIREN_ON = 4, PHYS_COLLIDE_ROOM = 1, MOVER_TYPE_PERM = 1,
       MOVER_FLAG_ACTIVE = 1, MOVER_FLAG_COLLIDE_TERRAIN = 2, MOVER_FLAG_COLLIDE_MOVERS = 8, MOVER_FLAG_20 = 32 };
enum class mmGameMode { Cruise, Race };
struct { mmGameMode GameMode{mmGameMode::Race}; int AudFlags{}; } MMSTATE;
struct mmIntersection {
    struct Hit { float GetPlaneY(float x, float z) { return x-z; } } plane;
    Hit* HitPoly{};
    void InitSegment(Vector3 a, Vector3 b, void* filter, int type, int flags) {
        assert(!filter && type==2 && flags==0 && a.y-b.y==10 && a.x==b.x && a.z==b.z);
    }
};
struct {
    int flags{};
    void DeclareMover(ModelInstance*, int type, int f) { assert(type==1); flags=f; }
    void Collide(mmIntersection* hit, int type) { assert(type==1); hit->HitPoly=&hit->plane; }
} PHYS;
struct mmCar {
    ModelInstance Model;
    mmCarSim Sim;
    int resets{}, clears{};
    void Init(char* model, int type, int paint) { assert(!std::strcmp(model,"unit") && type==3 && paint==0); }
    void Reset() { ++resets; }
    void ClearDamage() { ++clears; }
};
struct PoliceRaceData { char Model[8]{"unit"}; Vector3 Position{5,15,2}; float Rotation{1.5f}; int Type{1}; };
struct aiRaceData {
    struct {
        PoliceRaceData data;
        PoliceRaceData* Access(int index) { assert(index==3); return &data; }
    } Police;
};
int noRoadErrors{};
void Quitf(const char* fmt, ...) {
    assert(!std::strcmp(fmt,"No eligible start road for police vehicle %d."));
    ++noRoadErrors;
}
struct mmAnimation {
    int Count{8};
    struct { int Next; } Sequences[8]{{0},{3},{0},{3},{5},{5},{7},{7}};
    int LookupSequence(char* name) {
        const char* names[]{"STAND","STAND_WAVING","WAVING_STAND","WAVING","RDIVE","RPRONE","LDIVE","LPRONE"};
        for (int i=0;i<8;++i) if (!std::strcmp(name,names[i])) return i;
        return -1;
    }
};
struct mmAnimInstState {
    mmAnimation* Anim{};
    int CurrentSequence{}, NextSequence{}, Frame{};
};
struct mmPed {
    Matrix34 matrix;
    mmAnimation animations;
    mmAnimInstState Animation;
    int updates{};
    void Init(char* name, Vector3& p) {
        assert(!std::strcmp(name,"cop_init"));
        matrix.m3=p;
        Animation.Anim=&animations;
    }
    Vector3& GetPos() { return matrix.m3; }
    void FromMatrix(const Matrix34& m) { matrix=m; }
    void ToMatrix(Matrix34& m) { m=matrix; }
    void Update() { ++updates; }
};
struct City {
    struct {
        mmPed* removed{};
        void Unparent(mmPed* ped) { removed=ped; }
    } ObjectsChain;
    void* parented{};
    void ReparentObject(void* item) { parented=item; }
} city;
City* CullCity() { return &city; }
struct aiGoalChase : aiGoal {
    aiVehiclePolice* PoliceVehicle;
    aiRailSet* RailSet;
    mmCar* PoliceCar;
    mmCar** TargetCar;
    decltype(AIMAP.PoliceForce) PoliceForce;
    aiStuck Stuck;
    Vector3* TargetPos;
    b16 *StopId, *BackupId;
    aiGoalChase(aiVehiclePolice*, aiRailSet*, mmCar**, b16*, Vector3*, b16*);
};
struct aiGoalBackup : aiGoal {
    b16* flag;
    aiGoalBackup(aiRailSet*, mmCar*, b16* backup):flag(backup){}
};
struct aiGoalRandomDrive : aiGoal {
    aiRailSet* rail;
    aiVehicleSpline* owner;
    aiGoalRandomDrive(aiRailSet* set, aiVehicleSpline* sprite):rail(set),owner(sprite){}
};
constexpr int CAR_TYPE_POLICE=3;
struct aiVehiclePolice : aiVehicleSpline {
    using aiVehicle::Init;
    void Init(i32, aiRaceData*);
    mmCar Car;
    aiRaceData race;
    aiRaceData* RaceData=&race;
    mmCar* TargetCar{};
    mmPed* Ped{};
    Vector3 TargetPt;
    short State{}, PoliceType{};
    b16 StopId{}, BackupId{};
    int AudioIndexNumber{-1};
    float AudioMaxDist{25};
    aiGoal goals[4]{};
    aiGoal *RandomDriveGoal=&goals[0], *ChaseGoal=&goals[1], *BackupGoal=&goals[2], *StopGoal=&goals[3];
    void Reset();
    void ResetPed();
    void Update();
    void SetAudioMinDistance(f32 distance);
    void SetAudioMaxDistance(f32 distance);
    void SetAudioCloserMinDistMult(f32 multiplier);
    mmPoliceCarAudio* GetCarAudioPtr();
    mmPoliceCarAudio* GetAudioPtr();
    f32 GetDistanceToPlayer2();
    i32 GetEngineSoundIndex();
    void SetMainSirenLoop(i32 loop);
    void PlayVoice();
    void AssignSounds(AudSound* engine, AudSound* skid, AudSound* siren, AudSound* voice,
    mmOpponentImpactAudio* impact, AudSound* reverse);
    void UnAssignSounds();
    void UpdateAudio();
    void AddToAiAudMgr();
};
"""

CHECKS = r"""
int main()
{
    aiVehicle base;
    base.Init(5);
    assert(base.OppId == 5);
    aiGoal a{0,1,true}, b{4,2,false}, c{3,3,true}, d{};
    base.Goals.values = {&a, &b, &c};
    base.Update();
    assert((order == std::vector<int>{1,11,21,2,3,23}));
    order.clear();
    base.Update();
    assert(order.empty() && base.UpdateGroup == 1);
    AIMAP.UpdateGroup = 1;
    base.Update();
    assert((order == std::vector<int>{1,21,2,3,23}));
    assert(base.UpdateGroup == 0 && a.UpdateCount == 2 && b.UpdateCount == 4 && c.UpdateCount == 5);
    aiGoalStop stop;
    stop.UpdateCount = 42;
    stop.Init();
    assert(stop.UpdateCount == 0 && order.back() == 10);
    randomDraw = 0.25f;
    aiVehicleAmbient car;
    assert(car.TotReactTicks == 12 && std::abs(car.RailSet.LaneRandomness - .5f) < .00001f);
    assert(TrafficHermite.m0.y == -2 && TrafficHermite.m1.x == -3 && TrafficHermite.m2.z == 1);
    aiVehicleSpline stopped, moving;
    car.RailSet.TargetLane=1;
    car.Prev[1]=&stopped;
    stopped.RailSet.TargetLane=3;
    stopped.Prev[3]=&moving;
    moving.CurSpeed=.01f;
    car.ResetReactTicks();
    assert(car.CurReactTicks == 0 && stopped.CurReactTicks == 0 && moving.CurReactTicks == 9);
    car.Next[2]=&moving;
    car.UpdateGroup=1;
    car.Reset();
    assert(!car.Next[2] && !car.Prev[1] && !car.UpdateGroup);
    car.CurSpeed=10;
    car.TireRotation=3;
    AIMAP.SpeedRacerCheat=2;
    car.Update();
    assert(std::abs(car.TireRotation - (8 - 6.28318548f)) < 0.000001f);
    car.RandomDriveGoal=&a;
    car.CollisionGoal=&b;
    car.RegainRailGoal=&c;
    car.AvoidPlayerGoal=&d;
    aiPath path{32};
    car.RailSet.CurLink=&path;
    car.RailSet.ExheedLimit=3;
    car.State=5;
    car.Impact(1);
    assert(car.LastState == 5 && car.State == 6 && car.CurSpeed == 0);
    assert(!a.UpdateCount && !b.UpdateCount && !c.UpdateCount && !d.UpdateCount);
    assert(std::abs(car.RailSet.TargetVelocity - 35.0001f) < .000001f);
    car.Impact(0);
    assert(car.LastState == 6 && car.State == 7);
    car.Tries=3;
    car.Impact(0);
    assert(car.LastState == 7 && car.State == 10);
    Matrix34 pose{{1,0,0}, {0,1,0}, {0,0,1}, {8,2,10}};
    car.Matrix=&pose;
    car.DrawBBox(1);
    assert(selectedColor==ColBlue && starts.size()==4 && ends.size()==4);
    assert(starts[0].x==6 && starts[0].z==14 && starts[1].z==5 && starts[2].x==11);
    for (int i=0;i<4;++i) {
        assert(starts[i].y==3);
        assert(ends[i].x==starts[(i+1)%4].x && ends[i].z==starts[(i+1)%4].z);
    }
    aiVehicleOpponent opponent;
    mmOpponentCarAudio sound;
    sound.DistanceToPlayer2=25;
    opponent.Car.Sim.OpponentCarAudio=&sound;
    opponent.AddToAiAudMgr();
    assert(sound.measured==1 && opponent.AudIndexNumber==-1 && !manager.registered);
    sound.DistanceToPlayer2=24;
    opponent.AddToAiAudMgr();
    assert(sound.measured==2 && opponent.AudIndexNumber==4 && manager.registered==&opponent);
    aiGoalFollowWayPts goal;
    goal.start.samples[0]={3,1,-2};
    goal.start.samples[1]={3,1,-4};
    AIMAP.roadway.samples[1]={1,0,0};
    AIMAP.first.sink=&goal.start;
    AIMAP.second.source=&AIMAP.roadway;
    goal.UpdateCount=15;
    goal.Init();
    assert(messages==1 && warnings==1 && !goal.data.NextLink && goal.UpdateCount==15);
    AIMAP.first.sink=&AIMAP.roadway;
    goal.Stuck.State=CAR_STUCK;
    goal.Init();
    auto& sim=goal.vehicle.Sim;
    assert(goal.CurLap==1 && goal.WayPtIdx==1 && goal.UpdateCount==0 && !goal.Stuck.State);
    assert(sim.ResetPosition.z==-2 && sim.ICS.Matrix.m3.x==3);
    assert(sim.ICS.Matrix.m0.x==1 && sim.ICS.Matrix.m1.y==1 && sim.ICS.Matrix.m2.z==1);
    assert(goal.CurMapCompIdx==9 && goal.CurMapCompType==1 && goal.CurRdVertIdx==1);
    assert(goal.data.CurLink==&AIMAP.roadway && goal.data.RoadDist==13);
    assert(goal.TargetPtOffset==5 && goal.DistToSide==4 && std::abs(sim.ResetRotation-4.7107963f)<1e-5f);
    AIMAP.component=0;
    goal.Init();
    assert(goal.data.CurLink==&goal.start && std::abs(sim.ResetRotation-6.2815927f)<1e-5f);
    aiStuck stuck;
    stuck.Init(&sim);
    assert(stuck.ICS==&sim.ICS);
    sim.Stuck.Impacted=true;
    AIMAP.SpeedRacerCheat=1;
    sim.Steering=.5f;
    assert(!stuck.Pegged());
    stuck.Update();
    assert(stuck.State==CAR_MAYBE_STUCK && stuck.StuckTime==.25f);
    sim.Stuck.Impacted=false;
    sim.Steering=.2f;
    stuck.Update();
    assert(stuck.State==CAR_STUCK);
    sim.Steering=-1;
    stuck.Update();
    assert(sim.ICS.Matrix.angle==.25f);
    sim.Steering=1;
    stuck.Update();
    assert(sim.ICS.Matrix.angle==0);
    sim.Engine.Throttle=.75f;
    stuck.Update();
    assert(stuck.State==CAR_NOT_STUCK);
    stuck.State=CAR_STUCK;
    sim.Engine.Throttle=1;
    sim.ICS.Matrix.m3.x+=.75f;
    stuck.Update();
    assert(stuck.State==CAR_NOT_STUCK);
    stuck.Reset();
    assert(stuck.StuckTime==0 && stuck.Impacted==0);
    for (int type: {0,1,2}) {
        aiVehiclePolice spawned;
        spawned.race.Police.data.Type=type;
        spawned.Init(2,&spawned.race);
        assert(spawned.OppId==2 && spawned.AudioIndexNumber==-1 && spawned.Car.resets==1);
        assert(spawned.Matrix==&spawned.Car.Sim.ICS.Matrix && spawned.Car.Sim.ICS.Gravity.y==-40);
        assert(spawned.PoliceType==(type==2?3:1) && bool(spawned.Ped)==(type==1));
        auto* chase=static_cast<aiGoalChase*>(spawned.ChaseGoal);
        auto* backup=static_cast<aiGoalBackup*>(spawned.BackupGoal);
        auto* stop=static_cast<aiGoalStop*>(spawned.StopGoal);
        auto* random=static_cast<aiGoalRandomDrive*>(spawned.RandomDriveGoal);
        assert(chase->PoliceVehicle==&spawned && chase->RailSet==&spawned.RailSet);
        assert(chase->TargetCar==&spawned.TargetCar && chase->TargetPos==&spawned.TargetPt);
        assert(chase->PoliceForce==AIMAP.PoliceForce && chase->Stuck.CarSim==&spawned.Car.Sim);
        assert(chase->StopId==stop->flag && stop->flag==&spawned.StopId);
        assert(chase->BackupId==backup->flag && backup->flag==&spawned.BackupId);
        assert(random->owner==&spawned && random->rail==&spawned.RailSet);
        delete spawned.Ped;
        delete random;
        delete stop;
        delete backup;
        delete chase;
    }
    aiVehiclePolice police;
    mmCar target;
    mmPed ped;
    mmPoliceCarAudio radio;
    auto& psim=police.Car.Sim;
    auto& model=police.Car.Model;
    auto& record=police.race.Police.data;
    psim.ICS.Matrix=pose;
    psim.PoliceCarAudio=&radio;
    police.Init(2);
    police.Ped=&ped;
    police.Inst=&model;
    model.SetFlags(INST_FLAG_ACTIVE);
    police.Reset();
    assert(police.State==1 && police.StopId==1 && !police.UpdateGroup && AIMAP.located==1);
    assert(police.Car.clears==1 && police.Car.resets==1 && psim.resets==1 && radio.stops==1);
    assert(psim.ResetRotation==1.5f && psim.ResetPosition.y==3 && police.TargetPt.y==3);
    assert(police.RailSet.RoadDist==11 && !police.RailSet.NextLink && police.RailSet.CurLink==&AIMAP.roadway);
    assert(AIMAP.roadway.IsBlocked && !model.flags && PHYS.flags==11);
    assert((police.Goals.values==std::vector<aiGoal*>{police.RandomDriveGoal,police.ChaseGoal,
        police.BackupGoal,police.StopGoal}));
    assert(ped.GetPos().x==3 && ped.GetPos().y==3 && ped.GetPos().z==2);
    assert(ped.matrix.m0.z==-1 && ped.matrix.m2.x==1 && city.ObjectsChain.removed==&ped);
    assert(!ped.Animation.Frame && ped.Animation.CurrentSequence==0 && ped.Animation.NextSequence==0);
    AIMAP.force.perps_[0]=&target;
    target.Sim.ICS.Matrix.m3={-20,3,2};
    target.Sim.Speed=.5f;
    model.CarFlags=5;
    AIMAP.UpdateGroup=1;
    police.Update();
    assert(!ped.updates && !radio.measured && !police.TargetCar);
    auto advance=[&] { AIMAP.UpdateGroup=police.UpdateGroup; police.Update(); };
    radio.field_10F=true;
    advance();
    assert(ped.updates==1 && ped.Animation.NextSequence==1 && city.parented==&ped);
    assert(police.TargetCar==&target && model.flags==INST_FLAG_ACTIVE && model.CarFlags==1);
    assert(PHYS.flags==3 && radio.measured==1 && !manager.police);
    assert(std::abs(ped.matrix.m0.z+1)<1e-6f && std::abs(ped.matrix.m2.x-1)<1e-6f);
    psim.CurrentLOD=1;
    target.Sim.Speed=.49f;
    ped.Animation.CurrentSequence=3;
    radio.field_10F=false;
    radio.DistanceToPlayer2=25;
    advance();
    assert(ped.Animation.NextSequence==2 && PHYS.flags==11 && !manager.police);
    target.Sim.Speed=4;
    target.Sim.ICS.Matrix.m3={-4,3,3};
    radio.DistanceToPlayer2=24;
    advance();
    assert(ped.Animation.CurrentSequence==3 && police.AudioIndexNumber==5 && manager.police==&police);
    target.Sim.ICS.Matrix.m3={-3,3,3};
    advance();
    assert(ped.Animation.CurrentSequence==4 && ped.Animation.NextSequence==5);
    ped.Animation.CurrentSequence=5;
    int updates=ped.updates;
    advance();
    assert(ped.updates==updates && radio.measured==3);
    police.ResetPed();
    target.Sim.ICS.Matrix.m3={-3,3,1};
    advance();
    assert(ped.Animation.CurrentSequence==6 && ped.Animation.NextSequence==7);
    police.ResetPed();
    target.Sim.Speed=0;
    target.Sim.ICS.Matrix.m3={-5,3,1};
    advance();
    assert(ped.Animation.CurrentSequence==0 && ped.Animation.NextSequence==0);
    target.Sim.ICS.Matrix.m3={1,3,1};
    advance();
    assert(ped.Animation.CurrentSequence==6 && ped.Animation.NextSequence==7);
    police.ResetPed();
    city.ObjectsChain.removed=nullptr;
    AIMAP.force.perps_[0]=nullptr;
    advance();
    assert(!police.TargetCar && city.ObjectsChain.removed==&ped);
    record.Type=2;
    police.Ped=nullptr;
    police.Reset();
    assert(AIMAP.ambient==&police && police.State==2 && !police.StopId && AIMAP.located==1);
    assert(!manager.police && !model.flags && psim.resets==1 && police.Car.resets==2);
    model.SetFlags(INST_FLAG_COLLIDED_PLAYER);
    police.CurSpeed=4;
    advance();
    assert(psim.HasCollided && city.parented==&model && police.TireRotation==1);
    police.State=3;
    model.CarFlags=5;
    psim.CurrentLOD=0;
    advance();
    assert(PHYS.flags==35 && model.CarFlags==5);
    psim.CurrentLOD=1;
    advance();
    assert(PHYS.flags==11);
    police.State=10;
    psim.CurrentLOD=0;
    advance();
    assert(PHYS.flags==2 && model.CarFlags==1 && police.State==10);
    record.Type=0;
    MMSTATE.GameMode=mmGameMode::Cruise;
    aiPath opposite;
    AIMAP.roadway.IsBlocked=false;
    AIMAP.roadway.OncomingPath=&opposite;
    AIMAP.roadway.LaneVertices[4]={3,0,7};
    AIMAP.roadway.LaneVertices[5]={7,0,3};
    randomDraw=.95f;
    police.AudioIndexNumber=-1;
    radio.field_10F=true;
    AIMAP.occupied=true;
    advance();
    assert(police.State==10);
    AIMAP.occupied=false;
    const int callsBefore=randomCalls;
    randomSkips=AIMAP.NumPaths;
    advance();
    assert(randomCalls==callsBefore+AIMAP.NumPaths+1);
    assert(police.State==0 && police.StopId==1 && AIMAP.located==2 && model.TestFlags(INST_FLAG_COLLIDER));
    assert(psim.ResetPosition.x==6 && psim.ResetPosition.z==4 && psim.ResetPosition.y==2);
    assert(std::abs(psim.ResetRotation-1.57079633f)<1e-6f && city.parented==&model);
    advance();
    assert(PHYS.flags==3 && police.UpdateGroup==1);
    opponent.SetAudioMinDistance(10);
    opponent.SetAudioMaxDistance(32);
    opponent.SetAudioCloserMinDistMult(1.2f);
    assert(sound.AmpRange2==10 && sound.MaxDistance2==32 && sound.InvMaxDistance2==.03125f);
    assert(std::abs(sound.MaxAmp-1.2f)<1e-6f && sound.MinAmpSpeed==5 && opponent.MaxAudDist==32);
    assert(opponent.GetCarAudioPtr()==&sound && opponent.GetDistanceToPlayer2()==24 && opponent.GetEngineSoundIndex()==-3);
    opponent.AssignSounds(nullptr,nullptr,nullptr,nullptr);
    opponent.UpdateAudio();
    assert(sound.assignments==1 && sound.calls==12);
    MMSTATE.AudFlags=2;
    opponent.UpdateAudio();
    assert(sound.calls==122);
    sound.DistanceToPlayer2=32;
    opponent.UpdateAudio();
    assert(!manager.registered && sound.calls==122);
    opponent.UnAssignSounds();
    assert(opponent.AudIndexNumber==-1 && sound.cleared==1);

    police.SetAudioMinDistance(6);
    police.SetAudioMaxDistance(16);
    police.SetAudioCloserMinDistMult(2);
    assert(radio.AmpRange2==6 && radio.MaxDistance2==16 && radio.InvMaxDistance2==.0625f);
    assert(radio.MaxAmp==2 && radio.MinAmpSpeed==5 && police.AudioMaxDist==16);
    assert(police.GetCarAudioPtr()==&radio && police.GetAudioPtr()==&radio);
    assert(police.GetDistanceToPlayer2()==24 && police.GetEngineSoundIndex()==-3);
    police.AssignSounds(nullptr,nullptr,nullptr,nullptr,nullptr,nullptr);
    police.SetMainSirenLoop(2);
    police.PlayVoice();
    assert(radio.assignments==1 && radio.SirenMode==2 && radio.voices==1);
    radio.DistanceToPlayer2=12;
    radio.field_10F=false;
    police.AddToAiAudMgr();
    police.UpdateAudio();
    assert(manager.police && radio.calls==2);
    MMSTATE.AudFlags=0;
    radio.SirenActive=true;
    radio.DistanceToPlayer2=17;
    police.UpdateAudio();
    assert(manager.police && radio.calls==221);
    radio.SirenActive=false;
    radio.explosion=true;
    police.UpdateAudio();
    assert(manager.police && radio.calls==22121);
    radio.explosion=false;
    radio.DistanceToPlayer2=8;
    radio.field_10F=true;
    police.UpdateAudio();
    assert(!manager.police && radio.calls==22121);
    police.UnAssignSounds();
    assert(police.AudioIndexNumber==-1 && radio.cleared==1);
    AIMAP.roadway.IsBlocked=true;
    police.Reset();
    assert(noRoadErrors==1 && AIMAP.located==2);
    AIMAP.NumPaths=0;
    police.Reset();
    assert(noRoadErrors==2 && AIMAP.located==2);
}
"""


RAIL_CHECKS = r"""
static void road(aiPath& path, bool outgoing)
{
    path.VertexCount = 6;
    path.NumLanes = 2;
    path.CenterOffsets = new float[6];
    path.CenterVerts = new Vector3[6];
    path.LBoundaries = new Vector3[6]{};
    path.Boundaries = new Vector3[12]{};
    path.LaneLengths[3] = 8;
    path.IsDivided = 0;
    path.SubSectionOffsets = new float[12];
    path.LaneVertices = new Vector3[12];
    path.SubSectionDirs = new Vector3[6];
    path.VertXDirs = new Vector3[6];
    path.VertZDirs = new Vector3[6];
    for (int i = 0; i < 6; ++i) {
        path.CenterOffsets[i] = 10.f * i;
        path.CenterVerts[i] = outgoing ? Vector3(10*(i-1),0,40) : Vector3(0,0,10*(i-1));
        path.SubSectionDirs[i] = outgoing ? Vector3(1,0,0) : Vector3(0,0,1);
        path.VertXDirs[i] = outgoing ? Vector3(0,0,-1) : Vector3(1,0,0);
        path.VertZDirs[i] = -path.SubSectionDirs[i];
        for (int lane = 0; lane < 2; ++lane) {
            int j = lane * 6 + i;
            path.SubSectionOffsets[j] = i * 10.f;
            path.LaneVertices[j] = outgoing ? Vector3(4 + 10*(i-1), j, 38 + lane*4) : Vector3(lane*4,j,10*(i-1));
        }
    }
}

int main()
{
    MathSpeed = 0;
    aiPath first(0), next(1);
    road(first, false);
    road(next, true);
    aiRailSet rail;
    rail.CurLink = &first;
    rail.NextLink = &next;
    rail.FrontBumperDist = 2;
    rail.CurLane = 0;
    rail.TargetLane = 1;
    rail.NextLane = 0;
    rail.LaneRandomness = 0;
    Vector3 point;
    first.IntersectionEntryPt(point, 1, 2);
    assert(point.x == 4 && point.y == 11 && point.z == 28);
    const auto check = [&](float d, float x, float z) {
        rail.CalcRailPosition(point, d);
        assert(std::abs(point.x - x) < 1e-5f && point.y == 0 && std::abs(point.z - z) < 1e-5f);
    };
    check(-5, 4, 0);
    check(5, 4, 5);
    check(15, 4, 15);
    check(24, 4, 24);
    check(28, 4, 28);
    check(33, 2.75f, 34.25f);
    check(38, 4, 38);
    check(43, 9, 38);
    check(53, 19, 38);
    rail.LaneRandomness = .5f;
    check(4, 4.5f, 4);
    check(33, 3.25f, 34.25f);
    check(43, 9, 37.5f);
    const auto orient = [&](float distance, float x, float z, float dx, float dz) {
        Vector3 p, v;
        rail.CalcRailPosOrient(p, v, distance);
        assert(std::abs(p.x - x) < 1e-5f && p.y == 0 && std::abs(p.z - z) < 1e-5f);
        assert(std::abs(v.x - dx) < 1e-5f && v.y == 0 && std::abs(v.z - dz) < 1e-5f);
    };
    rail.LaneRandomness = 0;
    orient(-5, 4, -5, 0, 10);
    orient(5, 4, 5, 0, 10);
    orient(15, 4, 15, 0, 10);
    orient(24, 4, 24, 0, 8);
    orient(28, 4, 28, 0, 10);
    orient(33, 2.75f, 34.25f, -2.5f, 12.5f);
    orient(38, 4, 38, 8, 0);
    orient(42, 9, 38, 11, 0);
    orient(50, 16.3125f, 38, 10.25f, 0);
    orient(62, 24, 38, 10, 0);
    orient(90, 24, 38, 10, 0);
    rail.NextLane = 8;
    orient(46, 9, 42, 11, 0);
    assert(rail.NextLane == 1);
    rail.NextLane = 0;
    rail.LaneRandomness = .5f;
    orient(0, 5, 0, 0, 10);
    orient(5, 4.5f, 5, -1.5f, 10);
    orient(15, 4.5f, 15, 0, 10);
    orient(33, 3, 34, -3.25f, 11.75f);
    orient(42, 9, 37.5f, 11, 0);
    orient(62, 24, 37.5f, 10, 0);
    rail.NextLane = -1;
    orient(32, 4.5f, 28, 0, 8);
    rail.NextLane = 0;
    Vector3 a(1,5,0), b(3,5,0), tangent(2,0,0);
    rail.CalcXZPosition(a, b, tangent, tangent, point, 1.5f);
    assert(point.x == 4 && point.y == 0 && point.z == 0);
    rail.NextLink = nullptr;
    orient(32, 4.5f, 28, 0, 8);
    rail.LSideDist = rail.RSideDist = 1;
    rail.TurnCenterPtOffset = 0;
    Vector3 reference(0,0,0);
    auto cop = [&](float d, float side, int state, float x, float z) {
        const int value = rail.CalcCopRailPosition(point, reference, d, side);
        if (value != state)
            std::fprintf(stderr, "d=%g, offset=%g, expected %d, obtained %d\n", d, side, state, value);
        assert(value == state);
        assert(std::abs(point.x-x)<1e-4f && std::abs(point.z-z)<1e-4f);
    };
    assert(first.CenterIndex(-1)==2 && first.CenterIndex(10)==2 && first.CenterIndex(15)==3 && first.CenterIndex(40)==4);
    assert(rail.CalcRailState(31)==1 && rail.CalcRailLength()==30);
    cop(6, 2, 1, -2, 6);
    cop(12, 2, 1, -2, 12);
    cop(25, 2, 1, -2, 25);
    cop(33, 2, 1, -2, 33);

    aiPath straight(2);
    road(straight, false);
    for (int i = 0; i < 6; ++i) straight.CenterVerts[i].z += 40;
    rail.NextLink = &straight;
    assert(rail.CalcRailLength()==40 && rail.CalcRailState(29)==1);
    assert(rail.CalcRailState(30)==2 && rail.CalcRailState(39)==2 && rail.CalcRailState(40)==1);
    cop(5, 2, 2, -2, 5);
    cop(15, 2, 1, -2, 15);
    cop(25, 2, 1, -2, 25);
    cop(35, 2, 2, -2, 35);
    cop(45, 2, 1, -2, 45);
    cop(55, -2, 1, 2, 55);
    cop(65, 2, 1, -2, 80);
    straight.IsDivided=1;
    cop(46, 1, 1, -4, 46-std::sqrt(109.f)+10);
    cop(46,-1, 1, 4, 46-std::sqrt(109.f)+10);

    rail.NextLink=&next;
    first.LBoundaries[4]={0,0,30};
    next.LBoundaries[1]={0,0,40};
    assert(std::abs(rail.CalcRailLength()-40)<1e-5f);
    assert(rail.CalcRailState(20)==1 && rail.CalcRailState(40)==2 && rail.CalcRailState(65)==1);
    cop(20,0,1,0,20);
    cop(30,0,2,-6.0725913f,30.7764034f);
    cop(40,0,2,-.0153555f,39.9846573f);
    cop(50,0,2,9.1928978f,46.0418930f);
    cop(65,0,1,25,40);
    for (int i=0; i<6; ++i) {
        next.CenterVerts[i].x=-next.CenterVerts[i].x;
        next.VertZDirs[i].x=1;
        next.SubSectionDirs[i].x=-1;
    }
    first.Boundaries[10]={0,0,30};
    next.Boundaries[7]={0,0,40};
    assert(rail.CalcRailLength()==40 && rail.CalcRailState(40)==2);
    cop(30,0,2,6.0725913f,30.7764034f);
    cop(40,0,2,.0153555f,39.9846573f);
    cop(50,0,2,-9.1928978f,46.0418930f);
    cop(65,0,1,-25,40);
    assert(Clamp(-1,-2,3)==-1 && Clamp(4,-2,3)==3 && Clamp(-4,-2,3)==-2);

    Vector3 p0{1,8,2}, p1{5,9,12}, v0{2,3,8}, v1{0,4,-2}, direction;
    rail.ComputeXZCurve(p0,p1,v0,v1);
    rail.SolveXZCurve(point,direction,0);
    assert(point.x==1 && point.y==0 && point.z==2 && direction.x==2 && direction.y==0 && direction.z==8);
    Vector4 x,z;
    rail.ComputeXZCurve(a,b,tangent,tangent,x,z);
    assert(x.x==0 && x.y==0 && x.z==2 && x.w==1 && z.x==0 && z.y==0 && z.z==0 && z.w==0);
    rail.CalcXZPosOrient(a, b, tangent, tangent, point, direction, -1);
    assert(point.x == -1 && point.y == 0 && point.z == 0);
    assert(direction.x == 2 && direction.y == 0 && direction.z == 0);
    rail.SolveXZCurve(point,direction,1);
    assert(point.x==5 && point.z==12 && direction.x==0 && direction.z==-2);
    rail.SolveXZCurve(point,direction,.5f);
    assert(point.x==3.25f && point.z==8.25f && direction.x==5.5f && direction.z==13.5f);
    Vector3 compare;
    rail.CalcXZPosition(p0,p1,v0,v1,compare,.5f);
    assert(point.Dist2(compare)==0);
    rail.CalcXZPosition(p0,p1,v0,v1,compare,NAN);
    assert(compare.x==p0.x && compare.z==p0.z && compare.y==0);
}
"""


if __name__ == "__main__":
    unittest.main()

