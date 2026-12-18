"""Isolated checks for car physics reconfiguration and the ambient police handoff."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import car_reinit, joints, startup, suspension, traffic, vehicle
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import car_reinit, joints, startup, suspension, traffic, vehicle
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class CarReinitTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            car_reinit.generate("")
        with self.assertRaisesRegex(ValueError, "axle"):
            car_reinit.PORTS["mmcar/axle.cpp"][1]("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned checkout and C++")
    def test_car_reinit(self):
        assembly = ASM.read_text()
        source = car_reinit.generate(assembly)
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            ports = {**car_reinit.PORTS, **vehicle.PORTS, **joints.PORTS, **suspension.PORTS, **traffic.PORTS,
                     **{p: startup.PORTS[p] for p in ("mmai/aiPath.h", "mmai/aiMap.h")}}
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
            subprocess.run(compiler + ["-x", "c++", "-c", "-", "-o", "car_reinit.o"], input=source, **options)
            subprocess.run(compiler + ["-fsyntax-only", "mmcar/axle.cpp"], **options)
            axle = (stage / "mmcar/axle.cpp").read_text()
            vehicle_source = vehicle.generate(assembly)
            bodies = "\n".join(method(vehicle_source, name) for name in (
                "void mmWheel::Init(", "void mmDrivetrain::Init(", "void mmDrivetrain::Attach(",
                "i32 mmDrivetrain::AddWheel(", "void mmCarSim::ConfigureDrivetrain("))
            generated = source[source.index("void aiVehiclePolice::ConfigCar()"):]
            fixture = PRELUDE + bodies + "\n" + method(axle, "void mmAxle::Init(") + "\n" + generated + PROBE
            subprocess.run(compiler + ["-x", "c++", "-", "-o", "probe"], input=fixture, **options)
            subprocess.run(["./probe"], **options)


PRELUDE = r"""
#include "vector7/matrix34.h"
#include <cassert>
#include <cmath>
#include <string>
#include <vector>

constexpr i32 CAR_TYPE_NETOBJECT = 1, CAR_FLAG_LARGE = 0x100, CAR_FLAG_6_WHEELS = 0x20;
constexpr i32 INST_FLAG_ACTIVE = 0x20, MOVER_TYPE_PERM = 1;
constexpr i32 MOVER_FLAG_ACTIVE = 1, MOVER_FLAG_COLLIDE_TERRAIN = 2, MOVER_FLAG_COLLIDE_MOVERS = 8;
f32 GlobalDamageScale = 1.5f;
i32 warnings {}, logs {}, impacts {};
void Warningf(const char*, ...) { ++warnings; }
void Displayf(const char*, ...) { ++logs; }
void Errorf(const char*, ...) { std::abort(); }

struct DLPTemplate
{
    i32 refs = 1, calls = 0;
    bool present = true;
    void BoundBox(Vector3& low, Vector3& high, const char* part)
    {
        if (std::strcmp(part, "BODY_H") == 0)
        {
            low = {-1,-2,-3};
            high = {2,3,4};
        }
        else
        {
            low = {-.5f,-1,-1};
            high = {.5f,1,1};
        }
    }
    void GetCentroid(Vector3& center, const char* part)
    {
        assert(std::strncmp(part,"WHL",3) == 0);
        center = {f32(part[3]-'0'),1,2};
    }
    void Release() { assert(refs > 1); --refs; }
} model;
DLPTemplate* GetDLPTemplate(char* name)
{
    assert(std::strcmp(name,"sample") == 0);
    if (!model.present) return nullptr;
    ++model.calls;
    ++model.refs;
    return &model;
}
struct Node
{
    Node* parent {};
    int count {};
    bool active = true;
    void AddChild(Node* child)
    {
        assert(child->parent == nullptr);
        child->parent = this;
        ++count;
    }
    void RemoveChild(Node* child)
    {
        assert(child->parent == this && count > 0);
        child->parent = nullptr;
        --count;
    }
    void DeactivateNode() { active = false; }
};
struct mmCarSim;
struct asBound {};
struct mmIntersection {};
struct mmBoundTemplate {};
struct asInertialCS
{
    Vector3 LinearVelocity, LinearMomentum, Gravity, size;
    f32 Mass = 100, Elasticity, Friction, MaxAngVelocity;
    bool LimitAngVelocity {};
    void SetMass(f32 x, f32 y, f32 z, f32 m) { size = {x,y,z}; Mass = m; }
};
struct mmWheel : Node
{
    int Flags = 0x10, NumWheels;
    asInertialCS* ICS;
    mmCarSim* CarSim;
    mmBoundTemplate* Bound;
    Vector3 Center;
    f32 Radius, Width, NormalLoad, RubberSpringLat {}, RubberDampLat {}, RubberSpring = 5, RubberDamp = 7;
    void Init(char*,char*,Vector3,asInertialCS*,i32,mmBoundTemplate*,i32);
};
struct mmAxle : Node
{
    mmWheel *WheelL, *WheelR;
    Vector3 Center;
    void Init(char*,char*,mmWheel*,mmWheel*);
};
struct Unit
{
    f32 GCL;
    mmCarSim* CarSim;
    void Init(mmCarSim* car) { CarSim = car; }
};
struct mmDrivetrain : Node
{
    mmCarSim* CarSim;
    Unit *Engine, *Trans;
    mmWheel* Wheels[4] {};
    i32 NumWheels {};
    f32 DynamicCoeff, StaticCoeff;
    void Init(mmCarSim*);
    void Attach();
    i32 AddWheel(mmWheel*);
};
struct mmCarModel
{
    i32 CarFlags {}, flags {};
    void SetFlags(i32 bits) { flags |= bits; }
};
struct Calls
{
    int count {};
    void Init(mmCarSim*, u16 value) { assert(value == 1); ++count; }
};
void IMPACTCB(mmCarSim* car, asBound*, mmIntersection*, Vector3*, f32 energy, Vector3*)
{
    assert(car && energy == 6);
    ++impacts;
}
struct mmCarSim
{
    mmCarModel* Model;
    asInertialCS ICS;
    struct : Node { Matrix34 World; } LCS;
    struct {
        asInertialCS* ICS;
        void* Param;
        void (*Callback)(void*, asBound*, mmIntersection*, Vector3*, f32, Vector3*);
    } Bound;
    struct {
        Vector3 lo, hi;
        void Init(asInertialCS*, Vector3 a, Vector3 b) { lo = a; hi = b; }
    } Splash;
    Node Stuck;
    struct { asInertialCS* ICS; } AeroCollide;
    Unit Gyro, Force, Trans, Engine;
    mmDrivetrain DriveTrain1, DriveTrain2, DriveTrain3;
    mmWheel FrontLeft, FrontRight, BackLeft, BackRight;
    mmAxle FrontAxle, BackAxle;
    Calls* NetworkCarAudio;
    i32 NumWheels = 4, DriverType {}, RealDrivetrainType = -1, DrivetrainType = 0, requested = 0;
    Vector3 InertiaBox {2,4,6}, WHL2_Pos, WHL3_Pos, Dimensions;
    f32 Mass = 120, MaxDamage = 100, MedDamage, MaxDamageScaled, MedDamageScaled;
    f32 BoundFriction, BoundElasticity;
    std::string name;
    i32 loads {}, resets {}, particles {};
    void SetName(const char* s) { name = s; }
    void Load() { assert(name == "sample"); DrivetrainType = requested; ++loads; }
    void InitPtx() { assert(RealDrivetrainType == requested); ++particles; }
    void Reset() { assert(DriveTrain3.Engine == &Engine); ++resets; }
    void UnconfigureDrivetrain();
    void ConfigureDrivetrain();
    void ReconfigureDrivetrain();
    void ReInit(const char*);
};

struct aiVehiclePolice;
std::vector<int> events;
struct {
    f32 GetGravity() { return -10; }
    void DeclareMover(mmCarModel* model, i32 type, i32 flags)
    {
        assert((model->flags & INST_FLAG_ACTIVE) && type == 1 && flags == 11);
        events.push_back(2);
    }
} PHYS;
struct Path
{
    void RemoveVehicle(aiVehiclePolice* vehicle, i32 lane)
    {
        assert(vehicle && lane == 3);
        events.push_back(1);
    }
};
struct Instance { void Detach() { events.push_back(4); } };
struct City
{
    struct { void Unparent(Instance* inst) { assert(inst); events.push_back(3); } } ObjectsChain;
} city;
City* CullCity() { return &city; }
struct aiVehiclePolice
{
    struct { Path* CurLink; i32 CurLane; } RailSet;
    struct { mmCarModel Model; mmCarSim Sim; } Car;
    i16 State;
    f32 CurSpeed;
    Matrix34* Matrix;
    Instance* Inst;
    void ConfigCar();
};
"""

PROBE = r"""
int main()
{
    aiVehiclePolice car {};
    car.ConfigCar();
    assert(events.empty());
    Path path;
    Matrix34 matrix;
    matrix.m2 = {0,.6f,.8f};
    matrix.m3 = {8,9,10};
    Instance instance;
    car.RailSet = {&path,3};
    car.Inst = &instance;
    car.Matrix = &matrix;
    car.CurSpeed = 5;
    car.State = 2;
    car.ConfigCar();
    assert((events == std::vector<int>{1,2,3,4}));
    auto& sim = car.Car.Sim;
    assert(sim.ICS.LinearVelocity.y == -3 && sim.ICS.LinearVelocity.z == -4);
    assert(sim.ICS.LinearMomentum.y == -300 && sim.ICS.LinearMomentum.z == -400);
    assert(sim.LCS.World.m3.x == 8 && sim.LCS.World.m3.z == 10);

    Calls calls;
    sim.Model = &car.Car.Model;
    sim.NetworkCarAudio = &calls;
    sim.ConfigureDrivetrain();
    for (int pass=1; pass<=120; ++pass)
    {
        sim.requested = pass % 3;
        sim.DriverType = pass % 4;
        sim.Model->CarFlags = pass % 2 ? CAR_FLAG_6_WHEELS : CAR_FLAG_LARGE;
        sim.ReInit("sample");
        assert(model.refs == 1 && model.calls == pass * 7);
        assert(sim.loads == pass && sim.resets == pass && sim.particles == pass);
        assert(logs == pass * 3 && warnings == 0);
        const bool all = sim.requested == 2;
        const bool front = sim.requested == 1;
        assert(sim.LCS.count == (all ? 1 : 3));
        assert(sim.DriveTrain1.NumWheels == (all ? 0 : 1));
        assert(sim.DriveTrain2.NumWheels == (all ? 0 : 1));
        assert(sim.DriveTrain3.NumWheels == (all ? 4 : 2));
        assert(sim.DriveTrain3.Wheels[0] == (front || all ? &sim.FrontLeft : &sim.BackLeft));
        assert((sim.FrontRight.Flags & 4) == (front || all ? 4 : 0));
        assert((sim.BackLeft.Flags & 4) == (front ? 0 : 4));
        assert((sim.BackRight.Flags & 0x12) == 0x12);
        assert(sim.FrontLeft.CarSim == &sim && sim.BackRight.CarSim == &sim);
        assert(sim.Gyro.CarSim == &sim && sim.Force.CarSim == &sim && sim.AeroCollide.ICS == &sim.ICS);
        assert(sim.FrontAxle.Center.x == .5f);
        assert(sim.BackAxle.Center.x == (pass % 2 ? 4.5f : 2.5f));
        assert(sim.WHL2_Pos.x == 2 && sim.WHL3_Pos.x == 3);
        assert(sim.FrontLeft.NormalLoad == 250 && sim.BackRight.NormalLoad == 250);
        assert(sim.Bound.ICS == &sim.ICS && sim.Bound.Param == &sim);
        assert(std::abs(sim.BoundElasticity - .3f) < 1e-6f && std::abs(sim.ICS.Friction - .2f) < 1e-6f);
        assert(sim.ICS.Gravity.y == -10 && sim.ICS.LimitAngVelocity);
        assert(std::abs(sim.ICS.MaxAngVelocity - 5*ARTS_PI) < 1e-6f && sim.ICS.size.z == 6);
        assert(sim.MaxDamageScaled == 150 && std::abs(sim.MedDamageScaled-49.5f) < .001f);
        assert(sim.Dimensions.x == 3 && sim.Dimensions.y == 5 && sim.Dimensions.z == 7);
        assert(sim.Splash.lo.y == -2 && sim.Splash.hi.z == 4);
        sim.Bound.Callback(sim.Bound.Param, nullptr, nullptr, nullptr, 6, nullptr);
    }
    assert(impacts == 120 && calls.count == 30 && !sim.Stuck.active);
    model.present = false;
    sim.ReInit("sample");
    assert(model.refs == 1 && warnings == 1);
    assert(!sim.FrontAxle.active && !sim.BackAxle.active);
    assert(sim.Dimensions.x == 2 && sim.Dimensions.y == 1.5f && sim.Dimensions.z == 5);
}
"""


if __name__ == "__main__":
    unittest.main()
