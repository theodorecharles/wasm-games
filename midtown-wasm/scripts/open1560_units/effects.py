"""Particle, skid, shard and animation support from the checked Open1560 sources."""
from hashlib import sha256
import re


SOURCES = ("mmeffects/birth.cpp", "mmeffects/linespark.cpp", "mmanim/AnimSpline.cpp",
           "mmanim/AnimMgr.cpp", "mmanim/AnimDOF.cpp", "mmanim/bridge.cpp")


def _birth(source):
    # The two particle record types are private to this translation unit.
    if source.count("check_size(asSparkInfo, 0x28);") != 1 or source.count("check_size(asSparkPos, 0x18);") != 1:
        raise ValueError("Unexpected Open1560 particle layout")
    return source + _INIT_SPARK


def _anim_excel(source):
    if source.count("    u8 gap4[0xC];") != 1:
        raise ValueError("Unexpected animation list layout")
    return source.replace("    u8 gap4[0xC];", """    i32 Count {};
    i32 Current {-1};
    char** Paths {};""")


def _anim_spline(source):
    if source.count("    u8 gap20[0x14];") != 1:
        raise ValueError("Unexpected animation spline layout")
    return source.replace("    u8 gap20[0x14];", """    class mmAnimPlane* Plane {};
    asNode* Boat {};
    class mmAnimTrain* Train {};
    Vector3* Points {};
    i32 PointCount {};""")


def _skid_layout(source):
    if source.count("    u8 gap14[0x34];") != 1:
        raise ValueError("Unexpected skid layout")
    return source.replace("    u8 gap14[0x34];", """    Vector3 Corners[4] {};
    i16 Variation {};""")


def _dof(source):
    if source.count("    i32 field_84;\n    i32 field_88;") != 1:
        raise ValueError("Unexpected moving part layout")
    return source.replace("    i32 field_84;\n    i32 field_88;", "    f32 DelayElapsed;\n    f32 Progress;")


def _moving_matrix(source):
    if source.count("    u8 gap30[0x4];") != 1:
        raise ValueError("Unexpected moving instance layout")
    return source.replace("    u8 gap30[0x4];", "    Matrix34* Transform {};")


PORTS = {
    "mmanim/AnimDOF.h": ("479e3b754ba131f18b75e9615fdc818b19bc078f9c59bc25525809db4ccad507", _dof),
    "mmbangers/dof.h": ("421e384f8a4bb4e3ab921b3cfdba0a95391f9fea1307734d7c8a1c1fdc4cf9b0", _moving_matrix),
    "mmcar/skid.h": ("4bb882586f98c96ee5eb7783b9e5d86b85a8a9b6ebf16e0d727b300a7020c94c", _skid_layout),
    "mmanim/Excel.h": ("f7d66b47995f782c10a29e12e5223b66f68b28a72bcf05e92a6ea6c1a8e91f0d", _anim_excel),
    "mmanim/AnimSpline.h": ("5e53150061c52c5e759944b65100db8d1f71ec7ceb9ac2dcd28ad0f7bbd55bca", _anim_spline),
    "mmeffects/ptx.cpp": ("fa843f395ca9fc0f5fa9e27e590ed6cc5e50a32b0dbd2af9454ec728d12e59a7", _birth),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 effects assembly")
    start = assembly.index("\n?BuiltinClut@asSparkLut@@0PAIA dd ")
    colors = re.findall(r"\bdd ([\dA-F]+)h", assembly[start:assembly.index("\n\n", start)])
    if len(colors) != 32:
        raise ValueError("Unexpected spark color table")
    table = ", ".join(f"0x{int(color, 16):08x}u" for color in colors)
    return _SPARKS.replace("@COLORS@", table) + _ROTATE + _SHARDS + _SKIDS + _EMIT + _TRACK + _ANIM + _BRIDGE + _MOTION


_INIT_SPARK = r'''
#include "vector7/randmath.h"

// game.asm 321322–321517. Vector variation consumes Y, X, Z in that order.
void asBirthRule::InitSpark(asSparkInfo* info, asSparkPos* pos)
{
    auto vary = [](f32 base, f32 span) {
        return f32(double(base) + (double(frand()) - 0.5) * span);
    };
    auto vector = [](const Vector3& base, const Vector3& span) {
        f32 y = (frand() - 0.5f) * span.y;
        f32 x = (frand() - 0.5f) * span.x;
        f32 z = (frand() - 0.5f) * span.z;
        return base + Vector3 {x, y, z};
    };
    auto delta = [](i32 base, i32 span) {
        const f32 offset = (frand() - 0.5f) * f32(span);
        return i8(static_cast<long long>(double(base) + offset));
    };
    info->Velocity = vector(Velocity, VelocityVar);
    info->Mass = 1.0f / vary(Mass, MassVar);
    info->Life = vary(Life, LifeVar);
    info->Drag = vary(Drag, DragVar);
    info->Damp = vary(Damp, DampVar);
    if (BirthFlags & kCycleFrames)
        pos->Frame = i8(TexFrameStart);
    else
    {
        const double start = f32(TexFrameStart);
        const double end = f32(double(TexFrameEnd) + 1.0);
        pos->Frame = i8(static_cast<long long>(start + frand() * (end - start)));
    }
    pos->Radius = vary(Radius, RadiusVar);
    pos->Position = vector(Position, PositionVar);
    pos->Color = 0xffffffffu;
    info->Gravity = Gravity;
    info->DRadius = vary(DRadius, DRadiusVar);
    info->DAlpha = delta(DAlpha, DAlphaVar);
    info->DRotation = delta(DRotation, DRotationVar);
    if (InitCallback)
        InitCallback(info, pos);
}
'''


_SPARKS = r'''// Generated from the pinned GPL-3.0 Open1560 procedures and tables.
#include "data7/hash.h"
#include "mmeffects/linespark.h"
#include "stream/stream.h"
#include "vector7/matrix34.h"
#include "vector7/randmath.h"
#include <cmath>
#include <limits>

static_assert(sizeof(asLineSparks) == 0x5c && sizeof(asSparkLut) == 12);

// game.asm 113682–113697 and 322234–322488.
void Vector3::Scale(const Vector3& vec, f32 scale)
{
    *this = vec * scale;
}

HashTable SLH {4, "SLH"};
u32 asSparkLut::BuiltinClut[32] {@COLORS@};

asSparkLut* GetSparkLut(aconst char* path)
{
    if (auto* cached = static_cast<asSparkLut*>(SLH.Access(path)))
        return cached;
    auto* lut = new asSparkLut;
    lut->Init(const_cast<char*>(path));
    SLH.Insert(path, lut);
    return lut;
}

namespace {
struct SparkImage
{
    i32 height, shift, count, stride;
};

bool sparkHeader(const u8* h, SparkImage& image, const char*& reason)
{
    reason = "%s: Invalid or unsupported Targa file.";
    if (h[0] || h[1] || h[2] != 2 || (h[16] != 24 && h[16] != 32))
        return false;
    const u32 width = h[12] + (u32(h[13]) << 8);
    const u32 height = h[14] + (u32(h[15]) << 8);
    if (!width || !height || (width & (width - 1)) || (height & (height - 1)))
    {
        reason = "%s: size is not power of two (doesn't have to be square though)";
        return false;
    }
    if (width * height > 256)
    {
        reason = "%s: can't have more than 256 pixels.";
        return false;
    }
    i32 shift = 0;
    while ((width << shift) < 256)
        ++shift;
    image = {i32(height), shift, i32(width * height), i32(h[16] / 8)};
    return true;
}

bool sparkPixels(const SparkImage& image, const u8* src, i32 bytes, u32* out)
{
    if (bytes != image.count * image.stride)
        return false;
    for (i32 i = 0; i < image.count; ++i, src += image.stride)
        out[i] = src[0] | (u32(src[1]) << 8) | (u32(src[2]) << 16) |
                 (u32(image.stride == 3 ? 255 : src[3]) << 24);
    return true;
}
} // namespace

void asSparkLut::Init(char* path)
{
    auto file = arts_fopen(path, "r");
    Colors = BuiltinClut;
    RowShift = 5;
    Height = 4;
    if (!file)
        return;
    u8 header[18], pixels[256 * 4];
    SparkImage image;
    const char* reason = "%s: Invalid or unsupported Targa file.";
    if (file->Read(header, 18) != 18 || !sparkHeader(header, image, reason))
    {
        Errorf(reason, path);
        return;
    }
    auto decoded = arnewa u32[image.count];
    if (!sparkPixels(image, pixels, file->Read(pixels, image.count * image.stride), decoded.get()))
    {
        Errorf("%s: Invalid or unsupported Targa file.", path);
        return;
    }
    Colors = decoded.release();
    RowShift = image.shift;
    Height = image.height;
}

// game.asm 322491–322785. Basis vectors intentionally keep their original lengths.
void asLineSparks::RadialBlast(i32 count, Vector3& origin, Vector3& direction)
{
    const Vector3 side = direction % (std::fabs(direction ^ YAXIS) < 0.95 ? YAXIS : XAXIS);
    const Matrix34 basis {side, direction, side % direction, {}};
    for (i32 i = 0; i < count && NumActive < NumSparks; ++i)
    {
        Vector3& v = SparkVelocities[NumActive];
        v.x = (frand() - 0.5f) * PosVary.x;
        v.z = (frand() - 0.5f) * PosVary.z;
        v.y = frand() * PosVary.y;
        SparkEnds[NumActive] = origin + v;
        SparkStarts[NumActive] = SparkEnds[NumActive];
        v.Scale(v, v.InvMag());
        const f32 speed = f32(VelXZMin + frand() * (double(VelXZMax) - VelXZMin));
        v.x *= speed;
        v.y = f32(v.y * (VelYMin + frand() * (double(VelYMax) - VelYMin)));
        v.z *= speed;
        v.Dot3x3(v, basis);
        SparkRows[NumActive] = u8(irand() & ((Lut->Height - 1) << (8 - Lut->RowShift)));
        SparkColumns[NumActive] = u8((irand() & 63) + 192);
        ++NumActive;
    }
}
'''


_SHARDS = r'''
#include "data7/metadefine.h"
#include "arts7/sim.h"
#include "mmcar/shard.h"
#include "mmcity/cullcity.h"

// game.asm 149958–150114 and 150437–150465.
mmShard::mmShard()
    : Velocity {}, RotationAxis {0, 1, 0}, Age {std::numeric_limits<f32>::infinity()}, RotationSpeed {}
{
    ClearFlags(0x0c);
}

void mmShard::Init(char* name, i32 index)
{
    InitMeshes(name, 0x107, nullptr, nullptr);
    SubType = u8(index);
}

void mmShard::AddShard(Vector3 pos, Vector3 velocity, Vector3 axis, f32 speed)
{
    Age = 0;
    Matrix.m3 = pos;
    Velocity = velocity;
    RotationSpeed = speed;
    RotationAxis = axis;
    CullCity()->ReparentObject(this);
}

void mmShard::Update()
{
    if (Age < 1.8f)
    {
        Velocity.y -= Sim()->GetUpdateDelta() * 20.0f;
        Matrix.Rotate(RotationAxis, Sim()->GetUpdateDelta() * RotationSpeed);
        Matrix.m3 += Velocity * Sim()->GetUpdateDelta();
        CullCity()->ReparentObject(this);
        Age += Sim()->GetUpdateDelta();
    }
    else if (IsParented())
        CullCity()->ObjectsChain.Unparent(this);
}

void mmShardManager::Update()
{
    for (i32 i = 0; i < ShardCount; ++i)
        Shards[i].Update();
    asNode::Update();
}

// game.asm 150745–150772. VelZCoeff is intentionally absent from this table.
void mmShardManager::DeclareFields()
{
    using MetaThis = mmShardManager;
    META_FIELD("ImpThresh", ImpThresh);
    META_FIELD("ImpPerShard", ImpPerShard);
    META_FIELD("AngVelCoeff", AngVelCoeff);
    META_FIELD("VelXCoeff", VelXCoeff);
    META_FIELD("VelYCoeff", VelYCoeff);
}

MetaClass mmShardManagerMetaClass {"mmShardManager", sizeof(mmShardManager),
    MetaNew<mmShardManager>, MetaDelete<mmShardManager>, mmShardManager::DeclareFields, GetMetaClass<asNode>()};
template <> MetaClass* GetMetaClass<mmShardManager>() { return &mmShardManagerMetaClass; }
MetaClass* mmShardManager::GetClass() { return &mmShardManagerMetaClass; }
'''


_SKIDS = r'''
#include "mmcar/skid.h"
#include "mmcar/wheel.h"

// game.asm 148805–148828 and 149070–149249.
mmSkid::mmSkid()
{
    ClearFlags(0x0c);
}

void mmSkid::Init(char* name)
{
    InitMeshes(name, 0x107, nullptr, nullptr);
}

mmSkidManager::mmSkidManager() : FourWheelRadius2 {1000.0f} {}

mmSkidManager::~mmSkidManager()
{
    delete[] Skids;
}

void mmSkidManager::Init(char* name, i32 count, mmWheel* wheel)
{
    Wheel = wheel;
    Skids = new mmSkid[count];
    for (i32 i = 0; i < count; ++i)
        Skids[i].Init(name);
    MaxSkids = count;
    ReInit(wheel);
    Reset();
}

void mmSkidManager::ReInit(mmWheel* wheel)
{
    Wheel = wheel;
    // The checked assembly uses the patched SkidRotationThresh of 0.5.
    const f32 diameter = 2.0f * (Wheel->Radius * 0.5f);
    FourWheelRadius2 = diameter * diameter;
}

void mmSkidManager::Reset()
{
    for (i32 i = 0; i < MaxSkids; ++i)
        if (Skids[i].IsParented())
            CullCity()->ShadowChain.Unparent(&Skids[i]);
    NotSkidding = 0;
    TimeSinceLastTrack = 0;
}
'''


_ROTATE = r'''
// game.asm 421101–421690. RotateAbs has the same three scalar sine
// and cosine paths. Relative rotation preserves the translation.
void Matrix34::Rotate(const Vector3& axis, f32 angle)
{
    auto nonzero = [](f32 f) { return f != 0 && !std::isnan(f); };
    if (!nonzero(angle))
        return;
    const bool x = nonzero(axis.x), y = nonzero(axis.y), z = nonzero(axis.z);
    if (!x && !y && !z)
        return;
    Matrix34 r {};
    if ((z && (x || y)) || (x && y))
    {
        r.ArbitraryRotation(axis, angle);
        Dot3x3(*this, r);
        return;
    }
    r.RotateAbs(axis, angle);
    const double c = x ? r.m1.y : r.m0.x;
    const double s = x ? r.m1.z : y ? r.m2.x : r.m0.y;
    auto turn = [c, s](f32& a, f32& b) {
        const f32 old = a;
        a = f32(old * c - b * s);
        b = f32(old * s + b * c);
    };
    auto row = [&](Vector3& v) {
        if (x) turn(v.y, v.z);
        else if (y) turn(v.z, v.x);
        else turn(v.x, v.y);
    };
    row(m0);
    row(m1);
    row(m2);
}
'''


_ANIM = r'''
#include "mmcity/anim.h"
#include "mmgame/game.h"

// game.asm 477252–477253 and 506645–506650. PreUpdate remains in mmcity/anim.cpp.
f32 ProjectileY = 1.0f;
f32 mmAnimInstState::FrameFraction {};
i32 mmAnimInstState::FrameDelta {};

#include "mmanim/AnimMgr.h"
#include "mmanim/AnimSpline.h"
#include "mmanim/train.h"
#include "mmanim/plane.h"
#include "memory/allocator.h"
#include "stream/fsystem.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>

// Standalone asNode omits two developer fields.
static_assert(sizeof(mmAnimSpline) == sizeof(asNode) + 0x14 && sizeof(mmAnimExcel) == 0x10);
static_assert(sizeof(mmAnimMgr) == sizeof(asNode) + sizeof(mmBridgeMgr) + 0x1c);
static_assert(offsetof(mmAnimSpline, Plane) == sizeof(asNode) && offsetof(mmAnimSpline, Train) == sizeof(asNode) + 8);

// game.asm 242828–243132. A missing animation list still initializes the bridges.
mmAnimMgr::mmAnimMgr() : field_30 {}, Splines {}, SplineCount {}
{
    AddChild(&BridgeMgr);
}

mmAnimMgr::~mmAnimMgr() = default;

i32 mmAnimMgr::Init(char* city, mmInstance* first, mmInstance** objects, i32 count)
{
    char folder[128], path[128];
    const int n = std::snprintf(folder, sizeof(folder), "city\\%s", city);
    if (n > 0 && n < i32(sizeof(folder)) && FindFile("anim", folder, ".csv", 0, path, sizeof(path)))
    {
        SplineCount = AnimExcel.Init(path, folder);
        if (SplineCount > 0)
        {
            Splines = new mmAnimSpline[SplineCount];
            for (i32 i = 0; i < SplineCount; ++i)
                if (auto* name = AnimExcel.GetName(i); name && Splines[i].Init(name, i))
                    AddChild(&Splines[i]);
        }
    }
    ALLOCATOR.SanityCheck();
    BridgeMgr.Init(city, first, objects, count);
    return 1;
}

void mmAnimMgr::Update() { asNode::Update(); }

void mmAnimMgr::AirlinerSwap()
{
    for (i32 i = 0; i < SplineCount; ++i)
        if (Splines[i].Train)
            Splines[i].AirlinerSwap();
}

void mmAnimMgr::UFOSwap()
{
    for (i32 i = 0; i < SplineCount; ++i)
        if (Splines[i].Plane)
            Splines[i].UFOSwap();
}

// game.asm 245794–246052. Retain the 32-bit pointer array layout.
mmAnimExcel::mmAnimExcel() = default;

namespace {
void releasePaths(mmAnimExcel& list)
{
    while (list.Count > 0)
        delete[] list.Paths[--list.Count];
    delete[] list.Paths;
    list.Paths = nullptr;
}
} // namespace

mmAnimExcel::~mmAnimExcel()
{
    releasePaths(*this);
}

i32 mmAnimExcel::Init(char* filename, char* folder)
{
    releasePaths(*this);
    if (auto file = arts_fopen(filename, "r"))
    {
        char line[128];
        while (file->Gets(line, sizeof(line)))
            if (auto* name = std::strtok(line, "\r\n"))
                AddFile(name, folder);
    }
    return Count;
}

void mmAnimExcel::AddFile(char* name, char* folder)
{
    const usize capacity = std::strlen(name) + std::strlen(folder) + 10;
    auto path = arnewa char[capacity];
    std::snprintf(path.get(), capacity, "%s\\%s.csv", folder, name);
    auto entries = arnewa char*[Count + 1];
    for (i32 i = 0; i < Count; ++i)
        entries[i] = Paths[i];
    delete[] Paths;
    Paths = entries.release();
    Paths[Count++] = path.release();
}

char* mmAnimExcel::GetName(i32 index)
{
    return index >= 0 && index < Count ? Paths[index] : nullptr;
}

// game.asm 246072–246618. Names are compared exactly after the final separator.
mmAnimSpline::mmAnimSpline() = default;

mmAnimSpline::~mmAnimSpline()
{
    ClearVectors();
}

i32 mmAnimSpline::Init(char* path, i32)
{
    ClearVectors();
    if (!LoadFile(path))
        return 0;
    const char* base = std::strrchr(path, '\\');
    if (!base)
        return 0;
    ++base;
    if (!std::strcmp(base, "anim_boat.csv")) return InitBoat();
    if (!std::strcmp(base, "anim_plane.csv")) return InitPlane();
    if (!std::strcmp(base, "anim_eltrain.csv")) return InitTrain();
    return 0;
}

namespace {
bool parseSplinePoint(char* line, Vector3& point)
{
    auto* x = std::strtok(line, ",");
    auto* y = std::strtok(nullptr, ",");
    auto* z = std::strtok(nullptr, ",\r\n");
    if (!x || !y || !z)
        return false;
    point = {f32(std::atof(x)), f32(std::atof(y)), f32(std::atof(z))};
    return true;
}
} // namespace

i32 mmAnimSpline::LoadFile(char* path)
{
    auto file = arts_fopen(path, "r");
    if (!file)
        return 0;
    char line[128];
    while (file->Gets(line, sizeof(line)))
    {
        Vector3 v;
        if (!parseSplinePoint(line, v))
            return 0;
        AddVector(v);
    }
    return 1;
}

void mmAnimSpline::ClearVectors()
{
    delete[] Points;
    Points = nullptr;
    PointCount = 0;
}

void mmAnimSpline::AddVector(Vector3& v)
{
    auto next = arnewa Vector3[PointCount + 1];
    for (i32 i = 0; i < PointCount; ++i)
        next[i] = Points[i];
    next[PointCount++] = v;
    delete[] Points;
    Points = next.release();
}

i32 mmAnimSpline::InitPlane()
{
    char name[] = "vaboeing";
    Plane = new mmAnimPlane;
    Plane->Init(0, name, nullptr, Points, PointCount, 1, nullptr);
    return 1;
}

i32 mmAnimSpline::InitTrain()
{
    char name[] = "r_L_train";
    Train = new mmAnimTrain;
    Train->Init(0, name, nullptr, Points, PointCount, 1, nullptr);
    return 1;
}

void mmAnimSpline::Update()
{
    if (Boat) Boat->Update();
    if (Train) Train->Update();
    if (Plane) Plane->Update();
    asNode::Update();
}

void mmAnimSpline::Reset()
{
    if (Boat) Boat->Reset();
    if (Train) Train->Reset();
}

void mmAnimSpline::AirlinerSwap()
{
    ClearVectors();
    delete Train;
    Train = nullptr;
    char path[] = "city\\chicago\\anim_eltrain.csv";
    if (LoadFile(path))
    {
        char name[] = "vaboeing";
        Train = new mmAnimTrain;
        Train->Init(0, name, nullptr, Points, PointCount, 1, nullptr);
    }
}

void mmAnimSpline::UFOSwap()
{
    Plane->InitMeshes("ufo", 7, nullptr, nullptr);
}
'''


_EMIT = r'''
#include "mmcar/carsim.h"
#include "mmcar/carmodel.h"
#include "agiworld/meshset.h"

// game.asm 150116–150434. Select the high-detail paint texture for the fragments.
void mmShardManager::Init(char* name, i32 count, mmCarSim* sim)
{
    CarSim = sim;
    Shards = arnewa mmShard[count];
    for (i32 i = 0; i < count; ++i)
        Shards[i].Init(name, Index);
    ShardCount = count;
    mmCarModel* model = CarSim->Model;
    auto* mesh = model->GetMeshSet(3, 0);
    TexDef = nullptr;
    if (mesh && mesh->VariationCount && mesh->Textures && mesh->TextureCount > 1)
    {
        const int paint = std::clamp<int>(model->PaintJobIndex, 0, mesh->VariationCount - 1);
        if (mesh->Textures[paint])
            TexDef = mesh->Textures[paint][1];
    }
}

void mmShardManager::EmitShards(Vector3 pos, f32 impulse, f32 speed)
{
    if (impulse > ImpThresh && speed > SpeedThresh && ImpPerShard != 0)
    {
        const double n = double(impulse) / ImpPerShard;
        if (n >= 1) EmitShard(pos, speed);
        if (n >= 2) EmitShard(pos, speed);
    }
}

void mmShardManager::EmitAllShards(Vector3 pos, f32 speed)
{
    for (i32 i = 0; i < ShardCount; ++i)
        EmitShard(pos, speed);
}

void mmShardManager::EmitShard(Vector3 pos, f32 speed)
{
    if (ShardCount <= 0)
        return;
    Vector3 local {
        f32((2.0 * frand() - 1.0) * VelXCoeff * speed),
        f32((frand() + 1.0) * 0.5 * VelYCoeff * speed),
        f32((0.1f + double(0.9f) * frand()) * VelZCoeff * speed)
    };
    Vector3 velocity;
    velocity.Dot3x3(local, CarSim->ICS.Matrix);
    Vector3 axis {frand() - 0.5f, frand() - 0.5f, frand() - 0.5f};
    axis *= axis.InvMag();
    const f32 maxSpin = 5.0f * AngVelCoeff;
    const f32 spin = f32(AngVelCoeff + frand() * (double(maxSpin) - AngVelCoeff));
    mmShard& shard = Shards[ShardHead];
    ShardHead = (ShardHead + 1) & (ShardCount - 1);
    shard.AddShard(pos, velocity, axis, spin);
}
'''


_TRACK = r'''
#include "agi/physdef.h"
#include "agi/viewport.h"
#include "mmcityinfo/state.h"

static_assert(sizeof(mmSkid) == 0x48 && offsetof(mmSkid, Variation) == 0x44);
static_assert(offsetof(agiPhysParameters, Type) == 0x3c);

// game.asm 148831–149067. Endpoints are supplied in the new contact frame.
void mmSkid::AddSkid(Matrix34& frame, Vector3* previous, agiPhysParameters* phys, f32 width)
{
    Corners[0] = previous[0];
    Corners[1] = previous[1];
    Corners[2] = (-XAXIS * width) * 0.5f;
    Corners[3] = (XAXIS * width) * 0.5f;
    for (auto& v : Corners)
        v.Dot(v, frame);
    auto* city = CullCity();
    if (IsParented())
        city->ShadowChain.Unparent(this);
    city->ShadowChain.Parent(this, city->GetHitId(Corners[0]));
    if (phys)
        Variation = phys->Type == 2 || MMSTATE.Weather == mmWeather::Snow;
}

Matrix34& ARTS_FASTCALL mmSkid::ToMatrix(Matrix34& out)
{
    out.Identity();
    return out;
}

Vector3& ARTS_FASTCALL mmSkid::GetPos()
{
    return Corners[0];
}

void ARTS_FASTCALL mmSkid::Draw(i32)
{
    agiMeshSet* mesh = GetMeshSet(3, 0);
    if (!mesh)
        return;
    Matrix34 world;
    Viewport()->SetWorld(ToMatrix(world));
    if (mesh->Geometry((u32(Variation) << 4) | 1, Corners, nullptr) < 255)
        mesh->FirstPass(mesh->Colors, mesh->TexCoords, 0xffffffffu);
}

// game.asm 149252–149561. The original ring advances even on the first sample.
void mmSkidManager::LayTrack()
{
    if (MaxSkids <= 0)
        return;
    const Vector3 side = Wheel->World.m0;
    const Vector3 normal = Wheel->Intersection.Normal;
    Matrix34 frame {side, normal, side % normal, Wheel->Position};
    if (NotSkidding)
        NotSkidding = 0;
    else
    {
        const auto inverse = frame.FastInverse();
        // These are adjacent fields in the binary, not a C++ array.
        Vector3 previous[2] {field_40 ^ inverse, field_4C ^ inverse};
        Skids[SkidIndex].AddSkid(frame, previous, Wheel->Phys, Wheel->Width);
    }
    field_40 = ((-XAXIS * Wheel->Width) * 0.5f) ^ frame;
    field_4C = ((XAXIS * Wheel->Width) * 0.5f) ^ frame;
    SkidIndex = (SkidIndex + 1) & (MaxSkids - 1);
}
'''


_BRIDGE = r'''
#include "data7/miniparser.h"
#include "dyna7/gfx.h"
#include "mmanim/mmbridgeaudmgr.h"
#include "mmaudio/sound.h"
#include <cctype>

template <> MetaClass* GetMetaClass<mmBridgeSet>();

namespace {
// The engine's ArrayOfType for the fixed 9-entry structure array.
// game.asm 432532–432721, with all operations delegated to the element class.
struct BridgeArrayType final : MetaType
{
    static constexpr isize count = 9;
    void Save(MiniParser* p, void* data) override
    {
        p->Printf("[\n");
        p->Indent(1);
        for (isize i = 0; i < count; ++i)
        {
            GetMetaClass<mmBridgeSet>()->Save(p, static_cast<mmBridgeSet*>(data) + i);
            p->PutCh('\n');
        }
        p->Indent(-1);
        p->Printf("]");
    }
    void Load(MiniParser* p, void* data) override
    {
        p->Match('[');
        for (isize i = 0; i < count; ++i)
            GetMetaClass<mmBridgeSet>()->Load(p, static_cast<mmBridgeSet*>(data) + i);
        p->Match(']');
    }
    usize SizeOf() override { return sizeof(mmBridgeSet) * count; }
    void* New(isize arrays) override
    {
        ArAssert(arrays >= 0 && arrays <= std::numeric_limits<isize>::max() / count,
            "Invalid bridge table count");
        return MetaNew<mmBridgeSet>((arrays ? arrays : 1) * count);
    }
    void Delete(void* data, isize) override { MetaDelete<mmBridgeSet>(data, 1); }
};
BridgeArrayType bridgeArray;
} // namespace

// game.asm 244930–244968 and 245480–245544.
void mmBridgeSet::DeclareFields()
{
    using MetaThis = mmBridgeSet;
    META_FIELD("InitialPos", InitialPos);
    META_FIELD("DownInterval", DownInterval);
    META_FIELD("UpInterval", UpInterval);
    META_FIELD("Triggered", Triggered);
    META_FIELD("TriggerTimeout", TriggerTimeout);
    META_FIELD("TriggerPos", TriggerPos);
    META_FIELD("TriggerDist2", TriggerDist2);
}

MetaClass mmBridgeSetMetaClass {"mmBridgeSet", sizeof(mmBridgeSet),
    MetaNew<mmBridgeSet>, MetaDelete<mmBridgeSet>, mmBridgeSet::DeclareFields, GetMetaClass<asNode>()};
template <> MetaClass* GetMetaClass<mmBridgeSet>() { return &mmBridgeSetMetaClass; }
MetaClass* mmBridgeSet::GetClass() { return &mmBridgeSetMetaClass; }

void mmBridgeMgr::DeclareFields()
{
    using MetaThis = mmBridgeMgr;
    META_FIELD("BridgeDelta", BridgeDelta);
    META_FIELD("BridgeOffGoal", BridgeOffGoal);
    META_FIELD("BridgeOnGoal", BridgeOnGoal);
    META_FIELD("GateDelta", GateDelta);
    META_FIELD("GateOffGoal", GateOffGoal);
    META_FIELD("GateOnGoal", GateOnGoal);
    META_FIELD("BridgeOnDelay", BridgeOnDelay);
    META_FIELD("GateOffDelay", GateOffDelay);
    META_FIELD("BridgeOffDelay", BridgeOffDelay);
    META_FIELD("GateOnDelay", GateOnDelay);
    MetaClass::DeclareNamedTypedField("Bridges", offsetof(mmBridgeMgr, Bridges), &bridgeArray);
}

MetaClass mmBridgeMgrMetaClass {"mmBridgeMgr", sizeof(mmBridgeMgr),
    MetaNew<mmBridgeMgr>, MetaDelete<mmBridgeMgr>, mmBridgeMgr::DeclareFields, GetMetaClass<asNode>()};
template <> MetaClass* GetMetaClass<mmBridgeMgr>() { return &mmBridgeMgrMetaClass; }
MetaClass* mmBridgeMgr::GetClass() { return &mmBridgeMgrMetaClass; }

// game.asm 243389–243947. Audio registration belongs to the original audio manager.
mmBridgeMgr::mmBridgeMgr()
    : DrawBridges {}, NumBridges {}, BridgeDelta {0.2f}, BridgeOffGoal {}, BridgeOnGoal {0.47123894f},
      BridgeOnDelay {0.9f}, BridgeOffDelay {}, GateDelta {0.6f}, GateOffGoal {-1.57079637f},
      GateOnGoal {}, GateOnDelay {}, GateOffDelay {4.3f}, Inst {}, field_264C {}, NumTrackedObjects {}
{
    if (Instance)
        Quitf("Already have mmBridgeMgr");
    Instance = this;
    new mmBridgeAudMgr;
    AddChild(MMBRIDGEAUDMGRPTR);
}

mmBridgeMgr::~mmBridgeMgr()
{
    Instance = nullptr;
    RemoveChild(MMBRIDGEAUDMGRPTR);
    delete MMBRIDGEAUDMGRPTR;
}

void mmBridgeMgr::ToggleDrawLabels() { DrawBridges = !DrawBridges; }
void mmBridgeMgr::Save() { asNode::Save(); }

void mmBridgeMgr::Cull()
{
    if (DrawBridges)
        for (i32 i = 0; i < NumBridges; ++i)
            Bridges[i].Cull();
}

namespace {
Vector3 spanMidpoint(const mmBridgeSet& set)
{
    const Vector3& a = set.AnimDofs[0].field_18.m3;
    const Vector3& b = set.AnimDofs[3].field_18.m3;
    return a + (b - a) * 0.5f;
}

void bridgeTuneName(char (&name)[32], mmGameMode mode, i32 id, bool network)
{
    const char* suffix = network ? "m" : "";
    switch (mode)
    {
        case mmGameMode::Checkpoint: std::snprintf(name, sizeof(name), "race%d%s", id, suffix); break;
        case mmGameMode::CnR: std::snprintf(name, sizeof(name), "copsnrobbers%s", suffix); break;
        case mmGameMode::Circuit: std::snprintf(name, sizeof(name), "circuit%d%s", id, suffix); break;
        case mmGameMode::Blitz: std::snprintf(name, sizeof(name), "blitz%d%s", id, suffix); break;
        default: std::snprintf(name, sizeof(name), "roam%s", suffix); break;
    }
}

bool parseBridgePart(char* line, char*& name, Vector3& a, Vector3& b)
{
    name = std::strtok(line, ",");
    if (!name || !*name || !std::strtok(nullptr, ","))
        return false;
    ++name;
    for (auto* component : {&a.x, &a.y, &a.z, &b.x, &b.y, &b.z})
    {
        const char* field = std::strtok(nullptr, ",");
        if (!field)
            return false;
        *component = f32(std::atof(field));
    }
    return true;
}
} // namespace

void mmBridgeMgr::Init(char* city, mmInstance* first, mmInstance**, i32)
{
    auto file = OpenFile(city, "city", ".gizmo", 0, "gizmo file");
    char line[256];
    if (file && file->Gets(line, sizeof(line)))
    {
        do
        {
            if (NumBridges == 9)
            {
                Warningf("Reached max number of bridges");
                break;
            }
            for (char* p = line; *p; ++p)
                if (!std::isalnum(static_cast<unsigned char>(*p)))
                {
                    *p = 0;
                    break;
                }
            if (!Bridges[NumBridges].Init(line, file.get()))
            {
                Errorf("Error reading bridge data file");
                return;
            }
            AddChild(&Bridges[NumBridges++]);
            if (!file->Gets(line, sizeof(line)))
            {
                Errorf("Error reading bridge data file");
                return;
            }
        } while (file->Gets(line, sizeof(line)));
    }
    Inst = first;
    NumTrackedObjects = 1;
    if (!MMSTATE.NetworkStatus && MMSTATE.GameMode != mmGameMode::Cruise)
    {
        for (i32 i = 0; i < NumBridges; ++i)
        {
            auto& b = Bridges[i];
            const Vector3 span = b.AnimDofs[0].field_18.m3 - b.AnimDofs[3].field_18.m3;
            b.TriggerPos = spanMidpoint(b);
            b.Triggered = 1;
            b.TriggerDist2 = (span ^ span) * 16.0f;
            b.TriggerTimeout = std::numeric_limits<f32>::infinity();
        }
        BridgeOnGoal = 0.314159274f;
    }
    else
        for (i32 i = 0; i < NumBridges; ++i)
        {
            Bridges[i].InitialPos = 1;
            Bridges[i].UpInterval = std::numeric_limits<f32>::infinity();
        }
    char name[32];
    bridgeTuneName(name, MMSTATE.GameMode, MMSTATE.EventId, MMSTATE.NetworkStatus != 0);
    SetName(name);
    Load();
    for (i32 i = 0; i < NumBridges; ++i)
        Bridges[i].InitTrigger();
}

// game.asm 244118–244776.
mmBridgeSet::mmBridgeSet()
    : Triggered {}, TriggerTimeout {1000000.0f}, TriggerPos {}, TriggerDist2 {100.0f},
      NumEntries {6}, Switch {}, State {}, InitialPos {}, DownInterval {10.0f}, UpInterval {1.0f},
      field_404 {}, field_408 {}, Pan {}, Volume {}, field_414 {1.0f},
      MaxAudioDistSqr {2.0f * s_fAudioMaxDistance}, field_41C {}, field_420 {}, field_424 {-1.0f},
      field_428 {1.0f}, Sound1 {}, Sound2 {}, MgrIndex {-1}, Flags {}
{}

mmBridgeSet::~mmBridgeSet() = default;

void mmBridgeSet::Reset()
{
    Switch = InitialPos;
    State = Triggered ? 3 : InitialPos;
    for (i32 i = 0; i < NumEntries; ++i)
    {
        AnimDofs[i].Reset();
        AnimDofs[i].SetState(InitialPos);
    }
    if (MgrIndex != -1)
        MMBRIDGEAUDMGRPTR->Remove(this, MgrIndex);
    Pan = Volume = field_41C = field_420 = 0.0f;
    field_414 = field_428 = 1.0f;
    MaxAudioDistSqr = 2.0f * s_fAudioMaxDistance;
    field_424 = -1.0f;
    Flags = 0;
}

i32 mmBridgeSet::ReadEntry(Stream* file, i32 index)
{
    char line[256];
    char* name;
    Vector3 first, second;
    if (!file->Gets(line, sizeof(line)) || !parseBridgePart(line, name, first, second))
        return 0;
    AnimDofs[index].Init(nullptr, name, first, second, 0, nullptr);
    return 1;
}

// game.asm 362810–362841. The supplied patch forces the label color to white.
#include "agi/pipeline.h"
#include "agi/render.h"
#include "agi/vertex.h"
#include <cstdarg>

void DrawLabelf(Vector3& point, aconst char* format, ...)
{
    char text[256] {};
    va_list args;
    va_start(args, format);
    std::vsnprintf(text, sizeof(text), format, args);
    va_end(args);
    static agiVtx vertex {};
    vertex.Screen.x = point.x;
    vertex.Screen.y = point.y;
    vertex.Screen.z = point.z;
    vertex.Screen.color = 0xffffffffu;
    agiPipeline::CurrentRenderer->DrawLabel(vertex, text);
}

void mmBridgeSet::Cull()
{
    Vector3 label = spanMidpoint(*this);
    DrawBegin(IDENTITY);
    DrawLabelf(label, "%s", GetNodeName());
    DrawEnd();
}

namespace {
// Original zero-initialized debug flags, game.asm 506958–506973.
i32 bridgeDebug[6] {};
} // namespace

void mmBridgeSet::Update()
{
    auto removeAudio = [this]() {
        if (MgrIndex != -1)
        {
            if (Sound2->IsPlaying(0))
                RampDownBridgeVolume();
            MMBRIDGEAUDMGRPTR->Remove(this, MgrIndex);
        }
    };
    auto setSwitch = [this](i32 target) {
        for (i32 i = 0; i < NumEntries; ++i)
        {
            Switch = target;
            AnimDofs[i].SetSwitch(Switch);
        }
    };
    f32& down = field_404;
    f32& up = field_408;
    if (State == 0 && down < DownInterval)
    {
        removeAudio();
        Flags &= ~4;
        down += Sim()->GetUpdateDelta();
        if (bridgeDebug[0]) Displayf("DownTimer +=ing mmBridgeSet");
    }
    else if (State == 1 && up < UpInterval)
    {
        removeAudio();
        Flags |= 4;
        up += Sim()->GetUpdateDelta();
        if (bridgeDebug[1]) Displayf("UpTimer +=ing mmBridgeSet");
    }
    else if (State == 3)
    {
        if (Trigger.CheckCondition() != 1 && !(Sim()->GetElapsed() > TriggerTimeout))
        {
            if (bridgeDebug[3]) Displayf("dbug4 condition mmBridgeSet");
            for (i32 i = 0; i < NumEntries; ++i)
                AnimDofs[i].Update();
            return;
        }
        if (bridgeDebug[2]) Displayf("dbug3 condition mmBridgeSet");
        setSwitch(!InitialPos);
        State = 2;
    }
    if ((down > DownInterval || up > UpInterval) && State != 2)
    {
        if (bridgeDebug[4]) Displayf("dbug5 condition mmBridgeSet");
        setSwitch(!State);
        down = up = 0;
    }
    bool moving = false;
    for (i32 i = 0; i < NumEntries; ++i)
    {
        const auto state = AnimDofs[i].field_8C;
        if (state != 1 && state != 3)
            continue;
        if (bridgeDebug[5]) Displayf("dbug6 condition mmBridgeSet");
        if (MgrIndex == -1 && Flags)
        {
            CalculateDistToPlayer2();
            if (MaxAudioDistSqr < s_fAudioMaxDistance)
                MgrIndex = MMBRIDGEAUDMGRPTR->Add(this);
        }
        moving = true;
        break;
    }
    State = moving ? 2 : Switch;
    for (i32 i = 0; i < NumEntries; ++i)
    {
        auto& part = AnimDofs[i];
        part.Update();
        const u8 flag = part.Opposite ? 2 : 1;
        if (part.Progress > 0 && part.Progress < 1) Flags |= flag;
        else Flags &= ~flag;
    }
}
'''


_MOTION = r'''
#include "agi/dlptmpl.h"
#include "agi/getdlp.h"
#include "mmcity/cellrend.h"
#include "mmbangers/data.h"

static_assert(sizeof(mmAnimDOF) == 0x98 && offsetof(mmAnimDOF, Progress) == 0x88);
static_assert(sizeof(mmDofBangerInstance) == 0x34 && sizeof(mmDrawbridgeInstance) == 0x34);

// game.asm 247132–247364. The original header names the two pointers in reverse.
mmAnimTrigger::mmAnimTrigger()
    : TargetObject {}, TriggerDist2 {}, field_8 {}, ObjectToHit {}, TimeDelay {}, Elapsed {},
      TriggerPos {}, State {}, Disabled {}
{}

void mmAnimTrigger::Init(Vector3* position, f32* rangeSquared)
{
    State = 4;
    TriggerPos = rangeSquared;
    TriggerDist2 = position;
    Reset();
}

void mmAnimTrigger::Reset() { Elapsed = 0; }

i32 mmAnimTrigger::CheckCondition()
{
    switch (State)
    {
        case 1: return CheckTimeDelay();
        case 2: return CheckObjectHit();
        case 3: return CheckStateStatus();
        case 4: return CheckObjectDistance();
        case 5: return 1;
        default: return 0;
    }
}

i32 mmAnimTrigger::CheckTimeDelay()
{
    return !Disabled && Sim()->GetElapsed() >= TimeDelay;
}

i32 mmAnimTrigger::CheckObjectHit()
{
    return !Disabled && TargetObject && TargetObject->ChainId == ObjectToHit;
}

i32 mmAnimTrigger::CheckStateStatus()
{
    if (Disabled || !field_8 || !*field_8)
        return 0;
    const f32 now = Sim()->GetElapsed();
    if (Elapsed > 0)
        return double(now) - Elapsed >= TimeDelay;
    Elapsed = now;
    return 0;
}

i32 mmAnimTrigger::CheckObjectDistance()
{
    if (Disabled)
        return 0;
    auto* mgr = BridgeMgr();
    for (i32 i = 0; i < mgr->NumTrackedObjects && i < 10; ++i)
    {
        mmInstance* inst = i ? mem::bit_cast<mmInstance*>(mgr->field_264C[i - 1]) : mgr->Inst;
        if (!inst)
            continue;
        const Vector3 d = inst->GetPos() - *TriggerDist2;
        if ((d ^ d) < *TriggerPos)
            return 1;
    }
    return 0;
}

// game.asm 248175–248222 and 255736–255810. The instance observes an external transform.
void ARTS_FASTCALL mmDofBangerInstance::FromMatrix(const Matrix34&)
{
    Quitf("Can't set matrix with instance API");
}

Matrix34& ARTS_FASTCALL mmDofBangerInstance::ToMatrix(Matrix34&)
{
    ArAssert(Transform, "M");
    return *Transform;
}

Vector3& ARTS_FASTCALL mmDofBangerInstance::GetPos()
{
    ArAssert(Transform, "M");
    return Transform->m3;
}

usize mmDofBangerInstance::SizeOf() { return sizeof(mmDofBangerInstance); }

i32 mmDofBangerInstance::Init(char* name, char* part, i32 flags, Matrix34* matrix, Vector3* offset)
{
    BangerIndex = i16(BangerDataMgr()->AddBangerDataEntry(name, part));
    if (auto* data = GetData())
        data->CG = *offset;
    InitMeshes(name, 7, part, offset);
    InitBreakables(name, part, GetData());
    Transform = matrix;
    if (flags & 0x40)
    {
        AddMeshes(name, 5, "GLOW", offset);
        SetFlags(0x400);
    }
    if (MeshIndex)
    {
        CullCity()->ReparentObject(this);
        SetFlags(INST_FLAG_SHADOW);
    }
    return MeshIndex;
}

// game.asm 247367–247993.
i32 mmDrawbridgeInstance::InitBridge(char* name, char* part, i32 flags, Matrix34* matrix, Vector3* offset)
{
    const i32 result = mmDofBangerInstance::Init(name, part, flags, matrix, offset);
    AddMeshes(name, 7, "RAIL", offset);
    return result;
}

mmAnimDOF::mmAnimDOF()
    : field_4 {}, UnhitBanger {}, DofBanger {}, field_18 {}, field_48 {}, RotationAxis {},
      DelayElapsed {}, Progress {}, field_8C {}, Opposite {}, Trigger {}
{}

i32 mmAnimDOF::Init(mmAnimTrigger* trigger, char* name, Vector3& first, Vector3& second, i32 flags, i32*)
{
    Trigger = trigger;
    DLPTemplate* model = GetDLPTemplate(name);
    if (!model)
        return 1;
    model->Restrict("PIVOT");
    field_4 = {};
    if (DLPGroup* group = model->GroupExists("PIVOT"))
    {
        u32 index = ~0u;
        if (group->NumVertices == 1)
            index = group->VertexIndices[0];
        else if (group->NumPatches == 1 && group->PatchIndices[0] < model->NumPatches)
        {
            const auto& patch = model->Patches[group->PatchIndices[0]];
            if (patch.NumVertices > 0)
                index = patch.Vertices[0].Id;
        }
        if (index < u32(model->NumVertices))
            field_4 = model->Vertices[index];
    }
    field_18.m0 = second - first;
    field_18.m0.y = 0;
    field_18.m0 *= field_18.m0.InvMag();
    field_18.m1 = {0,1,0};
    field_18.m2 = {-field_18.m0.z, 0, field_18.m0.x};
    field_18.m3 = first;
    field_4.Dot3x3(field_4, field_18);
    field_18.m3 += field_4;
    field_48 = field_18;
    if (std::strncmp(name, "tpdrawbridge", 12) == 0)
    {
        auto* bridge = new mmDrawbridgeInstance;
        bridge->InitBridge(name, nullptr, flags, &field_48, &field_4);
        DofBanger = bridge;
        bridge->SetFlags(0x800);
        bridge->ClearFlags(INST_FLAG_SHADOW | INST_FLAG_ACTIVE);
        auto* cell = CullCity()->RenderWeb.GetCell(bridge->ChainId);
        if (cell && cell->CellRenderer)
        {
            auto* renderer = static_cast<mmCellRenderer*>(cell->CellRenderer);
            if (renderer->Drawbridge)
                Quitf("Drawbridge -- already one in this cullroom.");
            renderer->Drawbridge = bridge;
        }
        Opposite = 0;
        RotationAxis = {1,0,0};
    }
    else
    {
        UnhitBanger = new mmUnhitBangerInstance;
        DofBanger = new mmDofBangerInstance;
        DofBanger->Init(name, nullptr, flags, &field_48, &field_4);
        UnhitBanger->Init("tpcrossbase", first, second, flags, nullptr);
        Opposite = 1;
        RotationAxis = {0,0,1};
    }
    return 1;
}

void mmAnimDOF::Reset()
{
    field_8C = 0;
    Progress = DelayElapsed = 0;
    if (DofBanger) DofBanger->Reset();
    if (UnhitBanger) UnhitBanger->Reset();
}

void mmAnimDOF::SetSwitch(i32 open)
{
    field_8C = open ? 1 : 3;
    Progress = open ? 0.0f : 1.0f;
    DelayElapsed = 0;
}

void mmAnimDOF::SetState(i32 open)
{
    field_8C = open ? 2 : 0;
    Progress = open ? 1.0f : 0.0f;
    DelayElapsed = 0;
}

namespace {
f32 dofAngle(f32 progress, f32 off, f32 on)
{
    const double t = std::clamp(progress, 0.0f, 1.0f);
    const double eased = (std::cos((t + 1.0) * 3.14159274f) + 1.0) * 0.5;
    if (off < on)
        return f32(off + (double(on) - off) * eased);
    return f32(on - (double(off) - on) * (eased - 1.0));
}
} // namespace

void mmAnimDOF::Update()
{
    if (Trigger && Trigger->CheckCondition() == 1)
        SetSwitch(1);
    const auto* mgr = BridgeMgr();
    const f32 rate = Opposite ? mgr->GateDelta : mgr->BridgeDelta;
    const f32 off = Opposite ? mgr->GateOffGoal : mgr->BridgeOffGoal;
    const f32 on = Opposite ? mgr->GateOnGoal : mgr->BridgeOnGoal;
    const bool opening = field_8C == 1;
    if (opening || field_8C == 3)
    {
        const f32 delay = Opposite ? (opening ? mgr->GateOnDelay : mgr->GateOffDelay)
                                   : (opening ? mgr->BridgeOnDelay : mgr->BridgeOffDelay);
        const f32 dt = Sim()->GetUpdateDelta();
        if (delay > DelayElapsed)
            DelayElapsed += dt;
        else
        {
            Progress = std::clamp(f32(Progress + double(dt) * (opening ? rate : -rate)), 0.0f, 1.0f);
            if (Progress == 1.0f) field_8C = 2;
            else if (Progress == 0.0f) field_8C = 0;
        }
    }
    field_48.RotateAbs(RotationAxis, dofAngle(Progress, off, on));
    field_48.m3 = {};
    field_48.Dot(field_48, field_18);
}
'''
