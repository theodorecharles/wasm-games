"""Translate the supplied 222-entry CRT range without replaying C++ constructors."""

from collections import Counter
import re

from . import field_types, startup, statics


def _header(text):
    anchor = "    i32 index_ {-1};"
    if text.count(anchor) != 1 or "friend void GameStaticInit();" in text:
        raise ValueError("Unexpected metaclass index")
    return text.replace(anchor, "    friend void GameStaticInit();\n" + anchor)


PORTS = {
    "data7/metaclass.h": ("7fbcc1dfdc8103e2373a1edd9513068459c460aae9c88e0ad8ce5a02a10cb37c", _header),
}

_CODECS = {slot: (name, kind) for slot, _, name, kind, _ in field_types._TYPES}
_CODECS.update({204: ("Vector3", "Vector3"), 215: ("SignedShort", "i16"), 217: ("SignedInt", "i32"),
                220: ("Float", "f32"), 221: ("String", "char*")})

# These are already constructed by the standalone C++ runtime.
# None of the HashTables can be linked into First twice.
_EAGER = {
    61: "NETMGR", 145: "SLH", 146: "EnvPolySet", 147: "BigPolySet",
    162: "mmBoundTemplates", 185: "TexLutHash", 186: "DLPTemplateBadHash",
    187: "DLPTemplateHash", 188: "agiPal", 199: "DLPHash",
}
_EAGER.update({189 + i: "ColorModel" + kind for i, kind in enumerate((
    "RGB555", "RGB565", "RGB555_Rev", "RGB565_Rev", "RGB888", "RGB888_Rev",
    "RGBA5551", "RGBA4444", "ARGB", "ABGR"))})


def plan(assembly):
    _, slots = statics._table(assembly)
    procs = statics._procedures(assembly)
    entry = procs["?GameStaticInit@@YAXXZ"][1]
    if "    push offset ___xc_z\n    push offset ___xc_a\n    call sub_588440\n" not in entry:
        raise ValueError("Unsupported CRT range")
    labels = dict(re.findall(r"^(asc_\w+) db '(\w+)',0$", assembly, re.M))
    result = []
    for index, symbol in enumerate(slots, 1):
        body = procs[symbol][1]
        suffix = int(symbol[3:])
        outer = re.fullmatch(r"    call (sub_\w+)\n    jmp (sub_\w+)\n", body)
        if outer:
            body = procs[outer[1]][1]
        if index in startup.CALLBACKS and startup._ENTRIES[index] == suffix:
            kind, target = "deferred", startup.CALLBACKS[index]
        elif index in _EAGER:
            kind, target = "eager", _EAGER[index]
            marker = "sym_77EEE8" if index == 162 else "?" + target + "@"
            if marker not in body:
                raise ValueError("Unrecognized native initializer " + symbol)
        elif index in _CODECS:
            name, target = _CODECS[index]
            kind = "codec"
            if f"[?{name}Inst@@3U{name}Type@@A], offset ??_7{name}Type@@6B@" not in body:
                raise ValueError("Unrecognized metadata type " + symbol)
        elif suffix in statics.VECTOR_SLOTS or suffix in statics.MATRIX_SLOTS:
            kind, target = "literal", "statics"
        elif suffix in (534, 537):
            kind, target = "literal", "ZAXIS" if suffix == 534 else "Matrix34::IDENTITY"
        elif suffix in (375, 461):
            kind, target = "no stores", symbol
        elif outer and "call ??0MetaClass@@" in body:
            kind = "class"
            target = re.search(r"mov ecx, offset \?(\w+)MetaClass@@", body)[1]
            if labels[re.search(r"push offset (asc_\w+)", body)[1]] != target or \
                    f"?DeclareFields@{target}@@SAXXZ" not in body:
                raise ValueError("Mismatched class identifier " + symbol)
        else:
            raise ValueError("Unaccounted initializer " + symbol)
        result.append((index, symbol, kind, target))
    counts = Counter(kind for _, _, kind, _ in result)
    if counts != {"class": 118, "deferred": 36, "codec": 13,
                  "eager": 20, "literal": 33, "no stores": 2}:
        raise ValueError(f"Incomplete startup plan {counts}")
    return result


def generate(assembly):
    declarations, classes, steps = [], [], []
    for index, symbol, kind, name in plan(assembly):
        steps.append(f"    // {index} {symbol} {kind} {name}")
        if kind == "class":
            declarations.append(f"class {name};\ntemplate<> MetaClass* GetMetaClass<{name}>();")
            steps.append(f"    ordered[{len(classes)}].entry->Register();")
            classes.append(f'        {{GetMetaClass<{name}>(), "{name}"}},')
        elif kind == "deferred":
            declarations.append(f"void {name}();")
            steps.append(f"    {name}();")
        elif kind == "codec":
            steps.append(f'    checkCodec<{name}>("{name}");')
    return (_SOURCE.replace("@DECLARATIONS@", "\n".join(declarations))
            .replace("@CLASSES@", "\n".join(classes)).replace("@STEPS@", "\n".join(steps)))


_SOURCE = r"""
#include "data7/metaclass.h"
#include "data7/metatype.h"
#include "data7/quitf.h"
#include "vector7/vector2.h"
#include "vector7/vector3.h"
#include "vector7/vector4.h"
#include <cstring>

template<> const MetaType* CreateMetaType_<i16>();
@DECLARATIONS@

namespace {
template<class T> void checkCodec(const char* label)
{
    const MetaType* field = CreateMetaType_<T>();
    if (!field || const_cast<MetaType*>(field)->SizeOf() != sizeof(T))
        Quitf("Invalid startup field type %s", label);
}
}

void GameStaticInit()
{
    static bool complete = false;
    if (complete)
        return;

    // The original constructs each MetaClass at its own CRT position.
    // Standalone C++ has constructed them before main(). Reuse those
    // objects, moving only the registry entries into CRT order.
    struct Registration { MetaClass* entry; const char* name; };
    const Registration ordered[] {
@CLASSES@
    };
    const i32 count = MetaClass::NextSerial;
    auto& registry = MetaClass::ClassIndex;
    bool moved[MAX_CLASSES] {};
    if (count < 0 || static_cast<usize>(count) > MAX_CLASSES)
        Quitf("Invalid startup class count %d", count);
    for (i32 i = 0; i < count; ++i)
        if (!registry[i] || registry[i]->index_ != i)
            Quitf("Invalid registry position %d", i);
    for (const auto& item : ordered)
    {
        auto* cls = item.entry;
        if (!cls || !cls->GetName() || std::strcmp(cls->GetName(), item.name) != 0 ||
            cls->index_ < 0 || cls->index_ >= count || registry[cls->index_] != cls || moved[cls->index_])
            Quitf("Invalid startup class %s", item.name);
        moved[cls->index_] = true;
    }

    // Retain the root and any engine-only types in their existing order.
    i32 kept = 0;
    for (i32 i = 0; i < count; ++i)
    {
        MetaClass* cls = registry[i];
        registry[i] = nullptr;
        if (moved[i])
            cls->index_ = -1;
        else
        {
            registry[kept] = cls;
            cls->index_ = kept++;
        }
    }
    MetaClass::NextSerial = kept;
@STEPS@
    if (MetaClass::NextSerial != count)
        Quitf("Unexpected number of registered startup classes");
    complete = true;
}
"""
