"""Open1560 active vehicle pool and ambient instance transforms."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 vehicle manager assembly")
    return _SOURCE


_SOURCE = r"""
#include "agi/dlptmpl.h"
#include "agi/physlib.h"
#include "agi/viewport.h"
#include "mmdyna/poly.h"
#include "mmcar/carsim.h"
#include <algorithm>
#include "agi/getdlp.h"
#include "agiworld/meshset.h"
#include "agiworld/texsort.h"
#include "arts7/sim.h"
#include "data7/hash.h"
#include "mmai/aiVehicleAmbient.h"
#include "mmcar/opponentimpactaudio.h"
#include <cmath>
#include "mmai/aiMap.h"
#include "mmai/aiVehicleMGR.h"
#include "mmai/aiVehicleSpline.h"
#include "mmcity/cullcity.h"
#include "mmphysics/phys.h"

// __ftol stores a signed qword and uses its low word. Invalid or
// unrepresentable ratios produce a zero low word on the original x87.
static i32 vehicleInt(double value)
{
    return value >= -0x1p63 && value < 0x1p63 ? i32(static_cast<i64>(value)) : 0;
}

// game.asm:99634-99769. GetEntity decodes the one-based owner index.
mmPhysEntity* aiVehicleInstance::AttachEntity()
{
    if (auto* entity = GetEntity())
        return entity;

    auto* entity = AiVehicleMgr()->Attach(this);
    Spline->Impact(1);
    if (!entity)
        Errorf("aiVehicleInstance::AttachEntity - Unable to attach an entity");
    return entity;
}

Vector3 aiVehicleInstance::GetVelocity()
{
    if (auto* active = static_cast<aiVehicleActive*>(GetEntity()))
        return active->ICS.LinearVelocity;
    return Spline->Matrix->m2 * -Spline->CurSpeed;
}

void ARTS_FASTCALL aiVehicleInstance::FromMatrix(const Matrix34&)
{
    Quitf("Can't set the position of an aiCar through instance API!");
}

Matrix34& ARTS_FASTCALL aiVehicleInstance::ToMatrix(Matrix34&)
{
    return *Spline->Matrix;
}

Vector3& ARTS_FASTCALL aiVehicleInstance::GetPos()
{
    return Spline->Matrix->m3;
}

// game.asm:99770-99826. Member constructors run in header order.
aiVehicleActive::aiVehicleActive()
    : Inst(nullptr)
{
}

// game.asm:100044-100151.
void aiVehicleActive::Update()
{
    asNode::Update();
    if (Inst)
    {
        CullCity()->ReparentObject(Inst);
        *Inst->Spline->Matrix = ICS.Matrix;
        if (ICS.Matrix.m1.y < -0.75f)
        {
            ICS.Friction = 2.0f;
            ICS.Elasticity = 0.0f;
        }
    }
}

void aiVehicleActive::PostUpdate()
{
    if (ICS.State == ICS_STATE_ASLEEP || ICS.Matrix.m3.y < -100.0f)
    {
        Detach();
        return;
    }

    ICS.MoveICS();
    UpdateDamage();
    CullCity()->ReparentObject(Inst);
    ICS.State = (CullCity()->GetRoomFlags(Inst->ChainId) & 0x10) ? ICS_STATE_OFF : ICS_STATE_AWAKE;
}

void aiVehicleActive::UpdateDamage()
{
    Inst->GetData();
    PtxRule.Position = ICS.Matrix.m3;
    const i32 count = vehicleInt(double(Damage) / MaxDamage);
    if (count)
        Ptx.Blast(count, &PtxRule);
}

// game.asm:100154-100324. Attached is a permutation of ActiveVehicles,
// with the active prefix immediately followed by the spare slots.
void aiVehicleManager::Init(char* name)
{
    for (auto& vehicle : ActiveVehicles)
        vehicle.Init(name);
}

void aiVehicleManager::Reset()
{
    for (i32 i = 0; i < NumAttached; ++i)
        Attached[i]->Detach();
    NumAttached = 0;
}

aiVehicleActive* aiVehicleManager::Attach(aiVehicleInstance* inst)
{
    if (NumAttached < MAX_ACTIVE_VEHICLES)
    {
        Attached[NumAttached]->Attach(inst);
        return Attached[NumAttached++];
    }

    i32 oldest = 0;
    for (i32 i = 1; i < MAX_ACTIVE_VEHICLES; ++i)
        if (Attached[oldest]->ICS.Counter < Attached[i]->ICS.Counter)
            oldest = i;

    Attached[oldest]->Detach();
    Attached[oldest]->Attach(inst);
    return Attached[oldest];
}

void aiVehicleManager::Detach(aiVehicleActive* vehicle)
{
    for (i32 i = 0; i < NumAttached; ++i)
    {
        if (Attached[i] == vehicle)
        {
            Attached[i] = Attached[--NumAttached];
            Attached[NumAttached] = vehicle;
            return;
        }
    }
    Errorf("Attempting to detach an inactive banger");
}

// game.asm:100327-100403. x87 keeps the clock at extended precision
// through the signal tick conversion after writing the float clock.
void aiVehicleManager::Update()
{
    const double clock = double(Sim()->GetUpdateDelta()) * AIMAP.SpeedRacerCheat + FloatClock;
    FloatClock = f32(clock);
    SignalClock = vehicleInt(clock * 16.0);

    for (i32 i = 0; i < NumAttached; )
    {
        auto* vehicle = Attached[i];
        if (vehicle->ICS.State == ICS_STATE_ASLEEP || vehicle->ICS.Matrix.m3.y < -100.0f ||
            vehicle->Inst->ChainId == -1)
        {
            Attached[i] = Attached[--NumAttached];
            Attached[NumAttached] = vehicle;
        }
        else
            ++i;
    }
    for (i32 i = 0; i < NumAttached; ++i)
        PHYS.DeclareMover(Attached[i]->Inst, 1, 0x0b);
}

// game.asm:100839-100865, aiVehicleData vtable +0x2c.
void aiVehicleManager::Save()
{
    for (i32 i = 0; i < NumEntries; ++i)
        VehicleData[i].Save();
}

// game.asm:98621-98761. The damage comparison uses signed normal speed.
// The audio branch uses its rounded magnitude, including receding impacts.
void AMBIENTCB(aiVehicleActive* active, asBound*, mmIntersection* hit, Vector3* velocity, f32 impulse)
{
    const auto& n = hit->Normal;
    const double speed = -((double(n.y) * velocity->y + double(n.z) * velocity->z) + double(n.x) * velocity->x);
    if (speed > 4.0)
        active->Damage += impulse;

    const f32 threshold = active->Inst->GetData()->PtxThresh;
    if (impulse > threshold)
    {
        active->ExplosionRule.Position = hit->Position;
        if (vehicleInt(double(impulse) / threshold))
            active->ExplosionPtx.Blast(1, &active->ExplosionRule);
    }

    if (auto* audio = active->Inst->Spline->GetImpactAudioPtr())
    {
        const f32 magnitude = std::abs(f32(speed));
        if (audio->CurrentImpact != audio->PreviousImpact)
        {
            if (magnitude >= 10.0f)
            {
                mmOpponentImpactAudio::SetSecondsElapsed(0);
                active->Inst->Spline->StopVoice();
                if (aiVehicleAmbient::GetSecsSinceImpactReaction() > 150.0f)
                    active->Inst->Spline->ImpactAudioReaction(magnitude);
            }
            else if (magnitude >= 5.0f)
                mmOpponentImpactAudio::SetSecondsElapsed(0);
            audio->Play(magnitude, 0, 1.0f, 1.0f);
        }
        if (magnitude >= 20.0f)
            active->Inst->Spline->PlayHorn(4.0f, 1.0f);
    }
}

// game.asm:99829-99983.
void aiVehicleActive::Init(char*)
{
    AddChild(&OverSample);
    OverSample.AddChild(&ICS);
    ICS.AddChild(&Bound);
    ICS.Time = 3.25f;
    ICS.Vel2 = ICS.AngVel2 = 0.5f;
    ICS.State = ICS_STATE_AWAKE;
    ICS.Gravity = Vector3(0, PHYS.GetGravity(), 0);
    Bound.ICS = &ICS;
    ICS.AddChild(&WheelFL);
    ICS.AddChild(&WheelFR);
    ICS.AddChild(&WheelBL);
    ICS.AddChild(&WheelBR);

    const auto setup = [this](asParticles& particles, char* texture, asBirthRule& rule, f32 spread,
                              f32 life, i32 start, i32 end) {
        particles.Init(32, 4, 4, 4, agiMeshSet::DefaultQuad);
        particles.SetTexture(texture);
        AddChild(&particles);
        rule.SetName("AI Vehicle explosion rule");
        rule.Velocity = Vector3(0, 1, 0);
        rule.VelocityVar = Vector3(spread, spread, spread);
        rule.Life = life;
        rule.Mass = 0.1f;
        rule.Gravity = 2.0f;
        rule.Drag = 0;
        rule.Radius = 0.9f;
        rule.RadiusVar = 1.0f;
        rule.TexFrameStart = start;
        rule.TexFrameEnd = end;
        AddChild(&rule);
    };
    char explosion[] = "explosion", particles[] = "particles";
    setup(ExplosionPtx, explosion, ExplosionRule, 1, 0.25f, 1, 12);
    setup(Ptx, particles, PtxRule, 0, 1.0f, 11, 13);

    Inst = nullptr;
    Bound.Param = this;
    // The generic bound callback passes one more vector than AMBIENTCB.
    Bound.Callback = [](void* object, asBound* bound, mmIntersection* hit, Vector3* velocity,
                        f32 impulse, Vector3*) {
        AMBIENTCB(static_cast<aiVehicleActive*>(object), bound, hit, velocity, impulse);
    };
}

// game.asm:100591-100836. A tune overrides geometry. Only generated
// records are saved here, before the manager assigns their index.
i32 aiVehicleManager::AddVehicleDataEntry(char* name)
{
    if (auto* found = static_cast<aiVehicleData*>(VehicleDataHash.Access(name)))
        return found->ManagerIdx;
    if (NoDataWhined.Access(name))
        return 0;

    if (NumEntries >= MAX_VEHICLE_TYPES)
        Abortf(__assertFailed, "C:\\mm\\src\\mmai\\aiVehicleMGR.c", 706, "NumEntries < MAX_VEHICLE_TYPES");

    auto& entry = VehicleData[NumEntries];
    if (entry.LoadEntry(name))
    {
        entry.SetName(name);
        entry.ManagerIdx = NumEntries++;
        VehicleDataHash.Insert(name, &entry);
        AddChild(&entry);
        return entry.ManagerIdx;
    }

    Rc<DLPTemplate> model {GetDLPTemplate(name)};
    if (!model)
    {
        Errorf("No file for '%s' for vehicle data", name);
        NoDataWhined.Insert(name, reinterpret_cast<void*>(1));
        return 0;
    }

    Vector3 low, high, center;
    model->GetCentroid(center, "BODY_H"_xconst);
    model->BoundBox(low, high, "BODY_H"_xconst);
    entry.BodyOff = center;
    entry.Size = high - low;
    entry.Mass = f32(double(entry.Size.z) * entry.Size.y * entry.Size.x * 100.0);
    model->GetCentroid(entry.FLOff, "WHL0_H"_xconst);
    model->GetCentroid(entry.FROff, "WHL1_H"_xconst);
    model->GetCentroid(entry.BLOff, "WHL2_H"_xconst);
    model->GetCentroid(entry.BROff, "WHL3_H"_xconst);
    model->GetCentroid(entry.BBLOff, "WHL4_H"_xconst);
    model->GetCentroid(entry.BBROff, "WHL5_H"_xconst);
    model->BoundBox(low, high, "WHL0_H"_xconst);
    entry.TireRadius = f32(std::abs((double(high.y) - low.y) * 0.5));
    entry.MaxDamage = entry.PtxThresh = entry.Mass * 80.0f;
    entry.Spring = entry.Mass * 20.0f;
    entry.Damping = f32(entry.Mass * 1.4);
    entry.SoundId = 9;
    entry.RubberSpring = entry.Mass * 14.0f;
    entry.Friction = 0.5f;
    entry.Elasticity = 0.1f;
    entry.RubberDamp = f32(entry.Mass * 0.7);
    entry.SuspensionLimit = 0.07f;
    entry.SetName(name);
    AddChild(&entry);
    VehicleDataHash.Insert(name, &entry);
    entry.Save();
    entry.ManagerIdx = NumEntries;
    return NumEntries++;
}

// game.asm:144288-144332 and 144986-144998. The supplied
// mmcar/carsimcheap.cpp initializes the load when the wheel is attached.
mmWheelCheap::mmWheelCheap()
{
    EggFriction = 1.0f;
    VehicleICS = nullptr;
    Phys = nullptr;
    SuspensionLimit = 0.07f;
    Spring = 50000.0f;
    Damping = 5000.0f;
    OnGround = 0;
    RubberSpring = 40000.0f;
    RubberDamp = 2000.0f;
    Radius = 0.3f;
    WheelOffset = Vector3(0, 0, 0);
    SuspensionY = SuspensionX = SuspensionZ = 0.0f;
    LastHitPoly = nullptr;
}

void mmWheelCheap::Reset()
{
    asNode::Reset();
    SuspensionY = SuspensionX = 0.0f;
    ActivateNode();
}

// game.asm:144335-144983. Signed travel approaches a moving friction
// limit, with the old and integrated positions bounding each step.
static f32 travelTowards(f32 last, f32 step, f32 target)
{
    const f32 next = last + step;
    return step < 0 ? std::max(next, std::min(target, last)) : std::max(last, std::min(target, next));
}

void mmWheelCheap::Update()
{
    const auto& frame = VehicleICS->World;
    const auto center = WheelOffset ^ frame;
    const auto span = frame.m1 * (SuspensionLimit + Radius);
    ISect.InitSegment(center + span, center - span, nullptr, 2, 0);
    OnGround = 0;
    if (EnableCachedPoly && LastHitPoly)
    {
        static u8 cacheFlags[8] {};
        CachedFullSegmentTests = i32(u32(CachedFullSegmentTests) + 1u);
        ISect.field_AC = cacheFlags;
        OnGround = LastHitPoly->FullSegment(&ISect);
        if (OnGround)
            CachedFullSegmentHits = i32(u32(CachedFullSegmentHits) + 1u);
    }
    if (!OnGround)
        OnGround = PHYS.Collide(&ISect, PHYS_COLLIDE_ROOM);

    const auto& normal = ISect.Normal;
    if (OnGround && normal.Mag() != 0)
    {
        LastHitPoly = ISect.HitPoly;
        const auto& position = ISect.Position;
        Vector3 tangent = VehicleICS->LinearVelocity + (VehicleICS->AngularVelocity % (position - frame.m3));
        tangent -= normal * (normal ^ tangent);

        const i32 material = LastHitPoly ? LastHitPoly->MtlIndex : 0;
        Phys = material && material <= agiPhysLib.Count() ? &agiPhysLib[material] : nullptr;
        const f32 friction = f32(double(Phys ? Phys->Friction : 1.0f) * EggFriction * WeatherFriction);

        const f32 delta = Sim()->GetUpdateDelta();
        const f32 inverse = 1.0f / delta;
        const double compression = double(SuspensionLimit) + 2.0 * Radius - std::sqrt(ISect.field_74);
        const double rate = std::clamp((compression - SuspensionY) * inverse, -3.0, 3.0);
        SuspensionY = f32(compression);
        const double load = std::max(0.0, compression * Spring + rate * Damping + Load);
        const double normalLoad = load * ((double(frame.m1.y) * normal.y + double(frame.m1.z) * normal.z)
            + double(frame.m1.x) * normal.x);

        const f32 limit = f32(normalLoad * friction * 0.4 / RubberSpring);
        const f32 side = f32((double(tangent.x) * frame.m0.x + double(tangent.z) * frame.m0.z)
            + double(tangent.y) * frame.m0.y);
        const f32 forward = -(frame.m2 ^ tangent);
        const f32 oldX = SuspensionX, oldZ = SuspensionZ;
        SuspensionX = travelTowards(oldX, side * delta, side < 0 ? -limit : limit);
        SuspensionZ = travelTowards(oldZ, forward * delta, forward < 0 ? -limit : limit);
        const double fx = -double(SuspensionX) * RubberSpring - ((double(SuspensionX) - oldX) * inverse) * RubberDamp;
        const double fz = -double(SuspensionZ) * RubberSpring - ((double(SuspensionZ) - oldZ) * inverse) * RubberDamp;
        const auto force = normal * f32(normalLoad) + (frame.m0 * f32(fx) - frame.m2 * f32(fz));
        VehicleICS->ApplyForce(force, position);
    }
    else
    {
        SuspensionY = -SuspensionLimit;
        SuspensionX = SuspensionZ = 0;
    }
    Matrix.Identity();
    Matrix.m3 += Vector3(f32(WheelOffset.x - 0.2 * SuspensionX), WheelOffset.y + SuspensionY,
        f32(WheelOffset.z - 0.3 * SuspensionZ));
    asLinearCS::Update();
}

// game.asm:99502-99612. MeshSetTable addresses use a one-based mesh
// index. The glow and shadow are parts two and one, respectively.
void ARTS_FASTCALL aiVehicleInstance::DrawGlow()
{
    Matrix34 scratch;
    Viewport()->SetWorld(ToMatrix(scratch));
    if (auto* glow = GetMeshSet(INST_LOD_HIGH, 2))
        glow->Draw(1);
}

void ARTS_FASTCALL aiVehicleInstance::DrawShadow()
{
    Matrix34 scratch;
    auto& matrix = ToMatrix(scratch);
    auto* shadow = GetMeshSet(INST_LOD_HIGH, 1);
    if (GetEntity())
        DrawDropShadow(INST_LOD_HIGH, 1, matrix);
    else if (matrix.m1.y > 0 && shadow)
    {
        Viewport()->SetWorld(matrix);
        shadow->Draw(1);
    }
}

// game.asm:98764-99499. All wheel meshes follow the rail transform at
// low detail. High detail uses the physical wheel frames when attached.
i32 ambTriCount {};

void ARTS_FASTCALL aiVehicleInstance::Draw(i32 lod)
{
    if (Sim()->IsDebugDrawEnabled())
    {
        mmInstance::Draw(lod);
        return;
    }

    Matrix34 world;
    world = ToMatrix(world);
    if (AIMAP.BackwardsCheat)
        world.Rotate(world.m1, 3.14f);
    auto* active = static_cast<aiVehicleActive*>(GetEntity());
    auto* data = GetData();
    const u32 before = u32(agiPolySet::TriCount);
    auto* viewport = Viewport();
    auto* body = GetResidentMeshSet(lod, 0);
    viewport->SetWorld(world);
    if (body)
    {
        if (body->LockIfResident())
        {
            if (body->DrawLit(DynamicLighter, 1, Variants ? Variants[lod] : nullptr) && lod == INST_LOD_HIGH)
                body->SphereMap(CullCity()->SphereMap, SphMapColor);
            body->Unlock();
        }
        else
            body->PageIn();
    }

    const bool braking = Spline->RailSet.CurAccelFactor < 0 || Spline->CurSpeed == 0;
    if (braking || ShowLights)
    {
        if (auto* light = GetResidentMeshSet(lod, 3))
        {
            if (braking)
                light->Draw(1);
            else
                light->DrawColor(0xff808080u, 1);
        }
    }
    if ((u32(Random) + u32(aiVehicleManager::SignalClock)) & 8u)
    {
        for (i32 side = 0; side < 2; ++side)
            if (Indicators & (1 << side))
                if (auto* signal = GetResidentMeshSet(lod, 4 + side))
                    signal->Draw(1);
    }

    Matrix34 local, wheel;
    local.Identity();
    const bool physical = lod == INST_LOD_HIGH && active;
    if (!physical && lod == INST_LOD_HIGH)
    {
        const f32 angle = -Spline->TireRotation;
        const f32 cosine = std::cos(angle), sine = std::sin(angle);
        local.m1 = Vector3(0, cosine, sine);
        local.m2 = Vector3(0, -sine, cosine);
    }

    if (physical)
    {
        Matrix34* frames[] = {&active->WheelFL.World, &active->WheelFR.World,
            &active->WheelBL.World, &active->WheelBR.World};
        for (i32 i = 0; i < 4; ++i)
        {
            viewport->SetWorld(*frames[i]);
            if (auto* mesh = GetResidentMeshSet(lod, 6 + i))
                mesh->Draw(1);
        }
    }
    else
    {
        const Vector3 offsets[] = {data->FLOff, data->FROff, data->BLOff, data->BROff};
        for (i32 i = 0; i < 4; ++i)
        {
            local.m3 = offsets[i];
            wheel.Dot(local, world);
            viewport->SetWorld(wheel);
            if (auto* mesh = GetResidentMeshSet(lod, 6 + i))
                mesh->Draw(1);
        }
    }

    // Extra rear wheels are an optional pair. For an attached vehicle,
    // the original uses the rear wheel's local Y minus the tire radius.
    for (i32 i = 0; i < 2; ++i)
    {
        auto* mesh = GetResidentMeshSet(lod, 10 + i);
        if (!mesh)
            break;
        local.m3 = i ? data->BBROff : data->BBLOff;
        if (physical)
        {
            const auto& rear = i ? active->WheelBR : active->WheelBL;
            local.m3.y += rear.Matrix.m3.y - data->TireRadius;
        }
        wheel.Dot(local, world);
        viewport->SetWorld(wheel);
        mesh->Draw(1);
    }

    LastDrawLod = i16(lod + 1);
    if (physical)
    {
        auto& web = CullCity()->RenderWeb;
        if (web.PtxCount < 64)
            web.Particles[web.PtxCount++] = &active->ExplosionPtx;
    }
    if (AIMAP.BackwardsCheat)
        world.Rotate(world.m1, 3.14f);
    ambTriCount = i32(u32(ambTriCount) + u32(agiPolySet::TriCount) - before);
}
"""
