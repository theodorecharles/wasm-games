"""Owner city mesh groups, terrain cells and breakable city objects in Open1560."""

from hashlib import sha256


SOURCES = ("mmbangers/active.cpp",)


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 city object assembly")
    return _CPP + _CELLS + _DRAW + _DATA


_CPP = r'''// Generated from the pinned GPL-3.0 Open1560 game.asm.
#include "agi/texdef.h"
#include "agiworld/getmesh.h"
#include "agiworld/meshrend.h"
#include "agiworld/texsort.h"
#include "data7/hash.h"
#include "mmbangers/active.h"
#include "mmbangers/banger.h"
#include "mmbangers/data.h"
#include "mmcity/cellrend.h"
#include "mmcity/cullcity.h"
#include "mmcity/inst.h"
#include "mmdyna/bndtmpl.h"
#include "stream/problems.h"
#include <algorithm>
#include <cstdint>
#include <optional>
#include <string>

static_assert(sizeof(mmCellRenderer) == 0x48);
static_assert(sizeof(mmBangerInstance) == 0x1c && sizeof(mmHitBangerInstance) == 0x50);
static_assert(sizeof(mmUnhitBangerInstance) == 0x30);
static_assert(sizeof(mmInstance::MeshSetTableEntry) == 0x14);

// Constructed in slots 66, 106 and 107 by the engine startup unit.
extern HashTable& mmMeshSetsByName;
extern HashTable& mmMissingMeshSets;
extern HashTable& mmBangersByName;
extern HashTable& mmMissingBangers;

i32 mmInstance::GetMeshSetSet(aconst char* name, i32 flags, aconst char* part, Vector3* offset)
{
    if (!name) return 0;
    std::string key(name);
    if (part) key.append("_").append(part);
    if (!MeshSetSetCount && (mmMeshSetsByName.Size() || mmMissingMeshSets.Size()))
    {
        mmMeshSetsByName.Kill();
        mmMissingMeshSets.Kill();
    }
    if (void* found = mmMeshSetsByName.Access(key.c_str()))
        return static_cast<i32>(reinterpret_cast<std::uintptr_t>(found));
    if (mmMissingMeshSets.Access(key.c_str())) return 0;
    if (MeshSetSetCount < 0 || MeshSetSetCount >= MaxMeshSetSets)
    {
        Abortf("MeshSetSetCount < MaxMeshSetSets");
        return 0;
    }

    auto& entry = MeshSetTable[MeshSetSetCount];
    flags |= MESH_SET_PLANES;
    constexpr const char* endings[] {"VL", "L", "M", "H"};
    for (i32 lod = INST_LOD_HIGH; lod >= INST_LOD_VLOW; --lod)
    {
        std::string group;
        if (part) group.append(part).append("_");
        group.append(endings[lod]);
        auto*& mesh = entry.Meshes[lod];
        mesh = ::GetMeshSet(name, group.c_str(), offset, flags);
        if (part && !mesh && lod == INST_LOD_HIGH)
            mesh = ::GetMeshSet(name, part, offset, flags);
    }
    auto*& low = entry.Meshes[INST_LOD_LOW];
    auto*& medium = entry.Meshes[INST_LOD_MED];
    auto*& high = entry.Meshes[INST_LOD_HIGH];
    if (!low)
    {
        if (!medium) RegisterProblem("Missing medium and low LOD's", key.c_str(), nullptr);
        else if (medium->VertexCount != 4)
            RegisterProblem("Missing low LOD, medium LOD has more than 4 verts", key.c_str(), nullptr);
        else (low = medium)->AddRef();
    }
    if (low && !medium) (medium = low)->AddRef();
    if (medium && !high) (high = medium)->AddRef();

    if (!high)
    {
        mmMissingMeshSets.Insert(key.c_str(), reinterpret_cast<void*>(1));
        RegisterProblem("Herbert! Object Missing!", key.c_str(), nullptr);
        // Reserve missing slots too. Instances index subsequent parts by offset.
        ++MeshSetSetCount;
        return 0;
    }

    entry.Bound = nullptr;
    if (!(flags & MESH_SET_NO_BOUND))
    {
        const bool breakable = (flags & MESH_SET_BREAKABLE) != 0;
        std::string boundName(name);
        if (breakable && part) boundName.append("_break");
        boundName.append("_bnd");
        entry.Bound = mmBoundTemplate::GetBoundTemplate(
            boundName.c_str(), breakable ? part : nullptr, offset, 1, 0, 0, 0, 1).release();
        if (!entry.Bound)
        {
            RegisterProblem("No bound object, using bounding box for bound", key.c_str(), nullptr);
            high->MakeResident();
            std::string group(part ? part : "");
            entry.Bound = mmBoundTemplate::MakeBox(boundName.data(), part ? group.data() : nullptr,
                static_cast<i32>(high->VertexCount), high->Vertices, nullptr);
            high->UnlockAndFree();
        }
    }
    MeshSetNames[MeshSetSetCount] = arts_strdup(key.c_str());
    ++MeshSetSetCount;
    mmMeshSetsByName.Insert(key.c_str(), reinterpret_cast<void*>(static_cast<std::uintptr_t>(MeshSetSetCount)));
    return MeshSetSetCount;
}

namespace {
f32 bangerDistance {};
// Card tables own allocations in the current city heap. Destroy them
// with their texture before the engine restarts that heap.
std::optional<agiMeshCardInfo> glowCard, halfGlowCard;
Rc<agiTexDef> glowTexture;
agiMeshCardVertex halfGlowVertices[4] {
    {-1, -1, 0, 0}, {1, -1, 1, 0}, {1, 0, 1, 0.5f}, {-1, 0, 0, 0.5f}
};
}

i32 ExpensiveShadows = 1;

i32 mmBangerInstance::ComputeLod(f32 distance, f32 scale)
{
    bangerDistance = distance;
    return mmInstance::ComputeLod(distance, scale);
}

void mmUnhitBangerInstance::InitBreakables(aconst char* name, aconst char* part, mmBangerData* data)
{
    if (part || !data || !data->PartNames) return;
    for (i32 i = 0; i < data->NumParts; ++i)
    {
        auto* group = data->PartNames[i];
        if (!group) continue;
        if (auto* child = BangerDataMgr()->GetBangerData(name, group))
            child->MeshIndex = GetMeshSetSet(name,
                MESH_SET_UV | MESH_SET_NORMAL | MESH_SET_CPV | MESH_SET_BREAKABLE, group, &child->CG);
    }
}

void mmUnhitBangerInstance::Reset()
{
    auto* data = GetData();
    if (!data) return;
    if (data->CollisionType != BANGER_COLLISION_TYPE_1)
    {
        if (TestFlags(INST_FLAG_UNHIT_BANGER)) return;
        i16 old = ChainId;
        ChainId = -1;
        CullCity()->ObjectsChain.Parent(this, old);
    }
    SetFlags(INST_FLAG_UNHIT_BANGER | INST_FLAG_COLLIDER);
}

void mmBangerManager::Init(i32 capacity)
{
    if (capacity <= 0 || static_cast<usize>(capacity) > (SIZE_MAX - sizeof(usize)) / sizeof(*Bangers))
        Quitf("Invalid hit object capacity");
    if (Bangers)
    {
        Reset();
        delete[] Bangers;
    }
    NextBanger = 0;
    MaxBangers = capacity;
    Bangers = new mmHitBangerInstance[capacity];
    glowTexture = GetPackedTexture("fxltglow", 0);
    glowCard.emplace().Init(4, agiMeshSet::DefaultQuad, 1, 1, 1);
    halfGlowCard.emplace().Init(4, halfGlowVertices, 1, 1, 1);
}

void mmBangerManager::Reset()
{
    NextBanger = 0;
    for (i32 i = 0; i < MaxBangers; ++i)
        Bangers[i].Detach();
}
'''


_CELLS = r'''
#include "agi/rsys.h"
#include "agi/viewport.h"
#include "agiworld/quality.h"
#include "arts7/camera.h"
#include "arts7/sim.h"
#include "mmbangers/dof.h"
#include "mmcityinfo/state.h"
#include "stream/stream.h"
#include "vector7/algmath.h"
#include "vector7/const.h"
#include "vector7/geomath.h"
#include <cmath>
#include <cstring>
#include <vector>

i32 CRPass1Only {}, CRPass3Only {}, CRPassBoth {};
i32 CellTypeCount[3] {}, CellTriCount[3] {};
i32 DrawLabelFArg {}, DrawLabelPArg {};
Stream* StaticLog {};
extern f32 BuildingMaxDist, LightDistances[4];

f32 Vector3::Dist(const Vector3& p) const
{
    const double dx = double(x) - p.x, dy = double(y) - p.y, dz = double(z) - p.z;
    const double squared = dx * f32(dx) + (dy * f32(dy) + dz * dz);
    if (MathSpeed == 0) return f32(std::sqrt(squared));
    const f32 length2 = f32(squared);
    return MathSpeed == 1 ? invsqrtf_fast(length2) * length2 : sqrtf_faster(length2);
}

namespace {
i16 cityRoomFlags(i32 index, i32 flags, bool chicago)
{
    if (chicago)
    {
        if (index < 200 || index == 513 || index == 646 || (flags & ROOM_FLAG_4))
            flags |= ROOM_FLAG_20;
        if ((flags & ROOM_FLAG_10) || index == 36) flags |= ROOM_FLAG_40;
        if (index == 5) flags |= ROOM_FLAG_80;
        if (index == 1379 || index == 1352) flags |= ROOM_FLAG_100;
    }
    return i16(flags);
}

// SlideData is a little-endian count followed by sorted, unsigned byte
// deltas into the adjunct array. A fourth surface index of zero is a triangle.
u8* encodeWaterSlide(const agiMeshSet& mesh, u32 texture)
{
    if (!texture || !mesh.SurfaceIndices || !mesh.TextureIndices || mesh.AdjunctCount > 65536)
        return nullptr;
    std::vector<u8> used(mesh.AdjunctCount);
    for (u32 face = 0; face < mesh.SurfaceCount; ++face)
    {
        if (mesh.TextureIndices[face] != texture) continue;
        if (face >= mesh.IndicesCount / 4) return nullptr;
        const auto* indices = mesh.SurfaceIndices + face * 4;
        for (i32 k = 0; k < (indices[3] ? 4 : 3); ++k)
        {
            if (indices[k] >= mesh.AdjunctCount) return nullptr;
            used[indices[k]] = 1;
        }
    }
    const auto count = std::count(used.begin(), used.end(), 1);
    if (count > 65535) return nullptr;
    std::vector<u8> deltas;
    deltas.reserve(count + 2);
    deltas.push_back(u8(count));
    deltas.push_back(u8(count >> 8));
    u32 previous = 0;
    for (u32 i = 0; i < mesh.AdjunctCount; ++i)
        if (used[i])
        {
            if (i - previous > 255) return nullptr;
            deltas.push_back(u8(i - previous));
            previous = i;
        }
    auto* result = new u8[deltas.size()];
    std::copy(deltas.begin(), deltas.end(), result);
    return result;
}

void slideWater(agiMeshSet& mesh, const u8* slide, f32 elapsed)
{
    if (!mesh.TexCoords || !mesh.VertexIndices || !mesh.Vertices) return;
    const f32 phase = f32(std::fmod(double(elapsed) * -0.1f, 1.0));
    const u32 count = slide[0] + (u32(slide[1]) << 8);
    u32 index = 0;
    for (u32 i = 0; i < count; ++i)
    {
        index += slide[i + 2];
        if (index >= mesh.AdjunctCount) return;
        const u32 vertex = mesh.VertexIndices[index];
        if (vertex < mesh.VertexCount)
            mesh.TexCoords[index].x = f32(phase - double(mesh.Vertices[vertex].x) * -0.1);
    }
}

agiMeshSet* cellBoundsMesh(agiMeshSet* const* meshes)
{
    return meshes[2] ? meshes[2] : (meshes[7] ? meshes[7] : meshes[6]);
}

i32 terrainLod(f32 distance, const f32* limits)
{
    return distance > limits[0] ? 0 : (distance > limits[1] ? 1 : 2);
}
}

mmCellRenderer::mmCellRenderer() = default;

void mmCellRenderer::Init(aconst char* name, i32 index, i32 flags, i32 room, i32 count, i32* tags)
{
    if (!name || index <= 0 || index > 32767 || count < 0 || count > 32767 || (count && !tags))
        Quitf("Invalid cell or visit tags");
    Index = i16(index);
    RoomFlags = cityRoomFlags(index, room, CHICAGO != 0);
    delete[] VisitTags;
    delete[] SlideData;
    VisitTags = nullptr;
    SlideData = nullptr;
    VisitTagCount = i16(count);
    if (count)
    {
        VisitTags = new u16[count];
        for (i32 i = 0; i < count; ++i) VisitTags[i] = u16(tags[i]);
    }
    std::fill_n(Meshes, 8, nullptr);
    auto load = [&](i32 slot, i32 bit, const char* suffix) {
        if (flags & bit)
            Meshes[slot] = ::GetMeshSet(name, arts_formatf<48>("CULL%02d%s", index, suffix),
                nullptr, MESH_SET_UV | MESH_SET_NORMAL | MESH_SET_CPV);
    };
    load(2, 0x18, flags & 16 ? "" : "_H");
    load(0, 2, "_L");
    load(1, 4, "_M");
    load(3, 1, "_A");
    if (flags & 31)
    {
        if (flags & 0x1e0) ++CRPassBoth;
        else ++CRPass1Only;
    }
    else if (flags & 0x1e0) ++CRPass3Only;
    load(6, 0x100, "_H2");
    load(4, 0x40, "_L2");
    load(5, 0x80, "_M2");
    load(7, 0x20, "_A2");
    auto* bounds = cellBoundsMesh(Meshes);
    if (!bounds)
    {
        Displayf("Flags nlod=%d h=%d m=%d l=%d a=%d h2=%d m2=%d l2=%d a2=%d",
            flags & 16, flags & 8, flags & 4, flags & 2, flags & 1,
            flags & 256, flags & 128, flags & 64, flags & 32);
        Quitf("Group CULL%02d (or _H) is missing from city '%s'", index, name);
    }
    if (StaticLog)
        arts_fprintf(StaticLog, "%d,%d,%d,%d,%d,%d,%d,%d,%d\n", index,
            GetPolyInfo(Meshes[0]), GetPolyInfo(Meshes[1]), GetPolyInfo(Meshes[2]), GetPolyInfo(Meshes[3]),
            GetPolyInfo(Meshes[4]), GetPolyInfo(Meshes[5]), GetPolyInfo(Meshes[6]), GetPolyInfo(Meshes[7]));
    for (i32 base : {0, 4})
    {
        if (!Meshes[base + 1]) Meshes[base + 1] = Meshes[base + 2];
        if (!Meshes[base]) Meshes[base] = Meshes[base + 1];
    }
    CellMagnitude = 0;
    if (bounds->Vertices)
        GetBoundInfo(bounds->VertexCount, bounds->Vertices, nullptr, nullptr, &CellCenter, &CellMagnitude);
    if (auto* mesh = Meshes[7]; mesh && (RoomFlags & ROOM_FLAG_4))
    {
        mesh->MakeResident();
        u32 water = 0;
        if (mesh->Textures && mesh->VariationCount && mesh->Textures[0])
            for (u32 i = 1; i <= mesh->TextureCount; ++i)
                if (auto* tex = mesh->Textures[0][i]; tex && !std::strncmp(tex->Tex.Name, "T_WATER", 7))
                    water = i;
        SlideData = encodeWaterSlide(*mesh, water);
        mesh->Unlock();
    }
}

void mmCellRenderer::Cull(b32 subCull)
{
    Viewport()->SetWorld(IDENTITY);
    auto* city = CullCity();
    if (!CellMagnitude)
    {
        auto* mesh = cellBoundsMesh(Meshes);
        if (!mesh) return;
        if (!mesh->LockIfResident())
        {
            mesh->PageIn();
            return;
        }
        if (mesh->Vertices)
            GetBoundInfo(mesh->VertexCount, mesh->Vertices, nullptr, nullptr, &CellCenter, &CellMagnitude);
        mesh->Unlock();
    }
    if (u32(agiRQ.TerrainQuality) >= 4) Quitf("Invalid terrain quality");
    const i32 quality = agiRQ.TerrainQuality;
    const f32 distance = city->Camera->GetCameraMatrix()->m3.Dist(CellCenter) - CellMagnitude;
    i32 lod = terrainLod(distance, StaticTerrainLodTable[quality]);
    const f32 fog = agiMeshSet::FogValue;
    if (RoomFlags & ROOM_FLAG_80) agiMeshSet::FogValue = 0.25f;
    auto choose = [&](i32 base) {
        if (!Meshes[base + lod]->IsFullyResident(0) && lod && Meshes[base + lod - 1]) --lod;
    };
    auto terrain = [&](agiMeshSet* mesh) {
        if (lod && !(RoomFlags & ROOM_FLAG_1))
            mesh->DrawLitEnv(mmInstance::StaticLighter, city->ShadowMap, city->EnvMatrix, MESH_DRAW_CLIP);
        else mesh->DrawLit(nullptr, MESH_DRAW_CLIP, nullptr);
    };
    auto draw = [&](mmInstChain& chain, i16 flags, u32 table, i32 sort, f32 dist) {
        if (Index >= 0 && Index < chain.NumChains) chain.Draw(Index, flags, table, sort, dist);
    };
    if (asRenderWeb::PassMask & RENDER_PASS_TERRAIN)
    {
        agiCurState.SetZEnable(!agiCurState.GetSoftwareRendering() || (RoomFlags & ROOM_FLAG_20));
        agiCurState.SetZWrite(ZWRITE != 0);
        if (EnableSlide && !EnableBinaryFileMapping && SlideData && Meshes[7])
        {
            auto* mesh = Meshes[7];
            if (mesh->LockIfResident())
            {
                slideWater(*mesh, SlideData, Sim()->GetElapsed());
                mesh->Unlock();
            }
            else mesh->PageIn();
        }
        TexSorter()->Cull(true);
        const i32 before = agiTexSorter::TotalTris;
        if (Meshes[7] && !Sim()->IsDebugDrawEnabled()) terrain(Meshes[7]);
        if (Meshes[lod] && !Sim()->IsDebugDrawEnabled())
        {
            choose(0);
            terrain(Meshes[lod]);
        }
        TexSorter()->Cull(true);
        const i32 type = Index < 201 ? 0 : (Index < 860 ? 1 : 2);
        ++CellTypeCount[type];
        CellTriCount[type] = i32(u32(CellTriCount[type]) + u32(agiTexSorter::TotalTris) - u32(before));
        draw(city->BuildingChain, 0, 0, 0, BuildingMaxDist);
        if (Drawbridge) Drawbridge->Draw(lod);
    }
    if (asRenderWeb::PassMask & RENDER_PASS_SHADOWS)
    {
        agiCurState.SetZEnable(ShadowZBias != 0.0f);
        agiCurState.SetZWrite(false);
        if (agiCurState.GetSoftwareRendering()) agiCurState.SetTexturePerspective(false);
        if (agiRQ.Shadow == 3) draw(city->ShadowChain, 0, 1, 0, 30);
        const i16 flags = agiRQ.Shadow >= 2 && MMSTATE.TimeOfDay < mmTimeOfDay::Night
            ? INST_FLAG_SHADOW : INST_FLAG_SHADOW | INST_FLAG_2000;
        draw(city->ObjectsChain, flags, 1, 0, 70);
        if (agiCurState.GetSoftwareRendering()) agiCurState.SetTexturePerspective(true);
    }
    if (asRenderWeb::PassMask & RENDER_PASS_BUILDINGS)
    {
        agiCurState.SetZEnable(ZREAD != 0);
        agiCurState.SetZWrite(ZWRITE != 0);
        if (Meshes[3] && !Sim()->IsDebugDrawEnabled())
            Meshes[3]->DrawLit(mmInstance::StaticLighter, MESH_DRAW_CLIP, nullptr);
        if (DrawLabelFArg) LabelInstances = true;
        draw(city->BuildingChain, 0, 0, 0, BuildingMaxDist);
        if (DrawLabelFArg) LabelInstances = false;
        if (Meshes[4 + lod] && !Sim()->IsDebugDrawEnabled())
        {
            choose(4);
            Viewport()->SetWorld(IDENTITY);
            Meshes[4 + lod]->DrawLit(mmInstance::StaticLighter, MESH_DRAW_CLIP, nullptr);
        }
    }
    if ((asRenderWeb::PassMask & RENDER_PASS_OBJECTS) && distance < ObjectMaxDist)
    {
        agiCurState.SetZEnable(ZREAD != 0);
        agiCurState.SetZWrite(ZWRITE != 0);
        if (agiCurState.GetSoftwareRendering()) agiCurState.SetTexturePerspective(false);
        const auto sphere = agiRQ.SphMap;
        if (RoomFlags & ROOM_FLAG_1) agiRQ.SphMap = false;
        if (DrawLabelPArg) LabelInstances = true;
        draw(city->ObjectsChain, 0, 1, 1, ObjectMaxDist);
        if (DrawLabelPArg) LabelInstances = true;
        agiRQ.SphMap = sphere;
        if (agiCurState.GetSoftwareRendering()) agiCurState.SetTexturePerspective(true);
        if (Drawbridge) Drawbridge->Draw(lod);
    }
    agiMeshSet::FogValue = fog;
    if (asRenderWeb::PassMask & RENDER_PASS_LIGHTS)
        draw(city->ObjectsChain, INST_FLAG_GLOW, 1, 1, LightDistances[quality]);
    if (subCull && VisitTags && city->RenderWeb.CellArray)
        for (i32 i = 0; i < VisitTagCount; ++i)
        {
            const i32 tag = i16(VisitTags[i]);
            auto* cell = city->RenderWeb.GetCell(std::abs(tag));
            if (cell && cell->CellRenderer && (tag < 0 || cell->VisitTag != asPortalWeb::VisitTag))
                cell->CellRenderer->Cull(false);
        }
}
'''


_DRAW = r'''
#include "agiworld/meshlight.h"
#include "agiworld/packnorm.h"
#include "mmdyna/isect.h"
#include "mmdyna/poly.h"
#include "vector7/matrix44.h"

Matrix44 ShadowMatrix {};
i32 bangerTriCount {};

namespace {
Matrix44 planarShadow(const Vector4& p, const Vector3& light)
{
    const f32 x = light.x * p.x, y = light.y * p.y, z = light.z * p.z;
    return {{y + z, -p.x * light.y, -p.x * light.z, 0},
            {-p.y * light.x, x + z, -p.y * light.z, 0},
            {-p.z * light.x, -p.z * light.y, x + y, 0},
            {-p.w * light.x, -p.w * light.y, -p.w * light.z, x + y + z}};
}

void queueBangerParticles(mmBangerInstance* object)
{
    auto* active = BangerActiveMgr()->GetActive(object);
    if (!active || !active->Particles.GetNumActive()) return;
    auto& web = CullCity()->RenderWeb;
    if (web.PtxCount >= 0 && web.PtxCount < ARTS_SSIZE32(web.Particles))
        web.Particles[web.PtxCount++] = &active->Particles;
}

i32 bangerLod(i32 lod, bool boost, i32 increment)
{
    return std::min(INST_LOD_HIGH, std::clamp(lod, 0, INST_LOD_HIGH) + (boost ? increment : 0));
}

void recordBangerTris(i32 before)
{
    bangerTriCount = i32(u32(bangerTriCount) + u32(agiPolySet::TriCount) - u32(before));
}
}

void ARTS_FASTCALL agiMeshSet::ShadowInit(const Vector4& plane, const Vector3& light)
{
    auto& v = Viewport()->GetParams();
    const Matrix44 projection {{v.ProjX, 0, 0, 0}, {0, v.ProjY, 0, 0},
                               {v.ProjXZ, v.ProjYZ, v.ProjZZ, -1}, {0, 0, v.ProjZW, 0}};
    Matrix44 viewProj, shadowViewProj;
    viewProj.Dot(Matrix44(v.View), projection);
    shadowViewProj.Dot(planarShadow(plane, light), viewProj);
    ShadowMatrix.Dot(Matrix44(v.World), shadowViewProj);
    if (ViewSerial != agiViewParameters::ViewSerial)
    {
        ViewSerial = agiViewParameters::ViewSerial;
        InitViewport(v);
    }
}

void ARTS_FASTCALL mmBangerInstance::Draw(i32 lod)
{
    if (Sim()->IsDebugDrawEnabled()) return mmInstance::Draw(lod);
    auto* data = GetData();
    if (!data) return;
    lod = bangerLod(lod, TestFlags(INST_FLAG_1000), 1);
    Matrix34 world;
    world = ToMatrix(world);
    const bool billboard = (data->BillFlags & (1 << lod)) != 0;
    auto& view = Viewport()->GetParams();
    if (billboard) view.SetBillY(world);
    else view.SetWorld(world);
    auto* mesh = GetResidentMeshSet(lod, 0);
    if (!mesh) return;
    const i32 before = agiPolySet::TriCount;
    if (billboard)
    {
        const double fade = double(FadeScale) * bangerDistance + FadeConstant;
        if (fade > 250) mesh->Draw(MESH_DRAW_CLIP);
        else if (f32(fade) > 5) mesh->DrawColor((u32(f32(fade)) << 24) | 0xffffff, MESH_DRAW_CLIP);
    }
    else mesh->DrawLit(DynamicLighter, MESH_DRAW_CLIP, nullptr);
    queueBangerParticles(this);
    recordBangerTris(before);
}

void ARTS_FASTCALL mmBangerInstance::DrawGlow()
{
    if (!TestFlags(INST_FLAG_UNHIT_BANGER)) return;
    Matrix34 world;
    auto& matrix = ToMatrix(world);
    auto* data = GetData();
    if (!data) return;
    Viewport()->GetParams().SetWorld(matrix);
    agiCurState.SetTexture(glowTexture.get());
    agiMeshSet::InitCards(data->BillFlags & BANGER_BILL_FLAG_LOWER_HALF_GLOW ? *halfGlowCard : *glowCard);
    agiMeshSet::DrawCard(data->GlowOffset, 1, 0, 0xfffaf0a0u, 0);
}

void ARTS_FASTCALL mmHitBangerInstance::Draw(i32 lod)
{
    if (Sim()->IsDebugDrawEnabled()) return mmInstance::Draw(lod);
    auto* data = GetData();
    if (!data) return;
    lod = bangerLod(lod, TestFlags(INST_FLAG_1000), 2);
    Matrix34 world;
    world = ToMatrix(world);
    auto& view = Viewport()->GetParams();
    view.SetWorld(world);
    auto* mesh = GetResidentMeshSet(lod, 0);
    if (!mesh) return;
    const i32 before = agiPolySet::TriCount;
    mesh->DrawLit(DynamicLighter, MESH_DRAW_CLIP | MESH_DRAW_VARIANT(u32(MeshVariant)), nullptr);
    if (TestFlags(INST_FLAG_GLOW) && TestFlags(INST_FLAG_UNHIT_BANGER) && MMSTATE.TimeOfDay > mmTimeOfDay::Noon)
    {
        Vector3 glow;
        glow.Dot(data->GlowOffset, world);
        view.SetBill(glow);
        const i32 slot = MeshIndex + data->NumParts;
        if (MeshIndex && data->NumParts >= 0 && slot < MeshSetSetCount)
            if (auto* card = MeshSetTable[slot].Meshes[INST_LOD_HIGH])
                card->Draw(MESH_DRAW_CLIP);
    }
    queueBangerParticles(this);
    recordBangerTris(before);
}

void ARTS_FASTCALL mmBangerInstance::DrawShadow()
{
    auto& web = CullCity()->RenderWeb;
    if (Normal == 0 && ChainId >= 0 && ChainId < web.MaxCells && web.Bounds)
    {
        auto* bound = web.Bounds[ChainId].get();
        if (bound && !bound->LockIfResident()) bound->PageIn();
        else if (bound)
        {
            mmIntersection hit;
            Vector3 origin = GetPos();
            if (auto* data = GetData())
            {
                Matrix34 matrix;
                Vector3 center;
                center.Dot3x3(data->CG, ToMatrix(matrix));
                origin -= center;
            }
            Vector3 from {origin.x, origin.y + 10, origin.z}, to {origin.x, origin.y - 20, origin.z};
            hit.InitTransformedSegment(from, to, nullptr, 0, 0);
            const bool local = bound->Collide(&hit);
            if ((local || (web.HitIdBound && web.HitIdBound->Collide(&hit))) && hit.HitPoly)
            {
                NormalIndex = PackNormal(hit.HitPoly->PlaneN);
                if (!local) hit.Position.y = f32(double(hit.Position.y) + 0.15);
                const auto& n = UnpackNormal[NormalIndex];
                Normal = -f32(double(n.x) * hit.Position.x + double(n.y) * hit.Position.y +
                    double(n.z) * hit.Position.z);
            }
            bound->Unlock();
        }
    }
    if (NormalIndex && NormalIndex < ARTS_SIZE(UnpackNormal))
    {
        const auto& n = UnpackNormal[NormalIndex];
        Vector4 plane {n.x, n.y, n.z, Normal};
        auto* mesh = GetMeshSet(INST_LOD_MED, 0);
        if (!mesh) mesh = GetMeshSet(INST_LOD_HIGH, 0);
        Matrix34 world;
        if (mesh && ExpensiveShadows)
        {
            Viewport()->SetWorld(ToMatrix(world));
            mesh->DrawShadow(MESH_DRAW_CLIP, plane, agiMeshLighterSun);
        }
        else if (mesh)
        {
            Matrix34 projection, shadow;
            ComputeShadowMatrix(projection, plane);
            shadow.Dot(ToMatrix(world), projection);
            Viewport()->SetWorld(shadow);
            const auto saved = agiMeshSet::MirrorMode;
            agiMeshSet::MirrorMode = true;
            mesh->DrawColor(0, MESH_DRAW_CLIP);
            agiMeshSet::MirrorMode = saved;
        }
    }
    if (BangerActiveMgr()->GetActive(this)) Normal = 0;
}
'''


def _banger_data(source):
    marker = "    friend mmBangerDataManager* BangerDataMgr();"
    if source.count(marker) != 1:
        raise ValueError("Unexpected mmBangerDataManager layout")
    return source.replace(marker, "    friend class mmBangerData;\n" + marker)


PORTS = {
    "mmbangers/data.h": ("9005bafb566e3d9f3a943d87bb09cb6e0f1522d133a85977ae5b93f84a6e98c8", _banger_data)
}


_DATA = r'''
#include "agi/dlptmpl.h"
#include "agi/getdlp.h"
#include "data7/global.h"
#include "data7/metadefine.h"
#include "data7/miniparser.h"
#include "data7/str.h"
#include "mmphysics/phys.h"
#include <string_view>

f32 mmBangerDataManager::FloatClock {};
i32 mmBangerDataManager::SignalClock {};

// The standalone asNode omits two development fields, including one
// before node_name_. Derive the offset from its final two members.
static_assert(sizeof(asNode) == 24 && sizeof(ConstString) == 4);
static_assert(sizeof(mmBangerData) == sizeof(asNode) + sizeof(asBirthRule) + 0x64);
template <> const MetaType* CreateMetaType_<i16>(); // vehicle_camera

namespace {
constexpr i32 maxParts = 32;

// The metadata parser writes NumParts before PartNames. Allocate a zeroed
// array large enough for any legal group count so a second load can safely
// free the old strings even after that count has already changed.
void clearPartNames(char**& names)
{
    if (!names) return;
    for (i32 i = 0; i < maxParts; ++i)
        if (names[i]) arts_free(names[i]);
    delete[] names;
    names = nullptr;
}

struct PartNamesType final : MetaType
{
    static i16& count(void* field)
    {
        return reinterpret_cast<mmBangerData*>(static_cast<u8*>(field) - offsetof(mmBangerData, PartNames))->NumParts;
    }

    void Save(MiniParser* parser, void* field) override
    {
        auto** names = *static_cast<char***>(field);
        if (!names) return parser->Printf("$0");
        parser->Printf("[\n");
        parser->Indent(1);
        auto* text = const_cast<MetaType*>(CreateMetaType<char*>());
        for (i32 i = 0; i < count(field) && i < maxParts; ++i)
        {
            text->Save(parser, &names[i]);
            parser->PutCh('\n');
        }
        parser->Indent(-1);
        parser->Printf("]");
    }

    void Load(MiniParser* parser, void* field) override
    {
        auto**& names = *static_cast<char***>(field);
        clearPartNames(names);
        const auto token = parser->NextToken();
        if (token == MiniParser::LabelRefToken)
        {
            count(field) = 0;
            return;
        }
        parser->PutBack(token);
        parser->Match('[');
        const i32 size = count(field);
        if (size < 0 || size > maxParts)
        {
            count(field) = 0;
            parser->Errorf("Invalid breakable part count %d", size);
            return;
        }
        names = new char*[maxParts] {};
        auto* text = const_cast<MetaType*>(CreateMetaType<char*>());
        for (i32 i = 0; i < size; ++i) text->Load(parser, &names[i]);
        parser->Match(']');
    }

    usize SizeOf() override { return sizeof(char**); }
    void* New(isize count) override { return MetaNew<char**>(count); }
    void Delete(void* ptr, isize count) override { MetaDelete<char**>(ptr, count); }
};

struct AudioIdType final : MetaType
{
    void Save(MiniParser* parser, void* field) override { parser->Printf("%u ", *static_cast<u32*>(field)); }
    void Load(MiniParser* parser, void* field) override { *static_cast<u32*>(field) = u32(parser->IntVal()); }
    usize SizeOf() override { return sizeof(u32); }
    void* New(isize count) override { return MetaNew<u32>(count); }
    void Delete(void* ptr, isize count) override { MetaDelete<u32>(ptr, count); }
};

PartNamesType partNamesType;
AudioIdType audioIdType;

std::string breakableGroup(std::string_view name)
{
    if (name.substr(0, 5) != "BREAK") return {};
    const auto last = name.rfind('_');
    return std::string(name.substr(0, last));
}

f32 baseRadius(const Vector3* vertices, u32 count, const Vector3& center)
{
    if (!vertices || !count) return 0;
    f32 low = vertices[0].y;
    for (u32 i = 1; i < count; ++i) low = std::min(low, vertices[i].y);
    Vector3 farthest {};
    f32 best = 0;
    for (u32 i = 0; i < count; ++i)
    {
        if (vertices[i].y > double(low) + 3.0) continue;
        const double x = double(vertices[i].x) + center.x, z = double(vertices[i].z) + center.z;
        const double length2 = x * f32(x) + z * f32(z);
        if (length2 > best)
        {
            best = f32(length2);
            farthest = {f32(x), 0, f32(z)};
        }
    }
    return farthest.Mag();
}
}

void mmBangerData::DeclareFields()
{
    using MetaThis = mmBangerData;
    MetaClass::DeclareNamedTypedField("NodeName", sizeof(asNode) - sizeof(i32) - sizeof(ConstString),
        const_cast<MetaType*>(CreateMetaType<ConstString>()));
    MetaClass::DeclareNamedTypedField("AudioId", offsetof(MetaThis, AudioId), &audioIdType);
    META_FIELD("Size", Size);
    META_FIELD("CG", CG);
    META_FIELD("Offset", Offset);
    META_FIELD("GlowOffset", GlowOffset);
    META_FIELD("Mass", Mass);
    META_FIELD("Elasticity", Elasticity);
    META_FIELD("Friction", Friction);
    META_FIELD("ImpulseLimit2", ImpulseLimit2);
    META_FIELD("SpinAxis", SpinAxis);
    META_FIELD("Flash", Flash);
    META_FIELD("CollisionType", CollisionType);
    META_FIELD("NumParts", NumParts);
    MetaClass::DeclareNamedTypedField("PartNames", offsetof(MetaThis, PartNames), &partNamesType);
    META_FIELD("BirthRule", BirthRule);
    META_FIELD("TexNumber", TexNumber);
    META_FIELD("BillFlags", BillFlags);
    META_FIELD("YRadius", YRadius);
}

MetaClass mmBangerDataMetaClass {"mmBangerData", sizeof(mmBangerData), MetaNew<mmBangerData>,
    MetaDelete<mmBangerData>, mmBangerData::DeclareFields, GetMetaClass<asNode>()};
template <> MetaClass* GetMetaClass<mmBangerData>() { return &mmBangerDataMetaClass; }
MetaClass* mmBangerData::GetClass() { return &mmBangerDataMetaClass; }

mmBangerData::mmBangerData()
    : Index(0), CG {}, Size {}, Offset {}, GlowOffset {}, Mass(0), Elasticity(0.5f), Friction(0.9f),
      ImpulseLimit2(0), YRadius(0), TexNumber(0), BillFlags(0), SpinAxis(0), Flash(0),
      CollisionType(BANGER_COLLISION_TYPE_4), NumParts(0), PartNames(nullptr), AudioId(0), MeshIndex(0)
{}

mmBangerData::~mmBangerData()
{
    clearPartNames(PartNames);
}

mmBangerDataManager::mmBangerDataManager()
    : NumEntries(0), ParticleTextures {}, LaunchVelocity(0, 0.2f, -1), LaunchAngularVelocity(0.2f, 0.5f, 1)
{
    if (Instance) Quitf("Already have mmBangerDataManager");
    Instance = this;
    mmBangersByName.Init(NUM_BANGER_TYPES);
    for (i32 i = 0; i < ARTS_SSIZE32(ParticleTextures); ++i)
        ParticleTextures[i] = GetPackedTexture(arts_formatf<16>("fxpt%d", i + 1), 0).release();
}

mmBangerDataManager::~mmBangerDataManager()
{
    mmBangersByName.Kill();
    mmBangersByName.Init(NUM_BANGER_TYPES);
    mmMissingBangers.Kill();
    Instance = nullptr;
    for (auto* texture : ParticleTextures)
        if (texture) texture->Release();
    halfGlowCard.reset();
    glowCard.reset();
    glowTexture.reset();
}

void mmBangerDataManager::Save()
{
    for (i32 i = 0; i < NumEntries; ++i) Types[i].Save();
}

i32 mmBangerData::LoadEntry(char* name)
{
    string path;
    path.SaveName(name, 0, "tune", string(arts_formatf<128>(".%s", GetNodeType())));
    const bool ok = asNode::Load(path.get());
    if (!ok || NumParts < 0 || NumParts > maxParts || (NumParts && !PartNames))
    {
        clearPartNames(PartNames);
        NumParts = 0;
        return 0;
    }
    return 1;
}

i32 mmBangerDataManager::AddBangerDataEntry(aconst char* name, aconst char* part)
{
    if (!name) return -1;
    std::string key(name);
    if (part) key.append("_").append(part);
    if (auto* found = static_cast<mmBangerData*>(mmBangersByName.Access(key.c_str()))) return found->Index;
    if (mmMissingBangers.Access(key.c_str())) return -1;
    if (NumEntries < 0 || NumEntries >= NUM_BANGER_TYPES)
    {
        Abortf("NumEntries < NUM_BANGER_TYPES");
        return -1;
    }
    auto& data = Types[NumEntries];
    data.SetName(key.c_str());
    std::string mesh(name), group(part ? part : "");
    if (data.LoadEntry(key.data()))
    {
        std::string tune = "tune/" + key + ".mmbangerdata", geo = "geo/" + mesh + ".geo";
        if (DevelopmentMode && OutOfDate(tune.data(), geo.data()) && !part)
        {
            Displayf("found newer geo file, re-bootstrapping breakable parts for : %s, %s", name, "");
            data.BootstrapBreakablesOnly(mesh.data());
            data.Save();
        }
        else
        {
            data.Index = NumEntries++;
            AddChild(&data);
        }
    }
    else if (data.Bootstrap(mesh.data(), part ? group.data() : nullptr))
    {
        if (DevelopmentMode) data.Save();
    }
    else
    {
        mmMissingBangers.Insert(key.c_str(), reinterpret_cast<void*>(1));
        return -1;
    }
    if (!mmBangersByName.Insert(key.c_str(), &data))
    {
        Errorf("can't insert banger data entry in hash table");
        mmMissingBangers.Insert(key.c_str(), reinterpret_cast<void*>(1));
        return -1;
    }
    return data.Index;
}

i32 mmBangerData::Bootstrap(char* name, char* part)
{
    if (!InitPhysics(name, part)) return 0;
    auto* manager = BangerDataMgr();
    Index = manager->NumEntries++;
    manager->AddChild(this);
    if (!part)
    {
        InitBreakables(name);
        ComputeYRadius(name);
    }
    return 1;
}

void mmBangerData::BootstrapBreakablesOnly(char* name)
{
    auto* manager = BangerDataMgr();
    Index = manager->NumEntries++;
    manager->AddChild(this);
    InitBreakables(name);
}

void mmBangerData::InitBreakables(char* name)
{
    clearPartNames(PartNames);
    NumParts = 0;
    Rc<DLPTemplate> model {GetDLPTemplate(name)};
    if (!model) return;
    std::string names[maxParts];
    for (i32 i = 0; i < model->NumGroups && NumParts < maxParts; ++i)
    {
        const auto& group = model->Groups[i];
        std::string part = breakableGroup({group.Name, usize(std::find(group.Name, group.Name + 32, '\0') - group.Name)});
        if (part.empty()) continue;
        if (BangerDataMgr()->AddBangerDataEntry(name, part.c_str()) < 0)
        {
            Errorf("Bad breakable group: %s %s", name, part.c_str());
            continue;
        }
        if (std::find(names, names + NumParts, part) == names + NumParts)
            names[NumParts++] = std::move(part);
    }
    PartNames = new char*[maxParts] {};
    for (i32 i = 0; i < NumParts; ++i) PartNames[i] = arts_strdup(names[i].c_str());
}

i32 DLPTemplate::GetCentroid(Vector3& centroid, aconst char* group)
{
    Vector3 low, high;
    if (!BoundBox(low, high, group)) return 0;
    centroid = {f32((double(low.x) + high.x) * 0.5), f32((double(low.y) + high.y) * 0.5),
                f32((double(low.z) + high.z) * 0.5)};
    return 1;
}

i32 mmBangerData::InitPhysics(char* name, char* part)
{
    Rc<DLPTemplate> model {GetDLPTemplate(name)};
    if (!model) return 0;
    std::string group = part ? std::string(part) + "_" : "";
    const usize prefix = group.size();
    for (char lod : {'H', 'M', 'L'})
    {
        group.resize(prefix);
        group += lod;
        if (model->GroupExists(group.c_str())) break;
    }
    if (!model->GroupExists(group.c_str()))
    {
        Errorf("NoLODs at all on %s - using default physics parameters", name);
        CG = {0, 0.25f, 0};
        Size = {0.5f, 0.5f, 0.5f};
        Mass = 12.5f;
        ImpulseLimit2 = Mass * 1000000;
        return 0;
    }
    Vector3 low, high;
    if (!model->GetCentroid(CG, group.c_str()) || !model->BoundBox(low, high, group.c_str())) return 0;
    Size = high - low;
    Size.x = std::max(Size.x, 0.1f);
    Size.y = std::max(Size.y, 0.1f);
    Size.z = std::max(Size.z, 0.1f);
    const double mass = double(Size.z) * Size.y * Size.x * 100;
    Mass = f32(mass);
    ImpulseLimit2 = f32(mass * 1000000);
    model->GetCentroid(GlowOffset, "GLOW");
    GlowOffset -= CG;
    // The pinned branch skips only FNDR0. WHL0 jumps directly into this block.
    if (part && std::strcmp(part, "FNDR0"))
    {
        TexNumber = 3;
        BirthRule.TexFrameStart = BirthRule.TexFrameEnd = 4;
    }
    return 1;
}

void mmBangerData::ComputeYRadius(char* name)
{
    std::string boundName = std::string(name) + "_bnd";
    auto bound = mmBoundTemplate::GetBoundTemplate(boundName.c_str(), nullptr, &CG, 1, 0, 0, 0, 1);
    if (bound)
    {
        if (bound->Verts) YRadius = baseRadius(bound->Verts, bound->NumVerts, CG);
    }
    else if (Rc<DLPTemplate> model {GetDLPTemplate(name)}; model && model->Vertices && model->NumVertices > 0)
        YRadius = baseRadius(model->Vertices.get(), u32(model->NumVertices), CG);
}

void mmBangerData::LaunchInstance(f32 height, Vector3* velocity)
{
    auto* manager = BangerDataMgr();
    Matrix34 matrix = *CullCity()->Camera->GetCameraMatrix();
    matrix.m3 -= matrix.m2 * 6;
    matrix.m3.y += height;
    auto* hit = BangerMgr()->GetBanger();
    hit->BangerIndex = i16(Index);
    hit->MeshIndex = u16(MeshIndex);
    auto* active = static_cast<mmBangerActive*>(hit->AttachEntity());
    if (!active) return;
    auto& ics = active->ICS;
    ics.LinearMomentum.Dot3x3((velocity ? *velocity : manager->LaunchVelocity) * Mass, matrix);
    ics.AngularMomentum.Dot3x3(manager->LaunchAngularVelocity * Mass, matrix);
    ics.State = ICS_STATE_AWAKE;
    hit->FromMatrix(matrix);
    ics.Matrix = ics.World = matrix;
    CullCity()->ReparentObject(hit);
    PHYS.NewMover(hit);
}
'''
