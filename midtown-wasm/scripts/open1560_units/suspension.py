"""Standalone Open1560 vehicle reset, gearing and body damage from game.asm."""

from hashlib import sha256


def _damage(text: str) -> str:
    old = "    ARTS_IMPORT ~mmDamage();"
    if text.count(old) != 1:
        raise ValueError("Unexpected Open1560 damage declaration")
    # surfaces_ is unique to the instance, never a copy of an owning pointer.
    return text.replace(old, old + """
    friend class mmCarModel;
    mmDamage(const mmDamage&) = delete;
    friend class mmVehicleForm;
    mmDamage& operator=(const mmDamage&) = delete;""")


def _transmission(text: str) -> str:
    old = "    ARTS_IMPORT MetaClass* GetClass() override;"
    if text.count(old) != 1:
        raise ValueError("Unexpected Open1560 transmission declaration")
    return text.replace(old, "    VIRTUAL_META_DECLARE;")


def _splash(text: str) -> str:
    old = "    u8 gap20[0x310];"
    if text.count(old) != 1:
        raise ValueError("Unexpected Open1560 splash declaration")
    return text.replace('#include "arts7/node.h"', '#include "arts7/node.h"\n#include "vector7/vector3.h"').replace(
        old, """    asInertialCS* ICS;
    f32 WaterLevel;
    f32 Buoyancy;
    f32 Damp;
    Vector3 Samples[4][4][4];""")


PORTS = {
    "mmcar/splash.h": ("a6ea772d0c7dc1b082985497a5c390d6639316c2e10ecd5564214c7d67184e16", _splash),
    "mmcar/transmission.h": ("6b84ba9fb9fd7aaa7b4a0f892220d8093a21c70695d52166e0ae4a72c04a8337", _transmission),
    "mmeffects/damage.h": ("ebaf92b266b807f9808737dac10634f1287e1a8a20251511ac2c811fe37e5e4b", _damage),
}
SOURCES = ("mmbangers/banger.cpp",)


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 vehicle assembly")
    return _VEHICLE + _GEARS + _DAMAGE


_VEHICLE = r"""// Generated from the pinned GPL-3.0 Open1560 source.
#include "agi/texdef.h"
#include "agiworld/meshset.h"
#include "arts7/sim.h"
#include "data7/metadefine.h"
#include "data7/miniparser.h"
#include "mmbangers/banger.h"
#include "mmcar/car.h"
#include "mmcar/networkcaraudio.h"
#include "mmcar/playercaraudio.h"
#include "mmcar/policecaraudio.h"
#include "mmcar/roadff.h"
#include "mminput/input.h"
#include <algorithm>
#include <cstring>
#include <limits>
#include <memory>
#include <string>

static_assert(sizeof(void*) == 4 && sizeof(Vector3) == 12 && sizeof(mmDamage) == 0x20);
static_assert(sizeof(mmTransmission::GearRatios) == 8 * sizeof(f32));
static_assert(sizeof(mmCarModel::Bangers) == 6 * sizeof(mmHitBangerInstance*));
static_assert(offsetof(mmSplash, Samples) - offsetof(mmSplash, ICS) == 0x10 && sizeof(mmSplash::Samples) == 0x300);

agiTexDef* mmCarSim::GrassTex {};
agiTexDef* mmCarSim::DirtTex {};
agiTexDef* mmCarSim::SnowTex {};

// game.asm 135344-135542. Destruction of embedded objects and of the
// base is automatic. Keep every owned service object's virtual destructor.
mmCarSim::~mmCarSim()
{
    delete PlayerCarAudio;
    delete OpponentCarAudio;
    delete PoliceCarAudio;
    delete NetworkCarAudio;
    delete CarRoadFF;
    for (auto** slot : {&GrassTex, &DirtTex, &SnowTex})
    {
        if (*slot)
        {
            (*slot)->Release();
            *slot = nullptr;
        }
    }
}

i32 mmCarSim::OnGround()
{
    return FrontLeft.OnGround || FrontRight.OnGround || BackLeft.OnGround || BackRight.OnGround;
}

void mmCarSim::UpdateICSParams()
{
    ICS.SetMass(InertiaBox.x, InertiaBox.y, InertiaBox.z, ICS.Mass);
}

// game.asm 136960-137076.
void mmCarSim::Reset()
{
    ExhaustParticles = 0;
    SmokeParticleFraction = 0;
    Exploded = 0;
    asNode::Reset();
    ICS.Reset();
    ICS.Matrix.m3 = ResetPosition;
    // Reset has just restored the identity basis. RotateAbs leaves m3 intact.
    ICS.Matrix.RotateAbs(YAXIS, ResetRotation);
    ICS.asLinearCS::Update();
    Bound.Reset();
    FrontLeft.Reset();
    FrontRight.Reset();
    BackLeft.Reset();
    BackRight.Reset();
    Splash.DeactivateNode();
    SmokeParticles.Reset();
    GrassParticles.Reset();
    ExplosionParticles.Reset();
    Steering = Brakes = 0;
    field_1800 = 0;
    if (GameInput()->DoingFF() && EnableFF)
    {
        CarRoadFF->Stop();
        GameInput()->FFPlay(0);
        GameInput()->FFPlay(3);
    }
    field_1854 = field_1850 = field_184C = 0;
    Speed = CurrentDamage = Damage = 0;
    RestoreImpactParams();
    if (PlayerCarAudio)
        PlayerCarAudio->Reset();
    if (OpponentCarAudio)
        OpponentCarAudio->Reset();
    if (PoliceCarAudio)
        PoliceCarAudio->Reset();
    if (NetworkCarAudio)
        NetworkCarAudio->Reset();
    SpeedMPH = 0;
}

asBound::asBound()
    : field_20(20.0f), field_24(5.0f), field_28 {}, ICS {}, Callback {}, Param {}, AudioId {}
{}

void asInertialCS::Zero()
{
    Matrix.Identity();
    LinearMomentum = AngularMomentum = LinearVelocity = AngularVelocity = {};
    LinearForce = AngularTorque = LinearImpulse = AngularImpulse = {};
    field_160 = field_16C = LinearPush = FramePush = TurnForce = {};
    NumImpulses = field_148 = 0;
    if (State != ICS_STATE_OFF)
        State = ICS_STATE_AWAKE;
    Counter = 0;
}

void asInertialCS::Reset()
{
    asNode::Reset();
    Zero();
}

void mmWheel::Reset()
{
    asNode::Reset();
    TireResistance = Wobble = MaybeGrip = Rotation = Steering = RotationSpeed = 0;
    dword1C0 = 0;
    CurrentTireDispLong = CurrentTireDispLat = Suspension = 0;
    PtxCount = ParticleCount = LongSlipPercent = LatSlipPercent = 0;
    ActivateNode();
}

void mmWheel::SetInputs(f32 steering, f32 braking)
{
    SteeringInput = steering;
    BrakingInput = braking;
}

void mmWheel::SetSteerMultiplier(f32 multiplier)
{
    SteerMultiplier = multiplier;
}

void mmWheel::SetFricMultiplier(f32 multiplier)
{
    FricMultiplier = multiplier;
    ComputeConstants();
}

void mmEngine::Reset()
{
    asNode::Reset();
    HPScale = 1;
    RotationSpeed = RPM = Horsepower = Torque = 0;
    ChangingGear = 0;
}

void mmSplash::Reset()
{
    Buoyancy = 0.7f;
    Damp = 0.08f;
}

void mmStuck::Init(mmCarSim* car)
{
    CarSim = car;
    ICS = &car->ICS;
}

void mmStuck::Impact()
{
    Impacted = true;
}

void mmStuck::Reset()
{
    State = 0;
    StuckTime = 0;
    Impacted = false;
}
"""


_GEARS = r"""
// game.asm 432532-432721, ArrayOfType with element FloatInst and count 8.
// Standalone MetaType only supplies a factory for the individual scalar.
namespace {
struct GearTableType final : MetaType
{
    static constexpr isize count = 8;
    void Save(MiniParser* parser, void* data) override
    {
        parser->Printf("[\n");
        parser->Indent(1);
        for (isize i = 0; i < count; ++i)
        {
            parser->Printf("%g ", static_cast<f32*>(data)[i]);
            parser->PutCh('\n');
        }
        parser->Indent(-1);
        parser->Printf("]");
    }

    void Load(MiniParser* parser, void* data) override
    {
        parser->Match('[');
        for (isize i = 0; i < count; ++i)
            static_cast<f32*>(data)[i] = parser->FloatVal();
        parser->Match(']');
    }

    usize SizeOf() override { return sizeof(f32) * count; }

    void* New(isize arrays) override
    {
        ArAssert(arrays >= 0 && arrays <= std::numeric_limits<isize>::max() / count,
            "Invalid transmission table count");
        return MetaNew<f32>((arrays ? arrays : 1) * count);
    }

    void Delete(void* data, isize) override { MetaDelete<f32>(data, 1); }
};
GearTableType gearTable;
}

// game.asm 140440-140518. This order and the arrays' eight slots are
// part of the original data format, including the manual override.
META_DEFINE_CHILD("mmTransmission", mmTransmission, asNode)
{
    META_FIELD("NumGears", NumGears);
    META_FIELD("UpshiftThreshold", UpshiftThreshold);
    META_FIELD("DownshiftThreshold", DownshiftThreshold);
    MetaClass::DeclareNamedTypedField("GearRatios", offsetof(MetaThis, GearRatios), &gearTable);
    MetaClass::DeclareNamedTypedField("UpshiftRPM", offsetof(MetaThis, UpshiftRPM), &gearTable);
    MetaClass::DeclareNamedTypedField("DownshiftRPM", offsetof(MetaThis, DownshiftRPM), &gearTable);
    META_FIELD("ManualNumGears", ManualNumGears);
    MetaClass::DeclareNamedTypedField("ManualGearRatios", offsetof(MetaThis, ManualGearRatios), &gearTable);
    META_FIELD("DownshiftBias", DownshiftBias);
}

void mmTransmission::DeclareFields() { MetaData::DeclareFields(); }

// game.asm 139902-140145. SetCurrentGear and drive mode are shared
// with input/replay handling in the manager unit.
mmTransmission::mmTransmission()
    : CarSim {}, IsAutomatic(true), Clutch(1.0f), NumGears(6),
      GearRatios {-10.f, 14.f, 10.f, 8.f, 6.5f, 4.f, 0.f, 0.f},
      ManualNumGears {}, DownshiftBias(1.55f), InPark(false)
{
    SetCurrentGear(2);
    std::fill_n(UpshiftRPM, 8, 6000.f);
    std::fill_n(DownshiftRPM, 8, 2000.f);
    TimeInGear = 0.4f;
}

void mmTransmission::Init(mmCarSim* car)
{
    CarSim = car;
    if (!ManualNumGears)
    {
        std::copy_n(GearRatios, 8, ManualGearRatios);
        ManualNumGears = NumGears;
    }
}

void mmTransmission::Reset()
{
    asNode::Reset();
    SetCurrentGear(2);
    Clutch = 1;
    TimeInGear = 0;
}

i32 mmTransmission::Upshift()
{
    if (IsAutomatic || CurrentGear == ManualNumGears - 1)
        return CurrentGear;
    return SetCurrentGear(CurrentGear + 1);
}

i32 mmTransmission::Downshift()
{
    if (IsAutomatic || CurrentGear <= 0)
        return CurrentGear;
    return SetCurrentGear(CurrentGear - 1);
}

void mmTransmission::Update()
{
    if (CarSim->Car->IsDrivingDisabled())
        return;
    if (IsAutomatic == 1 && CurrentGear > 1 && TimeInGear > GearChangeDelay)
    {
        const auto& engine = CarSim->Engine;
        const auto gear = CurrentGear;
        ArAssert(gear < 8, "Gear outside transmission RPM table");
        if (engine.RPM > UpshiftRPM[gear] && gear != NumGears - 1 && !GearChanged)
            SetCurrentGear(gear + 1);
        else if (gear != 2 && !GearChanged &&
                 (engine.RPM < DownshiftRPM[gear] ||
                  (engine.Throttle > 0.8 && double(DownshiftBias) * DownshiftRPM[gear] > engine.RPM)))
            SetCurrentGear(gear - 1);
    }
    TimeInGear += Sim()->GetUpdateDelta();
    asNode::Update();
}

void mmTransmission::CopyTrans()
{
    ArAssert(NumGears >= 0 && NumGears <= 8, "Transmission gear count out of range");
    ManualNumGears = NumGears;
    std::copy_n(GearRatios, NumGears, ManualGearRatios);
    CarSim->Save();
}
"""


_DAMAGE = r"""
// game.asm 140965-140990, 142855-143001, 143260-143298, 143472-143510.
void ARTS_FASTCALL mmCarModel::FromMatrix(const Matrix34& transform)
{
    CarSim->LCS.World = transform;
}

Matrix34& ARTS_FASTCALL mmCarModel::ToMatrix(Matrix34&)
{
    return CarSim->LCS.World;
}

Vector3& ARTS_FASTCALL mmCarModel::GetPos()
{
    return CarSim->LCS.World.m3;
}

mmPhysEntity* mmCarModel::GetEntity()
{
    return Entity;
}

mmPhysEntity* mmCarModel::AttachEntity()
{
    return Entity;
}

Vector3 mmCarModel::GetVelocity()
{
    return CarSim->ICS.LinearVelocity;
}

void mmCarModel::Activate()
{
    SetFlags(INST_FLAG_ACTIVE);
    CarFlags |= CAR_FLAG_ACTIVE;
}

void mmCarModel::Deactivate()
{
    if (CarSim->IsPlayer())
        CarFlags &= ~CAR_FLAG_ACTIVE;
    else
        ClearFlags(INST_FLAG_ACTIVE);
}

void mmCarModel::DashActivated()
{
    SetFlags(INST_FLAG_ACTIVE);
    CarFlags &= ~CAR_FLAG_ACTIVE;
}

void mmCarModel::DashDeactivated()
{
    CarFlags |= CAR_FLAG_ACTIVE;
}

void mmCarModel::InitDamage()
{
    DamageHigh.Init(GetMeshSet(INST_LOD_HIGH, 0));
    DamageMedium.Init(GetMeshSet(INST_LOD_MED, 0));
}

void mmCarModel::ApplyDamage(Vector3& position, f32 radiusSquared)
{
    DamageHigh.Apply(position, radiusSquared);
    DamageMedium.Apply(position, radiusSquared);
}

void mmCarModel::ClearDamage(b32 damaged)
{
    DamageHigh.Reset(damaged);
    DamageMedium.Reset(damaged);
    const u32 visible = CarFlags >> 9;
    for (i32 i = 0; i < 6; ++i)
    {
        if (!(visible & (1u << i)) && Bangers[i])
        {
            Bangers[i]->Detach();
            Bangers[i] = nullptr;
        }
    }
    CarFlags |= CAR_FLAG_FL_WHEEL | CAR_FLAG_FR_WHEEL | CAR_FLAG_BL_WHEEL | CAR_FLAG_BR_WHEEL |
        CAR_FLAG_L_FENDER | CAR_FLAG_R_FENDER;
    CarSim->FrontLeft.ActivateNode();
    CarSim->FrontRight.ActivateNode();
    CarSim->BackLeft.ActivateNode();
    CarSim->BackRight.ActivateNode();
    CarSim->FrontLeft.RotationSpeed = CarSim->FrontRight.RotationSpeed = 0;
    CarSim->BackLeft.RotationSpeed = CarSim->BackRight.RotationSpeed = 0;
    CarSim->Exploded = 0;
    CarSim->RestoreImpactParams();
}

void mmCarModel::Reset()
{
    field_50 = 0;
    ClearDamage(false);
}

// game.asm 322788-323283. Each instance owns its surface lookup. The
// shared mesh's texture indices remain unchanged when replacing damage.
mmDamage::mmDamage() = default;

mmDamage::~mmDamage()
{
    delete[] surfaces_;
}

namespace {
std::string damageTextureName(const char* name)
{
    std::string result(name);
    if (result.find("_DMG") != std::string::npos)
        result.resize(result.size() - 4);
    else
        result += "_DMG";
    return result;
}

bool insideDamageRadius(const Vector3& point, const Vector3& center, f32 radiusSquared)
{
    const double x = double(point.x) - center.x;
    const double y = double(point.y) - center.y;
    const double z = double(point.z) - center.z;
    return y * f32(y) + z * z + x * f32(x) < radiusSquared;
}
}

void mmDamage::Init(agiMeshSet* mesh)
{
    ArAssert(mesh, "S");
    ArAssert(mesh->TextureCount < sizeof(remap_), "S->TextureCount < sizeof(Remap)");
    mesh_ = mesh;
    remap_[0] = 0;
    for (i32 i = 1; i <= mesh->TextureCount; ++i)
    {
        remap_[i] = static_cast<i8>(i);
        const auto* texture = mesh->Textures[0][i];
        if (!texture)
            break;
        const char* name = texture->Tex.Name;
        const auto counterpart = damageTextureName(name);
        const auto mask = std::strstr(name, "_DMG") ? 0x80 : 0;
        remap_[i] = static_cast<i8>(i | mask);
        for (i32 j = 1; j <= mesh->TextureCount; ++j)
        {
            const auto* other = mesh->Textures[0][j];
            ArAssert(other, "T");
            if (counterpart == other->Tex.Name)
            {
                remap_[i] = static_cast<i8>(j | mask);
                break;
            }
        }
    }
    auto surfaces = std::make_unique<u8[]>(mesh->SurfaceCount);
    if (mesh->SurfaceCount)
        std::memcpy(surfaces.get(), mesh->TextureIndices, mesh->SurfaceCount);
    delete[] surfaces_;
    surfaces_ = surfaces.release();
    Reset(false);
}

void mmDamage::Reset(i32 damaged)
{
    for (u32 i = 0; i < mesh_->SurfaceCount; ++i)
    {
        const auto index = surfaces_[i];
        ArAssert(index <= mesh_->TextureCount, "Surface texture outside damage table");
        const auto mapped = static_cast<u8>(remap_[index]);
        if (bool(mapped & 0x80) != bool(damaged))
            surfaces_[i] = mapped & 0x7f;
    }
}

void mmDamage::Apply(Vector3& position, f32 radiusSquared)
{
    ArAssert(mesh_->IndicesCount % 4 == 0 && (mesh_->IndicesCount >> 2) <= mesh_->SurfaceCount,
        "Invalid damage surface index count");
    for (u32 i = 0; i < mesh_->IndicesCount; i += 4)
    {
        auto& texture = surfaces_[i >> 2];
        ArAssert(texture <= mesh_->TextureCount, "Surface texture outside damage table");
        const auto mapped = static_cast<u8>(remap_[texture]);
        if (!texture || (mapped & 0x80))
            continue;
        const auto* indices = mesh_->SurfaceIndices + i;
        const i32 count = indices[3] ? 4 : 3;
        for (i32 j = 0; j < count; ++j)
        {
            if (insideDamageRadius(mesh_->Vertices[mesh_->VertexIndices[indices[j]]], position, radiusSquared))
            {
                texture = mapped & 0x7f;
                break;
            }
        }
        ArAssert(texture > 0 && texture <= mesh_->TextureCount,
            "Surfaces[i>>2] > 0 && Surfaces[i>>2] <= S->TextureCount");
    }
}
"""

