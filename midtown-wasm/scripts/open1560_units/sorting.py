"""Generate the pinned texture sheet and render batch routines."""
from hashlib import sha256


_PIN = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def generate(assembly: str) -> str:
    if sha256(assembly.encode()).hexdigest() != _PIN:
        raise ValueError("Unexpected Open1560 texture sorting source")
    return _CPP


_CPP = r'''// Generated from the supplied Open1560 game.asm.
#include "agi/rsys.h"
#include "agi/texdef.h"
#include "agiworld/texsheet.h"
#include "agiworld/texsort.h"
#include "pcwindis/setupdata.h"
#include "stream/stream.h"
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <type_traits>

static_assert(sizeof(void*) != 4 || (sizeof(agiTexSheet) == 12 && sizeof(agiTexProp) == 32 &&
              offsetof(agiTexProp, Flags) == 12 && offsetof(agiTexProp, Sibling) == 20 &&
              offsetof(agiTexProp, Color) == 28 && sizeof(agiPolySet) == 44 &&
              offsetof(agiPolySet, IndexCount) == 24 && offsetof(agiPolySet, MultiTex) == 40));
static_assert(std::is_trivially_copyable_v<agiTexProp> && offsetof(agiTexProp, Name) == 0);

i32 agiTexSorter::MaxOpaqueSetCount = 0x40;
i32 agiTexSorter::MaxAlphaSetCount = 0x20;
i32 agiTexSorter::MaxVertsPerSet = 0x80;
i32 agiTexSorter::MaxIndicesPerSet = 0x180;
i32 agiTexSorter::InitialZMode = 1;
i32 agiTexSorter::AlphaSetCount {};
i32 agiTexSorter::OpaqueSetCount {};
i32 agiTexSorter::BigPoolFlushes {};
i32 agiTexSorter::OverflowFlushes {};
i32 agiTexSorter::OutOfPoolFlushes {};
i32 agiTexSorter::GeometryCalls {};
i32 agiPolySet::TriCount {};
i32 EnableTexSorting = 1;
i32 EnvMapFlushes {};
agiPolySet* ColoredPolySet {};
agiPolySet* LastPolySet {};

namespace {
template <typename Batch, typename Raster>
void submitTexture(Batch& batch, Raster& raster, u32 flags)
{
    auto& state = agiCurState;
    const auto fog = state.GetFogMode();
    const bool alpha = state.GetAlphaEnable();
    const bool zWrite = state.GetZWrite();
    if (state.GetDrawMode() == agiDrawDepth)
    {
        state.SetZEnable(false);
        state.SetZWrite(false);
        state.SetAlphaEnable(true);
        state.SetBlendSet(agiBlendSet::One_One);
    }
    else
    {
        state.SetTexture(batch.Textures[0]);
        if (flags & agiTexProp::AlphaGlow)
        {
            state.SetAlphaEnable(true);
            if (GetRendererInfo().AdditiveBlending)
                state.SetBlendSet(agiBlendSet::One_One);
            state.SetZWrite(false);
            state.SetFogMode(agiFogMode::None);
        }
        else if (flags & agiTexProp::Lightmap)
            state.SetBlendSet(agiBlendSet::SrcAlpha_InvSrcAlpha);
        else if (flags & agiTexProp::NotLit)
            state.SetTexEnv(agiTexEnv::Replace);
    }
    // dbl_620820 is exactly 0.334, truncated through __ftol.
    const i32 triangles = static_cast<i32>(batch.IndexCount * 0x1.5604189374bc7p-2);
    agiTexSorter::GeometryCalls = i32(u32(agiTexSorter::GeometryCalls) + 1u);
    agiTexSorter::TotalTris = i32(u32(agiTexSorter::TotalTris) + u32(triangles));
    if (batch.MultiTex)
    {
        if (batch.Textures[0] && !(flags & agiTexProp::DullOrDamaged))
            state.SetTexture2(batch.Textures[1]);
        raster.Mesh2(batch.Verts2, batch.VertCount, batch.Indices, batch.IndexCount);
        state.SetTexture2(nullptr);
    }
    else
    {
        raster.Mesh(agiVtxType::Screen, reinterpret_cast<agiVtx*>(batch.Verts), batch.VertCount,
                    batch.Indices, batch.IndexCount);
    }
    batch.BaseIndex = batch.VertCount = batch.IndexCount = 0;
    // The original restores only these three saved values. Blend and
    // texture environment return to defaults. ZEnable remains off in depth mode.
    state.SetTexEnv(agiTexEnv::Modulate);
    state.SetBlendSet(agiBlendSet::SrcAlpha_InvSrcAlpha);
    state.SetFogMode(fog);
    state.SetAlphaEnable(alpha);
    state.SetZWrite(zWrite);
}
} // namespace

void agiTexSorter::DoTexture(agiPolySet* set)
{
    const auto* texture = set->Textures[0];
    const bool readFlags = agiCurState.GetDrawMode() != agiDrawDepth || set->MultiTex;
    submitTexture(*set, *RAST, texture && readFlags ? texture->Tex.Props : 0);
}

namespace {
// Consecutive separators yield empty fields, including the palette or
// alternate texture columns. The final field may lack a trailing newline.
char* nextField(char*& next, const char* separators)
{
    if (!next || !*next)
    {
        next = nullptr;
        return nullptr;
    }
    char* field = next;
    char* end = std::strpbrk(next, separators);
    next = end ? end + 1 : nullptr;
    if (end) *end = 0;
    return field;
}
} // namespace

char* mystrtok(char* input, const char* separators)
{
    static char* next {};
    if (input) next = input;
    return nextField(next, separators);
}

i32 cmpTex(const void* lhs, const void* rhs)
{
    // bsearch passes the address of a name, qsort passes a full record.
    // Both begin with the same pointer word.
    const char *a, *b;
    std::memcpy(&a, lhs, sizeof(a));
    std::memcpy(&b, rhs, sizeof(b));
    return arts_stricmp(a, b);
}

namespace {
char* textureName(const char* field)
{
    char* name = arts_strdup(field);
    if (!name) Quitf("Out of memory copying texture name");
    for (char* p = name; *p; ++p)
        if (*p >= 'a' && *p <= 'z') *p -= 'a' - 'A';
    return name;
}

// Clamp to the signed 32-bit range of the original Win32 strtol.
i32 textureNumber(const char* field, int base)
{
    const auto n = std::strtoll(field, nullptr, base);
    if (n > std::numeric_limits<i32>::max()) return std::numeric_limits<i32>::max();
    if (n < std::numeric_limits<i32>::min()) return std::numeric_limits<i32>::min();
    return static_cast<i32>(n);
}

bool textureRow(agiTexProp& prop, char* line, i32 row, const char* path)
{
    // Keep the cursor local so no pointer to the stack line survives Load.
    auto field = [&line]() { return nextField(line, ",\r\n"); };
    char* name = field();
    char* palette = field();
    char* high = field();
    char* medium = field();
    char* low = field();
    if (!name || !palette || !high || !medium || !low)
    {
        Errorf("Row %d of '%s': Incomplete texture record", row, path);
        return false;
    }
    prop.Name = textureName(name);
    std::memcpy(prop.Palette, palette, std::min<usize>(3, std::strlen(palette)));
    prop.High = static_cast<u8>(textureNumber(high, 10));
    prop.Medium = static_cast<u8>(textureNumber(medium, 10));
    prop.Low = static_cast<u8>(textureNumber(low, 10));
    // Jump table sym_512020 / byte_51205C. The two upper-case codes
    // have different meanings from their lower-case counterparts.
    for (const char* p = field(); p && *p; ++p)
    {
        switch (*p)
        {
        case 'U': prop.Flags |= agiTexProp::ClampUOrNeither; break;
        case 'V': prop.Flags |= agiTexProp::ClampVOrNeither; break;
        case 'c': prop.Flags |= agiTexProp::ClampBoth; break;
        case 'd': prop.Flags |= agiTexProp::DullOrDamaged; break;
        case 'e': prop.Flags |= agiTexProp::RoadFloorCeiling; break;
        case 'g': prop.Flags |= agiTexProp::AlphaGlow; break;
        case 'k': prop.Flags |= agiTexProp::Chromakey; break;
        case 'l': prop.Flags |= agiTexProp::Lightmap; break;
        case 'n': prop.Flags |= agiTexProp::NotLit; break;
        case 's': prop.Flags |= agiTexProp::Shadow; break;
        case 't': prop.Flags |= agiTexProp::Transparent; break;
        case 'u': prop.Flags |= agiTexProp::ClampUOrBoth; break;
        case 'v': prop.Flags |= agiTexProp::ClampVOrBoth; break;
        case 'w': prop.Flags |= agiTexProp::Snowable; break;
        default: Errorf("Row %d of '%s': Unknown flag '%c'", row, path, *p);
        }
    }
    if (const char* alternate = field(); alternate && *alternate)
        prop.AlternateName = textureName(alternate);
    if (const char* sibling = field(); sibling && *sibling)
        prop.Sibling = textureName(sibling);
    if (const char* width = field())
        prop.Width = static_cast<u16>(textureNumber(width, 10));
    if (const char* height = field())
        prop.Height = static_cast<u16>(textureNumber(height, 10));
    if (const char* color = field())
        prop.Color = static_cast<u32>(textureNumber(color, 16));
    return true;
}

void appendSheet(Stream& file, const char* path, agiTexProp*& props, i32& count)
{
    char line[256];
    if (!file.Gets(line, sizeof(line))) return;
    const usize capacity = std::min<usize>(std::numeric_limits<i32>::max(),
                                           std::numeric_limits<usize>::max() / sizeof(agiTexProp));
    usize total = static_cast<usize>(count);
    while (file.Gets(line, sizeof(line)))
    {
        if (total >= capacity) Quitf("Texture sheet '%s' is too large", path);
        ++total;
    }
    if (file.Seek(0) < 0 || !file.Gets(line, sizeof(line)))
        Quitf("Can't rewind texsheet '%s'", path);
    if (total == static_cast<usize>(count)) return;
    // Existing string pointers survive appending and re-sorting the sheet.
    auto* merged = new agiTexProp[total] {};
    if (count) std::copy_n(props, count, merged);
    delete[] props;
    props = merged;
    const usize first = static_cast<usize>(count);
    for (usize i = first; i < total && file.Gets(line, sizeof(line)); ++i)
        if (textureRow(props[count], line, static_cast<i32>(i - first + 2), path)) ++count;
    std::qsort(props, count, sizeof(agiTexProp), cmpTex);
}

agiTexProp* findTexture(agiTexProp* props, i32 count, const char* name)
{
    if (!name || !count) return nullptr;
    return static_cast<agiTexProp*>(std::bsearch(&name, props, count, sizeof(agiTexProp), cmpTex));
}
} // namespace

void agiTexSheet::Load(aconst char* path)
{
    auto file = arts_fopen(path, "r");
    if (!file) Quitf("Can't open texsheet '%s'", path);
    appendSheet(*file, path, props_, prop_count_);
}

agiTexProp* agiTexSheet::Lookup(aconst char* name, i32 variation)
{
    // Stop at the last defined variation if there is no next sibling.
    // Bound traversal to the sheet size so a malformed cycle cannot hang.
    for (i32 i = 0; name && i < prop_count_; ++i)
    {
        auto* prop = findTexture(props_, prop_count_, name);
        if (!prop) return nullptr;
        if (variation == i || !prop->Sibling)
        {
            prop->Flags |= 0x40000000u;
            return prop;
        }
        name = prop->Sibling;
    }
    return nullptr;
}

i32 agiTexSheet::GetVariationCount(aconst char* name)
{
    i32 count = 0;
    while (name && count < prop_count_)
    {
        auto* prop = findTexture(props_, prop_count_, name);
        if (!prop) break;
        ++count;
        name = prop->Sibling;
    }
    if (count == prop_count_ && findTexture(props_, prop_count_, name))
        return 0; // cyclic input cannot supply a finite variation count
    return count;
}

char* agiTexSheet::RemapName(aconst char* name, i32 variation)
{
    auto* prop = Lookup(name, variation);
    if (!prop) return const_cast<char*>(name);
    return use_alternate_ && prop->AlternateName ? prop->AlternateName : prop->Name;
}
'''
