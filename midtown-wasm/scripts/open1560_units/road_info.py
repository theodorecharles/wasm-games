"""Open1560 street lists, road layouts and the counted road metadata fields."""
from hashlib import sha256
import re


_PIN = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected road declaration {old}")
    return text.replace(old, new)


def _mapdata(text):
    return _replace(text, "    u8 gap88[0x8];", """    i32 NumStreets {};
    Ptr<ConstString[]> Street;""")


def _roadsect(text):
    text = _replace(text, '#include "infobase.h"', '#include "infobase.h"\n#include "vector7/vector3.h"')
    # The roadside contains four complete mmPropInfo objects by value.
    before, prop = text.split("class mmPropInfo final")
    text = _replace(before, "class mmRoadSide final",
                    "class mmPropInfo final" + prop.rstrip() + "\n\nclass mmRoadSide final")
    text = _replace(text, "    u8 gap88[0xC];", """    f32 Spacing {};
    i32 NumThings {};
    Ptr<ConstString[]> Things;""")
    text = _replace(text, "    u8 gap88[0x258];", """    f32 Sidewalk {5.0f};
    f32 Curb {0.15f};
    mmPropInfo Bldgs, Signs, Trees, Posts;""")
    return _replace(text, "    u8 gap88[0x644];", """    f32 field88 {10.0f};
    ConstString field8C {"none"};
    mmRoadSide Sides[2];
    i32 NumVertexs {};
    i32 NumLanes[2] {};
    i32 NumSidewalks[2] {};
    i32 TotalVertexs {};
    Ptr<Vector3[]> Vertexs;
    Ptr<Vector3[]> Normals;
    Ptr<u32[]> RoomIds;
    i32 IntersectionType[2] {};
    Vector3 StopLightPos[4] {};
    i32 Blocked[2] {};
    i32 PedBlocked[2] {};
    Ptr<ConstString[]> StopLightName;
    i32 NumStopLights {2};
    i32 Divided {};
    i32 Alley {};""")


def _miniparser(text):
    # CharType writes a quoted byte. Preserve that byte, consume the closing
    # quote and leave the following character ready for the next token.
    text = _replace(text, """        // TODO: Is this GetCh() needed? Should it be after the sprintf?
        GetCh();

        v = GetCh();
        arts_sprintf(buffer_, "%d", v);""", r"""        v = GetCh();
        if (v == EndToken || GetCh() != '\'')
        {
            Errorf("Unterminated character literal");
            v = 0;
        }
        else
            GetCh();
        arts_sprintf(buffer_, "%d", v);""")
    # A final number or identifier may have no trailing whitespace. RawGetCh
    # keeps returning EndToken; it is neither a separator nor whitespace.
    return _replace(text, "while (v != ';' && !IsSpace(v))",
                    "while (v != EndToken && v != ';' && !IsSpace(v))")


PORTS = {
    "data7/miniparser.cpp": ("0bcf52a20b1cbfe33391734b02f7c1a552e80dc315242a890d0d493352cb13d6", _miniparser),
    "mmcityinfo/roadsect.h": ("2152f7dfda26f9941e3df6f8491e064be2969d3b476e90ba4d64b9892cb002d8", _roadsect),
    "mmcityinfo/mapdata.h": ("4e523d9b9ed7dbe746108af1fac570c816baf2a783d83e534a8cef85d1b9d89e", _mapdata),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("ascii")).hexdigest() != _PIN:
        raise ValueError("Unexpected Open1560 road assembly")
    labels = dict(re.findall(r"^(asc_643\w+) db '([\w\[\]]+)',0$", assembly, re.M))
    result = [_CPP]
    for name, size, count in (("mmPropInfo", 0x94, 3), ("mmRoadSide", 0x2E0, 6),
                              ("mmRoadSect", 0x6CC, 22), ("mmMapData", 0x90, 2)):
        symbol = f"?DeclareFields@{name}@@SAXXZ"
        body = assembly.split(symbol + " PROC PUBLIC\n", 1)[1].split(symbol + " ENDP", 1)[0]
        fields = body.split("    call ?DeclareNamedTypedField@MetaClass@@SAXPBDIPAUMetaType@@@Z\n")
        if len(fields) != count + 1:
            raise ValueError(f"Unexpected road field count in {name}")
        asserts = [f"static_assert(sizeof({name}) == {size:#x});"]
        calls = []
        for field in fields[:-1]:
            match = re.search(r"push ([\dA-F]+)h\n    push offset (asc_643\w+)\n$", field)
            offset = int(match.group(1), 16)
            label = labels[match.group(2)]
            asserts.append(f"static_assert(offsetof({name}, {label}) == {offset:#x});")
            ref = re.search(r"push ([\dA-F]+)h\n    push ([\dA-F]+)h\n    push offset \?(\w+)Inst@@[^\n]*\n"
                            r"    call \?RefTo@@", field)
            if ref:
                count_offset, slot = (int(v, 16) for v in ref.groups()[:2])
                if slot != offset:
                    raise ValueError(f"Unexpected road array offset for {label}")
                kind = {"String": "ConstString", "Vector3": "Vector3", "UnsignedInt": "u32"}[ref.group(3)]
                count_name = {"Street": "NumStreets", "Things": "NumThings", "Vertexs": "TotalVertexs",
                              "Normals": "NumVertexs", "RoomIds": "NumVertexs", "StopLightName": "NumStopLights"}[label]
                asserts.append(f"static_assert(offsetof({name}, {count_name}) == {count_offset:#x});")
                codec = f"roadArray<{kind}, {count_offset - offset}>()"
            elif "call ?Struct@@" in field and "?mmPropInfoMetaClass@@" in field:
                codec = "roadScalar<mmPropInfo>()"
            else:
                kind = re.search(r"push offset \?(\w+)Inst@@", field).group(1)
                codec = "roadScalar<" + {"Float": "f32", "SignedInt": "i32", "Vector3": "Vector3"}[kind] + ">()"
            calls.append(f'    MetaClass::DeclareNamedTypedField("{label}", {offset:#x}, {codec});')
        result.append("\n".join(asserts))
        result.append(f"""
void {name}::DeclareFields()
{{
    GetMetaClass<mmInfoBase>()->DeclareFields();
""")
        result.append("\n".join(calls))
        result.append(f"""
}}

MetaClass {name}MetaClass {{"{name}", sizeof({name}), MetaNew<{name}>, MetaDelete<{name}>,
    {name}::DeclareFields, GetMetaClass<mmInfoBase>()}};
template <> MetaClass* GetMetaClass<{name}>() {{ return &{name}MetaClass; }}
MetaClass* {name}::GetClass() {{ return &{name}MetaClass; }}

""")
    return "".join(result)


_CPP = r"""
#include "data7/metadefine.h"
#include "data7/miniparser.h"
#include "mmcityinfo/mapdata.h"
#include "mmcityinfo/roadsect.h"
#include <cstddef>
#include <cstring>
#include <limits>
#include <vector>

static_assert(sizeof(mmInfoBase) == 0x88 && sizeof(ConstString) == sizeof(char*));
static_assert(offsetof(mmRoadSect, Sides) == 0x90 && offsetof(mmRoadSect, Sides[1]) == 0x370);

namespace {
template<class T>
MetaType* roadScalar()
{
    static auto* type = const_cast<MetaType*>(CreateMetaType<T>());
    return type;
}

// RefToType stores a signed offset from the pointer field to its count.
// Unlike fixed arrays, null references are written as $0. The stop light
// count follows the field and is initialized in the constructor.
template<class T, isize Delta>
struct RoadReference final : MetaType
{
    using Slot = Ptr<T[]>;
    static_assert(sizeof(Slot) == sizeof(void*));
    usize SizeOf() override { return sizeof(Slot); }
    void* New(isize n) override { return MetaNew<Slot>(n); }
    void Delete(void* ptr, isize n) override { MetaDelete<Slot>(ptr, n); }

    static i32 count(void* ptr)
    {
        i32 n;
        std::memcpy(&n, static_cast<u8*>(ptr) + Delta, sizeof(n));
        return n;
    }

    void Save(MiniParser* parser, void* ptr) override
    {
        auto& row = *static_cast<Slot*>(ptr);
        if (!row)
        {
            parser->Printf("$0");
            return;
        }
        parser->Printf("[\n");
        parser->Indent(1);
        const i32 n = count(ptr);
        for (i32 i = 0; i < n; ++i)
        {
            if constexpr (std::is_same_v<T, u32>)
                parser->Printf("%u ", row[i]);
            else
                roadScalar<T>()->Save(parser, &row[i]);
            parser->PutCh('\n');
        }
        parser->Indent(-1);
        parser->Printf("]");
    }

    void Load(MiniParser* parser, void* ptr) override
    {
        auto& row = *static_cast<Slot*>(ptr);
        row.reset();
        const i32 token = parser->NextToken();
        if (token == MiniParser::LabelRefToken) return;
        if (token != '[')
        {
            parser->Errorf("Expected road array");
            return;
        }
        const i32 n = count(ptr);
        if (n < 0 || usize(n) > std::numeric_limits<isize>::max() / sizeof(T))
        {
            parser->Errorf("Invalid road array count");
            return;
        }
        // Only grow when input exists. A truncated file cannot allocate an
        // arbitrarily large array through a count lacking a matching payload.
        std::vector<T> values;
        for (i32 i = 0; i < n; ++i)
        {
            const auto next = parser->NextToken();
            if (next == 0 || next == ']' || next == '}')
            {
                if (next == '}') parser->PutBack(next);
                parser->Errorf("Truncated road array");
                return;
            }
            parser->PutBack(next);
            values.emplace_back();
            if constexpr (std::is_same_v<T, u32>)
                values.back() = u32(parser->IntVal());
            else
                roadScalar<T>()->Load(parser, &values.back());
        }
        if (parser->NextToken() != ']')
        {
            parser->Errorf("Expected end of road array");
            return;
        }
        row.reset(new T[values.size()] {});
        for (usize i = 0; i < values.size(); ++i)
            row[i] = std::move(values[i]);
    }
};

template<class T, isize Delta>
MetaType* roadArray()
{
    static RoadReference<T, Delta> type;
    return &type;
}

void newRoadItems(Ptr<ConstString[]>& items, i32& size, i32 n)
{
    if (n < 0 || usize(n) > std::numeric_limits<isize>::max() / sizeof(ConstString))
        return;
    items.reset(new ConstString[n] {});
    size = n;
}

void setRoadItem(Ptr<ConstString[]>& items, i32 count, i32 index, char* name)
{
    if (items && index >= 0 && index < count && name != items[index].get())
    {
        // A caller may pass a substring of the current name. Make the copy
        // before releasing the old allocation.
        ConstString replacement;
        replacement = name;
        items[index] = std::move(replacement);
    }
}
}

mmPropInfo::mmPropInfo() = default;
mmPropInfo::~mmPropInfo() = default;
void mmPropInfo::NewItems(i32 count) { newRoadItems(Things, NumThings, count); }
void mmPropInfo::SetItem(i32 index, char* name) { setRoadItem(Things, NumThings, index, name); }

mmMapData::mmMapData() = default;
mmMapData::~mmMapData() = default;
void mmMapData::NewItems(i32 count) { newRoadItems(Street, NumStreets, count); }
void mmMapData::SetItem(i32 index, char* name) { setRoadItem(Street, NumStreets, index, name); }
i32 mmMapData::GetNumItems() { return NumStreets; }
char* mmMapData::GetItem(i32 index)
{
    return Street && index >= 0 && index < NumStreets ? Street[index].get() : nullptr;
}

mmRoadSide::mmRoadSide() = default;
mmRoadSide::~mmRoadSide() = default;
mmRoadSect::mmRoadSect() : StopLightName(new ConstString[2])
{
    StopLightName[0] = "tplttrafc";
    StopLightName[1] = "tplttrafc";
}
mmRoadSect::~mmRoadSect() = default;

Vector3* mmRoadSect::GetVertex(i32 vertex, i32 lane, i32 side)
{
    if (!Vertexs || u32(side) > 1 || lane < 0 || vertex < 0 || vertex >= NumVertexs)
        return nullptr;
    const i64 i = (i64(NumLanes[0]) * side + lane) * NumVertexs + vertex;
    return i >= 0 && i < TotalVertexs ? &Vertexs[i] : nullptr;
}

Vector3* mmRoadSect::GetSidewalkVertex(i32 vertex, i32 sidewalk, i32 side)
{
    if (!Vertexs || u32(side) > 1 || sidewalk < 0 || vertex < 0 || vertex >= NumVertexs)
        return nullptr;
    const i64 row = i64(NumSidewalks[0]) * side + NumLanes[0] + NumLanes[1] + sidewalk;
    if (row < 0 || row > TotalVertexs) return nullptr;
    const i64 i = row * NumVertexs + vertex;
    return i < TotalVertexs ? &Vertexs[i] : nullptr;
}

Vector3* mmRoadSect::GetNormal(i32 i)
{
    return Normals && i >= 0 && i < NumVertexs ? &Normals[i] : nullptr;
}
i32 mmRoadSect::GetIntersectionType(i32 side) { return u32(side) < 2 ? IntersectionType[side] : 0; }
void mmRoadSect::GetStopLightPos(i32 side, Vector3& a, Vector3& b)
{
    if (u32(side) >= 2) return;
    a = StopLightPos[side * 2];
    b = StopLightPos[side * 2 + 1];
}
char* mmRoadSect::GetStopLightName(i32 side)
{
    return StopLightName && side >= 0 && side < NumStopLights ? StopLightName[side].get() : nullptr;
}
i32 mmRoadSect::IsBlocked(i32 side) { return u32(side) < 2 ? Blocked[side] : 0; }
i32 mmRoadSect::IsPedBlocked(i32 side) { return u32(side) < 2 ? PedBlocked[side] : 0; }
i32 mmRoadSect::IsDivided() { return Divided; }
i32 mmRoadSect::IsAlley() { return Alley; }
"""
