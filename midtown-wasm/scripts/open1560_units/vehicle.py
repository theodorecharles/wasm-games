"""Open1560 vehicle construction, registration, wheel friction and drawing."""

from hashlib import sha256

if __package__:
    from . import mesh, rotate
else:
    import mesh, rotate


def _metadata(text):
    old = "    ARTS_IMPORT MetaClass* GetClass() override;"
    if text.count(old) != 1:
        raise ValueError("Unexpected vehicle metadata declaration")
    return text.replace(old, "    VIRTUAL_META_DECLARE;")


def _gyro(text):
    old = "    u8 gap20[0x14];"
    if text.count(old) != 1:
        raise ValueError("Unexpected VehGyro layout")
    return _metadata(text).replace(old, """    mmCarSim* CarSim;
    f32 WeebleTorque;
    f32 WeebleY;
    f32 Steer;
    f32 field_30;""").replace("class VehGyro final", "class mmCarSim;\n\nclass VehGyro final")


def _remapping(text):
    if text.count("static const char* EggPlayerVehicles[14]") != 1 or text.count("i32 EggNameIndex(") != 1:
        raise ValueError("Unexpected vehicle remap tables")
    return text + _REMAP


def _drivetrain(text):
    old = "    u8 gap20[0x28];"
    if text.count(old) != 1:
        raise ValueError("Unexpected drivetrain layout")
    return _metadata(text).replace(old, """    mmCarSim* CarSim;
    mmEngine* Engine;
    mmTransmission* Trans;
    i32 NumWheels;
    mmWheel* Wheels[4];
    f32 DynamicCoeff;
    f32 StaticCoeff;""").replace("class mmCarSim;", "class mmCarSim;\nclass mmEngine;\nclass mmTransmission;")


def _force(text):
    old = "    u8 gap20[0xC];"
    if text.count(old) != 1:
        raise ValueError("Unexpected force layout")
    return text.replace(old, """    f32 Drag;
    f32 Downforce;
    mmCarSim* CarSim;""").replace("class mmForce final", "class mmCarSim;\n\nclass mmForce final")


def _road_feedback(text):
    old = "    u8 gap20[0x24];"
    if text.count(old) != 1:
        raise ValueError("Unexpected road feedback layout")
    return text.replace(old, """    AudSound* Sound {};
    i32 HasSound {};
    f32 Period {1};
    f32 Gain {1};
    f32 Elapsed {};
    f32 MinFrequency {1};
    f32 MaxFrequency {20};
    f32 PreviousPeriod {-1};
    f32 PreviousGain {-1};""").replace("class mmCarRoadFF final", "class AudSound;\n\nclass mmCarRoadFF final")


PORTS = {
    "mmcar/roadff.h": ("619e025d36a455d5e8e5ea3529a120c83afdc9cb0d2fa206f81ceb92299f36a3", _road_feedback),
    "mmcar/drivetrain.h": ("929105a7de8e7d495a25892e48d227548fe65f56924a971a857e816b22119451", _drivetrain),
    "mmcar/force.h": ("0eaf61a1adb269223dd403d2ac37f2aeff21834b6bce59cea15b3cc6cdbb541d", _force),
    "mmcar/car.cpp": ("52f0ac23c7ad0bc773374e0cae66c329833d90ef8b9213e41b13e643fe680776", _remapping),
    "mmcar/carsim.h": ("3a157b86a179c77195c05e71df08659a9fd12c6d7b37595041d7355ce452de52", _metadata),
    "mmcar/wheel.h": ("787e55997948fdbf4788cb5f5540a189341c707733fb216a41b36c3578f709ed", _metadata),
    "mmcar/engine.h": ("16225913a3b054680ab5163fcad792975b204a1b3c026c6f0f70092b9a7ee7ad", _metadata),
    "mmcar/gyro.h": ("be67a5f2ffe10324fdc54cf2718d3517419a32969d8579e15345913012d93d9e", _gyro),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 vehicle assembly")
    # Exact lookup for RotateToAbs when the original fast math mode is enabled.
    start = assembly.index("\n?asintable@@3PAMA ") + len("\n?asintable@@3PAMA ")
    table = assembly[start:assembly.index("\n\n", start)].splitlines()
    if len(table) != 4097 or table[-1].strip() != "dd 204 dup (03FC90FDBr)":
        raise ValueError("Unexpected Open1560 vehicle angle table")
    angles = [rotate._float(row.split()[1]) for row in table[:-1]]
    angles.extend([rotate._float("03FC90FDBr")] * 204)
    # Sphere mapping shares the exact CV, CT and mesh index mapping logic.
    helpers, marker, _ = mesh._PASS.partition("template<bool SW, bool UV, bool CPV, bool Dynamic>")
    if not marker:
        raise ValueError("Unexpected mesh pass layout")
    helpers = helpers[:helpers.index("struct MeshPassData")] + helpers[helpers.index("struct MeshMapping"):]
    return (_SOURCE.replace("@ANGLES@", rotate._rows(angles, 8)) +
            mesh._CLIP_TYPES + helpers + _SPHERE)


_REMAP = r"""
// game.asm 143832-144093. The two name tables are local to mmcar/car.cpp.
#include "mmcityinfo/playerdata.h"

char* mmCar::VehNameRemap(char* name, i32 type)
{
    if ((Model.CarFlags & (CAR_FLAG_TRAILER | CAR_FLAG_6_WHEELS | CAR_FLAG_FENDERS)) ||
        MMSTATE.NetworkStatus || MMSTATE.GameMode != mmGameMode::Cruise)
        return name;

    char* player = MMCURRPLAYER.GetName();
    char* network = MMCURRPLAYER.GetNetName();
    if (!player || !network)
        return name;
    if (!std::strcmp(network, "mmloaf"))
    {
        if (!std::strcmp(name, "vpcaddie") && type == CAR_TYPE_PLAYER)
        {
            if (!std::strcmp(player, "TaxiDriver") || !std::strcmp(player, "ryanc"))
                return const_cast<char*>("vataxicheck");
            if (!std::strcmp(player, "Cabbie") || !std::strcmp(player, "santi"))
                return const_cast<char*>("vataxi");
        }
        if (!std::strcmp(name, "vpmustang99"))
        {
            const bool angel = !std::strcmp(player, "DiegoAngel") || !std::strcmp(player, "eduardo");
            const bool black = !std::strcmp(player, "clint") || !std::strcmp(player, "dave");
            if (type == CAR_TYPE_PLAYER && angel)
                return const_cast<char*>("valimoangel");
            if (type == CAR_TYPE_PLAYER && black)
                return const_cast<char*>("valimoblack");
            if (type == CAR_TYPE_POLICE && (angel || black))
                return const_cast<char*>("vavan");
        }
        return name;
    }

    if (type == CAR_TYPE_PLAYER)
    {
        const auto index = EggNameIndex(player);
        if (index != -1 && !std::strcmp(name, EggPlayerVehicles[index]))
            return const_cast<char*>(EggPlayerNames[index]);
    }
    if (type == CAR_TYPE_POLICE)
    {
        const auto index = EggNameIndex(network);
        if (index != -1)
            return const_cast<char*>(EggPlayerNames[index]);
    }
    return name;
}
"""


_SOURCE = r"""// Generated from the supplied GPL-3.0 Open1560 source.
#include "agi/dlptmpl.h"
#include "agi/getdlp.h"
#include "agi/pipeline.h"
#include "agi/rsys.h"
#include "agi/texdef.h"
#include "agi/viewport.h"
#include "agiworld/meshset.h"
#include "agiworld/meshrend.h"
#include "agiworld/packnorm.h"
#include "agiworld/quality.h"
#include "agiworld/texsheet.h"
#include "agiworld/texsort.h"
#include "data7/utimer.h"
#include "memory/alloca.h"
#include "arts7/camera.h"
#include "arts7/sim.h"
#include "agiworld/meshlight.h"
#include "dyna7/gfx.h"
#include "data7/metadefine.h"
#include "midtown.h"
#include "mmbangers/data.h"
#include "mmcar/car.h"
#include "mmcar/networkcaraudio.h"
#include "mmcar/opponentcaraudio.h"
#include "mmcar/playercaraudio.h"
#include "mmcar/policecaraudio.h"
#include "mmcar/roadff.h"
#include "mmaudio/sound.h"
#include "mmcar/trailer.h"
#include "mmcity/cullcity.h"
#include "mmcityinfo/state.h"
#include "mmcityinfo/vehlist.h"
#include "mminput/input.h"
#include "mmphysics/joint3dof.h"
#include "mmphysics/phys.h"
#include "vector7/algmath.h"
#include "vector7/const.h"
#include "vector7/trigmath.h"
#include "vector7/randmath.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <string>

static_assert(sizeof(void*) == 4 && sizeof(Vector3) == 12);
static_assert(offsetof(mmWheel, UnkFriction2) - offsetof(mmWheel, OptimumSlipPercent) == 0x20);
static_assert(offsetof(VehGyro, field_30) - offsetof(VehGyro, CarSim) == 0x10);
static_assert(offsetof(mmCarSim, POVCamHeadlightOffset) - offsetof(mmCarSim, SpinThreshold) == 0x38);

i32 IsPlayerAutoCam {};


// game.asm 156644-156710. Preserve the f32 spills used by the x87
// calculation. The larger root is the transition to sliding friction.
void mmWheel::ComputeConstants()
{
    const double peak = double(StaticFric) * FricMultiplier;
    const double slip = OptimumSlipPercent;
    const f32 quadratic = f32(f32(peak) / (slip * slip));
    const f32 linear = f32(2.0 * peak / slip);
    const double sliding = double(SlidingFric) * FricMultiplier;
    const double root = std::sqrt(double(linear) * linear - 4.0 * sliding * quadratic);
    const f32 denominator = -2.0f * quadratic;
    const double first = (root - linear) / denominator;
    const f32 second = f32((-double(linear) - f32(root)) / denominator);
    UnkFriction1 = quadratic;
    UnkFriction2 = first > second ? f32(first) : second;
}

void mmWheel::AfterLoad()
{
    ComputeConstants();
}

// game.asm 156561-156641. Set the identity multiplier before deriving
// coefficients so the calculation never reads an uninitialized float.
mmWheel::mmWheel()
{
    Flags = 0;
    ICS = nullptr;
    Phys = nullptr;
    dword1E4 = 0;
    LatSlipPercent = 199999;
    Spring = RubberSpring = 40000;
    Damping = 4000;
    SteeringRatio = SuspensionBlend = .5f;
    StaticFriction = 1;
    RenderableSuspensionLimit = SuspensionLimit = .1f;
    dword168 = 0;
    RubberDamp = 2000;
    RubberSpringLat = RubberDampLat = 0;
    OptimumSlipPercent = .14f;
    StaticFric = .8f;
    SlidingFric = .4f;
    FricMultiplier = SteerMultiplier = 1;
    ComputeConstants();
    Radius = .3f;
    Width = .1f;
    Center = {};
    MaybeGrip = Rotation = Steering = 0;
    BrakingInput = SteeringInput = 0;
    dword244 = 0;
    Bound = nullptr;
    TireResistance = RotationSpeed = 0;
    BumpHeight = 0;
    dword1C0 = 0;
    CurrentTireDispLong = CurrentTireDispLat = Suspension = 0;
    FullUpdated = 0;
    Wobble = PtxCount = ParticleCount = 0;
    HitPoly = nullptr;
    BrakeRatio = .85f;
    BumpWidth = 2.5f;
    OtherNormalLoad = .25f;
}

// game.asm 155464-155563.
mmEngine::mmEngine()
    : GCL(.1f), HPScale(1), PullUpModifier(f32((std::sqrt(5.0) + 1.0) * .5)),
      BreakDownModifier(f32((std::sqrt(5.0) - 1.0) * .5)), PrevGearRPM(0), GearChangeTime(0),
      ChangingGear(0), Throttle(0), field_60(1),
      RotationSpeed(0), RPM(0), Horsepower(370), Torque(0)
{}

void mmEngine::Init(mmCarSim* car)
{
    Reset();
    CarSim = car;
    Trans = &car->Trans;
    EngineMass = f32(car->ICS.Mass * 0.0102);
}

void mmEngine::AfterLoad()
{
    ComputeConstants();
}

void mmEngine::ComputeConstants()
{
    const double maxSpeed = MaxRPM * double(2.f * ARTS_PI) / 60.0;
    const f32 optSpeed = f32(OptRPM * double(2.f * ARTS_PI) / 60.0);
    const double gap = maxSpeed - optSpeed;
    MaxRotationSpeed = f32(maxSpeed);
    OptRotationSpeed = optSpeed;
    TorqueDropoff = f32(1.0 / (gap * gap));
    MaxTorque = f32(double(HPScale) * MaxHorsePower * 746.0 / (double(optSpeed) * optSpeed * optSpeed));
}

VehGyro::VehGyro()
    : CarSim(nullptr), WeebleTorque(0), WeebleY(.99f), Steer(0), field_30(1)
{}

// game.asm 134972-135319. Embedded node constructors execute in field
// order. Only the links below are part of the vehicle update chain.
mmCarSim::mmCarSim()
{
    field_1828 = 0;
    SpinState = 0;
    HandBrake = SpinStartTimer = SpinEndTimer = field_1F2C = field_1F30 = 0;
    field_1864 = field_1868 = field_186C = field_1870 = field_1874 = 0;
    field_1860 = 1;
    HornPlaying = 0;
    PlayerCarAudio = nullptr;
    OpponentCarAudio = nullptr;
    PoliceCarAudio = nullptr;
    NetworkCarAudio = nullptr;
    CurrentDamage = 0;
    MaxDamage = MaxDamageScaled = 1000000;
    MedDamage = MedDamageScaled = 500000;
    EnableDamage = 1;
    RealDrivetrainType = DrivetrainType = DriverType = 0;
    Realism = nullptr;
    field_17E8 = 0;
    Steering = Brakes = 0;
    field_1800 = 0;
    NumWheels = 4;
    ResetRotation = 0;
    Vector3 origin {};
    SetResetPos(origin);
    ICS.State = ICS_STATE_OFF;
    AddChild(&Engine);
    AddChild(&Trans);
    AddChild(&ICS);
    AddChild(&Stuck);
    Stuck.Init(this);
    AddChild(&Splash);
    Splash.DeactivateNode();
    ICS.AddChild(&LCS);
    LCS.AddChild(&FrontAxle);
    LCS.AddChild(&BackAxle);
    RedistHeight = 1;
    RedistLongRatio = .5f;
    for (auto* wheel : {&FrontLeft, &FrontRight, &BackLeft, &BackRight})
    {
        wheel->StaticFric = 1.2f;
        wheel->SlidingFric = .9f;
    }
    LCS.AddChild(&Gyro);
    Gyro.Steer = 6;
    LCS.AddChild(&AeroCollide);
    AeroCollide.SetName("collide");
    LCS.AddChild(&Force);
    HasCollided = 0;
    TBWidth = Gain = 1;
    TBHeight = .1f;
    field_1840 = 0;
    field_1850 = field_184C = 0;
    CarRoadFF = nullptr;
    field_1F28 = .07f;
    field_840 = 0;
    field_844 = 1;
    field_848 = field_84C = .05f;
    field_850 = 10;
    field_854 = 80;
    EnableFF = 0;

    static char smoke[] = "fxpt8";
    static char explosion[] = "explosion";
    SmokeParticles.Init(32, 2, 2, 4, agiMeshSet::DefaultQuad);
    SmokeParticles.SetTexture(smoke);
    GrassParticles.Init(32, 2, 2, 4, agiMeshSet::DefaultQuad);
    if (!GrassTex)
        GrassTex = GetPackedTexture("fxpt5"_xconst, 0).release();
    GrassParticles.SetTexture(GrassTex);
    ExplosionParticles.Init(32, 8, 8, 4, agiMeshSet::DefaultQuad);
    ExplosionParticles.SetTexture(explosion);
    ExplosionParticles.SetBirthRule(&ExplosionRule);
    Exploded = 0;
    SmokePtx = .8f;
    ExhaustSmokeOffset = {.66f, 3.98f, .93f};
    ExhaustParticleMultiplier = 1.35f;
    EnableExhaust = 0;
    CarFrictionHandling = LongSlideMultiplier = 1;
    SlipPercentThresh = .5f;
    SteerMultiplier = 1;
    FrontDriftFricMultiplier = .98f;
    BackDriftFricMultiplier = .97f;
    FrontSpinFricMultiplier = 1;
    BackSpinFricMultiplier = .2f;
    BrakeFrontFricMultiplier = 1.1f;
    BrakeBackFricMultiplier = .9f;
    FrontFriction = BackFriction = field_1F90 = 1;
    DriftThreshold = .6f;
    SpinThreshold = .9f;
    SpinStartTime = .25f;
    SpinEndTime = .35f;
    SpinStart = .9f;
    SpinStop = 1.2f;
    SpinSight = 0;
    SpinFromMax = .3f;
    SpinFromMin = 0;
    SpinToMax = 1;
    SpinToMin = .6f;
    Damage = 0;
    DashCamHeadlightOffset = POVCamHeadlightOffset = {};
}

void mmCarSim::AddPlayerSpecifics()
{
    EnableFF = true;
    if (GameInput())
    {
        CarRoadFF = new mmCarRoadFF;
        AddChild(CarRoadFF);
    }
}

// game.asm 143513-143829, including the inactive trailer used by ReInit.
void mmCar::Init(aconst char* input, i32 type, i32 variant)
{
    auto* info = VehList()->GetVehicleInfo(input);
    if (!info)
    {
        Errorf("This vehicle does not exist");
        return;
    }
    TranslateFlags(info->Flags);
    auto* name = VehNameRemap(const_cast<char*>(input), type);
    Sim.Init(name, this, type);
    Model.Init(name, this, variant);
    static char skid[] = "skid";
    static char shard[] = "shard";
    FLSkid.Init(skid, 64, &Sim.FrontLeft);
    FRSkid.Init(skid, 64, &Sim.FrontRight);
    BLSkid.Init(skid, 64, &Sim.BackLeft);
    BRSkid.Init(skid, 64, &Sim.BackRight);
    Shards.Init(shard, 64, &Sim);
    auto* city = CullCity();
    city->ObjectsChain.Parent(&Model, city->GetHitId(Model.GetPos()));

    Vector3 trailerPos {};
    const Vector3 hitch {0, .7f, 3};
    const char* tractor = Model.HasTrailer() ? name : "vpsemi";
    std::string templateName = std::string(tractor) + "_trailer";
    auto* dlp = GetDLPTemplate(templateName.data());
    if (dlp)
        dlp->GetCentroid(trailerPos, "TRAILER_H"_xconst);
    TrailerJoint = new Joint3Dof;
    Trailer = new mmTrailer;
    Trailer->Init(Model.HasTrailer() ? name : "vpsemi"_xconst, &Sim, trailerPos);
    trailerPos.y += Sim.LCS.Matrix.m3.y;
    TrailerJoint->Init();
    TrailerJoint->InitJoint3Dof(&Sim.ICS, hitch, &Trailer->ICS, hitch - trailerPos);
    const Matrix34 rest {{1, 0, 0}, {0, 0, -1}, {0, 1, 0}, {}};
    TrailerJoint->SetRestOrientMat(rest, rest);
    TrailerJoint->SetRollLimit(-.3f, .3f, 0);
    TrailerJoint->SetLeanLimit(.3f, 0);
    TrailerJoint->SetFrictionLean(2, .9f, 2);
    TrailerJoint->SetFrictionRoll(2, .1f, 2);
    if (dlp)
        dlp->Release();
    city = CullCity();
    city->ObjectsChain.Parent(&Trailer->Inst, city->GetHitId(Trailer->Inst.GetPos()));
    if (Model.HasTrailer())
    {
        Trailer->Activate();
        TrailerJoined = true;
        TrailerJoint->UnbreakJoint();
        Sim.EnableExhaust = true;
    }
    else
    {
        TrailerJoined = false;
        Trailer->Deactivate();
        TrailerJoint->BreakJoint();
        CullCity()->ObjectsChain.Unparent(&Trailer->Inst);
    }
}

namespace {
bool interiorView(bool player, i32 camera, bool dash, bool xcam, bool automatic)
{
    return player && (camera == 1 || dash) && !xcam && !automatic;
}
}

void ARTS_FASTCALL mmCarModel::DrawGlow()
{
    if (interiorView(CarSim->IsPlayer(), MMSTATE.CameraIndex, MMSTATE.DashView, MMSTATE.XcamView, IsPlayerAutoCam))
        return;
    if (auto* mesh = GetMeshSet(INST_LOD_HIGH, 2))
    {
        Matrix34 world = CarSim->LCS.World;
        Viewport()->SetWorld(world);
        mesh->Draw(MESH_DRAW_CLIP);
    }
}

void ARTS_FASTCALL mmCarModel::DrawShadow()
{
    if (!MMSTATE.DashView && interiorView(CarSim->IsPlayer(), MMSTATE.CameraIndex, false, MMSTATE.XcamView, IsPlayerAutoCam))
        return;
    DrawDropShadow(INST_LOD_HIGH, 1, CarSim->LCS.World);
}

META_DEFINE_CHILD("mmWheel", mmWheel, asLinearCS)
{
    META_FIELD("Spring", Spring);
    META_FIELD("Damping", Damping);
    META_FIELD("SteeringRatio", SteeringRatio);
    META_FIELD("SuspensionBlend", SuspensionBlend);
    META_FIELD("BrakeRatio", BrakeRatio);
    META_FIELD("StaticFriction", StaticFriction);
    META_FIELD("SuspensionLimit", SuspensionLimit);
    META_FIELD("RenderableSuspensionLimit", RenderableSuspensionLimit);
    META_FIELD("RubberSpring", RubberSpring);
    META_FIELD("RubberDamp", RubberDamp);
    META_FIELD("OptimumSlipPercent", OptimumSlipPercent);
    META_FIELD("StaticFric", StaticFric);
    META_FIELD("SlidingFric", SlidingFric);
    META_FIELD("RubberSpringLat", RubberSpringLat);
    META_FIELD("RubberDampLat", RubberDampLat);
}
void mmWheel::DeclareFields() { MetaData::DeclareFields(); }

META_DEFINE_CHILD("mmEngine", mmEngine, asNode)
{
    META_FIELD("MaxHorsePower", MaxHorsePower);
    META_FIELD("OptRPM", OptRPM);
    META_FIELD("MaxRPM", MaxRPM);
    META_FIELD("GCL", GCL);
}
void mmEngine::DeclareFields() { MetaData::DeclareFields(); }

META_DEFINE_CHILD("VehGyro", VehGyro, asNode)
{
    META_FIELD("WeebleTorque", WeebleTorque);
    META_FIELD("WeebleY", WeebleY);
    META_FIELD("Steer", Steer);
}
void VehGyro::DeclareFields() { MetaData::DeclareFields(); }

META_DEFINE_CHILD("mmCarSim", mmCarSim, asNode)
{
    META_FIELD("Mass", Mass);
    META_FIELD("InertiaBox", InertiaBox);
    META_FIELD("BodyCG", BodyCG);
    META_FIELD("Drag", Drag);
    META_FIELD("Downforce", Downforce);
    META_FIELD("BoundFriction", BoundFriction);
    META_FIELD("BoundElasticity", BoundElasticity);
    META_FIELD("DriftTorque", DriftTorque);
    META_FIELD("DrivetrainType", DrivetrainType);
    META_FIELD("CarFrictionHandling", CarFrictionHandling);
    META_FIELD("MaxDamage", MaxDamage);
    META_FIELD("MedDamage", MedDamage);
    META_FIELD("RedistHeight", RedistHeight);
    META_FIELD("RedistLongRatio", RedistLongRatio);
    META_FIELD("SlipPercentThresh", SlipPercentThresh);
    META_FIELD("Engine", Engine);
    META_FIELD("Trans", Trans);
    META_FIELD("AeroCollide", AeroCollide);
    META_FIELD("FrontLeft", FrontLeft);
    META_FIELD("BackLeft", BackLeft);
    META_FIELD("DamageSmokeOffset", DamageSmokeOffset);
    META_FIELD("AsphaltRule", AsphaltRule);
    META_FIELD("OffroadRule", OffroadRule);
    META_FIELD("SnowRule", SnowRule);
    META_FIELD("SlushRule", SlushRule);
    META_FIELD("SmokeRule", SmokeRule);
    META_FIELD("DriftThreshold", DriftThreshold);
    META_FIELD("SpinThreshold", SpinThreshold);
    META_FIELD("BrakeFrontFricMultiplier", BrakeFrontFricMultiplier);
    META_FIELD("BrakeBackFricMultiplier", BrakeBackFricMultiplier);
    META_FIELD("SteerMultiplier", SteerMultiplier);
    META_FIELD("SpinStart", SpinStart);
    META_FIELD("SpinStop", SpinStop);
    META_FIELD("SpinStartTime", SpinStartTime);
    META_FIELD("SpinEndTime", SpinEndTime);
    META_FIELD("SpinFromMax", SpinFromMax);
    META_FIELD("SpinFromMin", SpinFromMin);
    META_FIELD("SpinToMin", SpinToMin);
    META_FIELD("SpinToMax", SpinToMax);
    META_FIELD("FrontDriftFricMultiplier", FrontDriftFricMultiplier);
    META_FIELD("BackDriftFricMultiplier", BackDriftFricMultiplier);
    META_FIELD("FrontSpinFricMultiplier", FrontSpinFricMultiplier);
    META_FIELD("BackSpinFricMultiplier", BackSpinFricMultiplier);
    META_FIELD("LongSlideMultiplier", LongSlideMultiplier);
    META_FIELD("DashCamHeadlightOffset", DashCamHeadlightOffset);
    META_FIELD("POVCamHeadlightOffset", POVCamHeadlightOffset);
}
void mmCarSim::DeclareFields() { MetaData::DeclareFields(); }


// game.asm 143004-143256, matching the body and accessory slots in Draw.
void mmCarModel::Init(aconst char* name, mmCar* car, i32 variant)
{
    Entity = car;
    CarSim = &car->Sim;
    WHL0_Entry = i16(BangerDataMgr()->AddBangerDataEntry(name, "WHL0"_xconst));
    if (CarFlags & CAR_FLAG_FENDERS)
        FNDR0_Entry = i16(BangerDataMgr()->AddBangerDataEntry(name, "FNDR0"_xconst));
    PaintJobIndex = variant;
    const i32 paint = i32(u32(MESH_SET_KEEP_LOADED) << (u32(variant) & 31));
    constexpr i32 base = MESH_SET_UV | MESH_SET_NORMAL | MESH_SET_CPV;
    constexpr i32 part = base | MESH_SET_NO_BOUND;
    constexpr i32 breakable = base | MESH_SET_BREAKABLE;
    InitMeshes(name, base | MESH_SET_KEEP_LOADED | paint, "BODY"_xconst, nullptr);
    InitDamage();
    AddMeshes(name, part, "SHADOW"_xconst, nullptr);
    AddMeshes(name, part, "HLIGHT"_xconst, nullptr);
    auto* body = GetMeshSet(INST_LOD_HIGH, 0);
    auto* light = GetMeshSet(INST_LOD_HIGH, 2);
    if (body && light && ShowLights && body->Radius < light->Radius)
    {
        body->Radius = light->Radius;
        body->RadiusSqr = light->RadiusSqr;
    }
    for (auto* tag : {"TLIGHT"_xconst, "SLIGHT0"_xconst, "SLIGHT1"_xconst})
        AddMeshes(name, part, tag, nullptr);
    AddMeshes(name, breakable, "WHL0"_xconst, &CarSim->FrontLeft.Center);
    AddMeshes(name, part, "WHL1"_xconst, &CarSim->FrontRight.Center);
    const bool six = (CarFlags & CAR_FLAG_6_WHEELS) != 0;
    AddMeshes(name, part, "WHL2"_xconst, six ? &CarSim->WHL2_Pos : &CarSim->BackLeft.Center);
    AddMeshes(name, part, "WHL3"_xconst, six ? &CarSim->WHL3_Pos : &CarSim->BackRight.Center);
    AddMeshes(name, part, "WHL4"_xconst, nullptr);
    AddMeshes(name, part, "WHL5"_xconst, nullptr);
    AddMeshes(name, part, "AXLE0"_xconst, &CarSim->FrontAxle.Center);
    AddMeshes(name, part, "AXLE1"_xconst, &CarSim->BackAxle.Center);
    AddMeshes(name, breakable | paint, "FNDR0"_xconst, &CarSim->FrontLeft.Center);
    AddMeshes(name, part | paint, "FNDR1"_xconst, &CarSim->FrontRight.Center);
    for (auto* tag : {"REDLIGHT"_xconst, "BLUELIGHT"_xconst, "REDCONE"_xconst, "BLUECONE"_xconst,
                      "RLIGHT"_xconst, "BLIGHT"_xconst})
        AddMeshes(name, part, tag, nullptr);
}

// game.asm 159518-159595 and 160138-160150.
mmDrivetrain::mmDrivetrain()
    : CarSim(nullptr), Engine(nullptr), Trans(nullptr), NumWheels(0), Wheels {},
      DynamicCoeff(2000), StaticCoeff(2400)
{}

void mmDrivetrain::Init(mmCarSim* car)
{
    CarSim = car;
    DynamicCoeff = 2 * car->ICS.Mass;
    StaticCoeff = f32(2.4 * car->ICS.Mass);
}

void mmDrivetrain::Attach()
{
    Engine = &CarSim->Engine;
    Trans = &CarSim->Trans;
}

void mmDrivetrain::Detach()
{
    Engine = nullptr;
    Trans = nullptr;
}

i32 mmDrivetrain::AddWheel(mmWheel* wheel)
{
    if (u32(NumWheels) >= ARTS_SIZE(Wheels))
    {
        Errorf("Too many wheels");
        return 0;
    }
    Wheels[NumWheels++] = wheel;
    return 1;
}

META_DEFINE_CHILD("mmDrivetrain", mmDrivetrain, asNode)
{
    META_FIELD("dyn_coeff", DynamicCoeff);
    META_FIELD("stat_coeff", StaticCoeff);
}
void mmDrivetrain::DeclareFields() { MetaData::DeclareFields(); }

// game.asm 136545-136724. The third drivetrain is connected to the
// engine. Free wheels each have their own otherwise detached drivetrain.
void mmCarSim::ConfigureDrivetrain()
{
    if (DrivetrainType == 2)
    {
        LCS.AddChild(&DriveTrain3);
        for (auto* w : {&FrontLeft, &FrontRight, &BackLeft, &BackRight})
            DriveTrain3.AddChild(w);
        for (auto* w : {&FrontLeft, &FrontRight, &BackLeft, &BackRight})
        {
            DriveTrain3.AddWheel(w);
            w->Flags |= 4;
        }
    }
    else if (DrivetrainType == 0 || DrivetrainType == 1)
    {
        const bool front = DrivetrainType == 1;
        auto* left = front ? &FrontLeft : &BackLeft;
        auto* right = front ? &FrontRight : &BackRight;
        auto* freeLeft = front ? &BackLeft : &FrontLeft;
        auto* freeRight = front ? &BackRight : &FrontRight;
        LCS.AddChild(&DriveTrain1);
        LCS.AddChild(&DriveTrain2);
        LCS.AddChild(&DriveTrain3);
        DriveTrain1.AddChild(freeLeft);
        DriveTrain2.AddChild(freeRight);
        DriveTrain3.AddChild(left);
        DriveTrain3.AddChild(right);
        DriveTrain1.AddWheel(freeLeft);
        DriveTrain2.AddWheel(freeRight);
        DriveTrain3.AddWheel(left);
        DriveTrain3.AddWheel(right);
        left->Flags |= 4;
        right->Flags |= 4;
    }
    RealDrivetrainType = DrivetrainType;
}

mmStuck::mmStuck()
    : State(CAR_NOT_STUCK), Impacted(false), StuckTime(0), TimeThresh(.3f), PosThresh(1.25f),
      MoveThresh(1.75f), PosThreshSqr(PosThresh * PosThresh), MoveThreshSqr(MoveThresh * MoveThresh),
      RotAmount(1)
{}

mmShock::mmShock()
{
    static_assert(sizeof(gap88) == 16);
    std::memset(gap88 + 12, 0, 4);
}

void mmShock::Update()
{
    asLinearCS::Update();
}

// game.asm 155082-155335.
i32 mmStuck::Pegged()
{
    const auto& engine = CarSim->Engine;
    return engine.Throttle > engine.field_60 * .75 && std::abs(CarSim->Steering) > .5f &&
        CarSim->Trans.GetCurrentGear() != -1;
}

void mmStuck::Update()
{
    if (ICS->Constraints & ICS_CONSTRAIN_RY)
        return;
    auto& matrix = ICS->Matrix;
    if (LastPosition.Dist2(matrix.m3) > MoveThreshSqr)
        State = CAR_NOT_STUCK;
    if (Impacted)
    {
        if (State == CAR_NOT_STUCK)
        {
            LastPosition = matrix.m3;
            StuckTime = 0;
            State = CAR_MAYBE_STUCK;
        }
        Impacted = false;
    }
    if (State == CAR_MAYBE_STUCK)
    {
        StuckTime += Sim()->GetUpdateDelta();
        const auto delta = LastPosition - matrix.m3;
        if (delta.x * delta.x + delta.z * delta.z < PosThreshSqr && StuckTime >= TimeThresh && Pegged())
            State = CAR_STUCK;
    }
    else if (State == CAR_STUCK)
    {
        if (!Pegged())
        {
            State = CAR_NOT_STUCK;
            return;
        }
        const auto steer = CarSim->Steering;
        const auto sign = steer < 0 ? -1 : 1;
        matrix.Rotate(YAXIS, -sign * (std::abs(steer) + 1) * RotAmount * Sim()->GetUpdateDelta());
    }
}

mmForce::mmForce() : CarSim(nullptr) {}

// game.asm 160798-160964.
f32 YDownForceMinHeight = 30;
f32 YDownForceMaxHeight = 50;
f32 YDownForceMin = 60;
f32 YDownForceMax = 90;

namespace
{
Vector3 vehicleForce(f32 speed, const Vector3& velocity, const Vector3& up, f32 drag, f32 downforce)
{
    const double square = double(speed) * speed;
    Vector3 force {};
    if (speed > .001)
        force = velocity * f32(1.0 / speed) * f32(-drag * square);
    return force - up * f32(square * downforce);
}

f32 heightDownforce(f32 y)
{
    // Continue the slope above MaxHeight as in the original.
    return YDownForceMin + (y - YDownForceMinHeight) / (YDownForceMaxHeight - YDownForceMinHeight)
        * (YDownForceMax - YDownForceMin);
}
}

void mmForce::Update()
{
    auto& ics = CarSim->ICS;
    ics.ApplyForce(vehicleForce(CarSim->Speed, ics.LinearVelocity, ics.Matrix.m1, Drag, Downforce));
    ics.AngularMomentum.y *= 1 - Sim()->GetUpdateDelta();
    if (CHICAGO && ics.Matrix.m3.y > YDownForceMinHeight)
        ics.ApplyForce(YAXIS * (-heightDownforce(ics.Matrix.m3.y) * ics.Mass));
    asNode::Update();
}

mmSplash::mmSplash()
{
    // SplashCB in this revision has no side effects (161203-161208).
    Reset();
}

f32 mmWheel::PtxMaxSkidCount = 1;

// game.asm 158875-158910 and 136870-136942.
void mmWheel::CopyVars(mmWheel* source)
{
    Spring = source->Spring;
    Damping = source->Damping;
    SteeringRatio = source->SteeringRatio;
    BrakeRatio = source->BrakeRatio;
    StaticFriction = source->StaticFriction;
    SuspensionLimit = source->SuspensionLimit;
    SuspensionBlend = source->SuspensionBlend;
    BumpWidth = source->BumpWidth;
    BumpHeight = source->BumpHeight;
    RubberSpring = source->RubberSpring;
    RubberDamp = source->RubberDamp;
    OptimumSlipPercent = source->OptimumSlipPercent;
    StaticFric = source->StaticFric;
    SlidingFric = source->SlidingFric;
    ComputeConstants();
}

void mmCarSim::AfterLoad()
{
    ICS.SetMass(InertiaBox.x, InertiaBox.y, InertiaBox.z, Mass);
    ICS.Elasticity = BoundElasticity;
    ICS.Friction = BoundFriction;
    LCS.Matrix.m3 = BodyCG;
    FrontRight.CopyVars(&FrontLeft);
    BackRight.CopyVars(&BackLeft);
    Force.Drag = Drag;
    Force.Downforce = Downforce;
    Gyro.Steer = DriftTorque;
    std::memcpy(&Gyro.WeebleTorque, &field_1828, sizeof(field_1828));
}

void mmCarSim::BeforeSave()
{
    Mass = ICS.Mass;
    BoundElasticity = ICS.Elasticity;
    BoundFriction = ICS.Friction;
    Drag = Force.Drag;
    Downforce = Force.Downforce;
    BodyCG = LCS.Matrix.m3;
    DriftTorque = Gyro.Steer;
    std::memcpy(&field_1828, &Gyro.WeebleTorque, sizeof(field_1828));
}

// game.asm 134934-134969. Adapter below has the exact asBound callback
// signature required for a WebAssembly indirect call.
void IMPACTCB(mmCarSim* sim, asBound* other, mmIntersection* hit, Vector3* velocity, f32 energy, Vector3* impulse)
{
    const i32 audioId = other ? other->AudioId : 0;
    sim->Stuck.Impact();
    sim->HasCollided = 1;
    sim->AeroCollide.ActivateNode();
    sim->Car->Impact(hit, velocity, energy, audioId, impulse);
}


// game.asm 161218-161560. The original populates a regular 4x4x4 grid.
// Preserve the three RNG calls per sample, even though the grid overwrites
// the random direction before the next sample.
void mmSplash::Init(asInertialCS* body, Vector3 low, Vector3 high)
{
    ICS = body;
    const Vector3 delta = high - low;
    for (i32 x = 0; x < 4; ++x)
        for (i32 y = 0; y < 4; ++y)
            for (i32 z = 0; z < 4; ++z)
            {
                const Vector3 direction {frand() - .5f, frand() - .5f, frand() - .5f};
                Samples[x][y][z] = direction * direction.InvMag();
                constexpr double scale = double(1.f / 3.f);
                Samples[x][y][z] = {f32(low.x + x * double(delta.x) * scale),
                    f32(low.y + y * double(delta.y) * scale), f32(low.z + z * double(delta.z) * scale)};
            }
}

void mmSplash::Activate(f32 height)
{
    WaterLevel = height;
    ActivateNode();
}

void mmSplash::Update()
{
    const auto lift = ICS->Mass * Buoyancy;
    for (const auto& plane : Samples)
        for (const auto& row : plane)
            for (const auto& position : row)
            {
                Vector3 point;
                point.Dot(position, ICS->World);
                if (point.y > WaterLevel)
                    continue;
                const auto velocity = ICS->LinearVelocity + (ICS->AngularVelocity % (point - ICS->World.m3));
                const auto drag = Vector3 {velocity.x - 1.f, velocity.y, velocity.z} * Damp * ICS->Mass;
                ICS->ApplyForce({-drag.x, lift - drag.y, -drag.z}, point);
            }
    if (Buoyancy > .4f)
        Buoyancy = f32(std::clamp(double(Buoyancy) - Sim()->GetUpdateDelta() * .03,
            double(.4f), double(.7f)));
}

// game.asm 156718-156838. Use the original DLP coordinates in vehicle
// space, and balance the lookup even when the wheel is reinitialized.
void mmWheel::Init(char* name, char* part, Vector3 offset, asInertialCS* body,
                   i32 count, mmBoundTemplate* bound, i32 flags)
{
    NumWheels = count;
    Flags |= flags;
    ICS = body;
    if (auto* dlp = GetDLPTemplate(name))
    {
        Vector3 low {}, high {};
        dlp->GetCentroid(Center, part);
        dlp->BoundBox(low, high, part);
        Radius = f32(std::abs(double(high.y) - low.y) * .5);
        Width = high.x - low.x;
        dlp->Release();
    }
    Center -= offset;
    Bound = bound;
    NormalLoad = f32(-double(PHYS.GetGravity()) * ICS->Mass / NumWheels);
    if (RubberSpringLat == 0)
        RubberSpringLat = RubberSpring;
    if (RubberDampLat == 0)
        RubberDampLat = RubberDamp;
}

// game.asm 135716-136182. Keep all original per-driver service calls
// external and use a correctly typed impact callback for the web target.
void mmCarSim::Init(char* name, mmCar* owner, i32 type)
{
    static f32 aiRealism {};
    Car = owner;
    Model = &owner->Model;
    Realism = &MMSTATE.PhysicsRealism;
    if (type == CAR_TYPE_OPPONENT || type == CAR_TYPE_POLICE)
    {
        SetName((std::string(name) + (type == CAR_TYPE_OPPONENT ? "_opp" : "_cop")).c_str());
        Realism = &aiRealism;
    }
    else
        SetName(name);
    Load();
    ConfigureDrivetrain();
    BoundElasticity = ICS.Elasticity = .3f;
    BoundFriction = ICS.Friction = .2f;
    if (Model->CarFlags & CAR_FLAG_LARGE)
        Stuck.DeactivateNode();
    DriverType = type;
    Engine.GCL = .25f;
    InitPtx();
    UpdateICSParams();
    ICS.Gravity = {0, PHYS.GetGravity(), 0};
    ICS.LimitAngVelocity = true;
    ICS.MaxAngVelocity = 4 * ARTS_PI;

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

    if (type == CAR_TYPE_PLAYER && !PlayerCarAudio)
        PlayerCarAudio = new mmPlayerCarAudio(this);
    if (type == CAR_TYPE_NETOBJECT && !NetworkCarAudio)
        NetworkCarAudio = new mmNetworkCarAudio(this);
    if (type == CAR_TYPE_OPPONENT && !OpponentCarAudio)
        OpponentCarAudio = new mmOpponentCarAudio(this);
    if (type == CAR_TYPE_POLICE && !PoliceCarAudio)
        PoliceCarAudio = new mmPoliceCarAudio(this, .95f);
    if (GameInput()->DoingFF() && EnableFF)
        CarRoadFF->AssignProperties(1, 0);
    const double medium = double(MaxDamage) * .33f;
    MedDamage = f32(medium);
    MaxDamageScaled = GlobalDamageScale * MaxDamage;
    MedDamageScaled = f32(GlobalDamageScale * medium);
    Reset();
}


// game.asm 137079-137700. Factor the timing and wheel loads out so
// each transition can be verified independently of the frame scheduler.
f32 MetricFactor = 0x1.1e361p+1f;
f32 WeatherFriction = 1;
Vector3 PlayerPos {};

namespace {
struct AxleGrip
{
    f32 front, rear;
};

AxleGrip updateGrip(mmCarSim& car, f32 dt)
{
    AxleGrip grip {1, 1};
    if (car.Brakes > .8)
        grip = {car.BrakeFrontFricMultiplier, car.BrakeBackFricMultiplier};
    if (car.HandBrake > .8)
        grip.rear *= car.BrakeBackFricMultiplier;
    car.field_1F2C = car.field_1F30 - car.Steering;
    if (car.SpinStartTimer > car.SpinStartTime)
        car.SpinStartTimer = 0;
    const f32 steer = std::abs(car.Steering);
    const f32 sign = car.Steering < 0 ? -1.f : 1.f;
    if (steer >= car.SpinFromMin && steer <= car.SpinFromMax &&
        (sign != car.SpinSight || !car.SpinStartTimer))
    {
        car.SpinStartTimer = dt;
        car.SpinSight = -sign;
    }
    else if (steer >= car.SpinToMin && steer <= car.SpinToMax && sign == car.SpinSight &&
             car.SpinStartTimer < car.SpinStartTime && car.SpinStartTimer != 0)
    {
        car.SpinState = 2;
        car.SpinEndTimer = dt;
    }
    if (car.SpinEndTimer >= car.SpinEndTime)
    {
        car.SpinState = 0;
        car.SpinEndTimer = 0;
    }
    if (car.SpinStartTimer)
        car.SpinStartTimer += dt;
    if (car.SpinEndTimer)
        car.SpinEndTimer += dt;
    if (car.SpinState == 2)
    {
        grip.front *= car.FrontSpinFricMultiplier;
        grip.rear *= car.BackSpinFricMultiplier;
    }
    else if (steer >= car.DriftThreshold)
    {
        grip.front *= car.FrontDriftFricMultiplier;
        grip.rear *= car.BackDriftFricMultiplier;
    }
    return grip;
}

void redistributeLoad(mmCarSim& car)
{
    const auto& fl = car.FrontLeft;
    const auto& fr = car.FrontRight;
    const auto& bl = car.BackLeft;
    const auto& br = car.BackRight;
    const f32 weight = -car.ICS.Gravity.y * car.ICS.Mass;
    const double lateral = double(fr.TireGripLat) + br.TireGripLat + bl.TireGripLat + fl.TireGripLat;
    const f32 longitudinal = f32(double(fr.TireGripLong) + fl.TireGripLong + br.TireGripLong + bl.TireGripLong);
    car.field_858 = f32(lateral);
    car.field_85C = longitudinal;
    const f32 rear = std::clamp(f32(double(car.RedistHeight) / car.Dimensions.z *
        (longitudinal / double(weight)) + car.RedistLongRatio), 0.f, 1.f);
    const f32 front = 1.f - rear;
    const double left = std::clamp(lateral / weight * (double(car.RedistHeight) / car.Dimensions.x) + .5, 0., 1.);
    const double right = 1. - left;
    car.FrontLeft.OtherNormalLoad = f32(left * front * weight);
    car.FrontRight.OtherNormalLoad = f32(right * front * weight);
    car.BackLeft.OtherNormalLoad = f32(left * rear * weight);
    car.BackRight.OtherNormalLoad = f32(right * rear * weight);
}
}

void mmCarSim::Update()
{
    Model->Sparks.Update();
    const auto grip = updateGrip(*this, Sim()->GetUpdateDelta());
    if (grip.front != FrontFriction)
    {
        FrontLeft.SetFricMultiplier(grip.front);
        FrontRight.SetFricMultiplier(grip.front);
    }
    if (grip.rear != BackFriction)
    {
        BackLeft.SetFricMultiplier(grip.rear);
        BackRight.SetFricMultiplier(grip.rear);
    }
    BackLeft.SetSteerMultiplier(1);
    BackRight.SetSteerMultiplier(1);
    FrontFriction = grip.front;
    BackFriction = grip.rear;
    field_1F90 = 1;
    field_1F30 = Steering;

    Speed = ICS.FrameVelocity.Mag();
    SpeedMPH = Speed * MetricFactor;
    Trans.InPark = Trans.IsAutomatic == 1 && Engine.Throttle == 0 && Speed < .5f && Brakes <= .5f;
    if (Trans.InPark)
        Brakes = .5f;
    if (!Trans.IsAutomatic && Trans.GetCurrentGear() == 0)
        Brakes = std::max(Brakes, .05f);
    FrontLeft.SetInputs(Steering, FrontLeft.BrakeRatio * Brakes);
    FrontRight.SetInputs(Steering, FrontRight.BrakeRatio * Brakes);
    BackLeft.SetInputs(-Steering, BackLeft.BrakeRatio * Brakes);
    BackRight.SetInputs(-Steering, BackRight.BrakeRatio * Brakes);
    if (HandBrake > 0)
    {
        BackLeft.SetInputs(-Steering, HandBrake);
        BackRight.SetInputs(-Steering, HandBrake);
    }
    FrontRight.CopyVars(&FrontLeft);
    BackRight.CopyVars(&BackLeft);
    redistributeLoad(*this);
    if (OnGround())
        Gyro.ActivateNode();
    else
        Gyro.DeactivateNode();
    if (Sim()->IsFullUpdate() && EnableDamage)
        UpdateDamage();
    if (ICS.Matrix.m1.y >= 0 && CurrentDamage <= MaxDamageScaled)
        RestoreImpactParams();
    else
        SetHackedImpactParams();
    asNode::Update();
    HasCollided = 0;
    AeroCollide.DeactivateNode();
    CurrentLOD = 0;

    if (PlayerCarAudio)
        PlayerCarAudio->Update(Trans.GetCurrentGear(), Engine.RPM, Speed,
            FrontLeft.BrakingInput > .5 || FrontRight.BrakingInput > .5);
    if (Sim()->IsFullUpdate())
    {
        if (EnableExhaust)
            UpdateExhaust();
        if (MMSTATE.TimeOfDay == mmTimeOfDay::Night && DriverType != CAR_TYPE_POLICE)
            agiDeclareCone(CullCity()->Camera->GetCameraMatrix()->m3, ICS.World.m3, ICS.World.m2, .7f, 50, ColWhite, 0);
        WeatherFriction = CullCity()->WeatherFriction;
        if (EnableFF && GameInput()->DoingFF())
            UpdateFF();
    }
    if (Model->HasTrailer())
    {
        Car->Trailer->Update();
        Car->TrailerJoint->Update();
    }
    PlayerPos = ICS.Matrix.m3;
}


// game.asm 137705-138088.
static_assert(offsetof(mmCarSim, SmokeRule) - offsetof(mmCarSim, SlushRule) == 3 * sizeof(asBirthRule));
static_assert(offsetof(mmWheel, RotationSpeed) - offsetof(mmWheel, Wobble) == 0x44);

namespace
{
f32 scaledLevel(f32 value, f32 low, f32 high)
{
    if (low == high)
        return value > low ? 1.f : 0.f;
    const auto fraction = (double(value) - low) / (double(high) - low);
    return fraction > 0 ? f32(std::min(fraction, 1.0)) : 0;
}

i32 advanceParticles(f32& fraction, double rate)
{
    const double count = fraction + rate;
    const auto whole = i32(count);
    fraction = f32(count - whole);
    return whole;
}

i32 smokeTexture(f32 level)
{
    constexpr i32 frames[] {-1, 1, 0, 3, 2};
    return frames[i32(std::ceil(level * 4))];
}

void updateWobble(mmCarSim& car, f32 delta)
{
    const auto speed = std::abs(car.FrontLeft.RotationSpeed);
    const double amount = car.Damage * (1.0 - std::min(1.0, double(speed) * delta * .63661975f));
    car.FrontLeft.Wobble = car.BackLeft.Wobble = f32(amount * .05f);
    car.FrontRight.Wobble = car.BackRight.Wobble = f32(amount * .35f);
}
}

void mmCarSim::Explode()
{
    if (Exploded)
        return;
    Exploded = 1;
    CurrentDamage = MaxDamageScaled * 1.5f;
    Vector3 position = ICS.Matrix.m3;
    position.y += Dimensions.y * .75f;
    Model->EjectWheels(0x7E00);
    Car->Shards.EmitAllShards(position, Speed);
    ExplosionRule.Position = position;
    ExplosionParticles.Blast(20, &ExplosionRule);
    Model->DamageHigh.Reset(1);
    Model->DamageMedium.Reset(1);
}

void mmCarSim::UpdateExhaust()
{
    const auto rate = scaledLevel(Engine.RPM, 2000, Engine.MaxRPM);
    auto position = ExhaustSmokeOffset;
    if (frand() > .5f)
        position.x = -position.x;
    // Exhaust uses the Slush rule in this revision.
    SlushRule.Position.Dot(position, ICS.Matrix);
    const auto count = advanceParticles(ExhaustParticles, double(ExhaustParticleMultiplier) * rate * ParticleMultiplier);
    if (count)
        SmokeParticles.Blast(count, &SlushRule);
}

void mmCarSim::UpdateDamage()
{
    Damage = scaledLevel(CurrentDamage, MedDamageScaled, MaxDamageScaled);
    const auto texture = smokeTexture(Damage);
    if (texture >= 0)
        SmokeRule.TexFrameStart = SmokeRule.TexFrameEnd = texture;
    auto offset = DamageSmokeOffset;
    if (IsPlayer() && (MMSTATE.CameraIndex == 1 || MMSTATE.DashView))
    {
        offset.x = f32(offset.x + .3 * Dimensions.x);
        if (frand() > .5f)
            offset.x = -offset.x;
    }
    SmokeRule.Position.Dot(offset, ICS.Matrix);
    const auto count = advanceParticles(SmokeParticleFraction, .8 * ParticleMultiplier);
    if (texture >= 0 && EnableSmoke)
        SmokeParticles.Blast(count, &SmokeRule);
    updateWobble(*this, Sim()->GetUpdateDelta());
    ExplosionRule.Position.Dot({0, Dimensions.y * 1.5f, Dimensions.z * -.25f}, ICS.Matrix);
}

// game.asm 138091-138307.
namespace
{
f32 springResponse(const mmCarSim& car)
{
    const auto& wheel = car.FrontLeft;
    if (std::abs(wheel.LatSlipPercent) >= car.field_848 || std::abs(wheel.LongSlipPercent) >= car.field_84C)
        return car.field_840;
    if (car.Speed > car.field_854)
        return car.field_844;
    if (car.Speed <= car.field_850)
        return car.field_840;
    return car.field_840 + (car.Speed - car.field_850) / (car.field_854 - car.field_850)
        * (car.field_844 - car.field_840);
}
}

void mmCarSim::UpdateFF()
{
    static f32 previousFriction, previousSpring;
    for (auto effect : {MM_FF_FRICTION, MM_FF_SPRING})
        if (!GameInput()->FFIsPlaying(effect))
            GameInput()->FFPlay(effect);
    if (FrontLeft.Friction != previousFriction)
    {
        GameInput()->FFSetValues(MM_FF_FRICTION, field_1F28 * FrontLeft.Friction, 0);
        previousFriction = FrontLeft.Friction;
    }
    if (Damage > 0)
    {
        if (OnGround())
            CarRoadFF->SetFGVals(Speed / (FrontLeft.Radius * 10), Damage * .4f, 0);
        else if (CarRoadFF->IsPlaying())
            CarRoadFF->Stop();
    }
    // The original comparison uses a zero-initialized speed slot with no writes.
    else if (field_184C != FrontLeft.BumpHeight || field_1850 != FrontLeft.BumpWidth || Speed != 0)
    {
        field_184C = FrontLeft.BumpHeight;
        field_1850 = FrontLeft.BumpWidth;
        field_1854 = FrontLeft.BumpDepth;
        if (field_184C != 0 && field_1850 >= .01 && Speed >= 1)
        {
            TB_Freq = Speed / field_1850;
            CarRoadFF->SetFGVals(TB_Freq, field_184C, field_1854);
        }
        else if (CarRoadFF->IsPlaying())
            CarRoadFF->Stop();
    }
    const auto spring = springResponse(*this);
    if (std::abs(double(previousSpring) - spring) > .01)
    {
        GameInput()->FFSetValues(MM_FF_SPRING, spring, 0);
        previousSpring = spring;
    }
}

// game.asm 161631-161964. Keep sound and controller calls in their original subsystems.
mmCarRoadFF::mmCarRoadFF() = default;

mmCarRoadFF::~mmCarRoadFF()
{
    delete Sound;
}

void mmCarRoadFF::AssignProperties(f32, i32 sound)
{
    HasSound = 0;
    if (sound)
    {
        if (!Sound)
            Sound = new AudSound(AudSound::Get2DFlags(), 1, -1);
        if (Sound->Load(sound, 0))
            HasSound = 1;
    }
    UpdateVals();
}

void mmCarRoadFF::SetFGVals(f32 frequency, f32 gain, f32)
{
    if (frequency < MinFrequency)
    {
        if (IsPlaying())
            Stop();
        return;
    }
    if (!IsPlaying())
        Start();
    Period = 1 / std::clamp(frequency, MinFrequency, MaxFrequency);
    Gain = std::clamp(gain, 0.f, 1.f);
    UpdateVals();
}

void mmCarRoadFF::Start()
{
    if (!Sim()->IsPaused())
        GameInput()->FFPlay(MM_FF_ROAD);
}

void mmCarRoadFF::Stop()
{
    GameInput()->FFStop(MM_FF_ROAD);
}

void mmCarRoadFF::Reset()
{
    Stop();
    Period = Gain = 1;
    PreviousPeriod = PreviousGain = -1;
    UpdateVals();
}

i32 mmCarRoadFF::IsPlaying()
{
    return GameInput()->FFIsPlaying(MM_FF_ROAD);
}

void mmCarRoadFF::Update()
{
    if (IsPlaying() && HasSound == 1)
    {
        Elapsed += Sim()->GetUpdateDelta();
        if (Elapsed > Period)
        {
            Elapsed = 0;
            Sound->PlayOnce(-1, -1);
        }
    }
}

void mmCarRoadFF::UpdateVals()
{
    if (Period != PreviousPeriod || Gain != PreviousGain)
    {
        GameInput()->FFSetValues(MM_FF_ROAD, Period, Gain);
        PreviousPeriod = Period;
        PreviousGain = Gain;
    }
}

// game.asm 155566-155857.
f32 mmEngine::CalcTorqueAtFullThrottle()
{
    const double speed = RotationSpeed;
    const double optimum = OptRotationSpeed;
    if (speed > MaxRotationSpeed && speed > optimum)
        return 0;
    double torque = (PullUpModifier * optimum - speed) * (BreakDownModifier * optimum + speed);
    if (speed > optimum)
        torque *= (MaxRotationSpeed + speed - 2 * optimum) * (MaxRotationSpeed - speed) * TorqueDropoff;
    return f32(torque * MaxTorque);
}

f32 mmEngine::CalcTorqueAtZeroThrottle()
{
    return f32(double(HPScale) * MaxHorsePower * 746.0 / OptRotationSpeed *
        (160.0 - RotationSpeed) * .5 / (OptRotationSpeed - 160.0));
}

f32 mmEngine::CalcTorque(f32 throttle)
{
    const f32 idle = f32(CalcTorqueAtZeroThrottle() * (1.0 - throttle));
    return f32(double(CalcTorqueAtFullThrottle()) * throttle + idle);
}

void mmEngine::Update()
{
    if (Trans->GearChanged && !ChangingGear)
    {
        PrevGearRPM = RPM;
        GearChangeTime = GCL;
        ChangingGear = true;
    }
    Torque = CalcTorque(Throttle);
    if (MMSTATE.Difficulty == mmSkillLevel::Professional)
        Torque = f32(Torque * std::clamp(1.3 - CarSim->Damage, 0., 1.));
    ArAssert(u32(Trans->CurrentGear) < 8, "Gear outside transmission ratio table");
    const auto* ratios = Trans->IsAutomatic ? Trans->GearRatios : Trans->ManualGearRatios;
    if (ratios[Trans->CurrentGear] == 0)
    {
        CarSim->DriveTrain3.Detach();
        const auto speed = f32(RotationSpeed + Sim()->GetUpdateDelta() * (Torque / (CarSim->ICS.Mass * .001)));
        RotationSpeed = std::clamp(speed, 0.f, MaxRotationSpeed);
    }
    else
        CarSim->DriveTrain3.Attach();
    RPM = RotationSpeed * 0x1.3193d6p+3f;
    if (RotationSpeed < 0)
        Displayf("Negative RPM's on the engine!!!");
    if (GearChangeTime > 0)
    {
        RPM = f32(((double(GCL) - GearChangeTime) * RPM + double(PrevGearRPM) * GearChangeTime) / GCL);
        Torque = 0;
        GearChangeTime -= Sim()->GetUpdateDelta();
    }
    else
    {
        ChangingGear = false;
        Trans->GearChanged = false;
    }
    Horsepower = f32(double(RotationSpeed) * Torque * 0x1.5f6644p-10f);
    asNode::Update();
}

// game.asm 160359-160512.
void VehGyro::Update()
{
    auto& ics = CarSim->ICS;
    const auto& up = ics.Matrix.m1;
    if (Steer)
    {
        const auto& axis = ics.Matrix.m2;
        const auto& velocity = ics.LinearVelocity;
        const double speed = double(velocity.x) * axis.x + double(velocity.y) * axis.y +
            double(velocity.z) * axis.z;
        const auto amount = std::trunc(speed * std::abs(speed)) * field_30 * CarSim->Steering * Steer;
        ics.ApplyTorque({f32(amount * up.x), f32(amount * up.y), f32(amount * up.z)});
    }
    if (WeebleTorque && up.y < WeebleY)
    {
        const Vector3 correction = up % YAXIS;
        const auto direction = correction * correction.InvMag();
        ics.ApplyTorque(direction * f32(std::acos(double(up.y)) * WeebleTorque));
    }
    asNode::Update();
}

// game.asm 141471-142760. Indices correspond to the table in mmcar/carmodel.cpp.
i32 carTriCount {};

namespace {
i32 vehicleDetail(i32 requested, bool highQuality)
{
    return requested + (highQuality && requested < INST_LOD_HIGH);
}

f32 wheelShakeMix(f32 rotationSpeed, f32 delta)
{
    return f32(std::clamp((std::abs(double(rotationSpeed)) * delta - ARTS_PI * .5f) *
        0x1.45f306p-2f, 0.0, 1.0));
}

void queueVehicleParticles(asRenderWeb& web, mmCarSim& car)
{
    for (asParticles* particles : {&car.SmokeParticles, &car.ExplosionParticles, &car.GrassParticles})
        if (u32(web.PtxCount) < ARTS_SIZE(web.Particles))
            web.Particles[web.PtxCount++] = particles;
}

Matrix34 fenderFrame(const Matrix34& wheel, const Matrix34& body)
{
    Matrix34 local;
    local.Identity();
    local.m3 = wheel.m3;
    local.m0 = wheel.m0;
    local.m2.Cross(local.m0, local.m1);
    Matrix34 world;
    world.Dot(local, body);
    return world;
}

Matrix34 extraWheelFrame(const Matrix34& wheel, const Vector3& position, const Matrix34& body)
{
    Matrix34 local = wheel;
    local.m3 = position;
    local.m3.y = wheel.m3.y;
    Matrix34 world;
    world.Dot(local, body);
    return world;
}

struct DamageTextures
{
    agiMeshSet& mesh;
    u8* saved;
    DamageTextures(agiMeshSet& mesh, u8* texture) : mesh(mesh), saved(mesh.TextureIndices)
    {
        mesh.TextureIndices = texture;
    }
    ~DamageTextures() { mesh.TextureIndices = saved; }
};
}

void ARTS_FASTCALL mmCarModel::Draw(i32 lod)
{
    if (Sim()->IsDebugDrawEnabled())
    {
        mmInstance::Draw(lod);
        return;
    }
    auto& car = *CarSim;
    auto& city = *CullCity();
    if (car.IsPlayer() && city.RenderWeb.CurrentPass)
    {
        queueVehicleParticles(city.RenderWeb, car);
        return;
    }
    const u32 before = u32(agiPolySet::TriCount);
    auto* viewport = Viewport();
    const u32 flags = MESH_DRAW_VARIANT(u32(PaintJobIndex)) | MESH_DRAW_CLIP;

    auto draw = [&](i32 index) {
        if (auto* mesh = GetMeshSet(INST_LOD_HIGH, index))
            mesh->Draw(MESH_DRAW_CLIP);
    };
    auto drawFender = [&](i32 index, const mmWheel& wheel) {
        auto world = fenderFrame(wheel.Matrix, car.LCS.World);
        viewport->SetWorld(world);
        if (auto* mesh = GetMeshSet(INST_LOD_HIGH, index))
            mesh->DrawLitSph(DynamicLighter, city.SphereMap, flags);
    };
    auto drawWheel = [&](i32 index, u32 bit, Matrix34& world) {
        if (CarFlags & bit)
        {
            viewport->SetWorld(world);
            draw(index);
        }
    };
    auto drawFrontWheels = [&]() {
        drawWheel(6, CAR_FLAG_FL_WHEEL, car.FrontLeft.World);
        drawWheel(7, CAR_FLAG_FR_WHEEL, car.FrontRight.World);
    };

    if (!(CarFlags & CAR_FLAG_ACTIVE))
    {
        if ((CarFlags & CAR_FLAG_FENDERS) && car.IsPlayer() && MMSTATE.DashView && MMSTATE.HudmapMode != 2)
        {
            // The original dash pass tests the left flag for both fenders.
            if (CarFlags & CAR_FLAG_L_FENDER)
            {
                drawFender(14, car.FrontLeft);
                drawFender(15, car.FrontRight);
            }
            drawFrontWheels();
        }
        queueVehicleParticles(city.RenderWeb, car);
        return;
    }

    auto drawBody = [&](mmDamage& damage, bool exploded) {
        if (!damage.mesh_)
            return;
        DamageTextures swap(*damage.mesh_, damage.surfaces_);
        if (exploded)
            damage.mesh_->DrawColor(0xff808080, flags | MESH_DRAW_DYNTEX);
        else
            damage.mesh_->DrawLitSph(DynamicLighter, city.SphereMap, flags | MESH_DRAW_DYNTEX);
    };
    auto siren = [&]() {
        if (CarFlags & CAR_FLAG_SIREN_ON)
            draw(16 + (Sim()->IsPaused() ? 0 : i32(Sim()->GetElapsed() * 8) & 1));
    };

    lod = vehicleDetail(lod, (CarFlags & CAR_FLAG_HIGH_QUALITY) != 0);
    if (lod == INST_LOD_HIGH)
    {
        GetResidentMeshSet(INST_LOD_HIGH, 0, 0);
        Matrix34 world = car.LCS.World;
        if (car.OnGround() && !Sim()->IsPaused())
        {
            const auto mix = wheelShakeMix(car.FrontLeft.RotationSpeed, Sim()->GetUpdateDelta());
            world.Rotate(world.m2 + world.m0, f32((double(frand()) - .5) * car.Damage * mix * .06));
            const double amplitude = (CarFlags & CAR_FLAG_6_WHEELS) ? .01 : .03;
            world.Rotate(world.m2 + world.m0, f32(std::sin(double(car.FrontLeft.Rotation)) *
                car.Damage * (1.0 - mix) * amplitude));
        }
        viewport->SetWorld(world);
        if (CarFlags & CAR_FLAG_UNIMPL_DAMAGE)
            Errorf("This kind of damage is no longer implemented");
        else
            drawBody(DamageHigh, car.Exploded);
        siren();
        const bool braking = car.Brakes > .1f && !car.Trans.InPark;
        if (auto* tail = GetMeshSet(INST_LOD_HIGH, 3))
        {
            if (braking)
                tail->Draw(MESH_DRAW_CLIP);
            else if (ShowLights)
                tail->DrawColor(0xff808080, MESH_DRAW_CLIP);
        }
        if (car.Trans.GetCurrentGear() == -1 && !car.Trans.InPark)
            draw(20);
        if (braking)
            draw(21);
        drawFrontWheels();
        drawWheel(8, CAR_FLAG_BL_WHEEL, car.BackLeft.World);
        drawWheel(9, CAR_FLAG_BR_WHEEL, car.BackRight.World);
        if (CarFlags & CAR_FLAG_6_WHEELS)
        {
            auto left = extraWheelFrame(car.BackLeft.Matrix, car.WHL2_Pos, car.LCS.World);
            viewport->SetWorld(left);
            draw(8);
            auto right = extraWheelFrame(car.BackRight.Matrix, car.WHL3_Pos, car.LCS.World);
            viewport->SetWorld(right);
            draw(9);
        }
        if (CarFlags & CAR_FLAG_AXLES)
        {
            viewport->SetWorld(car.FrontAxle.World);
            draw(12);
            viewport->SetWorld(car.BackAxle.World);
            draw(13);
        }
        if (CarFlags & CAR_FLAG_FENDERS)
        {
            if (CarFlags & CAR_FLAG_L_FENDER)
                drawFender(14, car.FrontLeft);
            if (CarFlags & CAR_FLAG_R_FENDER)
                drawFender(15, car.FrontRight);
        }
        queueVehicleParticles(city.RenderWeb, car);
    }
    else if (auto* body = GetMeshSet(lod, 0))
    {
        viewport->SetWorld(car.LCS.World);
        if (lod == INST_LOD_MED)
            drawBody(DamageMedium, false);
        else
            body->DrawLitSph(DynamicLighter, city.SphereMap, flags);
        siren();
    }
    carTriCount = i32(u32(carTriCount) + u32(agiPolySet::TriCount) - before);
    if (Sparks.NumActive)
        Sparks.Draw();
    car.CurrentLOD = i16(lod + 1);
}

// game.asm 422802-423091. Only the basis changes. Rotation does not
// translate the matrix, even in either of the nearly parallel cases.
f32 asintable[4300] {
@ANGLES@
};

void Matrix34::RotateToAbs(const Vector3& from, const Vector3& to, f32 limit)
{
    auto dot = [](const Vector3& a, const Vector3& b) {
        return double(a.x) * b.x + double(a.y) * b.y + double(a.z) * b.z;
    };
    const double product = dot(from, from) * dot(to, to);
    const double inverse = MathSpeed ? invsqrtf_fast(f32(product)) : 1.0 / std::sqrt(product);
    if (!product || !inverse || !std::isfinite(inverse))
    {
        Warningf("Matrix34::RotateTo()- Magnitude=0");
        return;
    }
    const f32 cosine = f32(dot(from, to) * inverse);
    if (cosine > .999f || cosine < -.999f)
    {
        if (cosine < -.999f)
            Errorf("RotateToAbs - Bad inputs");
        m0 = {1, 0, 0};
        m1 = {0, 1, 0};
        m2 = {0, 0, 1};
        return;
    }
    f32 angle;
    if (MathSpeed)
    {
        const i32 index = i32(cosine * 4096);
        angle = index < 0 ? asintable[4096] + asintable[-index] : asintable[4096] - asintable[index];
    }
    else
        angle = f32(std::acos(double(cosine)));
    Vector3 axis;
    axis.Cross(from, to);
    ArbitraryRotation(axis, std::min(angle, limit));
}

void Matrix34::RotateTo(const Vector3& from, const Vector3& to, f32 limit)
{
    Matrix34 rotation;
    rotation.Identity();
    rotation.RotateToAbs(from, to, limit);
    Dot3x3(*this, rotation);
}

// game.asm 185000-185242. Extend the probe for cars above the ground.
// Never project onto water or a wall.
void mmInstance::DrawDropShadow(i32 lod, i32 index, const Matrix34& world)
{
    if (ChainId < 1)
        return;
    mmIntersection hit;
    if (Sim()->IsDebugDrawEnabled())
        return;
    auto* shadow = GetMeshSet(lod, index);
    if (!shadow)
        return;
    auto start = world.m3;
    auto end = world.m3;
    start.y += 1;
    end.y -= 1;
    hit.InitSegment(start, end, nullptr, 2, 0);
    if (!PHYS.Collide(&hit, PHYS_COLLIDE_ROOM, ChainId, 0))
    {
        end.y -= 5;
        hit.InitSegment(start, end, nullptr, 2, 0);
        if (!PHYS.Collide(&hit, PHYS_COLLIDE_ROOM, ChainId, 0))
            return;
    }
    if (CullCity()->IsPolyWater(hit.HitPoly) || hit.Normal.y < .7)
        return;

    Matrix34 transform = world;
    if (world.m1.y > 0)
        transform.RotateTo(world.m1, hit.Normal, ARTS_PI);
    else
    {
        transform.RotateTo(-world.m1, hit.Normal, ARTS_PI);
        transform.m1 = -transform.m1;
    }
    transform.m3 = hit.Position;
    Viewport()->SetWorld(transform);
    if (agiCurState.GetSoftwareRendering())
    {
        agiCurState.SetStippledAlpha(true);
        shadow->DrawColor(0x80ffffff, MESH_DRAW_CLIP);
        agiCurState.SetStippledAlpha(false);
    }
    else
        shadow->Draw(MESH_DRAW_CLIP);
}

// game.asm 324904-324991. Keep the mesh resident for both passes.
void agiMeshSet::DrawLitSph(agiMeshLighter lighter, agiTexDef* sphere, u32 flags)
{
    if (!LockIfResident())
    {
        PageIn();
        return;
    }
    if (Geometry(flags, Vertices, Planes) <= 0xff)
    {
        if (lighter)
        {
            auto* shaded = ARTS_ALLOCA(u32, AdjunctCount);
            {
                ARTS_UTIMED(agiLightTimer);
                lighter(codes, shaded, Colors, this);
            }
            FirstPass(shaded, TexCoords, 0);
        }
        else
            FirstPass(Colors, TexCoords, 0xffffffffu);
        if (SphMapColor)
            SphereMap(sphere, SphMapColor);
    }
    Unlock();
}

extern i32 CurrentMeshSetVariant;
extern i32 DynTexFlag;
"""


_SPHERE = r"""
// game.asm 333960-334805. Use per-adjunct normals at texture seams.
Vector2 sphereUV(const Vector3& point, const Vector3& normal, const Matrix34& modelView, const Matrix34& camera)
{
    Vector3 eye, facing, reflected;
    eye.Dot(point, modelView);
    eye *= eye.InvMag();
    facing.Dot3x3(normal, modelView);
    const double projection = 2.0 * (double(facing.x) * eye.x + double(facing.y) * eye.y + double(facing.z) * eye.z);
    const Vector3 ray {f32(eye.x - projection * facing.x), f32(eye.y - projection * facing.y),
        f32(eye.z - projection * facing.z)};
    reflected.Dot3x3(ray, camera);
    const double z = double(reflected.z) + 1.0;
    const f32 mag2 = f32(double(reflected.x) * reflected.x + double(reflected.y) * reflected.y + z * z);
    const f32 inverse = .5f * invsqrtf_fast(mag2);
    return inverse == 0 ? Vector2(.5f, .5f) :
        Vector2(.5f + reflected.x * inverse, .5f + reflected.y * inverse);
}

Vector3 sphereMix(const Vector3& a, const Vector3& b, const Vector3& c, const f32* weights)
{
    return a * weights[0] + (b * weights[1] + c * weights[2]);
}
}

void agiMeshSet::SphereMap(agiTexDef* sphere, u32 color)
{
    if (!agiRQ.SphMap || agiCurState.GetDrawMode() == agiDrawSolid || !Normals)
        return;
    ARTS_UTIMED(agiSecondPass);
    if (agiCurState.GetDrawMode() == agiDrawDepth)
        color = 0xff202020;
    const u32 size = std::min(AdjunctCount, 65536u);
    MeshMapping map {ARTS_ALLOCA(i16, std::max(size, 1u)), size};
    map.begin(true);
    const auto& view = ViewParams();
    auto normal = [&](u32 id) -> const Vector3& {
        ArAssert(id < size && Normals[id] < ARTS_SIZE(UnpackNormal), "Invalid sphere normal");
        return UnpackNormal[Normals[id]];
    };
    auto point = [&](u32 id) -> const Vector3& {
        ArAssert(id < size && VertexIndices[id] < VertexCount && VertexIndices[id] < 16384, "Invalid sphere vertex");
        return Vertices[VertexIndices[id]];
    };
    for (u32 slot = 0; slot <= TextureCount; ++slot)
    {
        map.begin(DynTexFlag != 0);
        if (slot && Textures && u32(CurrentMeshSetVariant) < VariationCount && Textures[CurrentMeshSetVariant])
        {
            const auto* material = Textures[CurrentMeshSetVariant][slot];
            if (material && (material->Tex.Props & agiTexProp::DullOrDamaged))
                continue;
        }
        if (vertCounts[slot])
        {
            auto* batch = agiTexSorter::GetEnv(sphere, vertCounts[slot], indexCounts[slot]);
            for (i32 f = firstFacet[slot]; f != -1; f = nextFacet[f])
            {
                ArAssert(u32(f) < SurfaceCount && u32(f) < 16384, "Invalid sphere face");
                auto* face = SurfaceIndices + f * 4;
                for (i32 k = 0; k < (face[3] ? 4 : 3); ++k)
                {
                    const auto id = face[k];
                    ArAssert(id < size, "Invalid sphere adjunct");
                    if (map.insert(id) < 0)
                        continue;
                    const auto uv = sphereUV(point(id), normal(id), view.ModelView, view.Camera);
                    const auto& p = out[VertexIndices[id]];
                    batch->Vert() = {p.x, p.y, p.z, p.w, color, 0xffffffffu, uv.x, uv.y};
                }
            }
            if (!map.next)
                Quitf("Bug?");
            for (i32 f = firstFacet[slot]; f != -1; f = nextFacet[f])
            {
                auto* face = SurfaceIndices + f * 4;
                const auto order = map.reversed(face);
                if (face[3])
                    batch->Quad(order.a, order.b, order.c, order.d);
                else
                    batch->Triangle(order.a, order.b, order.c);
            }
        }
        for (auto* poly = ClippedTextures[slot]; poly; poly = poly->Next)
        {
            const u32 n = poly->Count;
            ArAssert(n >= 3 && n <= 16 && poly->Index <= 4096 - n, "Invalid clipped sphere polygon");
            auto* batch = agiTexSorter::GetEnv(sphere, i32(n), 3 * (i32(n) - 2));
            const auto* tri = poly->Tri;
            for (u32 j = 0; j < n; ++j)
            {
                const auto& p = ClippedVerts[poly->Index + j];
                const auto position = sphereMix(point(tri[0]), point(tri[1]), point(tri[2]), p.map);
                const auto direction = sphereMix(normal(tri[0]), normal(tri[1]), normal(tri[2]), p.map);
                const auto uv = sphereUV(position, direction, view.ModelView, view.Camera);
                batch->Vert() = {p.x, p.y, p.z, p.w, color, 0xffffffffu, uv.x, uv.y};
            }
            for (i32 j = 2; j < i32(n); ++j)
                batch->Triangle(0, j, j - 1);
        }
    }
}

"""
