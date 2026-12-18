"""Pedestrian state, sequence playback and traffic lights from the pinned Open1560 sources."""
from hashlib import sha256


def _replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Unexpected pedestrian layout at " + old)
    return text.replace(old, new)


def _lights(text):
    text = _replace(text, "    u8 gap20[0x18];", """public:
    class aiTrafficLightInstance** Lights {};
    aiIntersection* Intersection {};
    i16 Id {};
    i16 Active {};
    i16 Count {};
    f32 Duration {10};
    f32 Elapsed {};""")
    return _replace(text, "    u8 gap30[0x4];", "    i16 State {};\n    i16 field_32 {};")


def _ped(text):
    text = _replace(text, '#include "inst.h"', '#include "inst.h"\n#include "anim.h"')
    text = _replace(text, "    u8 gap2C[0x8];", "    mmAnimInstState Animation;")
    return _replace(text, "    u8 gap20[0xC];", """    mmPed** Peds {};
    i32 Count {};
    i32 First {};""")


def _animation(text):
    text = _replace(text, "class mmAnimation\n", """class agiMeshModel;
class agiLitAnimation;
class bnAnimation;

struct mmAnimationSequence
{
    char* Name {};
    i32 Limit {};
    f32 SpeedZ {};
    f32 SpeedX {};
    i32 Step {};
    agiLitAnimation* Lit {};
    bnAnimation* Skeleton {};
    i32 Offset {};
    char* NextName {};
    i32 Next {};
};

class mmAnimation
""")
    return _replace(text, "    u8 gap0[0x18];", """    i32 Count {};
    mmAnimationSequence* Sequences {};
    i32 field_8 {};
    agiMeshModel* Model {};
    agiMeshModel* LowModel {};
    i32 MeshIndex {};""")


PORTS = {
    "mmai/aiTrafficLight.h": ("26351fb1d4d995f8cdcdf51eec3c79ed4bbdd242ad8859690d8a1efbccbbcc7b", _lights),
    "mmcity/anim.h": ("2cc0a266a8db026146ae7e11d035481dd814018c509f522369349ecb4958cc75", _animation),
    "mmcity/ped.h": ("21e6a193f58330c5f4d5f4dae49657fd3de7f7324a6986b6fa0cc88136e70260", _ped),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 pedestrian assembly")
    return _SOURCE + _ANIMATION


_SOURCE = r'''
#include "agi/viewport.h"
#include "agiworld/meshrend.h"
#include "agiworld/texsort.h"
#include "arts7/sim.h"
#include "mmai/aiIntersection.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiPedestrian.h"
#include "mmai/aipedaudiomanager.h"
#include "mmai/aiTrafficLight.h"
#include "mmai/aiVehicleSpline.h"
#include "mmbangers/active.h"
#include "mmbangers/data.h"
#include "mmcity/cullcity.h"
#include "mmcity/ped.h"
#include "mmcityinfo/state.h"
#include "vector7/randmath.h"
#include <cmath>
#include <cstring>

static_assert(sizeof(aiTrafficLightSet) == sizeof(asNode) + 0x18);
static_assert(sizeof(aiTrafficLightInstance) == 0x34);
static_assert(sizeof(mmPed) == 0x34 && sizeof(mmPedManager) == sizeof(asNode) + 12);
static_assert(sizeof(mmAnimation) == 0x18 && sizeof(mmAnimationSequence) == 0x28);
static_assert(sizeof(aiPedestrian) == 0xac && sizeof(aiPedestrianInstance) == 0x28);
static_assert(offsetof(aiMap, SpeedRacerCheat) == sizeof(asNode) + 0x74);
static_assert(offsetof(mmStatePack, TimeOfDay) == 0x68);
static_assert(offsetof(aiPath, StopLightPos) == 0x80 && offsetof(aiPath, Splines) == 0xa0);
static_assert(offsetof(mmBangerData, CG) == sizeof(asNode) + 4);
static_assert(offsetof(mmBangerData, NumParts) == sizeof(asNode) + sizeof(asBirthRule) + 0x56);

i16 aiTrafficLightSet::ObjCount {};
i32 pedTriCount {};
extern i32 bangerTriCount;

// game.asm 81106–81507. The instance heap owns the fixtures. The set owns
// just the compact array of source paths equipped with traffic lights.
aiTrafficLightSet::aiTrafficLightSet(aiIntersection* intersection)
    : Intersection(intersection), Id(intersection->Id)
{
    for (i32 i = 0; i < intersection->NumSourcePaths; ++i)
        if (intersection->SourcePath(i)->IntersectionType == 1) ++Count;
    Lights = new aiTrafficLightInstance*[Count];
    i32 index = 0;
    for (i32 i = 0; i < intersection->NumSourcePaths; ++i)
    {
        auto* path = intersection->SourcePath(i);
        if (path->IntersectionType != 1) continue;
        auto* light = Lights[index] = new aiTrafficLightInstance;
        light->Init(path->StopLightName, path->StopLightPos[0], path->StopLightPos[1], 0, nullptr);
        path->StopLightIndex = i16(index++);
    }
    ArAssert(index == Count, "nIndex == m_nNumDirections");
}

aiTrafficLightSet::~aiTrafficLightSet()
{
    --ObjCount;
    delete[] Lights;
}

void aiTrafficLightSet::Reset()
{
    Active = 0;
    i32 index = 0;
    for (i32 i = 0; i < Intersection->NumSourcePaths && index < Count; ++i)
    {
        if (Intersection->SourcePath(i)->IntersectionType != 1) continue;
        auto* light = Lights[index++];
        if (!light->TestFlags(INST_FLAG_UNHIT_BANGER)) light->Reset();
    }
    for (i32 i = 0; i < Count; ++i)
        Lights[i]->State = i == 0 ? 3 : 1;
    Elapsed = 0;
}

namespace {
// 1 red, 2 yellow, 3 green. Both thresholds are strict comparisons.
i32 lightPhase(f32& elapsed, f32 duration, f32 dt, f32 speed)
{
    const double next = elapsed + double(dt) * speed;
    elapsed = f32(next);
    if (next > duration)
    {
        elapsed = 0;
        return 1;
    }
    return next > double(duration) - 4 ? 2 : 3;
}
}

void aiTrafficLightSet::Update()
{
    if (!Sim()->IsFullUpdate()) return;
    if (Count)
    {
        const auto phase = lightPhase(Elapsed, Duration, Sim()->GetUpdateDelta(), AIMAP.SpeedRacerCheat);
        if (phase == 1)
        {
            Lights[Active]->State = 1;
            if (++Active == Count) Active = 0;
            Lights[Active]->State = 3;
            if (auto* path = Intersection->SourcePath(Active)) path->ResetVehicleReactTicks();
        }
        else if (phase == 2) Lights[Active]->State = 2;
    }
    asNode::Update();
}

void aiPath::ResetVehicleReactTicks()
{
    for (i32 i = 0; i < NumLanes && i < ARTS_SSIZE32(Splines); ++i)
        if (Splines[i]) Splines[i]->ResetReactTicks();
}

namespace {
Matrix34 lightTransform(const Vector3& a, const Vector3& b, const Vector3& offset)
{
    Vector3 horizontal {b.x - a.x, 0, b.z - a.z};
    horizontal *= horizontal.InvMag();
    Matrix34 result {horizontal, {0, 1, 0}, {-horizontal.z, 0, horizontal.x}, a};
    Vector3 shift;
    shift.Dot3x3(offset, result);
    result.m3 += shift;
    return result;
}
}

b32 aiTrafficLightInstance::Init(aconst char* name, Vector3& a, Vector3& b, i32, aconst char* part)
{
    BangerIndex = i16(BangerDataMgr()->AddBangerDataEntry(name, part));
    auto* data = GetData();
    Vector3 offset = data ? data->CG : Vector3 {};
    InitMeshes(name, 7, part, &offset);
    InitBreakables(name, part, data);
    const bool loaded = MeshIndex != 0;
    if (loaded) FromMatrix(lightTransform(a, b, offset));
    for (auto* glow : {"GLOWREDDAY", "GLOWYELLOWDAY", "GLOWGREENDAY",
                       "GLOWREDNIGHT", "GLOWYELLOWNIGHT", "GLOWGREENNIGHT"})
        AddMeshes(name, 5, xconst(glow), &offset);
    if (loaded)
    {
        CullCity()->ReparentObject(this);
        SetFlags(INST_FLAG_SHADOW);
    }
    return loaded;
}

void ARTS_FASTCALL aiTrafficLightInstance::Draw(i32 lod)
{
    if (Sim()->IsDebugDrawEnabled()) return mmInstance::Draw(lod);
    auto* data = GetData();
    Matrix34 world;
    Viewport()->SetWorld(ToMatrix(world));
    auto* mesh = GetResidentMeshSet(lod, 0, 0);
    const i32 before = agiPolySet::TriCount;
    if (mesh)
    {
        mesh->DrawLit(StaticLighter, MESH_DRAW_CLIP, nullptr);
        auto* active = BangerActiveMgr()->GetActive(this);
        if (active && active->Particles.GetNumActive())
        {
            auto& web = CullCity()->RenderWeb;
            if (web.PtxCount >= 0 && web.PtxCount < ARTS_SSIZE32(web.Particles))
                web.Particles[web.PtxCount++] = &active->Particles;
        }
    }
    if (TestFlags(INST_FLAG_UNHIT_BANGER) && data && MeshIndex)
    {
        const i32 index = data->NumParts + State + (MMSTATE.TimeOfDay == mmTimeOfDay::Night ? 3 : 0);
        if (index >= 0 && MeshIndex - 1 + index < MeshSetSetCount)
            if (auto* glow = GetMeshSet(INST_LOD_HIGH, index)) glow->Draw(MESH_DRAW_CLIP);
    }
    bangerTriCount = i32(u32(bangerTriCount) + u32(agiPolySet::TriCount) - u32(before));
}

// game.asm 187709–187885 and 188281–188344. The original Draw updates
// only the viewport and records the triangle counter difference.
mmPed::mmPed() = default;
mmPedManager::mmPedManager() = default;

i32 mmAnimation::LookupSequence(char* name)
{
    for (i32 i = 0; i < Count; ++i)
        if (!std::strcmp(Sequences[i].Name, name)) return i;
    return -1;
}

namespace {
void setPedSequence(mmAnimInstState& state, i32 index)
{
    if (index < 0 || index >= state.Anim->Count)
    {
        Quitf("Sequence %d out of range 0...%d", index, state.Anim->Count - 1);
        return;
    }
    state.CurrentSequence = u8(index);
    state.Frame = 0;
    state.NextSequence = u8(state.Anim->Sequences[index].Next);
}
}

void mmAnimInstState::Update()
{
    if (CurrentSequence >= Anim->Count)
        Quitf("Sequence %d out of range 0...%d", CurrentSequence, Anim->Count - 1);
    const auto& seq = Anim->Sequences[CurrentSequence];
    if (seq.Step == -1)
    {
        Frame = i16(u16(Frame) - u16(FrameDelta));
        if (Frame > seq.Limit) return;
    }
    else if (seq.Step == 1)
    {
        Frame = i16(u16(Frame) + u16(FrameDelta));
        if (Frame < seq.Limit) return;
    }
    else if (!FrameDelta) return;
    setPedSequence(*this, NextSequence);
}

void mmPed::Init(char* name, Vector3& position)
{
    Animation.Anim = GetAnimation(name);
    setPedSequence(Animation, 0);
    MeshIndex = u16(Animation.Anim->MeshIndex);
    const double angle = -3.1415927f - double(frand()) * -6.2831855f;
    Rotation = {f32(std::cos(angle)), f32(std::sin(angle))};
    Position = position;
    CullCity()->ReparentObject(this);
}

void mmPed::Update()
{
    Animation.Update();
    CullCity()->ReparentObject(this);
}

void ARTS_FASTCALL mmPed::Draw(i32)
{
    const i32 before = agiPolySet::TriCount;
    Matrix34 matrix;
    Viewport()->SetWorld(mmYInstance::ToMatrix(matrix));
    pedTriCount = i32(u32(pedTriCount) + u32(agiPolySet::TriCount) - u32(before));
}

Matrix34& ARTS_FASTCALL mmPed::ToMatrix(Matrix34& matrix)
{
    mmYInstance::ToMatrix(matrix);
    const auto& camera = Viewport()->GetParams().Camera;
    matrix.m0 = camera.m0;
    matrix.m1 = camera.m1;
    return matrix;
}

void mmPedManager::Update()
{
    for (i32 i = First; i < Count; ++i) Peds[i]->Update();
    asNode::Update();
}

namespace {
agiMeshSet* pedestrianShadow;
}

namespace pedMotion {
i16 pedestrianVoiceA, pedestrianVoiceB;
f32 pedestrianBasis[4][4];
i32 sequenceIds[20] {-1};
u32 walkStates;
}

// game.asm 86435–86472, 94091–94110.
aiPedestrian::aiPedestrian()
    : SoundIndex(-1), Pan(0), field_30(1), field_34(0), Distance(100000), Voice(nullptr)
{
    static_assert(offsetof(aiPedestrian, SoundIndex) == 0xe && offsetof(aiPedestrian, Matrix) == 0x3c);
    static_assert(offsetof(aiPedestrian, NextAvailable) == 0x98 && offsetof(aiPedestrian, Voice) == 0xa8);
    constexpr f32 basis[4][4] {{2,-2,1,1}, {-3,3,-2,-1}, {0,0,1,0}, {1,0,0,0}};
    std::memcpy(pedMotion::pedestrianBasis, basis, sizeof(basis));
    pedMotion::pedestrianVoiceA = pedMotion::pedestrianVoiceB = -1;
}

aiPedestrian::~aiPedestrian()
{
    pedestrianShadow = nullptr;
}

void aiPedestrian::Reset()
{
    if (SoundIndex != -1) AIPEDAUDMGRPTR->Remove(this, SoundIndex);
    Pan = field_34 = 0;
    Distance = 100000;
}
'''


_ANIMATION = r'''
#include "agiworld/getmesh.h"
#include "agiworld/getmodel.h"
#include "agiworld/meshmodel.h"
#include "agiworld/quality.h"
#include "agiworld/skeleton.h"
#include "data7/hash.h"
#include "data7/memstat.h"
#include "stream/fsystem.h"
#include "stream/stream.h"
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <string>

extern HashTable& AnimationHash;
extern HashTable& MissingAnimationHash;

namespace {
enum PedSequence {
    Stand, StandWalk, Walk, WalkStand, StandAntic, WalkAntic, AnticWalk,
    Antic, AnticLDive, AnticRDive, LDive, RDive, LDiveStand, RDiveStand,
    WalkLDive, WalkRDive, Run, Backup, BackupWalk, RunWalk, PedSequenceCount
};
using pedMotion::sequenceIds;
using pedMotion::walkStates;

// game.asm 86473–86703. The sequence IDs and the common state mask are
// initialized from the first set of animations, shared among pedestrians.
void lookupPedSequences(mmAnimation& animation)
{
    char labels[][16] {
        "STAND", "STAND_WALK", "WALK", "WALK_STAND", "STAND_ANTIC", "WALK_ANTIC", "ANTIC_WALK",
        "ANTIC", "ANTIC_LDIVE", "ANTIC_RDIVE", "LDIVE", "RDIVE", "LDIVE_STAND", "RDIVE_STAND",
        "WALK_LDIVE", "WALK_RDIVE", "RUN", "BACKUP", "BACKUP_WALK", "RUN_WALK"
    };
    static_assert(ARTS_SSIZE32(labels) == PedSequenceCount);
    for (i32 i = 0; i < PedSequenceCount; ++i)
        sequenceIds[i] = animation.LookupSequence(labels[i]);
    walkStates = 0;
    for (auto id : {BackupWalk, Backup, Stand, WalkStand, Walk, StandWalk})
        walkStates |= 1u << (u32(sequenceIds[id]) & 31);
}

i32 pedestrianLod(f32 distance, f32 scale, i32 quality)
{
    constexpr f32 thresholds[] {30, 35, 40, 50};
    return double(distance) * scale < thresholds[std::clamp(quality, 0, 3)] ? 3 : 1;
}

void shadowCorners(Vector3* points, const Vector3& min, const Vector3& max)
{
    points[0] = {min.x, 0, min.z};
    points[1] = {min.x, 0, max.z};
    points[2] = {max.x, 0, max.z};
    points[3] = {max.x, 0, min.z};
}
}

void aiPedestrian::Init(char* name, i32 id, i32 alternate)
{
    field_10 = alternate == 0;
    Instance = new aiPedestrianInstance;
    Instance->SetFlags(INST_FLAG_SHADOW | INST_FLAG_2000);
    Instance->Owner = this;
    auto* animation = Instance->Animation.Anim = GetAnimation(name);
    if (!animation) return;
    Instance->MeshIndex = u16(animation->MeshIndex);
    const auto variants = animation->Model->ColorVariantCount;
    Instance->Variant = variants ? irand() % variants : 0;
    if (!pedestrianShadow)
    {
        pedestrianShadow = GetMeshSet("pedshws"_xconst, "PEDSTNSHW"_xconst, nullptr, 0x101);
        ArAssert(!pedestrianShadow || pedestrianShadow->VertexCount == 4, "_pmShadow->VertexCount == 4");
    }
    if (pedMotion::sequenceIds[Stand] == -1) lookupPedSequences(*animation);
    Id = i16(id);
}

Matrix34& ARTS_FASTCALL aiPedestrianInstance::ToMatrix(Matrix34&)
{
    return Owner->Matrix;
}

void ARTS_FASTCALL aiPedestrianInstance::FromMatrix(const Matrix34&)
{
    Quitf("Can't set the position of an aiPedestrian through instance API!");
}

Vector3& ARTS_FASTCALL aiPedestrianInstance::GetPos()
{
    return Owner->Matrix.m3;
}

i32 aiPedestrianInstance::ComputeLod(f32 distance, f32 scale)
{
    return pedestrianLod(distance, scale, agiRQ.TerrainQuality);
}

void ARTS_FASTCALL aiPedestrianInstance::Draw(i32 lod)
{
    const auto before = agiPolySet::TriCount;
    auto matrix = Owner->Matrix;
    matrix.Scale(BoneScale);
    Viewport()->SetWorld(matrix);
    const auto& seq = Animation.Anim->Sequences[Animation.CurrentSequence];
    const auto flags = MESH_DRAW_CLIP | MESH_DRAW_VARIANT(u32(Variant));
    const auto frame = seq.Offset + Animation.Frame;
    if (lod == 3 || BoneScale > 1.5f)
        Animation.Anim->Model->ModelDrawLit(DynamicLighter, flags, seq.Lit, frame);
    else
        Animation.Anim->LowModel->ModelDrawSkel(flags, seq.Skeleton, frame);
    field_24 = lod + 1;
    pedTriCount = i32(u32(pedTriCount) + u32(agiPolySet::TriCount) - u32(before));
}

void ARTS_FASTCALL aiPedestrianInstance::DrawShadow()
{
    Viewport()->SetWorld(Owner->Matrix);
    const auto& seq = Animation.Anim->Sequences[Animation.CurrentSequence];
    const auto* bounds = seq.Lit->Bounds + 2 * (seq.Offset + Animation.Frame);
    Vector3 corners[4];
    shadowCorners(corners, bounds[0], bounds[1]);
    if (pedestrianShadow && pedestrianShadow->Geometry(MESH_DRAW_CLIP, corners, nullptr) <= 255)
        pedestrianShadow->FirstPass(nullptr, pedestrianShadow->TexCoords, 0xffffffffu);
}

namespace {
struct SequenceRow
{
    char* name {};
    char* clip {};
    i32 first {};
    i32 last {};
    char* next {};
};

bool parseSequence(char* line, SequenceRow& result)
{
    // The four authored motion columns are read before the transition label.
    // Both velocity fields are subsequently replaced by the root motion.
    char* fields[9] {};
    i32 count = 0;
    while (*line && count < 9)
    {
        line += std::strspn(line, ",\r\n");
        if (!*line) break;
        fields[count++] = line;
        line += std::strcspn(line, ",\r\n");
        if (*line) *line++ = '\0';
    }
    if (count < 8) return false;
    auto frame = [](char* s, i32& out) {
        char* end;
        const long value = std::strtol(s, &end, 10);
        if (s == end || value <= 0 || value >= 0x7fffffff) return false;
        out = i32(value - 1);
        return true;
    };
    result.name = fields[0];
    result.clip = fields[1];
    result.next = fields[8];
    return frame(fields[2], result.first) && frame(fields[3], result.last);
}

// Only the horizontal coordinates contribute to the four-point shadow.
void poseBounds(Vector3* bounds, const Vector3* vertices, const Matrix34* matrices,
                const u8* counts, i32 bones)
{
    bounds[0] = {1.e10f, 1.e10f, 1.e10f};
    bounds[1] = {-1.e10f, -1.e10f, -1.e10f};
    for (i32 bone = 0; bone < bones; ++bone)
    {
        for (i32 vertex = 0; vertex < counts[bone]; ++vertex)
        {
            Vector3 point;
            point.Dot(*vertices++, matrices[bone]);
            bounds[0].x = std::min(bounds[0].x, point.x);
            bounds[1].x = std::max(bounds[1].x, point.x);
            bounds[0].z = std::min(bounds[0].z, point.z);
            bounds[1].z = std::max(bounds[1].z, point.z);
        }
    }
}

// game.asm 188764–188959. Stabilize the clip's root displacement in XZ
// and translate the already computed bounds by the same amounts.
void prepareSequence(mmAnimationSequence& seq, Vector3** frames, Vector3* bounds,
                     i32 frameCount, i32 first, i32 last)
{
    first = std::min(first, frameCount - 1);
    last = std::min(last, frameCount - 1);
    const i32 span = last - first;
    const Vector3 start = frames[first][0];
    const Vector3 end = frames[last][0];
    const double dx = double(start.x) - end.x;
    const double dz = double(start.z) - end.z;
    const f32 stepX = span ? f32(dx / span) : 0;
    const f32 stepZ = span ? f32(dz / span) : 0;
    for (i32 i = first; i <= last; ++i)
    {
        const Vector3 shift {f32(double(stepX) * (i - first) - start.x), 0,
                             f32(double(stepZ) * (i - first) - start.z)};
        frames[i][0] += shift;
        bounds[2 * i] += shift;
        bounds[2 * i + 1] += shift;
    }
    seq.Offset = first;
    seq.Step = (span > 0) - (span < 0);
    seq.Limit = span + 1;
    const double duration = double(seq.Limit) * .03333f;
    seq.SpeedZ = duration ? f32(dz / duration) : 0;
    seq.SpeedX = duration ? f32(dx / duration) : 0;
}
}

namespace {
void computePedestrianBounds(agiLitAnimation& clip)
{
    auto& model = *clip.Model;
    auto& skeleton = model.Skeleton;
    if (model.MatrixCount < 0 || model.MatrixCount > skeleton.BoneCount ||
        (model.MatrixCount && (!model.VertexCounts || !model.Vertices || !skeleton.Matrices)))
        Quitf("Invalid animation model transforms");
    u32 used = 0;
    for (i32 i = 0; i < model.MatrixCount; ++i)
    {
        if (model.VertexCounts[i] > model.VertexCount - used)
            Quitf("Animation vertex groups exceed model size");
        used += model.VertexCounts[i];
    }
    const auto frames = clip.Animation->FrameCount;
    clip.Bounds = new Vector3[2 * frames];
    for (i32 i = 0; i < frames; ++i)
    {
        skeleton.Pose(clip.Animation->Frames[i]);
        skeleton.Transform(nullptr);
        poseBounds(clip.Bounds + 2 * i, model.Vertices, skeleton.Matrices, model.VertexCounts, model.MatrixCount);
    }
}

agiLitAnimation* loadPedestrianClip(agiMeshModel* model, char* name, char* clipName)
{
    auto* animation = new bnAnimation;
    if (!animation->Load(clipName) || !animation->Frames || animation->FrameCount < 1 ||
        u32(animation->FrameCount) > 0x7fffffffu / (2 * sizeof(Vector3)))
        Quitf("Couldn't load animation seq. '%s'", clipName);
    if (model->Skeleton.BoneCount != animation->VectorCount - 1)
        Quitf("Animation channel count does not match the model: %s", clipName);
    const auto path = std::string("rex/") + name + "_" + clipName + ".pn";
    auto file = arts_fopen(path.c_str(), "r");
    const bool cache = bool(file);
    auto* lit = new agiLitAnimation(model, animation, file.release());
    if (!lit->Normals || !lit->Normals[0] || model->AdjunctCount > 0x7fffffffu / u32(animation->FrameCount))
        Quitf("Invalid animation normals: %s", clipName);
    if (!cache)
    {
        auto output = arts_fopen(path.c_str(), "w");
        const isize size = isize(model->AdjunctCount * u32(animation->FrameCount));
        if (!output || output->Write(lit->Normals[0], size) != size)
            Quitf("Fatal error writing normals file: %s", path.c_str());
    }
    computePedestrianBounds(*lit);
    return lit;
}
}

// game.asm 188345–189045. Two passes over the sequence list. Pose data
// is shared by rows using the same clip, with the original per-file cache.
void mmAnimation::Load(char* name, Stream* input)
{
    HashTable clips(4, "Animation clips");
    MemStat memory("mmAnimation::Load");
    char line[128];
    Count = 0;
    input->Seek(0);
    while (input->Gets(line, sizeof(line)))
    {
        if (line[0] == '#') continue;
        ++Count;
    }
    if (Count < 1 || Count > 256)
        Quitf("Invalid animation sequence count for '%s'", name);
    Sequences = new mmAnimationSequence[Count];
    input->Seek(0);
    i32 index = 0;
    while (input->Gets(line, sizeof(line)))
    {
        if (line[0] == '#') continue;
        SequenceRow row;
        if (index >= Count || !parseSequence(line, row))
            Quitf("Invalid animation sequence %d in '%s'", index, name);
        auto& seq = Sequences[index++];
        seq.Name = arts_strdup(row.name);
        if (row.next) seq.NextName = arts_strdup(row.next);
        auto* clip = static_cast<agiLitAnimation*>(clips.Access(row.clip));
        if (!clip)
        {
            clip = loadPedestrianClip(Model, name, row.clip);
            clips.Insert(row.clip, clip);
        }
        seq.Lit = clip;
        seq.Skeleton = clip->Animation;
        prepareSequence(seq, seq.Skeleton->Frames, clip->Bounds, seq.Skeleton->FrameCount, row.first, row.last);
    }
    if (index != Count) Quitf("Incomplete animation sequence list for '%s'", name);
    for (i32 i = 0; i < Count; ++i)
    {
        auto& seq = Sequences[i];
        if (!seq.NextName) continue;
        seq.Next = LookupSequence(seq.NextName);
        if (seq.Next < 0) Quitf("Unknown transition state '%s' from '%s'", seq.NextName, seq.Name);
    }

    if (u32(mmInstance::MeshSetSetCount) >= mmInstance::MaxMeshSetSets)
        Quitf("Animation mesh table full");
    auto& meshes = mmInstance::MeshSetTable[mmInstance::MeshSetSetCount++];
    meshes.Meshes[1] = meshes.Meshes[2] = nullptr;
    meshes.Meshes[3] = Model;
    meshes.Bound = nullptr;
    MeshIndex = mmInstance::MeshSetSetCount;
}

mmAnimation* GetAnimation(char* name)
{
    if (auto* found = static_cast<mmAnimation*>(AnimationHash.Access(name))) return found;
    if (MissingAnimationHash.Access(name)) return nullptr;
    auto file = OpenFile(name, "anim", ".csv", 0, nullptr);
    if (!file)
    {
        MissingAnimationHash.Insert(name, reinterpret_cast<void*>(1));
        Quitf("Unknown animation sequence file: '%s'", name);
    }
    auto* animation = new mmAnimation;
    AnimationHash.Insert(name, animation);
    animation->Model = GetModel(name, nullptr, nullptr);
    std::string low(name);
    const auto split = low.rfind('_');
    if (split == std::string::npos) Quitf("Invalid animation model name '%s'", name);
    low.replace(split, std::string::npos, "_low");
    animation->LowModel = GetModel(low.data(), name, name);
    if (!animation->Model || !animation->LowModel) Quitf("Missing animation model '%s'", name);
    animation->Load(name, file.get());
    return animation;
}
'''
