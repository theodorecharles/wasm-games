"""Pinned Open1560 mesh lighting controls and fixed-point color updates."""
import hashlib
import re
import struct


def _mmx(source):
    # The KNI path uses packed storage but never issues MMX instructions.
    # Keep the original intrinsic member for the native MMX implementation.
    old = """#include <mmintrin.h>

union mmx
{
    __m64 mm;
    u16 m16[4];
};"""
    new = """#ifndef ARTS_ENABLE_KNI
#    include <mmintrin.h>
#endif

union alignas(8) mmx
{
#ifndef ARTS_ENABLE_KNI
    __m64 mm;
#endif
    u16 m16[4];
};"""
    if source.count(old) != 1:
        raise ValueError("Unexpected Open1560 mmx layout")
    return source.replace(old, new)


PORTS = {
    "agiworld/mmx.h": ("21d8f6cb27099303377a1d67e45fe006391d40535688ad4109bef8ce87ad8b70", _mmx),
}


def _float(word):
    bits = int(word.rstrip("rh"), 16) & 0xFFFFFFFF
    return struct.unpack("<f", struct.pack("<I", bits))[0].hex() + "f"


def generate(assembly: str) -> str:
    if hashlib.sha256(assembly.encode("ascii")).hexdigest() != (
        "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"
    ):
        raise ValueError("Unexpected Open1560 mesh lighting assembly")
    lines = [_HEADERS]
    for suffix in ("Min", "Max", "ConeRange2", "SpecularExponent"):
        name = "agiMeshLighter" + suffix
        word = assembly.split(f"\n?{name}@@3MA dd ", 1)[1].splitlines()[0]
        lines.append(f"f32 {name} = {_float(word)};")

    # statics.py owns the eight Vector3 globals. The reset procedure restores
    # only seven of them and must leave the specular values untouched.
    body = assembly.split("?agiMeshLighterReset@@YAXXZ PROC PUBLIC\n", 1)[1].split("    retn\n", 1)[0]
    stores = body.splitlines()
    if len(stores) != 23:
        raise ValueError("Unexpected agiMeshLighterReset length")
    lines.append("void agiMeshLighterReset()\n{")
    for store in stores:
        match = re.fullmatch(r"    mov dword ptr \[\?(agiMeshLighter\w+)@@(3VVector3@@A|3MA)(\+[48])?\], (\S+)", store)
        if not match:
            raise ValueError("Unexpected mesh lighting store")
        field = {None: ".x", "+4": ".y", "+8": ".z"}[match[3]] if match[2] == "3VVector3@@A" else ""
        lines.append(f"    {match[1]}{field} = {_float(match[4])};")
    lines.append("}")
    for address, name in (("620884", "lightBias"), ("620888", "ambientBias"),
                          ("620880", "channelBias"), ("6208BC", "quarterScale")):
        word = assembly.split(f"\nflt_{address} dd ", 1)[1].splitlines()[0]
        lines.append(f"static constexpr f32 {name} = {_float(word)};")
    return "\n".join(lines) + _LIGHTING + _CONES


_HEADERS = r"""
#include "vector7/vector3.h"
#include "agiworld/meshlight.h"
#include "agiworld/meshset.h"
#include "agiworld/mmx.h"
#include "agiworld/packnorm.h"
#include "data7/b2f.h"

static_assert(sizeof(mmx) == 8 && sizeof(Vector3) == 12);
static_assert(ARTS_SIZE(UnpackNormal) == 198);

mmx keyColor {}, fill1Color {}, fill2Color {}, ambColor {};
mmx minus1 {}, zero {}, clampSSS_3_10 {}, unclampSSS_3_10 {};
"""

_LIGHTING = r"""

namespace {
u16 lightWord(f32 channel, f32 bias)
{
    return u16(mem::bit_cast<u32>(channel + bias));
}

void packLight(mmx& dest, const Vector3& color, f32 bias)
{
    dest.m16[0] = lightWord(color.z, bias);
    dest.m16[1] = lightWord(color.y, bias);
    dest.m16[2] = lightWord(color.x, bias);
}

u32 quarterColor(const Vector3& light, const Vector3& normal, u32 color)
{
    const u32 alpha = color & 0xFF000000;
    const u32 base = (color >> 2) & 0x3F3F3F;
    const double intensity = (double(light.x) * normal.x + double(light.z) * normal.z)
                           + double(light.y) * normal.y;
    if (!(intensity > 0))
        return alpha | base;
    u32 result = alpha + base;
    for (u32 shift = 0; shift <= 16; shift += 8)
    {
        double value = intensity * ByteToFloat(u8(base >> shift));
        if (shift != 16)
            value = f32(value);
        result += (mem::bit_cast<u32>(f32(value + channelBias)) & 0xFF) << shift;
    }
    return result;
}
}

void agiMeshLighterUpdateColors()
{
    packLight(keyColor, agiMeshLighterSunColor, lightBias);
    packLight(fill1Color, agiMeshLighterFill1Color, lightBias);
    packLight(fill2Color, agiMeshLighterFill2Color, lightBias);
    keyColor.m16[3] = fill1Color.m16[3] = fill2Color.m16[3] = 0;
    // The original stores three ambient channels and leaves its alpha intact.
    packLight(ambColor, agiMeshLighterAmbient, ambientBias);
    for (i32 i = 0; i < 4; ++i)
    {
        minus1.m16[i] = 0xFFFF;
        clampSSS_3_10.m16[i] = i == 3 ? 0x7FFF : 0x7BFF;
        unclampSSS_3_10.m16[i] = 0x7BFF;
    }
}

void agiMeshLighterQuarter(u8* codes, u32* output, u32* colors, agiMeshSet* mesh)
{
    agiMeshSet::InitLocalize();
    Vector3 direction;
    agiMeshSet::LocalizeDirection(direction, agiMeshLighterSun);
    direction.x *= quarterScale;
    direction.y *= quarterScale;
    direction.z *= quarterScale;
    for (u32 i = 0; i < mesh->AdjunctCount; ++i)
    {
        if (codes && !(codes[mesh->VertexIndices[i]] & MESH_CLIP_SCREEN))
            continue;
        const auto normal = mesh->Normals[i];
        ArAssert(normal < ARTS_SIZE(UnpackNormal), "Invalid packed normal");
        output[i] = quarterColor(direction, UnpackNormal[normal], colors ? colors[i] : 0xFFFFFFFF);
    }
}
"""

_CONES = r"""
#include "agi/viewport.h"
#include "vector7/matrix34.h"
#include <algorithm>
#include <cmath>
#include <cstddef>

// agiBeginCones in software.py owns the two per-frame counts, sym_73E698.
extern i32 agiConeCounts[2];

namespace {
struct MeshLightCone
{
    Vector3 position, direction;
    Vector3 localPosition, localDirection;
    f32 threshold, radius, inverseRadius;
    Vector3 color;
};
static_assert(sizeof(MeshLightCone) == 0x48 && offsetof(MeshLightCone, color) == 0x3C);
static_assert(offsetof(agiViewParameters, World) == 0xA4);

MeshLightCone cones[2][32] {};  // sym_73D410
MeshLightCone* activeCones[4] {};  // dword_73D400
i32 activeConeCount {};  // dword_73E6A0

double coneDot(const Vector3& a, const Vector3& b)
{
    return (double(a.x) * b.x + double(a.z) * b.z) + double(a.y) * b.y;
}

double coneDistanceSquared(const Vector3& a, const Vector3& b)
{
    const double x = double(a.x) - b.x, y = double(a.y) - b.y, z = double(a.z) - b.z;
    return (y * y + z * z) + x * x;
}

Vector3 coneLocal(const Matrix34& world, const Vector3& point, const Vector3& offset)
{
    return {f32(coneDot(world.m0, point) + offset.x),
            f32(coneDot(world.m1, point) + offset.y),
            f32(coneDot(world.m2, point) + offset.z)};
}

double coneDistance(double x, double y, double z)
{
    // loc_51137E sorts the magnitudes, then uses the supplied weighted
    // approximation for both the range test and direction normalization.
    x = std::abs(x);
    y = std::abs(y);
    z = std::abs(z);
    if (x < y) std::swap(x, y);
    if (y < z) std::swap(y, z);
    if (x < y) std::swap(x, y);
    return x + (0.34375 * y + 0.25 * z);
}

template<class Normal>
u32 coneVertexColor(const Vector3* position, Normal getNormal, u32 color)
{
    f32 red = agiMeshLighterMin, green = agiMeshLighterMin;
    double blue = agiMeshLighterMin;
    for (i32 i = 0; i < activeConeCount; ++i)
    {
        const auto& cone = *activeCones[i];
        const double x = double(cone.localPosition.x) - position->x;
        const double y = double(cone.localPosition.y) - position->y;
        const double z = double(cone.localPosition.z) - position->z;
        const double distance = coneDistance(x, y, z);
        if (distance > cone.radius || distance == 0)
            continue;
        const Vector3 towards {f32(f32(x) / distance), f32(f32(y) / distance), f32(f32(z) / distance)};
        if (!(coneDot(cone.localDirection, towards) >= cone.threshold))
            continue;
        const double facing = coneDot(getNormal(), towards);
        if (facing > 0)
        {
            const double intensity = facing * (1.0 - distance * cone.inverseRadius);
            red = f32(red + cone.color.x * intensity);
            green = f32(green + cone.color.y * intensity);
            blue += cone.color.z * intensity;
        }
    }
    const auto component = [](double value) {
        return mem::bit_cast<u32>(f32(value + channelBias)) & 255u;
    };
    const auto r = component(std::clamp(red, 0.0f, 1.0f) * ByteToFloat(u8(color >> 16)));
    const auto g = component(std::clamp(green, 0.0f, 1.0f) * ByteToFloat(u8(color >> 8)));
    const auto b = component(std::clamp(blue, 0.0, 1.0) * ByteToFloat(u8(color)));
    return (color & 0xFF000000) | (r << 16) | (g << 8) | b;
}
}

void agiDeclareCone(Vector3& eye, Vector3& position, Vector3& direction, f32 threshold,
                    f32 radius, Vector3& color, i32 group)
{
    if (coneDistanceSquared(eye, position) > agiMeshLighterConeRange2)
        return;
    if (u32(group) >= 2 || agiConeCounts[group] >= 32)
        return;
    auto& cone = cones[group][agiConeCounts[group]++];
    cone.position = position;
    cone.direction = direction;
    cone.threshold = threshold;
    cone.radius = radius;
    cone.inverseRadius = 1.0f / radius;
    cone.color = color;
}

void agiInitCones(Matrix34& world, f32 radius)
{
    const Vector3 offset {-f32(coneDot(world.m0, world.m3)), -f32(coneDot(world.m1, world.m3)),
                          -f32(coneDot(world.m2, world.m3))};
    activeConeCount = 0;
    for (i32 group = 0; group < 2; ++group)
    {
        for (i32 i = 0; i < agiConeCounts[group]; ++i)
        {
            auto& cone = cones[group][i];
            const double sum = double(radius) + cone.radius;
            if (cone.radius > radius && sum * sum < coneDistanceSquared(cone.position, world.m3))
                continue;
            cone.localPosition = coneLocal(world, cone.position, offset);
            cone.localDirection = coneLocal(world, cone.direction, Vector3 {0, 0, 0});
            activeCones[activeConeCount++] = &cone;
            if (activeConeCount == 4)
                return;
        }
    }
}

void agiConeLighter(u8* codes, u32* output, u32* colors, agiMeshSet* mesh)
{
    agiInitCones(Viewport()->GetParams().World, mesh->Radius);
    for (u32 i = 0; i < mesh->AdjunctCount; ++i)
    {
        if (codes && !(codes[mesh->VertexIndices[i]] & MESH_CLIP_SCREEN))
            continue;
        const auto* position = activeConeCount ? &mesh->Vertices[mesh->VertexIndices[i]] : nullptr;
        const auto normal = [mesh, i]() -> const Vector3& {
            const u8 index = mesh->Normals[i];
            ArAssert(index < ARTS_SIZE(UnpackNormal), "Invalid light cone normal");
            return UnpackNormal[index];
        };
        output[i] = coneVertexColor(position, normal, colors ? colors[i] : 0xFFFFFFFF);
    }
}
"""
