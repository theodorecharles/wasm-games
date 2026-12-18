"""Open1560 city path animation. Keep sound calls delegated to their original owners."""
from hashlib import sha256

SOURCES = ("mmanim/traincar.cpp",)


def _replace(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f"Unexpected Open1560 city animation layout near {before!r}")
    return source.replace(before, after)


def plane_layout(source: str) -> str:
    return _replace(source, "    u8 gap44[0xC4];", """    f32 Progress {}, Speed {300};
    f32* Lengths {};
    f32 Length {}, Duration {60}, Phase {};
    f32* TimeScale {};
    f32 field_60 {}, field_64 {}, field_68 {1}, field_6C {};
    f32 field_70 {}, field_74 {}, field_78 {-1};
    u8 gap7C[0x28] {};
    i32 Id {}, Loop {}, PointCount {}, Segment {};
    Vector4 *CurveX {}, *CurveY {}, *CurveZ {};
    class AudSound* Sound {};
    Vector3 Tangent {};
    Vector3* Points {};
    Matrix34 PathMatrix {};
    i32 Spin {};""")


def train_layout(source: str) -> str:
    source = _replace(source, "class mmAnimTrain\n{",
                      '#include "vector7/matrix34.h"\n\nclass mmAnimTrain\n{')
    return _replace(source, "    u8 gap0[0x100];", """    u8 gap0[0x30] {};
    f32* Progress {};
    f32 Speed {600};
    f32* Lengths {};
    f32 Length {}, Duration {65}, Phase {};
    f32* TimeScale {};
    f32 field_4C {}, field_50 {}, field_54 {1}, field_58 {};
    f32 field_5C {}, field_60 {}, field_64 {-1};
    char Name[40] {};
    i32 Id {}, Loop {}, PointCount {};
    i32* Segment {};
    i32 CarCount {6}, CurrentCar {};
    i16 AudioCar {3};
    i16 field_AA {};
    Vector4 *CurveX {}, *CurveY {}, *CurveZ {};
    Vector3 Tangent {};
    Vector3* Points {};
    Matrix34 PathMatrix {};
    class mmAnimTrainCar* Cars {};
    class AudSound* Sound {};""")


def _car(source: str) -> str:
    return _replace(source, "    u8 gap44[0x14];", """    f32 Length {}, Progress {}, StartProgress {};
    i32 Segment {}, StartSegment {};""")


def _boat(source: str) -> str:
    source = _replace(source, '#include "arts7/node.h"',
                      '#include "arts7/node.h"\n#include "arts7/dof.h"\n#include "arts7/form.h"\n#include "vector7/vector4.h"')
    return _replace(source, "    u8 gap20[0x384];", """    Vector4 CurveX {}, CurveY {}, CurveZ {};
    asDofCS Local, Path;
    asForm Form;
    Vector3* Points {};
    i32 PointCount {}, Segment {}, Active {1};
    f32 Progress {}, Speed {300};
    f32* Lengths {};
    f32 Length {}, Duration {30}, Phase {};
    f32 field_330 {0.15f}, field_334 {0.35f};
    f32* TimeScale {};
    u8 gap33C[0x34] {};
    i32 Loop {};
    u8 gap374[0x30] {};""")


PORTS = {
    "mmanim/traincar.h": ("ff6df85ca9a080b5f0eb3fd018174c675a0b2b5bc2672cead4d64ffbc5cc4b2b", _car),
    "mmanim/boat.h": ("8054bd2db9b6f091a31709d02a91ea3deb0129b7796d4c792e09e0af207906a3", _boat),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 city animation assembly")
    return _CPP


_CPP = r'''// Generated from the pinned GPL-3.0 Open1560 game.asm.
#include "mmanim/boat.h"
#include "mmanim/train.h"
#include "mmanim/traincar.h"
#include "mmanim/plane.h"
#include "mmcity/cullcity.h"
#include "vector7/const.h"
#include "vector7/matrix44.h"
#include "arts7/sim.h"
#include "agi/viewport.h"
#include "agiworld/meshset.h"
#include "agi/getdlp.h"
#include "agi/dlptmpl.h"
#include "mmaudio/sound.h"
#include <algorithm>
#include <cmath>
#include <cstdio>

f32 GSFDef = 1;

Vector4 Matrix44::operator^(const Vector4& v) const
{
    auto dot = [&](const Vector4& row) {
        return f32(double(row.x) * v.x + double(row.y) * v.y + double(row.z) * v.z + double(row.w) * v.w);
    };
    return {dot(m0), dot(m1), dot(m2), dot(m3)};
}

namespace {
void pathCoefficients(const Matrix44& basis, const Vector3& a, const Vector3& b,
                      const Vector3& c, const Vector3& d, Vector4& x, Vector4& y, Vector4& z)
{
    x = basis ^ Vector4{a.x, b.x, c.x, d.x};
    y = basis ^ Vector4{a.y, b.y, c.y, d.y};
    z = basis ^ Vector4{a.z, b.z, c.z, d.z};
}

Vector3 pathUnit(const Vector3& delta)
{
    return (delta.x || delta.y || delta.z) ? ~delta : Vector3{0, 0, 0};
}

void pathSlopes(const Vector3* points, i32 n, i32 i, f32 length, Vector3& a, Vector3& b)
{
    a = pathUnit(points[(i + 1) % n] - points[i ? i - 1 : n - 1]) * length;
    b = pathUnit(points[(i + 2) % n] - points[i]) * length;
}

void pathSample(const Vector4& x, const Vector4& y, const Vector4& z,
                f32 t, Vector3& pos, Vector3& tangent)
{
    auto value = [t](const Vector4& v) {
        return f32(((double(v.x) * t + v.y) * t + v.z) * t + v.w);
    };
    auto slope = [t](const Vector4& v) {
        return f32((3.0 * v.x * t + 2.0 * v.y) * t + v.z);
    };
    pos.Set(value(x), value(y), value(z));
    tangent.Set(slope(x), slope(y), slope(z));
}

void pathOffset(const f32* lengths, i32 n, f32 target, i32& index, f32& t)
{
    double distance = 0;
    for (i32 i = 0; i < n; ++i)
    {
        distance += lengths[i];
        if (distance > target && lengths[i] > 0)
        {
            index = i;
            t = f32((target - (distance - lengths[i])) / lengths[i]);
            return;
        }
    }
}

// Planes repeat their first point, while the train has a distinct closing leg.
// Bound the search for a nonzero leg on malformed paths with coincident points.
bool pathAdvance(const f32* lengths, i32 points, i32 legs, bool loop,
                 double step, i32& index, f32& t)
{
    if (!lengths || index < 0 || index >= legs)
        return false;
    const f32 current = lengths[index];
    if (current > 0)
    {
        t = f32(t + step / current);
        if (t <= 1)
            return true;
        step = (double(t) - 1) * current;
    }
    for (i32 i = 0; i < legs; ++i)
    {
        if (loop)
            index = (index + 1) % legs;
        else
            index = std::max(1, (index + 1) % std::max(1, points - 4));
        if (index >= legs)
            return false;
        if (lengths[index] > 0)
        {
            t = f32(step / lengths[index]);
            return true;
        }
    }
    return false;
}

void pathFrame(Matrix34& m, const Vector3& tangent)
{
    m.Identity();
    m.m2 = -pathUnit(tangent);
    m.m0 = YAXIS % m.m2;
    m.m1 = m.m2 % m.m0;
}

void pathInit(Vector3*& copy, f32*& lengths, f32& total, const Vector3* points, i32 n, i32 legs)
{
    copy = new Vector3[n];
    std::copy_n(points, n, copy);
    lengths = new f32[n]{};
    total = 0;
    for (i32 i = 0; i < legs; ++i)
    {
        lengths[i] = (copy[(i + 1) % n] - copy[i]).Mag();
        total += lengths[i];
    }
}
} // namespace

void mmAnimTrain::ComputeXZCurve(Vector3& a, Vector3& b, Vector3& c, Vector3& d,
                                 Vector4& x, Vector4& y, Vector4& z)
{
    pathCoefficients(TrainHermite, a, b, c, d, x, y, z);
}

void mmAnimTrain::CalculateCubics(i32 i, Vector4& x, Vector4& y, Vector4& z)
{
    if (i < 0 || i >= PointCount || PointCount < 3)
        return;
    Vector3 a, b;
    pathSlopes(Points, PointCount, i, Lengths[i], a, b);
    ComputeXZCurve(Points[i], Points[(i + 1) % PointCount], a, b, x, y, z);
}

void mmAnimTrain::PreCalcCubics()
{
    CurveX = new Vector4[PointCount]{};
    CurveY = new Vector4[PointCount]{};
    CurveZ = new Vector4[PointCount]{};
    for (i32 i = 0; i < PointCount; ++i)
        CalculateCubics(i, CurveX[i], CurveY[i], CurveZ[i]);
}

void mmAnimTrain::SolveXZCurve(Vector3& pos, Vector3& tangent, f32 t)
{
    pathSample(CurveX[*Segment], CurveY[*Segment], CurveZ[*Segment], t, pos, tangent);
}

void mmAnimTrain::GetStart(f32 offset, i32& index, f32& t)
{
    pathOffset(Lengths, PointCount, offset < 0 ? Length + offset : offset, index, t);
}

void mmAnimTrain::SetPathSpeed()
{
    Speed = Duration ? Length / Duration : 0;
}

void mmAnimTrain::SolvePosition(Vector3& pos, f32& angle)
{
    if (pathAdvance(Lengths, PointCount, PointCount, Loop,
                    double(Speed) * *TimeScale * Sim()->GetUpdateDelta(), *Segment, *Progress))
    {
        SolveXZCurve(pos, Tangent, *Progress);
        angle = std::atan2(-Tangent.x, -Tangent.z);
    }
}

void mmAnimTrain::UpdatePathPosition()
{
    Vector3 pos = PathMatrix.m3;
    f32 angle;
    SolvePosition(pos, angle);
    pathFrame(PathMatrix, Tangent);
    PathMatrix.m3 = pos;
}

void mmAnimPlane::CalculateCubics(i32 i, Vector4& x, Vector4& y, Vector4& z)
{
    if (i < 0 || i >= PointCount - 1 || PointCount < 3)
        return;
    pathCoefficients(CatmullBasis, Points[i ? i - 1 : PointCount - 2], Points[i],
                     Points[i + 1], Points[(i + 2) % (PointCount - 1)], x, y, z);
}

void mmAnimPlane::PreCalcCubics()
{
    CurveX = new Vector4[PointCount - 1]{};
    CurveY = new Vector4[PointCount - 1]{};
    CurveZ = new Vector4[PointCount - 1]{};
    for (i32 i = 0; i < PointCount - 1; ++i)
        CalculateCubics(i, CurveX[i], CurveY[i], CurveZ[i]);
}

void mmAnimPlane::SolveVector(f32 t, Vector3& pos, Vector3& tangent)
{
    t = std::clamp(t, 0.0f, 1.0f);
    const f32 t2 = t * t;
    const double t3 = double(t) * t2;
    auto value = [&](const Vector4& v) {
        return f32(t3 * v.x + double(t2) * v.y + double(t) * v.z + v.w);
    };
    auto slope = [&](const Vector4& v) {
        return f32(3.0 * t2 * v.x + 2.0 * t * v.y + v.z);
    };
    const auto& x = CurveX[Segment];
    const auto& y = CurveY[Segment];
    const auto& z = CurveZ[Segment];
    pos.Set(value(x), value(y), value(z));
    tangent.Set(slope(x), slope(y), slope(z));
}

void mmAnimPlane::SetPathSpeed()
{
    Speed = Duration ? Length / Duration : 0;
}

void mmAnimPlane::AdjustPhaseOffsets()
{
    pathOffset(Lengths, PointCount - 1, Length * Phase, Segment, Progress);
}

void mmAnimPlane::SolvePosition(Vector3& pos, f32& angle)
{
    if (pathAdvance(Lengths, PointCount, PointCount - 1, Loop,
                    double(Speed) * *TimeScale * Sim()->GetUpdateDelta(), Segment, Progress))
    {
        SolveVector(Progress, pos, Tangent);
        angle = std::atan2(-Tangent.x, -Tangent.z);
    }
}

void mmAnimPlane::UpdatePathPosition()
{
    Vector3 pos{};
    f32 angle;
    SolvePosition(pos, angle);
    pathFrame(PathMatrix, Tangent);
    if (Spin)
        PathMatrix.Rotate(PathMatrix.m1, Sim()->GetUpdateDelta());
    PathMatrix.m3 = pos + PlaneFudge;
    FromMatrix(PathMatrix);
}

void mmBoat::ComputeXZCurve(Vector3& a, Vector3& b, Vector3& c, Vector3& d)
{
    pathCoefficients(_Hermite, a, b, c, d, CurveX, CurveY, CurveZ);
}

void mmBoat::CalculateCubics(i32 i)
{
    if (i < 0 || i >= PointCount || PointCount < 3)
        return;
    Vector3 a, b;
    pathSlopes(Points, PointCount, i, Lengths[Segment], a, b);
    ComputeXZCurve(Points[i], Points[(i + 1) % PointCount], a, b);
}

void mmBoat::SolveXZCurve(Vector3& pos, Vector3& tangent, f32 t)
{
    pathSample(CurveX, CurveY, CurveZ, t, pos, tangent);
}

void mmBoat::SetPathSpeed()
{
    Speed = Duration ? Length / Duration : 0;
}

void mmBoat::ReverseCalcPathSpeed()
{
    Duration = Speed ? Length / Speed : 0;
}

void mmBoat::AdjustPhaseOffsets()
{
    pathOffset(Lengths, PointCount - 1, Length * Phase, Segment, Progress);
}

void mmBoat::SolvePosition(Vector3& pos, f32& angle)
{
    const i32 old = Segment;
    if (pathAdvance(Lengths, PointCount, PointCount, Loop,
                    double(Speed) * (TimeScale ? *TimeScale : GSFDef) * Sim()->GetUpdateDelta(), Segment, Progress))
    {
        if (old != Segment)
            CalculateCubics(Segment);
        Vector3 tangent;
        SolveXZCurve(pos, tangent, Progress);
        angle = std::atan2(-tangent.x, -tangent.z);
    }
}

void mmBoat::UpdatePathPosition()
{
    SolvePosition(Path.offset_, Path.value_);
}

mmBoat::mmBoat()
{
    AddChild(&Path);
    Path.AddChild(&Local);
    Local.AddChild(&Form);
}

mmBoat::~mmBoat() = default;

void mmBoat::Reset()
{
    Segment = !Loop;
    Progress = 0;
    if (PointCount > 3)
    {
        CalculateCubics(Segment);
        if (Loop)
            AdjustPhaseOffsets();
        SetPathSpeed();
        UpdatePathPosition();
    }
    asNode::Reset();
}

void mmBoat::Update()
{
    if (PointCount > 1 && Active > 0)
        UpdatePathPosition();
    asNode::Update();
}

mmAnimPlane::mmAnimPlane()
{
    Sound = new AudSound(AudSound::GetFreqChange2DFlags(), 1, -1);
    char effect[] = "Airplane";
    Sound->Load(effect, 0);
    Sound->SetVolume(0, -1);
    Sound->SetPriority(23);
    field_6C = 2 * s_fAudioMaxDistance;
}

mmAnimPlane::~mmAnimPlane()
{
    delete[] Points;
    delete[] Lengths;
    delete[] CurveX;
    delete[] CurveY;
    delete[] CurveZ;
    delete Sound;
}

void mmAnimPlane::Init(i32 id, char* name, char* part, Vector3* points, i32 count, i32 loop, f32* scale)
{
    Id = id;
    InitMeshes(name, 7, part, nullptr);
    TimeScale = scale ? scale : &GSFDef;
    Loop = loop;
    if (!points)
        Quitf("mmanim path is null");
    if (count <= 1)
        Abortf("pathvcount>1");
    if (!Loop && count <= 3)
        Abortf("pathvcount>3");
    PointCount = count;
    Progress = 0;
    Segment = !Loop;
    pathInit(Points, Lengths, Length, points, count, count - 1);
    SetPathSpeed();
    if (Loop)
        AdjustPhaseOffsets();
    PreCalcCubics();
    CullCity()->ObjectsChain.Parent(this, 200);
}

void mmAnimPlane::Reset()
{
    Progress = 0;
    Segment = !Loop;
    field_60 = field_64 = field_70 = field_74 = 0;
    field_68 = 1;
    field_6C = 2 * s_fAudioMaxDistance;
    field_78 = -1;
    if (PointCount > 3)
    {
        if (Loop)
            AdjustPhaseOffsets();
        SetPathSpeed();
        UpdatePathPosition();
    }
}

void mmAnimPlane::Update()
{
    if (PointCount > 1)
        UpdatePathPosition();
    UpdateAudio();
}

void ARTS_FASTCALL mmAnimPlane::Draw(i32 lod)
{
    Matrix34 matrix;
    Viewport()->SetWorld(ToMatrix(matrix));
    if (auto* mesh = GetResidentMeshSet(lod, 0, 0))
        mesh->DrawLit(DynamicLighter, 1, nullptr);
}

mmAnimTrain::mmAnimTrain()
{
    Sound = new AudSound(AudSound::GetFreqChange2DFlags(), 1, -1);
    char effect[] = "THEL";
    Sound->Load(effect, 0);
    Sound->SetVolume(0, -1);
    Sound->SetPriority(23);
    field_58 = 2 * s_fAudioMaxDistance;
}

mmAnimTrain::~mmAnimTrain()
{
    delete[] Points;
    delete[] Lengths;
    delete[] CurveX;
    delete[] CurveY;
    delete[] CurveZ;
    // Train cars stay attached to the city object chain, as in the original.
    delete Sound;
}

void mmAnimTrain::Init(i32 id, char* name, char* part, Vector3* points, i32 count, i32 loop, f32* scale)
{
    std::snprintf(Name, sizeof(Name), "%s", name);
    Id = id;
    TimeScale = scale ? scale : &GSFDef;
    Loop = loop;
    if (!points)
        Quitf("mmanim path is null");
    if (count <= 1)
        Abortf("pathvcount>1");
    if (!Loop && count <= 3)
        Abortf("pathvcount>3");
    PointCount = count;
    pathInit(Points, Lengths, Length, points, count, loop ? count : count - 1);
    SetPathSpeed();
    PreCalcCubics();
    Cars = new mmAnimTrainCar[CarCount];
    f32 distance = 0;
    for (i32 i = 0; i < CarCount; ++i)
    {
        Cars[i].Init(name, part);
        i32 index = 0;
        f32 t = 0;
        GetStart(distance, index, t);
        Cars[i].SetStart(f32(index), t);
        distance -= Cars[i].Length - 1;
    }
    Reset();
}

void mmAnimTrain::Reset()
{
    if (PointCount > 3)
        SetPathSpeed();
    field_4C = field_50 = field_5C = field_60 = 0;
    field_54 = 1;
    field_58 = 2 * s_fAudioMaxDistance;
    field_64 = -1;
    for (i32 i = 0; Cars && i < CarCount; ++i)
        Cars[i].Reset();
}

void mmAnimTrain::Update()
{
    for (CurrentCar = 0; Cars && CurrentCar < CarCount; ++CurrentCar)
    {
        auto& car = Cars[CurrentCar];
        Progress = &car.Progress;
        Segment = &car.Segment;
        UpdatePathPosition();
        car.SetMatrix(PathMatrix);
        if (CurrentCar == AudioCar)
            UpdateAudio();
    }
}

void mmAnimTrainCar::Init(char* name, char* part)
{
    InitMeshes(name, 7, part, nullptr);
    if (auto* model = GetDLPTemplate(name))
    {
        Vector3 min{}, max{};
        model->BoundBox(min, max, "H");
        Length = f32(std::fabs(double(max.z) - min.z) + 1.0);
        // GetDLPTemplate transfers one reference, including on cache hits.
        model->Release();
    }
    else
        Length = 10;
    CullCity()->ObjectsChain.Parent(this, 200);
    Reset();
}

void mmAnimTrainCar::SetMatrix(Matrix34& matrix)
{
    FromMatrix(matrix);
    CullCity()->ReparentObject(this);
}

void ARTS_FASTCALL mmAnimTrainCar::Draw(i32 lod)
{
    Matrix34 matrix;
    Viewport()->SetWorld(ToMatrix(matrix));
    if (auto* mesh = GetResidentMeshSet(lod, 0, 0))
        mesh->DrawLit(DynamicLighter, 1, nullptr);
}

void mmAnimTrainCar::Reset()
{
    Segment = StartSegment;
    Progress = StartProgress;
}

void mmAnimTrainCar::SetStart(f32 index, f32 t)
{
    Segment = StartSegment = i32(index);
    Progress = StartProgress = t;
}
'''
