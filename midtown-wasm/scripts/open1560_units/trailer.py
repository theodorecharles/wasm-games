"""Open1560 mmcar trailer dynamics, scene instance and metadata."""

from hashlib import sha256


def _layout(text):
    gap = "    u8 gap14[0x34];"
    meta = "    ARTS_IMPORT MetaClass* GetClass() override;"
    if text.count(gap) != 1 or text.count(meta) != 1:
        raise ValueError("Unexpected mmTrailer layout")
    return text.replace(gap, "    class mmTrailer* Trailer;\n    Matrix34 Matrix;").replace(
        meta, "    VIRTUAL_META_DECLARE;")


PORTS = {
    "mmcar/trailer.h": ("8e6486676b1f553a4f2c90377cc7a96eb95edd05f8ee89d60e71ebce8c3c6f6f", _layout),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 trailer assembly")
    return _SOURCE


_SOURCE = r"""
// game.asm 150965-152352, mmcar:trailer
#include "agi/dlptmpl.h"
#include "agi/getdlp.h"
#include "agi/viewport.h"
#include "agiworld/meshset.h"
#include "arts7/sim.h"
#include "data7/metadefine.h"
#include "mmcar/carsim.h"
#include "mmcar/trailer.h"
#include "mmcity/cullcity.h"
#include "mmphysics/phys.h"
#include "vector7/const.h"
#include <string>

mmTrailer::mmTrailer()
{
    AddChild(&ICS);
    ICS.AddChild(&Bound);
    Bound.ICS = &ICS;
    ICS.AddChild(&DrivetrainFL);
    ICS.AddChild(&DrivetrainFR);
    ICS.AddChild(&DrivetrainBL);
    ICS.AddChild(&DrivetrainBR);
    ICS.AddChild(&Splash);
    Splash.DeactivateNode();
    DrivetrainFL.AddChild(&WheelFL);
    DrivetrainFR.AddChild(&WheelFR);
    DrivetrainBL.AddChild(&WheelBL);
    DrivetrainBR.AddChild(&WheelBR);
    DrivetrainFL.AddWheel(&WheelFL);
    DrivetrainFR.AddWheel(&WheelFR);
    DrivetrainBL.AddWheel(&WheelBL);
    DrivetrainBR.AddWheel(&WheelBR);
    InertiaBox = {3, 4, 9};
}

mmTrailer::~mmTrailer() = default;

void mmTrailer::Init(aconst char* name, mmCarSim* car, Vector3 center)
{
    SetName(name);
    Load();
    CarSim = car;
    Center = center;
    ICS.Gravity = {0, PHYS.GetGravity(), 0};
    ICS.LimitAngVelocity = true;
    Bound.Param = car;
    // Preserve the exact callback signature for WebAssembly indirect calls.
    Bound.Callback = [](void* who, asBound* bound, mmIntersection* hit, Vector3* a, f32 speed, Vector3* b) {
        IMPACTCB(static_cast<mmCarSim*>(who), bound, hit, a, speed, b);
    };
    std::string model = std::string(name) + "_trailer";
    char parts[][8] = {"TWHL0_H", "TWHL1_H", "TWHL2_H", "TWHL3_H"};
    WheelFL.Init(model.data(), parts[0], center, &ICS, 4, nullptr, 1);
    WheelFR.Init(model.data(), parts[1], center, &ICS, 4, nullptr, 1);
    WheelBL.Init(model.data(), parts[2], center, &ICS, 4, nullptr, 3);
    WheelBR.Init(model.data(), parts[3], center, &ICS, 4, nullptr, 3);
    WheelFL.CarSim = WheelFR.CarSim = WheelBL.CarSim = WheelBR.CarSim = car;
    DrivetrainFL.Init(car);
    DrivetrainFR.Init(car);
    DrivetrainBL.Init(car);
    DrivetrainBR.Init(car);
    Vector3 lo {}, hi {};
    if (auto* dlp = GetDLPTemplate(model.data()))
    {
        dlp->BoundBox(lo, hi, "TRAILER_H");
        dlp->Release();
    }
    Splash.Init(&ICS, lo, hi);
    ICS.SetMass(hi.x - lo.x, f32((double(hi.y) - lo.y) * 3.0), hi.z - lo.z, ICS.Mass);
    Inst.Trailer = this;
    Inst.Init(model.data(), &center);
}

void ARTS_FASTCALL mmTrailerInstance::FromMatrix(const Matrix34& matrix)
{
    Trailer->ICS.Matrix = matrix;
}

Matrix34& ARTS_FASTCALL mmTrailerInstance::ToMatrix(Matrix34& matrix)
{
    matrix = Trailer->ICS.Matrix;
    return matrix;
}

Vector3& ARTS_FASTCALL mmTrailerInstance::GetPos()
{
    return Trailer->ICS.Matrix.m3;
}

mmPhysEntity* mmTrailerInstance::GetEntity()
{
    return Trailer;
}

mmPhysEntity* mmTrailerInstance::AttachEntity()
{
    return Trailer;
}

Vector3 mmTrailerInstance::GetVelocity()
{
    return Trailer->ICS.LinearVelocity;
}

void mmTrailerInstance::Init(char* name, Vector3* center)
{
    Matrix.Identity();
    SetFlags(INST_FLAG_SHADOW | INST_FLAG_MOVER | INST_FLAG_100 | INST_FLAG_2000);
    InitMeshes(name, 7, "TRAILER", center);
    auto wheel = [&](const char* part, const mmWheel& wheel) {
        Vector3 offset = wheel.Center + *center;
        AddMeshes(name, 7, part, &offset);
    };
    wheel("TWHL0", Trailer->WheelFL);
    wheel("TWHL1", Trailer->WheelFR);
    wheel("TWHL2", Trailer->WheelBL);
    wheel("TWHL3", Trailer->WheelBR);
    Vector3 shadow {0, 0, center->z};
    AddMeshes(name, 0x47, "SHADOW", &shadow);
    AddMeshes(name, 0x47, "TLIGHT", center);
}

void ARTS_FASTCALL mmTrailerInstance::Draw(i32 lod)
{
    if (Sim()->IsDebugDrawEnabled())
        return mmInstance::Draw(lod);
    auto* viewport = Viewport();
    if (lod != INST_LOD_HIGH)
    {
        if (auto* mesh = GetMeshSet(lod, 0))
        {
            viewport->SetWorld(Trailer->ICS.World);
            mesh->Draw(MESH_DRAW_CLIP);
        }
        return;
    }
    viewport->SetWorld(Trailer->ICS.World);
    if (auto* body = GetMeshSet(lod, 0))
        body->DrawLit(DynamicLighter, MESH_DRAW_CLIP, nullptr);
    const auto& car = *Trailer->CarSim;
    if (auto* lights = GetMeshSet(lod, 6))
    {
        if (car.Brakes > .1f && !car.Trans.InPark)
            lights->Draw(MESH_DRAW_CLIP);
        else if (ShowLights)
            lights->DrawColor(0xff808080, MESH_DRAW_CLIP);
    }
    auto wheel = [&](i32 part, const mmWheel& wheel) {
        viewport->SetWorld(wheel.World);
        if (auto* mesh = GetMeshSet(lod, part))
            mesh->Draw(MESH_DRAW_CLIP);
    };
    wheel(1, Trailer->WheelFL);
    wheel(2, Trailer->WheelFR);
    wheel(3, Trailer->WheelBL);
    wheel(4, Trailer->WheelBR);
}

void ARTS_FASTCALL mmTrailerInstance::DrawShadow()
{
    DrawDropShadow(INST_LOD_HIGH, 5, Trailer->ICS.World);
}

void mmTrailer::AfterLoad()
{
    ICS.SetMass(InertiaBox.x, InertiaBox.y, InertiaBox.z, Mass);
    ICS.Elasticity = BoundElasticity;
    ICS.Friction = BoundFriction;
    WheelFR.CopyVars(&WheelFL);
    WheelBR.CopyVars(&WheelBL);
}

void mmTrailer::Activate()
{
    Inst.SetFlags(INST_FLAG_ACTIVE);
}

void mmTrailer::Deactivate()
{
    Inst.ClearFlags(INST_FLAG_ACTIVE);
}

void mmTrailer::BeforeSave()
{
    Mass = ICS.Mass;
    BoundElasticity = ICS.Elasticity;
    BoundFriction = ICS.Friction;
}

void mmTrailer::RestoreImpactParams()
{
    ICS.Elasticity = BoundElasticity;
    ICS.Friction = BoundFriction;
    WheelFL.BrakingInput = 0;
}

void mmTrailer::SetHackedImpactParams()
{
    ICS.Elasticity = 0;
    ICS.Friction = 2;
    WheelFL.BrakingInput = 0.5f;
}

void mmTrailer::Reset()
{
    Splash.DeactivateNode();
    asNode::Reset();
    ICS.Reset();
    ICS.Matrix.m3 = CarSim->ResetPosition + Center;
    ICS.Matrix.Rotate(YAXIS, CarSim->ResetRotation);
    Bound.Reset();
    WheelFL.Reset();
    WheelFR.Reset();
    WheelBL.Reset();
    WheelBR.Reset();
    RestoreImpactParams();
}

void mmTrailer::Update()
{
    WheelFL.SetInputs(CarSim->Steering, WheelFL.BrakeRatio * CarSim->Brakes);
    WheelFR.SetInputs(CarSim->Steering, WheelFR.BrakeRatio * CarSim->Brakes);
    WheelBL.SetInputs(-CarSim->Steering, WheelBL.BrakeRatio * CarSim->Brakes);
    WheelBR.SetInputs(-CarSim->Steering, WheelBR.BrakeRatio * CarSim->Brakes);
    WheelFR.CopyVars(&WheelFL);
    WheelBR.CopyVars(&WheelBL);
    asNode::Update();
}

void mmTrailer::PostUpdate()
{
    CullCity()->ReparentObject(&Inst);
}

META_DEFINE_CHILD("mmTrailer", mmTrailer, asNode)
{
    META_FIELD("Mass", Mass);
    META_FIELD("InertiaBox", InertiaBox);
    META_FIELD("BoundFriction", BoundFriction);
    META_FIELD("BoundElasticity", BoundElasticity);
    META_FIELD("WheelFL", WheelFL);
    META_FIELD("WheelBL", WheelBL);
}

void mmTrailer::DeclareFields() { MetaData::DeclareFields(); }

asInertialCS* mmTrailer::GetICS()
{
    return &ICS;
}

asBound* mmTrailer::GetBound()
{
    return &Bound;
}
"""
