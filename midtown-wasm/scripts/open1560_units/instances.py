"""Standalone city instance transforms and mesh registration from Open1560."""
from hashlib import sha256


def _header(source):
    marker = "    u8 gap38[0xC];"
    quad = "    u8 gap0[0x18];"
    if source.count(marker) != 1 or source.count(quad) != 1:
        raise ValueError("Unexpected facade instance layout")
    source = source.replace(quad, """    i16 FixedUV[4][2];
    f32 ClipY;
    f32 ClipZ;""")
    return source.replace(marker, """    f32 FacadeScale;
    struct mmFacadeQuad* LeftQuad;
    struct mmFacadeQuad* RightQuad;""")


PORTS = {
    "mmcity/inst.h": ("fe68b6706a574755d37bd6294c9f338a2d3882434e701e624a291cbc922904d9", _header)
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 instance assembly")
    metadata = []
    for name, parent, create in (
        ("mmInstance", "Base", False), ("mmYInstance", "mmInstance", False),
        ("mmMatrixInstance", "mmInstance", True), ("mmShearInstance", "mmMatrixInstance", True),
        ("mmBuildingInstance", "mmMatrixInstance", True), ("mmStaticInstance", "mmYInstance", True),
        ("mmFacadeInstance", "mmStaticInstance", True),
    ):
        marker = f"?DeclareFields@{name}@@SAXXZ PROC PUBLIC\n    jmp ?DeclareFields@{parent}@@SAXXZ"
        if assembly.count(marker) != 1:
            raise ValueError(f"Unexpected instance metadata {name}")
        factory = f"MetaNew<{name}>" if create else "nullptr"
        metadata.append(f"""
void {name}::DeclareFields() {{ GetMetaClass<{parent}>()->DeclareFields(); }}
MetaClass {name}MetaClass {{"{name}", sizeof({name}), {factory},
    MetaDelete<{name}>, {name}::DeclareFields, GetMetaClass<{parent}>()}};
template <> MetaClass* GetMetaClass<{name}>() {{ return &{name}MetaClass; }}
MetaClass* {name}::GetClass() {{ return &{name}MetaClass; }}
""")
    return _CPP + "".join(metadata)


_CPP = r'''// Generated from pinned GPL-3.0 Open1560 game.asm.
#include <cfloat>
#include "agi/viewport.h"
#include "agiworld/meshset.h"
#include "agiworld/texsort.h"
#include "arts7/sim.h"
#include "data7/metadefine.h"
#include "mmcity/inst.h"
#include "mmdyna/bndtmpl.h"
#include "mmcity/cullcity.h"
#include "mmcity/renderweb.h"
#include "stream/problems.h"
#include "stream/stream.h"
#include "vector7/algmath.h"
#include <algorithm>
#include <cmath>
#include <cstdio>

static_assert(sizeof(mmInstance) == 0x14 && sizeof(mmMatrixInstance) == 0x44);
static_assert(sizeof(mmYInstance) == 0x2c && sizeof(mmStaticInstance) == 0x38);
static_assert(sizeof(mmFacadeInstance) == 0x44 && sizeof(mmShearInstance) == 0x48);
static_assert(sizeof(mmBuildingInstance) == 0x48 && sizeof(mmInstance::MeshSetTableEntry) == 0x14);
static_assert(sizeof(mmFacadeQuad) == 0x18);

i32 EnableFacadeSideClipping = 1;
i32 facadeTriCount {};
void (*mmInstance::DynamicLighter)(u8*, u32*, u32*, agiMeshSet*) {};

i32 GetPolyInfo(agiMeshSet* mesh)
{
    if (!mesh || mesh->Resident <= 1 || i32(mesh->IndicesCount) <= 0)
        return 0;
    i32 count = 0;
    for (u32 i = 0; i < mesh->IndicesCount; i += 4)
        count += mesh->SurfaceIndices[i + 3] ? 2 : 1;
    return count;
}

void mmInstance::ResetAll()
{
    char path[64];
    const int length = std::snprintf(path, sizeof(path), "%s.csv", CullCity()->CityName.get());
    if (length >= 0 && usize(length) < sizeof(path))
    {
        if (Ptr<Stream> out {arts_fopen(path, "w")})
        {
            arts_fprintf(out.get(), "Name,VeryLow,Low,Med,High,Bound\n");
            for (i32 i = 0; i < MeshSetSetCount; ++i)
            {
                if (!MeshSetNames[i])
                    continue;
                const auto& entry = MeshSetTable[i];
                arts_fprintf(out.get(), "%s,%d,%d,%d,%d,%s\n", MeshSetNames[i],
                    GetPolyInfo(entry.Meshes[0]), GetPolyInfo(entry.Meshes[1]),
                    GetPolyInfo(entry.Meshes[2]), GetPolyInfo(entry.Meshes[3]), entry.Bound ? "Yes" : "No");
            }
        }
    }
    for (i32 i = 0; i < MeshSetSetCount; ++i)
    {
        if (MeshSetNames[i]) arts_free(MeshSetNames[i]);
        if (auto* bound = MeshSetTable[i].Bound) bound->Release();
    }
    MeshSetSetCount = 0;
    std::fill_n(MeshSetTable, MaxMeshSetSets, MeshSetTableEntry {});
    std::fill_n(MeshSetNames, MaxMeshSetSets, nullptr);
}

mmYInstance::mmYInstance() : Position {0,0,0}, Rotation {0,1} {}
mmStaticInstance::mmStaticInstance() = default;
mmFacadeInstance::mmFacadeInstance() = default;
mmShearInstance::mmShearInstance() { ClearFlags(INST_FLAG_COLLIDER); }
mmBuildingInstance::mmBuildingInstance() { ClearFlags(INST_FLAG_COLLIDER); }

void mmYInstance::FromMatrix(const Matrix34& m)
{
    Position = m.m3;
    Rotation = {m.m0.x, m.m0.z};
    Scale = invsqrtf_fast(f32(double(Rotation.x) * Rotation.x + double(Rotation.y) * Rotation.y));
}

Matrix34& mmYInstance::ToMatrix(Matrix34& m)
{
    m.m0 = {Rotation.x, 0, Rotation.y};
    m.m1 = {0, 1, 0};
    m.m2 = {-Scale * Rotation.y, 0, Scale * Rotation.x};
    m.m3 = Position;
    return m;
}

Vector3& mmYInstance::GetPos() { return Position; }
usize mmYInstance::SizeOf() { return sizeof(*this); }
usize mmStaticInstance::SizeOf() { return sizeof(*this); }
usize mmShearInstance::SizeOf() { return sizeof(*this); }
usize mmBuildingInstance::SizeOf() { return sizeof(*this); }
usize mmFacadeInstance::SizeOf() { return sizeof(*this); }
f32 mmShearInstance::GetScale() { return Scale; }
f32 mmBuildingInstance::GetScale() { return Scale; }
f32 mmFacadeInstance::GetScale() { return FacadeScale; }

namespace {
constexpr i32 facadeFlags = MESH_SET_UV | MESH_SET_NORMAL | MESH_SET_CPV | MESH_SET_NO_BOUND;
static_assert(facadeFlags == 0x47);

f32 cityInstanceScale(const Matrix34& matrix)
{
    const f32 x = matrix.m0.Mag(), y = matrix.m1.Mag(), z = matrix.m2.Mag();
    const f32 yz = y > z ? y : z;
    return x > yz ? x : yz;
}

bool loadFacadeBase(mmInstance& instance, char* name)
{
    instance.InitMeshes(name, facadeFlags, "FACADE", nullptr);
    if (!instance.MeshIndex)
        instance.InitMeshes(name, facadeFlags, "BLDG", nullptr);
    if (instance.MeshIndex)
        return true;
    RegisterProblem("No FACADE or BLDG group in facade", name, nullptr);
    return false;
}

Matrix34 instanceSpan(const Vector3& start, const Vector3& end, f32 width)
{
    const Vector3 delta = end - start;
    const f32 factor = delta.Mag() / width;
    const Vector3 axis = delta * delta.InvMag();
    return {axis * factor, {0,1,0}, {-axis.z,0,axis.x}, start};
}
}

void MatrixFromPoints(Matrix34& m, Vector3& start, Vector3& end, f32 width)
{
    m = instanceSpan(start, end, width);
    if (m.m3.y > end.y)
        m.m3.y = end.y;
}

i32 mmMatrixInstance::Init(char* name, Vector3& a, Vector3& b, Vector3& offset, i32, char* part)
{
    Vector3 copy = offset;
    InitMeshes(name, MESH_SET_UV | MESH_SET_NO_BOUND, part, &copy);
    if (!MeshIndex)
        return 0;
    const Vector3 heading {b.x - a.x, 0, b.z - a.z};
    const Vector3 axis = heading * heading.InvMag();
    Matrix34 m {axis, {0,1,0}, {-axis.z,0,axis.x}, a};
    Vector3 worldOffset;
    worldOffset.Dot3x3(offset, m);
    m.m3 += worldOffset;
    FromMatrix(m);
    return 1;
}

i32 mmShearInstance::Init(char* name, Vector3& a, Vector3& b, f32 width, i32, char*)
{
    InitMeshes(name, 0, nullptr, nullptr);
    if (!MeshIndex && !loadFacadeBase(*this, name))
        return 0;
    const Matrix34 m = instanceSpan(a, b, width);
    FromMatrix(m);
    Scale = cityInstanceScale(m);
    return 1;
}

i32 mmBuildingInstance::Init(char* name, Vector3& a, Vector3& b, Vector3& c)
{
    InitMeshes(name, facadeFlags, "FACADE", nullptr);
    if (!MeshIndex)
    {
        RegisterProblem("No FACADE group in building", name, nullptr);
        return 0;
    }
    AddMeshes(name, facadeFlags, "GRND", nullptr);
    const Matrix34 m {b - a, YAXIS, c - a, a};
    FromMatrix(m);
    Scale = cityInstanceScale(m);
    return 1;
}

f32 mmFacadeQuad::DoubleArea(agiMeshSet* mesh)
{
    const Vector3& a = mesh->Vertices[mesh->VertexIndices[0]];
    const Vector3& b = mesh->Vertices[mesh->VertexIndices[1]];
    const Vector3& c = mesh->Vertices[mesh->VertexIndices[2]];
    return f32((double(c.y) - a.y) * (double(b.z) - a.z) -
               (double(c.z) - a.z) * (double(b.y) - a.y));
}

i32 mmFacadeQuad::Valid(agiMeshSet* mesh)
{
    return std::fabs(DoubleArea(mesh)) > 1.0f;
}

namespace {
// __ftol followed by a low-word store. Keep the conversion defined for
// wrapping UVs, outside the signed 16-bit range.
i16 fixedFacadeCoordinate(f32 value)
{
    if (!std::isfinite(value))
        return 0;
    i32 bits = i32(std::fmod(std::trunc(double(value) * 256.0), 65536.0));
    if (bits > 32767) bits -= 65536;
    if (bits < -32768) bits += 65536;
    return i16(bits);
}

// Private extrema tracked by the original constructor at 7055C8..7056B8.
struct FacadeRanges
{
    f32 lowU {}, lowV {}, highU {}, highV {}, highY {}, lowZ {};
} facadeRanges;
}

mmFacadeQuad::mmFacadeQuad(agiMeshSet* mesh, f32 cutY, f32 cutZ)
    : ClipY(cutY), ClipZ(cutZ)
{
    const Vector3& a = mesh->Vertices[mesh->VertexIndices[0]];
    const Vector3& b = mesh->Vertices[mesh->VertexIndices[1]];
    const Vector3& c = mesh->Vertices[mesh->VertexIndices[2]];
    const double by = double(b.y) - a.y, bz = double(b.z) - a.z;
    const double cy = double(c.y) - a.y, cz = double(c.z) - a.z;
    const f32 inverse = f32(1.0 / (cy * bz - cz * f32(by)));
    const Vector2* uv = mesh->TexCoords;
    const double bu = double(uv[1].x) - uv[0].x, bv = double(uv[1].y) - uv[0].y;
    const double cu = double(uv[2].x) - uv[0].x, cv = double(uv[2].y) - uv[0].y;
    const f32 uY = f32((f32(cu) * bz - f32(bu) * cz) * inverse);
    const double vY = (f32(cv) * bz - f32(bv) * cz) * inverse;
    const f32 uZ = f32((bu * f32(cy) - cu * f32(by)) * inverse);
    const f32 vZ = f32((bv * f32(cy) - cv * f32(by)) * inverse);
    auto& range = facadeRanges;
    range.highY = std::max(range.highY, ClipY);
    range.lowZ = std::min(range.lowZ, ClipZ);
    for (i32 i = 0; i < 4; ++i)
    {
        Vector2 tex = uv[i];
        const Vector3& p = mesh->Vertices[mesh->VertexIndices[i]];
        if (ClipY != 0 && p.y < ClipY)
        {
            const double delta = double(ClipY) - p.y;
            tex.x = f32(tex.x + delta * uY);
            tex.y = f32(tex.y + delta * vY);
        }
        if (ClipZ != 0 && p.z < ClipZ)
        {
            const double delta = double(ClipZ) - p.z;
            tex.x = f32(tex.x + delta * uZ);
            tex.y = f32(tex.y + delta * vZ);
        }
        range.lowU = std::min(range.lowU, tex.x);
        if (tex.x < 1000) range.highU = std::max(range.highU, tex.x);
        range.lowV = std::min(range.lowU, tex.y);
        if (tex.y < 1000) range.highV = std::max(range.highU, tex.y);
        FixedUV[i][0] = fixedFacadeCoordinate(tex.x);
        FixedUV[i][1] = fixedFacadeCoordinate(tex.y);
    }
}

void mmFacadeQuad::DrawLit(agiMeshLighter lighter, agiMeshSet* mesh)
{
    if (!mesh->LockIfResident())
    {
        mesh->PageIn();
        return;
    }
    Vector3 vertices[4];
    Vector2 tex[4];
    for (i32 i = 0; i < 4; ++i)
    {
        vertices[i] = mesh->Vertices[i];
        tex[i] = {FixedUV[i][0] / 256.0f, FixedUV[i][1] / 256.0f};
        if (ClipY != 0 && vertices[i].y < ClipY) vertices[i].y = ClipY;
        if (ClipZ != 0 && vertices[i].z < ClipZ) vertices[i].z = ClipZ;
    }
    if (mesh->Geometry(MESH_DRAW_CLIP, vertices, mesh->Planes) <= 0xff)
    {
        if (lighter)
        {
            u32 colors[4];
            lighter(nullptr, colors, mesh->Colors, mesh);
            mesh->FirstPass(colors, tex, 0);
        }
        else
            mesh->FirstPass(mesh->Colors, tex, 0xffffffffu);
    }
    mesh->Unlock();
}

i32 mmFacadeInstance::InitFacade(char* name, Vector3& a, Vector3& b,
    f32 width, i32 flags, const Vector3& cuts)
{
    if (!loadFacadeBase(*this, name))
        return 0;
    Matrix34 m;
    MatrixFromPoints(m, a, b, width);
    FromMatrix(m);
    FacadeScale = cityInstanceScale(m);
    for (const char* part : {"LEFT", "RIGHT", "GRND", "TOP", "BACK"})
        AddMeshes(name, facadeFlags, part, nullptr);
    SubType = u8(flags);
    Owner = u8(u32(flags) >> 8);
    LeftQuad = RightQuad = nullptr;
    auto clip = [&](i32 index, f32 cut, mmFacadeQuad*& quad) {
        if (!(cut > 0 || cut < 0 || cuts.z > 0 || cuts.z < 0))
            return;
        agiMeshSet* mesh = GetMeshSet(INST_LOD_HIGH, index);
        if (!mesh)
        {
            RegisterProblem(index == 1 ? "Missing left-side quad" : "Missing right-side quad", name, nullptr);
            return;
        }
        mesh->MakeResident();
        if (mesh->VertexCount == 4 && mesh->SurfaceCount == 1 && mmFacadeQuad::Valid(mesh))
            quad = new mmFacadeQuad(mesh, cut, cuts.z);
        else
            RegisterProblem(index == 1 ? "Bad left-side quad" : "Bad right-side quad", name, nullptr);
        mesh->Unlock();
    };
    clip(1, cuts.x, LeftQuad);
    clip(2, cuts.y, RightQuad);
    return 1;
}

void mmShearInstance::Draw(i32 lod)
{
    if (asRenderWeb::PassMask & RENDER_PASS_BUILDINGS)
        mmInstance::Draw(std::max(lod, INST_LOD_LOW));
}

void mmStaticInstance::Draw(i32 lod)
{
    Matrix34 world;
    Viewport()->SetWorld(ToMatrix(world));
    if (agiMeshSet* mesh = GetResidentMeshSet(lod, 0); mesh && !Sim()->IsDebugDrawEnabled())
        mesh->DrawLit(StaticLighter, MESH_DRAW_CLIP, nullptr);
}

void mmFacadeInstance::Draw(i32 lod)
{
    Matrix34 world;
    Viewport()->SetWorld(ToMatrix(world));
    if (Sim()->IsDebugDrawEnabled())
        return;
    const u32 before = u32(agiPolySet::TriCount);
    if (asRenderWeb::PassMask & RENDER_PASS_TERRAIN)
    {
        auto* city = CullCity();
        if (auto* ground = GetMeshSet(INST_LOD_HIGH, 3))
            ground->DrawLitEnv(StaticLighter, city->ShadowMap, city->EnvMatrix, MESH_DRAW_CLIP);
        if (SubType & INST_INIT_FLAG_FCD_TOP)
            if (auto* roof = GetMeshSet(INST_LOD_HIGH, 4))
                roof->DrawLitEnv(StaticLighter, city->ShadowMap, city->EnvMatrix, MESH_DRAW_CLIP);
    }
    if (asRenderWeb::PassMask & RENDER_PASS_BUILDINGS)
    {
        if (auto* mesh = GetResidentMeshSet(lod, 0))
            mesh->DrawLit(StaticLighter, MESH_DRAW_CLIP, nullptr);
        auto side = [&](i32 index, mmFacadeQuad* quad) {
            if (auto* mesh = GetMeshSet(INST_LOD_HIGH, index))
            {
                if (quad && EnableFacadeSideClipping)
                    quad->DrawLit(StaticLighter, mesh);
                else
                    mesh->DrawLit(StaticLighter, MESH_DRAW_CLIP, nullptr);
            }
        };
        if (SubType & INST_INIT_FLAG_FCD_LEFT)
            side(1, LeftQuad);
        if (SubType & INST_INIT_FLAG_FCD_RIGHT)
            side(2, RightQuad);
        if (Owner & (INST_INIT_FLAG_FCD_BACK >> 8))
            if (auto* back = GetMeshSet(INST_LOD_HIGH, 5))
                back->DrawLit(StaticLighter, MESH_DRAW_CLIP, nullptr);
    }
    facadeTriCount = i32(u32(facadeTriCount) + u32(agiPolySet::TriCount) - before);
}
'''
