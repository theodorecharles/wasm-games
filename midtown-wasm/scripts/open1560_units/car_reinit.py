"""Open1560 police vehicle activation and car physics reconfiguration."""

from hashlib import sha256


def _axle(text: str) -> str:
    # Each successful GetDLPTemplate returns one caller-owned reference.
    line = "        Center = (WheelL->Center + WheelR->Center) * 0.5f;"
    if text.count(line) != 1 or "dlp->Release();" in text:
        raise ValueError("Unexpected axle initialization")
    return text.replace(line, line + "\n        dlp->Release();")


PORTS = {
    "mmcar/axle.cpp": ("b6908dae5bac468296506f635c22577d110dbf957fb4b89958beeefb4c1a42e0", _axle),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected car reinitialization assembly")
    return SOURCE


SOURCE = r"""
#include "agi/dlptmpl.h"
#include "agi/getdlp.h"
#include "midtown.h"
#include "mmai/aiPath.h"
#include "mmai/aiVehicleMGR.h"
#include "mmai/aiVehiclePolice.h"
#include "mmcar/car.h"
#include "mmcar/networkcaraudio.h"
#include "mmcity/cullcity.h"
#include "mmphysics/phys.h"
#include <cmath>
#include <string>

static_assert(offsetof(aiVehicleSpline, State) == 0xC2 && offsetof(aiVehicleSpline, CurSpeed) == 0xCC);
static_assert(offsetof(aiVehicleSpline, RailSet) + offsetof(aiRailSet, CurLane) == 0x40);
static_assert(offsetof(asInertialCS, LinearVelocity) - offsetof(asInertialCS, LinearMomentum) == 0x18);
static_assert(offsetof(mmDrivetrain, NumWheels) == sizeof(asNode) + 0xC);
static_assert(offsetof(mmWheel, RubberDamp) - offsetof(mmWheel, RubberSpring) == 4);

// game.asm 83636-83717. Hand a moving police vehicle over to physics
// before detaching the ambient instance. Its orientation defines forward.
void aiVehiclePolice::ConfigCar()
{
    if (State != 2)
        return;
    RailSet.CurLink->RemoveVehicle(this, RailSet.CurLane);
    Car.Model.SetFlags(INST_FLAG_ACTIVE);
    Car.Sim.LCS.World = *Matrix;
    auto& ics = Car.Sim.ICS;
    ics.LinearVelocity = Matrix->m2 * -CurSpeed;
    ics.LinearMomentum = ics.LinearVelocity * ics.Mass;
    PHYS.DeclareMover(&Car.Model, MOVER_TYPE_PERM,
        MOVER_FLAG_ACTIVE | MOVER_FLAG_COLLIDE_TERRAIN | MOVER_FLAG_COLLIDE_MOVERS);
    CullCity()->ObjectsChain.Unparent(Inst);
    Inst->Detach();
}

// game.asm 136727-136867. RealDrivetrainType still identifies the attached
// nodes after Load has selected a new DrivetrainType.
void mmCarSim::UnconfigureDrivetrain()
{
    if (RealDrivetrainType == 2)
    {
        LCS.RemoveChild(&DriveTrain3);
        DriveTrain3.RemoveChild(&FrontLeft);
        DriveTrain3.RemoveChild(&FrontRight);
        DriveTrain3.RemoveChild(&BackLeft);
        DriveTrain3.RemoveChild(&BackRight);
    }
    else if (RealDrivetrainType == 0 || RealDrivetrainType == 1)
    {
        const bool front = RealDrivetrainType == 1;
        LCS.RemoveChild(&DriveTrain1);
        LCS.RemoveChild(&DriveTrain2);
        LCS.RemoveChild(&DriveTrain3);
        DriveTrain1.RemoveChild(front ? &BackLeft : &FrontLeft);
        DriveTrain2.RemoveChild(front ? &BackRight : &FrontRight);
        DriveTrain3.RemoveChild(front ? &FrontLeft : &BackLeft);
        DriveTrain3.RemoveChild(front ? &FrontRight : &BackRight);
    }
    else
        return;
    DriveTrain1.NumWheels = DriveTrain2.NumWheels = DriveTrain3.NumWheels = 0;
    if (RealDrivetrainType != 0)
    {
        FrontLeft.Flags &= ~4;
        FrontRight.Flags &= ~4;
    }
    if (RealDrivetrainType != 1)
    {
        BackLeft.Flags &= ~4;
        BackRight.Flags &= ~4;
    }
}

// game.asm 136534-136542.
void mmCarSim::ReconfigureDrivetrain()
{
    UnconfigureDrivetrain();
    ConfigureDrivetrain();
}

// game.asm 136185-136531. Preserve the owner and reuse the existing
// components when the vehicle parameters change.
void mmCarSim::ReInit(aconst char* vehicle)
{
    // DLP and wheel interfaces expect a mutable model name.
    std::string model(vehicle);
    char* name = model.data();
    SetName(vehicle);
    Load();
    ReconfigureDrivetrain();
    BoundElasticity = ICS.Elasticity = .3f;
    BoundFriction = ICS.Friction = .2f;
    if (Model->CarFlags & CAR_FLAG_LARGE)
        Stuck.DeactivateNode();
    const double medium = double(MaxDamage) * .33f;
    MedDamage = f32(medium);
    MaxDamageScaled = GlobalDamageScale * MaxDamage;
    MedDamageScaled = f32(GlobalDamageScale * medium);
    Engine.GCL = .25f;
    InitPtx();
    ICS.SetMass(InertiaBox.x, InertiaBox.y, InertiaBox.z, ICS.Mass);
    ICS.Gravity = {0, PHYS.GetGravity(), 0};
    ICS.MaxAngVelocity = 5 * ARTS_PI;
    ICS.LimitAngVelocity = true;
    Bound.ICS = &ICS;
    Bound.Param = this;
    Bound.Callback = [](void* data, asBound* other, mmIntersection* hit, Vector3* velocity,
                        f32 energy, Vector3* impulse) {
        IMPACTCB(static_cast<mmCarSim*>(data), other, hit, velocity, energy, impulse);
    };

    Vector3 low {}, high {};
    if (auto* dlp = GetDLPTemplate(name))
    {
        dlp->BoundBox(low, high, "BODY_H"_xconst);
        Dimensions = high - low;
        dlp->GetCentroid(WHL2_Pos, "WHL2_H"_xconst);
        dlp->GetCentroid(WHL3_Pos, "WHL3_H"_xconst);
        dlp->Release();
    }
    else
    {
        Warningf("Not able to calc car dimensions");
        Dimensions = {2, 1.5f, 5};
    }
    Splash.Init(&ICS, low, high);
    static char wheels[][7] {"WHL0_H", "WHL1_H", "WHL2_H", "WHL3_H", "WHL4_H", "WHL5_H"};
    const i32 rear = Model->CarFlags & CAR_FLAG_6_WHEELS ? 4 : 2;
    FrontLeft.Init(name, wheels[0], {}, &ICS, NumWheels, nullptr, 0);
    FrontRight.Init(name, wheels[1], {}, &ICS, NumWheels, nullptr, 0);
    BackLeft.Init(name, wheels[rear], {}, &ICS, NumWheels, nullptr, 2);
    BackRight.Init(name, wheels[rear + 1], {}, &ICS, NumWheels, nullptr, 2);
    FrontLeft.CarSim = FrontRight.CarSim = BackLeft.CarSim = BackRight.CarSim = this;
    DriveTrain3.Init(this);
    DriveTrain3.Attach();
    DriveTrain1.Init(this);
    DriveTrain2.Init(this);
    Gyro.CarSim = Force.CarSim = this;
    AeroCollide.ICS = &ICS;
    Engine.Init(this);
    Trans.Init(this);
    static char axle0[] = "AXLE0", axle1[] = "AXLE1";
    FrontAxle.Init(name, axle0, &FrontLeft, &FrontRight);
    BackAxle.Init(name, axle1, &BackLeft, &BackRight);
    if (DriverType == CAR_TYPE_NETOBJECT)
        NetworkCarAudio->Init(this, 1);

    const double spring = double(Mass) * 5 * (40.0 / 3);
    const auto damp = f32(std::sqrt(spring * Mass));
    Displayf("Initing: %s", name);
    Displayf("RubberSpring -\tOLD: %2f\tNEW: %2f", FrontLeft.RubberSpring, f32(spring));
    Displayf("RubberDamp -\t\tOLD: %2f\tNEW: %2f", FrontLeft.RubberDamp, damp);
    Reset();
}
"""
