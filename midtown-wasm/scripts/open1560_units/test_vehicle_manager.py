"""Offline 32-bit Open1560 vehicle pool checks with synthetic traffic."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_fields, draw, pedestrian, siren, startup, traffic, vehicle_manager
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import audio_fields, draw, pedestrian, siren, startup, traffic, vehicle_manager
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers

CODE = ENGINE_ROOT / "code/midtown"


class VehicleManagerTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            vehicle_manager.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires owner source and C++")
    def test_manager(self):
        source = vehicle_manager.generate((CODE / "game.asm").read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="vehicle-manager-") as scratch:
            work = Path(scratch)
            stage_headers(work)
            for module in (audio_fields, draw, pedestrian, siren, startup, traffic):
                for name, (digest, transform) in module.PORTS.items():
                    raw = (CODE / name).read_bytes()
                    self.assertEqual(sha256(raw).hexdigest(), digest)
                    target = work / name
                    private = target.with_suffix(".private")
                    with private.open("x") as stream:
                        stream.write(transform(raw.decode()))
                    private.replace(target)
            # The stage_engine transform grants the wheel its original cached-polygon access.
            polygon = work / "mmdyna/poly.h"
            raw = polygon.read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), "e31161e98b3c7619027e1fba1b9c7d86b6ebbe68a78910d014736c496a4cbf9a")
            private = polygon.with_suffix(".private")
            with private.open("x") as stream:
                stream.write(raw.decode().replace("class mmPolygon\n{", "class mmPolygon\n{\n    friend class mmWheelCheap;"))
            private.replace(polygon)
            (work / "compat.h").write_text('#undef arts_strtok\n#include "wasm_strings.h"\n')
            run = dict(cwd=scratch, env=dict(os.environ, TMPDIR=scratch), check=True, timeout=30)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off"]
            headers = [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-Wno-invalid-offsetof",
                "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-include", "compat.h", "-I" + scratch, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                "-I" + str(ENGINE_ROOT / "vendor/mem")]
            (work / "manager.cpp").write_text(source + LAYOUT)
            subprocess.run(compiler + headers + ["-c", "manager.cpp"], **run)
            subset = source[source.index("static i32 vehicleInt("):]
            (work / "probes.cpp").write_text(PRELUDE + subset + CHECKS)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "probes.cpp", "-o", "probes"], **run)
            subprocess.run([str(work / "probes")], **run)


LAYOUT = r"""
static_assert(offsetof(mmWheelCheap, LastHitPoly) - offsetof(mmWheelCheap, VehicleICS) == 0x174 - 0x88);
static_assert(offsetof(asBirthRule, Gravity) - offsetof(asBirthRule, Velocity) == 0x88 - 0x38);
static_assert(offsetof(asBirthRule, TexFrameEnd) - offsetof(asBirthRule, Velocity) == 0xa0 - 0x38);
static_assert(offsetof(asInertialCS, Time) - offsetof(asInertialCS, State) == 12);
static_assert(offsetof(aiVehicleData, MaxDamage) - offsetof(aiVehicleData, Mass) == 12);
static_assert(offsetof(aiVehicleData, TireRadius) - offsetof(aiVehicleData, Mass) == 0xb4 - 0x8c);
static_assert(offsetof(mmIntersection, Position) == 0x80);
static_assert(offsetof(mmIntersection, Normal) == 0x8c);
// Standalone asNode differs in size. Check relative offsets in owner fields.
static_assert(offsetof(aiVehicleManager, Attached) - offsetof(aiVehicleManager, NumEntries) == 4);
static_assert(offsetof(aiVehicleManager, ActiveVehicles) - offsetof(aiVehicleManager, Attached) == 32 * 4);
static_assert(offsetof(aiVehicleManager, NumAttached) - offsetof(aiVehicleManager, ActiveVehicles)
    == 32 * sizeof(aiVehicleActive));
static_assert(offsetof(aiVehicleActive, ICS) - offsetof(aiVehicleActive, Inst) == 4);
static_assert(offsetof(aiVehicleActive, Inst) - offsetof(aiVehicleActive, Damage) == 12);
static_assert(offsetof(asInertialCS, Counter) - offsetof(asInertialCS, State) == 0x3f8 - 0x3e8);
static_assert(offsetof(asInertialCS, Friction) - offsetof(asInertialCS, Elasticity) == 4);
static_assert(offsetof(asInertialCS, LinearVelocity) - offsetof(asInertialCS, Matrix) == 0x334 - 0x288);
static_assert(offsetof(aiVehicleSpline, CurSpeed) - offsetof(aiVehicleSpline, Matrix) == 0xcc - 0xb8);
static_assert(offsetof(aiVehicleSpline, RailSet) + offsetof(aiRailSet, CurAccelFactor) == 0x58);
static_assert(offsetof(aiVehicleSpline, TireRotation) == 0xd4);
static_assert(offsetof(aiMap, BackwardsCheat) - offsetof(aiMap, VehicleMgr) == 0xba - 0x20);
static_assert(offsetof(asInertialCS, World) - offsetof(asInertialCS, Matrix) == 0x30);
static_assert(offsetof(aiMap, SpeedRacerCheat) - offsetof(aiMap, VehicleMgr) == 0x94 - 0x20);
"""

PRELUDE = r"""
#include <algorithm>
#include <cassert>
using u8 = unsigned char;
using u32 = unsigned;
using i16 = short;
#include <cstring>
#include <vector>
#include <map>
#include <string>
#include <cmath>
using i64 = long long;
constexpr const char* operator""_xconst(const char* s, unsigned) { return s; }
using i32 = int;
using f32 = float;
#define ARTS_FASTCALL
enum { ICS_STATE_OFF, ICS_STATE_AWAKE, ICS_STATE_ASLEEP };
struct Vector3 {
    float x{}, y{}, z{};
    Vector3() = default;
    Vector3(float a,float b,float c) : x(a), y(b), z(c) {}
    Vector3 operator+(Vector3 b) const { return {x+b.x,y+b.y,z+b.z}; }
    void operator+=(Vector3 b) { *this = *this + b; }
    void operator-=(Vector3 b) { *this = *this - b; }
    Vector3 operator%(Vector3 b) const { return {y*b.z-z*b.y, z*b.x-x*b.z, x*b.y-y*b.x}; }
    float operator^(Vector3 b) const { return x*b.x + y*b.y + z*b.z; }
    float Mag() const { return std::sqrt(*this ^ *this); }
    Vector3 operator-(const Vector3& other) const { return {x-other.x,y-other.y,z-other.z}; }
    Vector3 operator*(float a) const { return {x*a, y*a, z*a}; }
};
struct Matrix34 {
    Vector3 m0, m1, m2, m3;
    inline static int rotations{};
    void Identity() { m0 = {1,0,0}; m1 = {0,1,0}; m2 = {0,0,1}; m3 = {}; }
    void Dot(const Matrix34& m, const Matrix34& world) { *this = m; m3 += world.m3; }
    void Rotate(Vector3& axis, float angle) { assert(&axis == &m1 && std::abs(angle - 3.14f) < 0.000001f); ++rotations; }
};
Vector3 operator^(Vector3 a, Matrix34 b) { return b.m3 + b.m0*a.x + b.m1*a.y + b.m2*a.z; }
struct Simulation { bool debug{}; bool IsDebugDrawEnabled() { return debug; } float delta; float GetUpdateDelta() const { return delta; } } sim;
Simulation* Sim() { return &sim; }
struct Map { bool BackwardsCheat{}; float SpeedRacerCheat; } AIMAP;
int errors;
const char* __assertFailed = "assertion";
void Abortf(const char*,const char*,int line,const char*) { throw line; }
void Errorf(const char*,...) { ++errors; }
void Quitf(const char* msg) { throw msg; }
struct mmOpponentImpactAudio {
    short CurrentImpact{}, PreviousImpact{};
    int plays{};
    float last{};
    inline static float elapsed{};
    static void SetSecondsElapsed(float s) { elapsed = s; }
    void Play(float v,int id,float a,float b) { assert(!id && a == 1 && b == 1); ++plays; last = v; }
};
struct aiVehicleAmbient {
    inline static float elapsed{};
    static float GetSecsSinceImpactReaction() { return elapsed; }
};
struct VehicleSpline {
    Matrix34* Matrix;
    float CurSpeed;
    struct Rail { float CurAccelFactor{}; } RailSet{};
    float TireRotation{};
    int impacts{};
    mmOpponentImpactAudio* audio{};
    int stops{}, horns{};
    float reaction{};
    mmOpponentImpactAudio* GetImpactAudioPtr() { return audio; }
    void PlayHorn(float a,float b) { assert(a == 4 && b == 1); ++horns; }
    void StopVoice() { ++stops; }
    void ImpactAudioReaction(float value) { reaction = value; }
    void Impact(int value) { impacts += value; }
};
struct asNode {
    int updates{}, resets{};
    bool active{};
    void ActivateNode() { active = true; }
    void Reset() { ++resets; }

    std::vector<void*> children;
    void AddChild(void* n) { children.push_back(n); }
    void Update() { ++updates; }
};
struct Physics : asNode {
    float Vel2{}, AngVel2{}, Time{};
    Vector3 Gravity;
    int State = ICS_STATE_AWAKE;
    float Counter{}, Friction{}, Elasticity{};
    Matrix34 Matrix;
    Matrix34 World;
    Vector3 LinearVelocity,AngularVelocity,lastForce,lastPoint;
    int forces{};
    void ApplyForce(Vector3 force,Vector3 point) { ++forces; lastForce = force; lastPoint = point; }
    int moves{};
    void MoveICS() { ++moves; }
};
struct mmPolygon;
struct mmIntersection {
    Vector3 Position, Normal;
    mmPolygon* HitPoly{};
    u8* field_AC{};
    float field_74{};
    Vector3 start{}, end{};
    void InitSegment(Vector3 a, Vector3 b, void* bound, int flags, int extra) {
        assert(!bound && flags == 2 && !extra);
        start = a;
        end = b;
    }
};
struct mmPolygon {
    int MtlIndex{};
    bool cached{};
    bool FullSegment(mmIntersection* hit) { assert(hit->field_AC); return cached; }
};
struct Surface { float Friction = 1; };
struct Library {
    Surface material;
    int Count() const { return 1; }
    Surface& operator[](int i) { assert(i == 1); return material; }
} agiPhysLib;
int EnableCachedPoly{}, CachedFullSegmentTests{}, CachedFullSegmentHits{};
float EggFriction{}, WeatherFriction{1};
constexpr int PHYS_COLLIDE_ROOM = 1;
struct asLinearCS : asNode {
    Matrix34 Matrix,World;
};
struct mmWheelCheap : asLinearCS {
    Physics* VehicleICS;
    Surface* Phys;
    float SuspensionLimit,Spring,Damping,RubberDamp,RubberSpring,Radius;
    float SuspensionX,SuspensionY,SuspensionZ,Load{};
    int OnGround;
    Vector3 WheelOffset;
    mmPolygon* LastHitPoly;
    mmIntersection ISect;
    mmWheelCheap();
    void Update();
    void Reset();
};
struct asBound {
    Physics* ICS{};
    void* Param{};
    void (*Callback)(void*,asBound*,mmIntersection*,Vector3*,float,Vector3*){};
};
struct aiVehicleData {
    int saves{}, loads{}, ManagerIdx = -1, indexAtSave{};
    Vector3 Size, BodyOff, FLOff, FROff, BLOff, BROff, BBLOff, BBROff;
    float Mass{}, TireRadius{}, MaxDamage{}, PtxThresh{}, Spring{}, Damping{}, RubberSpring{},
          RubberDamp{}, Friction{}, Elasticity{}, SuspensionLimit{};
    int SoundId{};
    std::string name;
    bool LoadEntry(const char* n) { ++loads; return !std::strcmp(n,"tuned"); }
    void SetName(const char* n) { name = n; }
    void Save() { ++saves; indexAtSave = ManagerIdx; }
};
struct DLPTemplate {
    int requests{};
    void GetCentroid(Vector3& out,const char* part) {
        out = {part[0] == 'B' ? 99.f : float(part[3]-'0'),1,2};
    }
    void BoundBox(Vector3& low,Vector3& high,const char* part) {
        low = {1,2,3};
        high = {3,part[0] == 'B' ? 5.f : 1.5f,7};
    }
} model;
DLPTemplate* GetDLPTemplate(const char* name) {
    ++model.requests;
    return !std::strcmp(name,"computed") ? &model : nullptr;
}
template<class T> struct Rc {
    T* p;
    T* operator->() { return p; }
    explicit operator bool() const { return p; }
};
struct Lookup {
    std::map<std::string,void*> entries;
    void* Access(const char* name) { return entries[name]; }
    void Insert(const char* name,void* value) { entries[name] = value; }
} VehicleDataHash,NoDataWhined;
struct mmPhysEntity : asNode {};
const int INST_LOD_HIGH = 3;
const u32 SphMapColor = 7;
struct agiPolySet { inline static int TriCount{}; };
struct View {
    Matrix34 world;
    void SetWorld(Matrix34& m) { world = m; }
} view;
View* Viewport() { return &view; }
struct agiMeshSet {
    inline static int DefaultQuad[4]{};
    int draws{}, pages{}, unlocks{}, maps{};
    bool resident{true};
    Matrix34 last;
    u32 color{}, *variant{};
    void Draw(int n) { assert(n==1); ++draws; ++agiPolySet::TriCount; last = view.world; }
    void DrawColor(u32 c,int n) { color = c; Draw(n); }
    bool DrawLit(int mode,int n,u32* v) { assert(mode == 9); variant = v; Draw(n); return true; }
    void SphereMap(int sphere,u32 mask) { assert(sphere == 5 && mask == SphMapColor); ++maps; }
    bool LockIfResident() { return resident; }
    void Unlock() { ++unlocks; }
    void PageIn() { ++pages; }
};
struct mmInstance {
    int debug{}, shadows{};
    void Draw(int lod) { debug = lod; }
    void DrawDropShadow(int lod,int index,Matrix34&) { assert(lod==3 && index==1); ++shadows; }
};
struct aiVehicleInstance : mmInstance {
    int Random{}, Indicators{}, LastDrawLod{}, DynamicLighter{9};
    u32** Variants{};
    bool ShowLights{};
    agiMeshSet parts[12];
    int count = 12;
    agiMeshSet* GetMeshSet(int lod,int index) {
        assert(lod>=0 && lod<=3 && index>=0 && index<=11);
        return index < count ? &parts[index] : nullptr;
    }
    agiMeshSet* GetResidentMeshSet(int lod,int index) { return GetMeshSet(lod,index); }
    void DrawGlow();
    void DrawShadow();
    void Draw(int);
    i32 ChainId = 0;
    mmPhysEntity* owner{};
    VehicleSpline* Spline{};
    int requests{};
    aiVehicleData data;
    aiVehicleData* GetData() { ++requests; return &data; }
    mmPhysEntity* GetEntity() { return owner; }
    mmPhysEntity* AttachEntity();
    Vector3 GetVelocity();
    void FromMatrix(const Matrix34&);
    Matrix34& ToMatrix(Matrix34&);
    Vector3& GetPos();
};
struct City {
    int SphereMap = 5;
    struct Web { int PtxCount{}; void* Particles[64]{}; } RenderWeb;
    int rooms{}, flags{};
    void ReparentObject(aiVehicleInstance*) { ++rooms; }
    int GetRoomFlags(int id) { assert(id == 0); return flags; }
} city;
City* CullCity() { return &city; }
struct asBirthRule {
    Vector3 Position,Velocity,VelocityVar;
    float Life{}, Mass{}, Gravity{}, Drag{}, Radius{}, RadiusVar{};
    int TexFrameStart{}, TexFrameEnd{};
    std::string name;
    void SetName(const char* n) { name = n; }
};
struct asParticles {
    std::string tex;
    void Init(int n,int w,int h,int v,int* q) {
        assert(n==32 && w==4 && h==4 && v==4 && q==agiMeshSet::DefaultQuad);
    }
    void SetTexture(char* s) { tex = s; }
    int amount{};
    asBirthRule* last{};
    void Blast(int n, asBirthRule* rule) { amount += n; last = rule; }
};
struct aiVehicleActive : mmPhysEntity {
    aiVehicleInstance* Inst;
    Physics ICS;
    asNode OverSample;
    asBound Bound;
    mmWheelCheap WheelFL, WheelFR, WheelBL, WheelBR;
    asBirthRule PtxRule, ExplosionRule;
    asParticles Ptx, ExplosionPtx;
    float Damage{}, MaxDamage = 10;
    int detaches{};
    aiVehicleActive();
    void Init(char*);
    void Detach() {
        ++detaches;
        if (Inst) Inst->owner = nullptr;
        Inst = nullptr;
    }
    void Attach(aiVehicleInstance* i) { Inst = i; i->owner = this; }
    void Update();
    void PostUpdate();
    void UpdateDamage();
};
struct MoverLog {
    int calls{};
    bool ground{};
    bool Collide(mmIntersection*, int flags) { assert(flags == PHYS_COLLIDE_ROOM); ++calls; return ground; }
    float GetGravity() const { return -12; }
    std::vector<aiVehicleInstance*> movers;
    void DeclareMover(aiVehicleInstance* i, int type, int flags) {
        assert(type == 1 && flags == 11);
        movers.push_back(i);
    }
} PHYS;
struct aiVehicleManager : asNode {
    static constexpr int MAX_VEHICLE_TYPES = 32;
    int AddVehicleDataEntry(char*);
    static constexpr int MAX_ACTIVE_VEHICLES = 32;
    aiVehicleActive ActiveVehicles[32];
    aiVehicleActive* Attached[32];
    short NumAttached{};
    int NumEntries{};
    aiVehicleData VehicleData[32];
    float FloatClock{};
    inline static int SignalClock{};
    aiVehicleManager() {
        for (int i=0; i<32; ++i) Attached[i] = &ActiveVehicles[i];
    }
    void Init(char*);
    void Reset();
    void Save();
    void Update();
    aiVehicleActive* Attach(aiVehicleInstance*);
    void Detach(aiVehicleActive*);
} pool;
aiVehicleManager* AiVehicleMgr() { return &pool; }
"""

CHECKS = r"""
void checkWheel()
{
    Physics body;
    body.World.Identity();
    mmWheelCheap wheel;
    assert(std::abs(wheel.Radius - .3f) < 0.000001f && wheel.Spring == 50000 && !wheel.VehicleICS && !wheel.LastHitPoly);
    assert(wheel.Damping == 5000 && wheel.RubberSpring == 40000 && wheel.RubberDamp == 2000);
    wheel.VehicleICS = &body;
    wheel.Radius = .25f;
    wheel.SuspensionLimit = .25f;
    wheel.WheelOffset = {3,2,1};
    wheel.Update();
    assert(!wheel.OnGround && wheel.SuspensionY == -.25f && !wheel.SuspensionX && !body.forces);
    assert(wheel.ISect.start.y == 2.5f && wheel.ISect.end.y == 1.5f && wheel.Matrix.m3.y == 1.75f);
    PHYS.ground = true;
    wheel.Update();
    assert(wheel.OnGround && !body.forces);
    mmPolygon polygon{1,true};
    wheel.ISect.Normal = {0,1,0};
    wheel.ISect.Position = {0,0,1};
    wheel.ISect.HitPoly = &polygon;
    wheel.ISect.field_74 = .25f;
    wheel.Spring = 100;
    wheel.Damping = 10;
    wheel.Load = 45;
    wheel.RubberSpring = 100;
    wheel.RubberDamp = 2;
    agiPhysLib.material.Friction = .5f;
    WeatherFriction = .5f;
    sim.delta = .125f;
    body.LinearVelocity = {1,3,2};
    body.AngularVelocity = {0,1,0};
    wheel.Update();
    assert(body.forces == 1 && body.lastPoint.z == 1 && wheel.Phys == &agiPhysLib.material);
    assert(body.lastForce.y == 100 && wheel.SuspensionY == .25f && wheel.LastHitPoly == &polygon);
    assert(std::abs(wheel.SuspensionX - .1f) < 0.000001f && std::abs(wheel.SuspensionZ - -.1f) < 0.000001f && wheel.Matrix.m3.y == 2.25f);
    assert(std::abs(body.lastForce.x + 11.6f) < .0001f && std::abs(body.lastForce.z + 11.6f) < .0001f);
    assert(std::abs(wheel.Matrix.m3.x - 2.98f) < .0001f && std::abs(wheel.Matrix.m3.z - 1.03f) < .0001f);
    EnableCachedPoly = 1;
    PHYS.ground = false;
    wheel.Update();
    assert(CachedFullSegmentTests == 1 && CachedFullSegmentHits == 1 && PHYS.calls == 3);
    assert(body.lastForce.y == 70 && std::abs(wheel.SuspensionX - .1f) < 0.000001f && body.forces == 2);
    wheel.Reset();
    assert(wheel.active && wheel.resets == 1 && !wheel.SuspensionX && !wheel.SuspensionY && std::abs(wheel.SuspensionZ - -.1f) < 0.000001f);
    polygon.cached = false;
    wheel.Update();
    assert(!wheel.OnGround && PHYS.calls == 4 && wheel.updates == 5 && !wheel.SuspensionZ);
    assert(CachedFullSegmentTests == 2 && CachedFullSegmentHits == 1);
    assert(std::abs(travelTowards(.1f,-.05f,-1)-.05f) < 0.000001f && std::abs(travelTowards(-.1f,.05f,1)+.05f) < 0.000001f);
}

void checkDraw()
{
    aiVehicleInstance car;
    Matrix34 matrix;
    matrix.Identity();
    VehicleSpline spline{&matrix,10};
    car.Spline = &spline;
    sim.debug = true;
    car.Draw(2);
    assert(car.debug == 2 && !car.LastDrawLod);
    sim.debug = false;
    car.DrawGlow();
    car.DrawShadow();
    assert(car.parts[2].draws == 1 && car.parts[1].draws == 1);
    matrix.m1.y = 0;
    car.DrawShadow();
    assert(car.parts[1].draws == 1);
    matrix.m1.y = 1;
    car.ShowLights = true;
    car.Indicators = 3;
    pool.SignalClock = 7;
    car.Random = 1;
    car.parts[0].resident = false;
    car.count = 10;
    car.data.FLOff = {4,2,7};
    car.Draw(2);
    assert(car.parts[0].pages == 1 && !car.parts[0].unlocks && !car.parts[0].maps);
    assert(car.parts[3].color == 0xff808080u && car.parts[4].draws && car.parts[5].draws);
    assert(car.parts[6].last.m3.x == 4 && car.LastDrawLod == 3 && ambTriCount == 7);
    car.parts[0].resident = true;
    car.count = 12;
    spline.TireRotation = 1;
    spline.RailSet.CurAccelFactor = -1;
    pool.SignalClock = 0;
    u32 chosen = 0;
    u32* variants[] = {nullptr,nullptr,nullptr,&chosen};
    car.Variants = variants;
    car.Draw(3);
    assert(car.parts[0].unlocks == 1 && car.parts[0].maps == 1 && car.parts[0].variant == &chosen);
    assert(car.parts[3].draws == 2 && car.parts[4].draws == 1 && car.parts[11].draws == 1);
    assert(car.parts[6].last.m1.z < -.8f && ambTriCount == 15 && !city.RenderWeb.PtxCount);
    aiVehicleActive active;
    active.Attach(&car);
    active.WheelFL.World.m3.x = 9;
    active.WheelBR.Matrix.m3.y = 5;
    car.data.BBROff.y = 1;
    car.data.TireRadius = .25f;
    AIMAP.BackwardsCheat = true;
    city.RenderWeb.PtxCount = 63;
    car.DrawShadow();
    assert(car.shadows == 1);
    car.Draw(3);
    assert(Matrix34::rotations == 2 && car.parts[6].last.m3.x == 9 && car.parts[11].last.m3.y == 5.75f);
    assert(city.RenderWeb.PtxCount == 64 && city.RenderWeb.Particles[63] == &active.ExplosionPtx);
    car.Draw(3);
    assert(city.RenderWeb.PtxCount == 64 && car.LastDrawLod == 4 && ambTriCount == 31);
}

int main()
{
    checkWheel();
    checkDraw();
    char name[] = "test";
    pool.Init(name);
    for (auto& slot : pool.ActiveVehicles) {
        assert(!slot.Inst && slot.children.size() == 5 && slot.children[0] == &slot.OverSample);
        assert(slot.OverSample.children[0] == &slot.ICS && slot.ICS.children.size() == 5);
        assert(slot.ICS.children[0] == &slot.Bound && slot.ICS.children[4] == &slot.WheelBR);
        assert(slot.ICS.Gravity.y == -12 && slot.ICS.Time == 3.25f && slot.ICS.AngVel2 == .5f);
        assert(slot.Bound.ICS == &slot.ICS && slot.Bound.Param == &slot && slot.Bound.Callback);
        assert(slot.Ptx.tex == "particles" && slot.PtxRule.TexFrameStart == 11 && slot.PtxRule.TexFrameEnd == 13);
        assert(slot.ExplosionPtx.tex == "explosion" && slot.ExplosionRule.Life == 0.25f);
        assert(slot.ExplosionRule.VelocityVar.z == 1 && slot.PtxRule.VelocityVar.z == 0);
    }
    pool.NumEntries = 3;
    pool.Save();
    for (int i = 0; i < 32; ++i) assert(pool.VehicleData[i].saves == (i < 3));
    auto** a = pool.Attached;
    aiVehicleInstance instances[33];
    Matrix34 matrix, scratch;
    matrix.m2 = {1, -2, 3};
    VehicleSpline rail{&matrix, 4};
    auto& first = instances[0];
    first.Spline = &rail;
    assert(first.GetVelocity().y == 8 && first.GetVelocity().z == -12);
    assert(&first.GetPos() == &matrix.m3 && &first.ToMatrix(scratch) == &matrix);
    try { first.FromMatrix(scratch); assert(false); }
    catch (const char* message) { assert(std::strstr(message, "aiCar")); }
    assert(first.AttachEntity() == a[0] && first.AttachEntity() == a[0]);
    assert(rail.impacts == 1 && pool.NumAttached == 1);
    a[0]->ICS.LinearVelocity = {7, 9, 13};
    a[0]->ICS.Matrix.m3 = {9, 4, 2};
    a[0]->ICS.Matrix.m1.y = -0.75f;
    a[0]->ICS.Elasticity = 1;
    a[0]->Update();
    assert(first.GetVelocity().y == 9 && first.GetPos().z == 2 && a[0]->ICS.Elasticity == 1);
    a[0]->ICS.Matrix.m1.y = -0.8f;
    a[0]->Update();
    assert(a[0]->updates == 2 && city.rooms == 2 && a[0]->ICS.Elasticity == 0 && a[0]->ICS.Friction == 2);
    a[0]->Damage = 9;
    a[0]->PostUpdate();
    assert(!a[0]->Ptx.last && a[0]->ICS.moves == 1 && a[0]->ICS.State == ICS_STATE_AWAKE);
    city.flags = 0x10;
    a[0]->Damage = 29;
    a[0]->PostUpdate();
    assert(a[0]->Ptx.amount == 2 && a[0]->Ptx.last == &a[0]->PtxRule && a[0]->PtxRule.Position.x == 9);
    assert(a[0]->ICS.State == ICS_STATE_OFF && first.requests == 2 && city.rooms == 4);

    auto& bound = a[0]->Bound;
    mmIntersection hit{{1,2,3},{0,1,0}};
    first.data.PtxThresh = 10;
    auto impact = [&](float y,float impulse) {
        Vector3 velocity{1,y,3};
        bound.Callback(bound.Param,&bound,&hit,&velocity,impulse,nullptr);
    };
    a[0]->Damage = 0;
    impact(-4,10);
    assert(!a[0]->Damage && !a[0]->ExplosionPtx.amount);
    mmOpponentImpactAudio audio;
    rail.audio = &audio;
    audio.CurrentImpact = 1;
    audio.elapsed = 4;
    impact(-5,30);
    assert(a[0]->Damage == 30 && a[0]->ExplosionPtx.amount == 1 && a[0]->ExplosionRule.Position.z == 3);
    assert(!audio.elapsed && audio.last == 5 && !rail.stops);
    aiVehicleAmbient::elapsed = 150;
    impact(10,1);
    assert(a[0]->Damage == 30 && rail.stops == 1 && !rail.reaction);
    aiVehicleAmbient::elapsed = 151;
    impact(20,5);
    assert(rail.reaction == 20 && rail.horns == 1 && audio.plays == 3);
    audio.PreviousImpact = 1;
    impact(21,5);
    assert(audio.plays == 3 && rail.horns == 2 && rail.stops == 2);
    a[0]->MaxDamage = 0;
    a[0]->UpdateDamage();
    assert(a[0]->Ptx.amount == 2);

    for (int i = 1; i < 32; ++i) assert(pool.Attach(&instances[i]) == a[i]);
    a[7]->ICS.Counter = a[12]->ICS.Counter = 22;
    assert(pool.Attach(&instances[32]) == a[7] && pool.NumAttached == 32);
    assert(!instances[7].owner && instances[32].owner == a[7] && a[7]->detaches == 1 && !a[12]->detaches);
    auto *removed = a[2], *last = a[31];
    removed->Detach();
    pool.Detach(removed);
    assert(pool.NumAttached == 31 && a[2] == last && a[31] == removed);
    pool.Detach(removed);
    assert(errors == 1 && pool.NumAttached == 31);
    assert(pool.Attach(&instances[2]) == removed && pool.NumAttached == 32);
    pool.Reset();
    assert(pool.NumAttached == 0);
    for (auto& item : instances) assert(!item.owner);

    for (int i = 0; i < 5; ++i) pool.Attach(&instances[i]);
    a[0]->ICS.State = ICS_STATE_ASLEEP;
    a[0]->PostUpdate();
    a[4]->ICS.Matrix.m3.y = -101;
    a[4]->PostUpdate();
    a[1]->ICS.Matrix.m3.y = -100;
    instances[3].ChainId = -1;
    assert(!a[0]->Inst && !a[4]->Inst);
    auto* survivor = a[2];
    sim.delta = 0.125f;
    AIMAP.SpeedRacerCheat = 1.5f;
    pool.Update();
    assert(pool.FloatClock == 0.1875f && pool.SignalClock == 3);
    assert(pool.NumAttached == 2 && a[0] == survivor && PHYS.movers.size() == 2);
    assert(PHYS.movers[0] == &instances[2] && PHYS.movers[1] == &instances[1]);
    for (int i = 0; i < 32; ++i)
        for (int j = i+1; j < 32; ++j) assert(a[i] != a[j]);
    pool.Reset();
    pool.Detach(a[0]);
    assert(errors == 2);
    a[0]->Update();
    assert(a[0]->updates == 1 && city.rooms == 4);
    pool.FloatClock = 0.5f;
    sim.delta = 0x1.fffffep-2f;
    AIMAP.SpeedRacerCheat = 1;
    pool.Update();
    assert(pool.FloatClock == 1 && pool.SignalClock == 15);
    aiVehicleManager registry;
    char tune[] = "tuned", missing[] = "missing", computed[] = "computed";
    assert(registry.AddVehicleDataEntry(tune) == 0 && registry.NumEntries == 1 && !model.requests);
    assert(!registry.VehicleData[0].saves && registry.children[0] == &registry.VehicleData[0]);
    assert(!registry.AddVehicleDataEntry(missing) && !registry.AddVehicleDataEntry(missing));
    assert(errors == 3 && model.requests == 1 && registry.NumEntries == 1);
    assert(registry.AddVehicleDataEntry(computed) == 1 && registry.AddVehicleDataEntry(computed) == 1);
    assert(model.requests == 2 && registry.NumEntries == 2 && registry.children.size() == 2);
    auto& data = registry.VehicleData[1];
    assert(data.name == computed && data.saves == 1 && data.indexAtSave == -1 && data.ManagerIdx == 1);
    assert(data.TireRadius == .25f && data.Mass == 2400 && data.MaxDamage == 192000 && data.PtxThresh == 192000);
    assert(data.Spring == 48000 && data.Damping == 3360 && data.RubberSpring == 33600 && data.RubberDamp == 1680);
    assert(data.SoundId == 9 && data.BodyOff.x == 99 && data.FROff.x == 1 && data.BBROff.x == 5);
    registry.NumEntries = 32;
    assert(registry.AddVehicleDataEntry(computed) == 1);
    try { registry.AddVehicleDataEntry(name); assert(false); }
    catch (int line) { assert(line == 706); }
}
"""
