"""Offline checks for the Open1560 wheel contacts and coupled rotation."""

from hashlib import sha256
import os
from pathlib import Path
import subprocess
import shutil
import tempfile
import unittest

if __package__:
    from . import cells, physics, vehicle, wheel
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import cells, physics, vehicle, wheel
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "wheel"


class WheelTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            wheel.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_wheel(self):
        asm = (CODE / "game.asm").read_text()
        source = wheel.generate(asm)
        car = vehicle.generate(asm)
        geometry = cells.generate(asm)
        collision = physics.generate(asm)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            for name, (digest, transform) in vehicle.PORTS.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = stage / name
                private = target.with_suffix(".private")
                with private.open("x") as fp:
                    fp.write(transform(raw.decode()))
                private.replace(target)
            options = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=25)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off"]
            (stage / "wheel.cpp").write_text(source)
            (stage / "compat.h").write_text('#undef arts_strtok\n#include "wasm_strings.h"\n')
            subprocess.run(compiler + [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-Wno-invalid-offsetof",
                "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-include", "compat.h", "-I" + temp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                "-I" + str(ENGINE_ROOT / "vendor/mem"), "-fsyntax-only", "wheel.cpp"], **options)
            body = "\n".join(s for s in source.splitlines() if not s.startswith("#include"))
            # Use the actual type-to-wheel wiring and directed segment geometry.
            # The host supplies only a flat polygon and a record of applied forces.
            (stage / "fixture.cpp").write_text("\n".join((
                PRELUDE,
                method(car, "i32 mmDrivetrain::AddWheel("),
                method(car, "void mmCarSim::ConfigureDrivetrain("),
                method(collision, "void mmIntersection::InitSegment("),
                method(collision, "void mmIntersection::InitTransformedSegment("),
                method(geometry, "void incrementCounter("),
                method(geometry, "double cellDot("),
                method(geometry, "i32 mmPolygon::FullSegment("),
                body, GROUND, CHECKS,
            )))
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "fixture.cpp", "-o", "fixture"], **options)
            subprocess.run([str(stage / "fixture")], **options)


PRELUDE = r"""
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdio>
#include <iterator>
#define ARTS_SIZE(x) std::size(x)
void Errorf(const char*) { assert(false); }
using i32=int;
using u32=unsigned;
using f32=float;
struct Vector3 {
    float x{}, y{}, z{};
    Vector3 operator+(Vector3 p) const { return {x+p.x,y+p.y,z+p.z}; }
    Vector3 operator-(Vector3 p) const { return {x-p.x,y-p.y,z-p.z}; }
    Vector3 operator*(float v) const { return {x*v,y*v,z*v}; }
    float operator^(Vector3 p) const { return x*p.x+y*p.y+z*p.z; }
    Vector3 operator%(Vector3 p) const { return {y*p.z-z*p.y,z*p.x-x*p.z,x*p.y-y*p.x}; }
    void operator+=(Vector3 p){*this=*this+p;}
    void operator-=(Vector3 p){*this=*this-p;}
    float Mag2() const {return *this ^ *this;}
    float Mag() const {return std::sqrt(Mag2());}
    void Dot(Vector3 p, const struct Matrix34&);
};
enum {XAXIS, YAXIS, ZAXIS};
struct Matrix34 {
    Vector3 m0{1,0,0},m1{0,1,0},m2{0,0,1},m3{};
    float yaw{};
    void Identity(){ *this=Matrix34{}; }
    void Rotate(int axis,float amount){ if(axis==YAXIS)yaw=amount; }
    void RotateFull(int axis,float amount){ Rotate(axis,amount); }
};
void Vector3::Dot(Vector3 p,const Matrix34& m){ *this=p+m.m3; }
struct asNode {
    int updates{},count{};
    asNode* children[4]{};
    void AddChild(asNode* child) { assert(count < 4); children[count++] = child; }
    virtual void Update() {
        ++updates;
        for(int i=0; i<count; ++i) children[i]->Update();
    }
};
struct asLinearCS : asNode { Matrix34 World,Matrix; };
struct Inertia : asLinearCS {
    Vector3 FrameVelocity, LinearVelocity, AngularVelocity, force;
    float Mass{100};
    int forces{};
    Vector3 sum, moment;
    void ApplyForce(Vector3 value,Vector3 point) {
        ++forces;
        force=value;
        sum+=value;
        moment+=(point-Matrix.m3)%value;
    }
};
struct Model {int ChainId=9;};
struct Rule {Vector3 Position,Velocity;};
struct Particles {
    int total{}, texture{};
    Vector3 lastPosition,lastVelocity;
    void SetTexture(int tex){texture=tex;}
    void Blast(int n, Rule* rule){total+=n;lastPosition=rule->Position;lastVelocity=rule->Velocity;}
};
struct mmCarSim;
struct mmBoundTemplate;
struct mmIntersection;
struct mmPolygon {
    int MtlIndex=1, Flags=6;
    Vector3 PlaneN{0,1,0};
    float PlaneD=0;
    Vector3 PlaneEdges[4]{{1,0,-4},{-1,0,-4},{0,1,-4},{0,-1,-4}};
    int GetNumVerts() const {return 4;}
    int FullSegment(mmIntersection*);
    int GetCorner(Vector3&,Vector3&,Vector3&,Vector3&,Vector3&,Vector3&,float&) {assert(false);return 0;}
} poly;
int SegVCPoly{};
struct mmIntersection {
    Vector3 Position,Normal{0,1,0},Min,Max,LocalMin,LocalMax,Size;
    mmBoundTemplate* BoundTemplate{};
    int Type{},field_4{},field_70{};
    float MagnitudeSqr{}, field_6C{},field_74{},field_78{},field_7C{};
    mmPolygon* HitPoly=&poly;
    void InitSegment(const Vector3&,const Vector3&,mmBoundTemplate*,int,int);
    void InitTransformedSegment(const Vector3&,const Vector3&,mmBoundTemplate*,int,int);
};
enum { PHYS_COLLIDE_ROOM=1 };
struct Physics {
    int probes=0;
    bool active=true,ground=false;
    int Collide(mmIntersection* hit,int type) {
        ++probes;
        assert(type==1 && hit->Type==2 && hit->field_4==0);
        if (ground) return poly.FullSegment(hit);
        hit->field_74=1;
        return active;
    }
} PHYS;
struct City {
    int flags{};
    bool water{};
    bool IsPolyWater(mmPolygon*){return water;}
    int GetRoomFlags(int room){assert(room==9);return flags;}
} city;
City* CullCity(){return &city;}
struct Surface {
    float BumpHeight{},BumpWidth{},BumpDepth{},Friction=1;
    unsigned Type=1;
};
struct Surfaces {
    Surface surface;
    int Count(){return 1;}
    Surface& operator[](int id){assert(id==1);return surface;}
} agiPhysLib;
enum class mmWeather { Sun, Rain, Snow };
struct Weather { mmWeather Weather{}; } MMSTATE;
struct Simulation {
    bool full=true;
    float GetUpdateDelta(){return .125f;}
    bool IsFullUpdate(){return full;}
} simulation;
Simulation* Sim(){return &simulation;}
float ParticleMultiplier=2,WeatherFriction=.5f;
bool EnableSmoke=true;
struct mmWheel : asLinearCS {
    mmCarSim* CarSim{};
    Inertia* ICS{};
    int Flags{}, dword168{}, gap1C4{}, FullUpdated{};
    bool OnGround{};
    Surface* Phys{};
    mmBoundTemplate* Bound{};
    mmPolygon* HitPoly{};
    mmIntersection Intersection;
    Vector3 Center,Position,field_16C,field_178;
    float SteeringRatio=1,SteerMultiplier=1,SteeringInput{},BrakingInput{},BrakeRatio=1;
    float SuspensionLimit=.25f,RenderableSuspensionLimit=.125f,Radius=.5f,Steering{},Suspension{};
    float Spring=16,Damping=2,CurrentLoad{},NormalLoad=10,dword1E4{},BlendedLoad{},OtherNormalLoad=8;
    float SuspensionBlend=.5f,OptimumSlipPercent=.25f,RotationSpeed{},Rotation{},Wobble{},TireResistance{};
    float MaybeGrip{},UnkFriction1=16,UnkFriction2=.5f,FricMultiplier=1,SlidingFric=.5f;
    float BumpHeight{}, BumpWidth{}, BumpDepth{},Friction{};
    float TireGripLat{},TireGripLong{},LatSlipPercent{},LongSlipPercent{};
    float RubberSpring=16,RubberSpringLat=16,RubberDamp=2,RubberDampLat=2;
    float CurrentTireDispLat{},CurrentTireDispLong{},PtxCount{},ParticleCount{};
    float ComputeDwtdw(float,float*,float*,float*);
    void Update();
};
struct Motor {float Torque{},MaxRotationSpeed=200,RotationSpeed{};};
struct Transmission {
    int CurrentGear=0;
    bool IsAutomatic=true;
    float GearRatios[1]={2},ManualGearRatios[1]={-4};
};
struct mmDrivetrain : asNode {
    mmCarSim* CarSim{};
    Motor* Engine{};
    Transmission* Trans{};
    mmWheel* Wheels[4]{};
    int AddWheel(mmWheel*);
    int NumWheels=0;
    float StaticCoeff=20,DynamicCoeff=10;
    void Update();
};
struct mmCarSim {
    Inertia ICS;
    asLinearCS LCS;
    struct Model data;
    struct Model* Model=&data;
    float Steering{},HandBrake{},Brakes{},CarFrictionHandling=1,LongSlideMultiplier=1;
    float realism=1,*Realism=&realism;
    static constexpr int GrassTex=17;
    static constexpr float PlayerRawSteering=.25f;
    bool isPlayer{};
    bool IsPlayer(){return isPlayer;}
    Particles GrassParticles,SmokeParticles;
    Rule OffroadRule,SlushRule,AsphaltRule;
    int DrivetrainType{},RealDrivetrainType{};
    mmDrivetrain DriveTrain1,DriveTrain2,DriveTrain3;
    mmWheel FrontLeft,FrontRight,BackLeft,BackRight;
    void ConfigureDrivetrain();
};

"""

GROUND = r"""
// game.asm 136545-136724. Type 0 drives the rear pair, 1 the front
// pair, and 2 attaches all four wheels to the third drivetrain.
void groundCheck(int type)
{
    mmCarSim car;
    car.DrivetrainType = type;
    car.ConfigureDrivetrain();
    mmWheel* wheels[]{&car.FrontLeft,&car.FrontRight,&car.BackLeft,&car.BackRight};
    for(int i=0;i<4;++i) {
        auto& wheel = *wheels[i];
        wheel.CarSim=&car;
        wheel.ICS=&car.ICS;
        wheel.Center={i%2 ? 1.f : -1.f,0,i<2 ? -2.f : 2.f};
    }
    for(auto* drive : {&car.DriveTrain1,&car.DriveTrain2,&car.DriveTrain3})
        drive->CarSim=&car;
    auto& driven=car.DriveTrain3;
    assert(driven.NumWheels==(type==2 ? 4 : 2));
    assert(driven.Wheels[0]==wheels[type==0 ? 2 : 0]);
    if(type==2)
        for(int i=0;i<4;++i) assert(driven.Wheels[i]==wheels[i]);
    PHYS.ground=true;
    auto tick = [&](float height) {
        PHYS.probes=0;
        car.ICS.forces=0;
        car.ICS.sum=car.ICS.moment={};
        car.ICS.Matrix.m3.y=car.LCS.World.m3.y=height;
        car.LCS.Update();
        if(PHYS.probes!=4)
            std::fprintf(stderr,"drivetrain %d, probes=%d, applied loads=%d, vertical sum=%.1f\n",
                         type, PHYS.probes, car.ICS.forces, car.ICS.sum.y);
        assert(PHYS.probes==4);
    };
    // All four tires touch at rest. Their support forces must balance.
    tick(.5f);
    assert(car.ICS.forces==4 && car.ICS.sum.y==40 && car.ICS.moment.Mag2()==0);
    for(auto* w : wheels) {
        assert(w->OnGround && std::abs(w->Intersection.Position.y)<1.e-6f && std::abs(w->Suspension)<1.e-6f);
        assert(w->updates==1 && w->CurrentLoad==10);
    }
    // Remove support on the left, restore, then take off and land.
    poly.PlaneEdges[0].z=0;
    tick(.5f);
    assert(!car.FrontLeft.OnGround && car.FrontRight.OnGround);
    assert(!car.BackLeft.OnGround && car.BackRight.OnGround);
    assert(car.ICS.forces==2 && car.ICS.sum.y==20 && car.ICS.moment.z==20);
    poly.PlaneEdges[0].z=-4;
    tick(1);
    assert(!car.ICS.forces);
    for(auto* w : wheels) assert(!w->OnGround && w->TireResistance==0);
    tick(.5f);
    assert(car.ICS.forces==4 && car.ICS.sum.y==56 && car.ICS.moment.Mag2()==0);
    for(auto* w : wheels) assert(w->OnGround && w->updates==4);
    PHYS.ground=false;
}

// Only one corner is supported. Its rolling limit must influence the
// coupled axle just as much at the last slot as at the first.
float oneContact(int supported, float direction)
{
    mmCarSim car;
    car.DrivetrainType=2;
    car.ConfigureDrivetrain();
    auto& drive=car.DriveTrain3;
    drive.CarSim=&car;
    Motor motor;
    Transmission trans;
    drive.Engine=&motor;
    drive.Trans=&trans;
    motor.Torque=direction*200;
    car.ICS.LinearVelocity.z=-direction*.25f;
    for(int i=0;i<4;++i) {
        auto* w=drive.Wheels[i];
        w->CarSim=&car;
        w->ICS=&car.ICS;
        w->Center.y=i==supported ? .5f : 1.f;
    }
    PHYS.ground=true;
    car.LCS.Update();
    PHYS.ground=false;
    const float speed=drive.Wheels[0]->RotationSpeed;
    assert(std::isfinite(speed) && speed*direction<0);
    for(int i=0;i<4;++i) {
        assert(drive.Wheels[i]->OnGround==(i==supported));
        assert(drive.Wheels[i]->RotationSpeed==speed);
    }
    return speed;
}

// Trailer wheels use the trailer's own reference frame and inertia, even
// when the car is out of range of the floor.
void trailerCheck()
{
    mmCarSim car;
    car.LCS.World.m3.y=8;
    Inertia trailer;
    trailer.World.m3.y=.5f;
    mmWheel wheels[4];
    mmDrivetrain drives[4];
    for(int i=0;i<4;++i) {
        auto& w=wheels[i];
        w.CarSim=&car;
        w.ICS=&trailer;
        w.Flags=i<2 ? 1 : 3;
        drives[i].CarSim=&car;
        drives[i].AddWheel(&w);
        drives[i].AddChild(&w);
        trailer.AddChild(&drives[i]);
    }
    PHYS.ground=true;
    trailer.Update();
    PHYS.ground=false;
    assert(!car.ICS.forces && trailer.forces==4 && trailer.sum.y==40);
    for(const auto& w : wheels) assert(w.OnGround && w.CurrentLoad==10);
}

"""

CHECKS = r"""
int main()
{
    mmCarSim car;
    mmWheel w;
    w.CarSim=&car;w.ICS=&car.ICS;
    float a=1,b=1,c=1;
    w.Center={1,2,3};
    PHYS.active=false;
    assert(w.ComputeDwtdw(-1,&a,&b,&c)==0 && a==0 && b==1.e10f && c==0);
    assert(w.Intersection.Min.y==2.75f && w.Intersection.Max.y==1.25f);
    PHYS.active=true;city.water=true;
    assert(w.ComputeDwtdw(1,&a,&b,&c)==0 && b==-1.e10f && !w.dword168);
    city.water=false;
    w.Intersection.Normal={};
    w.ComputeDwtdw(1,&a,&b,&c);assert(!w.dword168);
    w.Intersection.Normal={0,1,0};
    car.ICS.FrameVelocity={1,0,-4};
    w.ComputeDwtdw(1,&a,&b,&c);
    assert(w.dword168 && w.HitPoly==&poly && w.CurrentLoad==18 && w.BlendedLoad==13);
    assert(w.Suspension==.25f && w.dword1E4==2 && b==-8);
    w.RotationSpeed=-8;
    w.Update();
    assert(w.OnGround && w.FullUpdated && w.Friction==.5f && w.ICS->forces==1);
    assert(w.Matrix.m3.y==2.125f && w.Rotation==-1);
    assert(w.LongSlipPercent==0 && w.LatSlipPercent==.25f && w.TireGripLat==-4);
    assert(w.ICS->force.x==-4 && w.ICS->force.y==18 && w.ICS->force.z==0);
    assert(w.TireResistance==0 && w.MaybeGrip==8);
    car.isPlayer=true;
    city.flags=1;
    w.Intersection.Position={2,4,6};
    w.ParticleCount=3.75f;
    w.Update();
    assert(w.Matrix.yaw==-.25f && w.Friction==1);
    assert(car.SmokeParticles.total==1 && w.ParticleCount==.75f);
    assert(car.SmokeParticles.lastVelocity.z==4 && car.AsphaltRule.Velocity.z==0);
    assert(car.SmokeParticles.lastPosition.y==4);
    w.RotationSpeed=20;
    agiPhysLib.surface.Type=2;
    w.Update();w.Update();
    assert(car.GrassParticles.total==1 && car.GrassParticles.texture==17);
    assert(car.GrassParticles.lastPosition.y==4.5f && car.GrassParticles.lastVelocity.z==5);
    w.dword168=0;
    simulation.full=false;
    w.Update();
    assert(!w.OnGround && !w.FullUpdated && w.TireGripLat==0 && w.TireResistance==0);
    assert(w.Matrix.m3.y==1.875f && w.CurrentTireDispLong==0);

    PHYS.active=false;
    mmWheel second;
    second.ICS=&car.ICS;second.CarSim=&car;
    mmDrivetrain drive;
    drive.CarSim=&car; drive.Wheels[0]=&w;drive.Wheels[1]=&second;drive.NumWheels=2;
    Motor motor;
    Transmission trans;
    drive.Engine=&motor;drive.Trans=&trans;
    motor.Torque=100; motor.MaxRotationSpeed=.25f;
    w.RotationSpeed=0;
    drive.Update();
    assert(w.RotationSpeed==-.125f && second.RotationSpeed==-.125f && motor.RotationSpeed==.25f);
    trans.IsAutomatic=false;drive.Update();
    assert(w.RotationSpeed==.0625f && second.RotationSpeed==.0625f && motor.RotationSpeed==.25f);
    car.Brakes=1;motor.Torque=0;drive.DynamicCoeff=100;
    drive.Update();
    assert(w.RotationSpeed==0 && second.RotationSpeed==0 && drive.updates==3);
    assert(wheelSlip(-2,0)==-1 && wheelSlip(0,0)==0 && wheelSlip(1,-4)==.25f);
    assert(rollingLimit(-2,4,.5f,0,.25f,-7)==-6);
    assert(rollingLimit(2,-4,.5f,0,.25f,7)==6);
    for(int type : {0,1,2}) groundCheck(type);
    for(float direction : {-1.f,1.f}) {
        const float first=oneContact(0,direction);
        assert(first!=oneContact(-1,direction));
        for(int i=1;i<4;++i) assert(oneContact(i,direction)==first);
    }
    trailerCheck();
    mmDrivetrain empty;
    empty.Update();
    empty.NumWheels=5;
    empty.Update();
}
"""

if __name__ == "__main__":
    unittest.main()
