"""Open1560 vector, byte and integer metadata types in CRT order."""
from hashlib import sha256
import re


_DIGEST = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"

# Position, original constructor, vtable prefix, standalone C++ type and size.
# 215 belongs to vehicle_camera and 217 is the engine's SignedIntType.
_TYPES = (
    (207, 539, "Vector4", "Vector4", 16),
    (210, 542, "Vector2", "Vector2", 8),
    (212, 549, "Char", "char", 1),
    (213, 550, "SignedChar", "i8", 1),
    (214, 551, "UnsignedChar", "u8", 1),
    (216, 553, "UnsignedShort", "u16", 2),
    (218, 555, "SignedInt64", "i64", 8),
    (219, 556, "UnsignedInt", "u32", 4),
)


def _header(text):
    marker = "template <>\nconst MetaType* CreateMetaType_<signed int>();"
    if text.count(marker) != 1:
        raise ValueError("Unexpected Open1560 primitive metadata declarations")
    declarations = [f"template <> const MetaType* CreateMetaType_<{t}>();" for _, _, _, t, _ in _TYPES]
    return text.replace(marker, "\n".join(declarations) + "\n\n" + marker)


PORTS = {
    "data7/metatype.h": ("7392441969c5400f6db8f89cc22900a9eb15eb8c4a3643db89130146afcfa370", _header),
}


def generate(assembly: str) -> str:
    if sha256(assembly.encode("ascii")).hexdigest() != _DIGEST:
        raise ValueError("Unexpected Open1560 field type assembly")
    result = [_CPP]
    for slot, init, name, kind, size in _TYPES:
        registration = (f"_$E{init} PROC PRIVATE\n"
                        f"    mov dword ptr [?{name}Inst@@3U{name}Type@@A], offset ??_7{name}Type@@6B@\n"
                        f"    retn\n_$E{init} ENDP")
        if registration not in assembly:
            raise ValueError(f"Unexpected {name} initialization in slot {slot}")
        methods = re.findall(rf"^\?(\w+)@{name}Type@@[^ ]+ PROC PUBLIC$", assembly, re.M)
        if sorted(methods) != ["Delete", "Load", "New", "Save", "SizeOf"]:
            raise ValueError(f"Unexpected {name} metadata methods")
        result.append(f"""
// Startup slot {slot} (_$E{init}) initializes only the codec vtable.
static_assert(sizeof({kind}) == {size});
template <> const MetaType* CreateMetaType_<{kind}>()
{{
    static const FieldType<{kind}> field;
    return &field;
}}
""")
    return "".join(result)


_CPP = r"""
#include "data7/metadefine.h"
#include "data7/miniparser.h"
#include "vector7/vector2.h"
#include "vector7/vector4.h"
#include <cinttypes>
#include <cstring>
#include <limits>
#include <type_traits>

namespace {
template<class T>
struct FieldType final : MetaType
{
    static_assert(std::is_trivially_copyable_v<T>);

    void Save(MiniParser* parser, void* ptr) override
    {
        // Some reflected records place 64-bit values on four-byte boundaries.
        T value;
        std::memcpy(&value, ptr, sizeof(value));
        if constexpr (std::is_same_v<T, Vector4>)
            parser->Printf("%.4g %.4g %.4g %.4g", value.x, value.y, value.z, value.w);
        else if constexpr (std::is_same_v<T, Vector2>)
            parser->Printf("%.4g %.4g", value.x, value.y);
        else if constexpr (std::is_same_v<T, char>)
        {
            // A NUL inside the original quoted %c format truncates Printf's
            // result. IntVal accepts the equivalent numeric token.
            if (value == 0)
                parser->Printf("0 ");
            else
                parser->Printf("'%c' ", int(value));
        }
        else if constexpr (std::is_same_v<T, i64>)
            // The old %lu format truncated the high word on 32-bit hosts.
            parser->Printf("%" PRId64 " ", value);
        else if constexpr (std::is_same_v<T, u32>)
            parser->Printf("%" PRIu32 " ", value);
        else
            parser->Printf("%d ", int(value));
    }

    void Load(MiniParser* parser, void* ptr) override
    {
        T value;
        if constexpr (std::is_same_v<T, Vector4> || std::is_same_v<T, Vector2>)
        {
            value.x = parser->FloatVal();
            value.y = parser->FloatVal();
            if constexpr (std::is_same_v<T, Vector4>)
            {
                value.z = parser->FloatVal();
                value.w = parser->FloatVal();
            }
        }
        else if constexpr (std::is_same_v<T, i64> || std::is_same_v<T, u32>)
            // IntVal uses atoi and cannot represent unsigned values above INT_MAX.
            value = static_cast<T>(parser->Int64Val());
        else
            value = static_cast<T>(parser->IntVal());
        std::memcpy(ptr, &value, sizeof(value));
    }

    usize SizeOf() override { return sizeof(T); }

    void* New(isize count) override
    {
        if (count < 0 || usize(count) > std::numeric_limits<isize>::max() / sizeof(T))
            return nullptr;
        return MetaNew<T>(count);
    }

    void Delete(void* ptr, isize count) override { MetaDelete<T>(ptr, count); }
};
static_assert(sizeof(FieldType<char>) == sizeof(MetaType));
}
"""
