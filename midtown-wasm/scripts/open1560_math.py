"""Translate selected leaf methods from the pinned Open1560 source.

Only the named thiscall signatures and their scalar/register operations
are supported. No assembly is executed, copied into the tree, or fetched.
The generated C++ stays inside the build directory. x87 temporaries use
double, with binary32 rounding at the original memory stores.
"""

from dataclasses import dataclass
import re
import struct


ASSEMBLY_DIGEST = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"

# Each entry describes the owner source signature and its stack arguments.
METHODS = {
    "?Dot@Matrix34@@QAEXABV1@0@Z": (
        "void Matrix34::Dot(const Matrix34& left, const Matrix34& right)", ("&left", "&right")),
    "?Dot3x3@Matrix34@@QAEXABV1@0@Z": (
        "void Matrix34::Dot3x3(const Matrix34& left, const Matrix34& right)", ("&left", "&right")),
    "?FastInverse@Matrix34@@QAEXABV1@@Z": ("void Matrix34::FastInverse(const Matrix34& src)", ("&src",)),
    "?Transpose@Matrix34@@QAEXABV1@@Z": ("void Matrix34::Transpose(const Matrix34& src)", ("&src",)),
    "?Scale@Matrix34@@QAEXM@Z": ("void Matrix34::Scale(f32 value)", ("f:value",)),
    "?Scale@Matrix34@@QAEXMMM@Z": ("void Matrix34::Scale(f32 x, f32 y, f32 z)", ("f:x", "f:y", "f:z")),
    "?Identity@Matrix44@@QAEXXZ": ("void Matrix44::Identity()", ()),
    "??0Matrix44@@QAE@ABVMatrix34@@@Z": ("Matrix44::Matrix44(const Matrix34& src)", ("&src",)),
    "??0Matrix44@@QAE@ABV0@@Z": ("Matrix44::Matrix44(const Matrix44& src)", ("&src",)),
    "?Reset@asBenchStats@@QAEXXZ": ("void asBenchStats::Reset()", ()),
    "?Current@asBenchStats@@QAEXPAV1@@Z": ("void asBenchStats::Current(asBenchStats* src)", ("src",)),
    "??0mmIntersection@@QAE@XZ": ("mmIntersection::mmIntersection()", ()),
    "?Reset@mmIntersection@@QAEXXZ": ("void mmIntersection::Reset()", ()),
    "??0mmEdgeBodyIsect@@QAE@XZ": ("mmEdgeBodyIsect::mmEdgeBodyIsect()", ()),
    "?Reset@mmEdgeBodyIsect@@QAEXXZ": ("void mmEdgeBodyIsect::Reset()", ()),
}


PRELUDE = """// Generated from the pinned GPL-3.0 Open1560 sources.
#include "vector7/matrix34.h"
#include "vector7/matrix44.h"
#include "arts7/benchstats.h"
#include "mmdyna/isect.h"
#include <cstring>
static_assert(sizeof(Matrix34) == 48 && sizeof(Matrix44) == 64);
static_assert(sizeof(asBenchStats) == 80 && sizeof(mmIntersection) == 176);
static_assert(sizeof(mmEdgeBodyIsect) == 244);
namespace {
template <typename Value, unsigned Offset, typename T>
Value load(const T* object)
{
    static_assert(sizeof(Value) == 4 && Offset + 4 <= sizeof(T));
    Value value;
    std::memcpy(&value, reinterpret_cast<const unsigned char*>(object) + Offset, 4);
    return value;
}
template <typename Value, unsigned Offset, typename T>
void store(T* object, Value value)
{
    static_assert(sizeof(Value) == 4 && Offset + 4 <= sizeof(T));
    std::memcpy(reinterpret_cast<unsigned char*>(object) + Offset, &value, 4);
}
}
"""


@dataclass(frozen=True)
class Pointer:
    name: str
    offset: int = 0


def literal(value):
    if re.fullmatch(r"[+-]?[0-9A-F]+h", value):
        return int(value[:-1], 16)
    if re.fullmatch(r"[+-]?[0-9]+", value):
        return int(value)
    raise ValueError(f"Unsupported operand {value!r}")


class Method:
    def __init__(self, symbol):
        self.symbol = symbol
        self.signature, args = METHODS[symbol]
        self.lines = [self.signature, "{"]
        self.reg = {"ecx": Pointer("this"), "ebp": Pointer("frame")}
        self.slots = {8 + i * 4: ("float", arg[2:]) if arg.startswith("f:") else Pointer(arg)
                      for i, arg in enumerate(args)}
        self.local_size = 0
        self.saved = []
        self.fpu = []
        self.finished = False

    def address(self, operand):
        match = re.fullmatch(r"(?:dword ptr )?\[(e[a-z]{2})([+-][A-F0-9]+h?)?\]", operand)
        if not match:
            raise ValueError(f"Unsupported address {operand!r}")
        base = self.reg[match[1]]
        if not isinstance(base, Pointer):
            raise ValueError("Expected object pointer")
        offset = base.offset + literal(match[2] or "0")
        if offset % 4 or (offset < 0 and base.name != "frame"):
            raise ValueError("Expected aligned dword offset")
        return Pointer(base.name, offset)

    def temporary(self, kind, expression):
        name = f"v{len(self.lines)}"
        self.lines.append(f"    const {kind} {name} = {expression};")
        return name

    def read(self, operand, kind="u32"):
        if operand in self.reg:
            return self.reg[operand]
        if not operand.startswith("dword ptr "):
            return f"{literal(operand)}u"
        source = self.address(operand)
        if source.name == "frame":
            value = self.slots[source.offset]
            if isinstance(value, Pointer):
                return value
            stored, name = value
            # x86 can move float bits through integer registers. Never
            # numerically convert those words when reloading a spill.
            return name if stored == kind else f"load<{kind}, 0>(&{name})"
        return self.temporary(kind, f"load<{kind}, {source.offset}>({source.name})")

    def write(self, operand, value, kind="u32"):
        if re.fullmatch(r"e(?:ax|cx|dx|si|di)", operand):
            self.reg[operand] = value
            return
        dest = self.address(operand)
        if isinstance(value, Pointer):
            raise ValueError("Cannot write an object address into a scalar field")
        if dest.name == "frame":
            if dest.offset not in self.slots and not (-self.local_size <= dest.offset < 0):
                raise ValueError("Unexpected spill slot")
            self.slots[dest.offset] = (kind, self.temporary(kind, f"static_cast<{kind}>({value})"))
        else:
            self.lines.append(f"    store<{kind}, {dest.offset}>({dest.name}, {value});")

    def fp_index(self, operand):
        if operand == "st":
            return 0
        match = re.fullmatch(r"st\(([0-7])\)", operand)
        if not match or int(match[1]) >= len(self.fpu):
            raise ValueError(f"Bad FPU index {operand!r}")
        return int(match[1])

    def floating(self, op, args):
        stack = self.fpu
        if op == "fld":
            if len(stack) == 8:
                raise ValueError("Unbalanced x87 input stack")
            value = stack[self.fp_index(args[0])] if args[0].startswith("st") else self.read(args[0], "float")
            stack.insert(0, self.temporary("double", value))
        elif op == "fchs":
            stack[0] = self.temporary("double", f"-{stack[0]}")
        elif op == "fxch":
            index = self.fp_index(args[0])
            stack[index], stack[0] = stack[0], stack[index]
        elif op in ("fadd", "fmul", "faddp"):
            if len(args) == 1:
                index = 0
                other = self.read(args[0], "float")
            else:
                index = self.fp_index(args[0])
                other = stack[self.fp_index(args[1])]
            operator = "*" if op == "fmul" else "+"
            stack[index] = self.temporary("double", f"{stack[index]} {operator} {other}")
            if op.endswith("p"):
                stack.pop(0)
        elif op in ("fstp", "fst"):
            if args[0].startswith("st"):
                stack[self.fp_index(args[0])] = stack[0]
            else:
                self.write(args[0], stack[0], "float")
            if op == "fstp":
                stack.pop(0)
        else:
            raise ValueError(f"Unsupported floating-point instruction {op}")

    def instruction(self, line):
        if self.finished:
            raise ValueError("Unexpected instruction after return")
        op, _, rest = line.partition(" ")
        args = rest.split(", ")
        if op.startswith("f"):
            self.floating(op, args)
        elif op == "push":
            self.saved.append((rest, self.reg.get(rest)))
            if rest == "ecx":
                self.local_size = 4
        elif op == "pop":
            reg, value = self.saved.pop()
            if reg != rest:
                raise ValueError("Unexpected register restoration")
            self.reg[reg] = value
        elif line == "mov ebp, esp":
            if self.saved != [("ebp", Pointer("frame"))]:
                raise ValueError("Unexpected frame pointer")
        elif line == "sub esp, 0Ch":
            self.local_size = 12
        elif line == "mov esp, ebp":
            if self.local_size == 4 and self.saved.pop()[0] != "ecx":
                raise ValueError("Unexpected local stack size")
            self.local_size = 0
        elif op == "mov":
            self.write(args[0], self.read(args[1]))
        elif op == "lea":
            self.write(args[0], self.address(args[1]))
        elif op == "add":
            self.write(args[0], self.address(f"[{args[0]}+{args[1]}]"))
        elif op == "xor" and args[0] == args[1]:
            self.write(args[0], "0u")
        elif op == "call" and self.symbol.startswith("??0mm"):
            owner = self.symbol[3:].split("@", 1)[0]
            if rest != f"?Reset@{owner}@@QAEXXZ" or self.reg["ecx"] != Pointer("this"):
                raise ValueError("Unsupported constructor call")
            self.lines.append("    Reset();")
        elif op == "retn":
            if self.saved or self.local_size or self.fpu or literal(rest or "0") != len(METHODS[self.symbol][1]) * 4:
                raise ValueError("Unbalanced return")
            self.finished = True
        else:
            raise ValueError(f"Unsupported instruction {line!r}")

    def translate(self, source):
        start = source.index(self.symbol + " PROC PUBLIC\n") + len(self.symbol + " PROC PUBLIC\n")
        stop = source.index(self.symbol + " ENDP", start)
        for raw in source[start:stop].splitlines():
            instruction = raw.strip()
            if instruction:
                try:
                    self.instruction(instruction)
                except (ValueError, KeyError, IndexError) as error:
                    raise ValueError(f"{self.symbol}: {instruction}: {error}") from error
        if not self.finished:
            raise ValueError(f"{self.symbol} has no return")
        return "\n".join(self.lines + ["}", ""])


def math_source(assembly):
    return PRELUDE + "\n".join(Method(symbol).translate(assembly) for symbol in METHODS)


def state_layout(source):
    # ARTS_STANDALONE defaults b32 to one byte. MMSTATE is shared with
    # the x86 definitions and needs full dwords in each of these slots.
    flags = ("ChaseOpponents", "AutoTransmission", "DisableDamage", "DisableAI",
             "SuperCops", "DisablePeds", "EnablePaging", "Interlaced")
    for flag in flags:
        before = f"    b32 {flag};"
        if source.count(before) != 1:
            raise ValueError(f"Expected one flag declaration for {flag}")
        source = source.replace(before, f"    i32 {flag};")
    # The current player's actual lifetime starts at the original slot 110.
    # Keep callers bound to the same storage without running its constructor
    # twice or before the earlier initializer slots.
    current = "ARTS_IMPORT extern mmPlayerData MMCURRPLAYER;"
    if source.count(current) != 1:
        raise ValueError("Expected the original current player declaration")
    return source.replace(current, current.replace("Data ", "Data& "))


MASKS = ("StereoOn", "HiRes", "HiSampleSize", "EchoOn", "DSound3D", "SoundFXOn", "CDMusicOn",
         "CommentaryOn", "UsingEAX")


def audio_settings(assembly):
    # Only read the immutable option flags used by mmStatePack::SetDefaults
    # and the original audio initializer. The audio backend is separate.
    for mask in MASKS:
        getter = f"Get{mask}Mask"
        target = f"?{getter}@DSGlobal@@SA?BIXZ"
        method = f"?{getter}@AudManager@@SA?BIXZ"
        jump = f"{method} PROC PUBLIC\n    jmp {target}\n{method} ENDP"
        body = assembly.split(target + " PROC PUBLIC\n", 1)[1].split(target + " ENDP", 1)[0]
        match = re.fullmatch(r"    mov eax, ([0-9A-F]+h?)\n    retn\n", body)
        if not match or jump not in assembly or f"?s_i{mask}Mask@DSGlobal@@0IB dd {match[1]}\n" not in assembly:
            raise ValueError(f"Unexpected audio setting definition for {mask}")
        yield f"const u32 AudManager::{getter}() {{ return {literal(match[1])}u; }}"


# Only scalar storage, pointer variables and the trivial mmStatePack
# aggregate are covered. Objects with constructor tables are excluded.
VARIABLES = {
    "gRandSeed": "vector7/randmath.h",
    "LogRandomCalls": "vector7/randmath.h",
    "EnableCachedPoly": "mmcity/renderweb.h",
    "MMSTATE": "mmcityinfo/state.h",
    "CHEATING": "mmcityinfo/state.h",
    "CHICAGO": "mmcityinfo/state.h",
    "CityListPtr": "mmcityinfo/citylist.h",
    "VehicleListPtr": "mmcityinfo/vehlist.h",
    "BenchOSample": "mmphysics/osample.h",
    "GameInputPtr": "mminput/input.h",
    "AUDMGRPTR": "mmaudio/manager.h",
    "DebugMemory": "arts7/node.h",
    "Update3D": "arts7/cullmgr.h",
    "PGRAPH": "arts7/pgraph.h",
    "AnnotateTextures": "agi/surface.h",
    "PROBER": "agi/pipeline.h",
    "PackShift": "agi/texdef.h",
    "STATS": "agi/pipeline.h",
    "agiEnableZBuffer": "agi/pipeline.h",
    "agiVerbose": "agi/error.h",
    "myFont": "mmcity/loader.h",
}
for variable in ("debugTri", "swActualScreenStride", "swBlueMask", "swBytesPerPixel", "swDepthBuffer",
                 "swFbHeight", "swFbWidth", "swFrameOffset", "swGreenMask", "swIsInterlaced",
                 "swRedMask", "swScreen", "swScreenStride"):
    VARIABLES[variable] = "agisw/swrend.h"
CLASS_POINTERS = {
    "MenuManager::Instance": "mmwidget/manager.h",
    "mmPhysicsMGR::Instance": "mmphysics/phys.h",
    "agiTexSorter::Instance": "agiworld/texsort.h",
    "agiPipeline::CurrentPipe": "agi/pipeline.h",
    "agiViewport::Active": "agi/viewport.h",
}
STATIC_MEMBERS = {
    "agiPipeline::CurrentRenderer": "agiRenderer*",
    "agiViewParameters::MtxSerial": "u32",
    "agiViewParameters::ViewSerial": "u32",
}


def render_parameters(assembly):
    # The data section stores these ten words as a typed aggregate with
    # two binary32 immediates, using MASM's hex real syntax.
    marker = "?agiRQ@@3UagiWorldRenderQuality@@A "
    words = assembly.split("\n" + marker, 1)[1].split("\n\n", 1)[0].splitlines()
    if len(words) != 10:
        raise ValueError("Unexpected quality state size")
    fields = []
    for index, line in enumerate(words):
        directive, value = line.split()
        if directive != "dd":
            raise ValueError("Expected a dword")
        if index in (7, 8) and value.endswith("r"):
            number = struct.unpack("<f", struct.pack("<I", int(value[:-1], 16)))[0]
            fields.append(number.hex() + "f")
        else:
            fields.append(str(literal(value)))
    yield '#include "agiworld/quality.h"'
    yield "static_assert(sizeof(agiWorldRenderQuality) == 40);"
    yield "agiWorldRenderQuality agiRQ {" + ", ".join(fields) + "};"
    # Texture search order is a null-separated path list stored by label.
    target = assembly.split("\n?TexSearchPath@@3PADA dd offset ", 1)[1].splitlines()[0]
    lines = assembly.split("\n" + target + " db ", 1)[1].split("\n\n", 1)[0].splitlines()
    entries = []
    for line in lines[:-1]:
        match = re.fullmatch(r"(?:    db )?'([a-z0-9]+)',0", line)
        if not match:
            raise ValueError("Unexpected texture directory")
        entries.append(match[1])
    if not entries or lines[-1].strip() != "db 0":
        raise ValueError("Unterminated texture search path")
    yield 'static char mounted_search[] = "' + r'\0'.join(entries) + r'\0";'
    yield 'decltype(TexSearchPath) TexSearchPath = mounted_search;'


def texture_queue(source):
    # This file completes lutQentry, which is forward-declared in texdef.h.
    marker = "static i32 lutQhead = 0;"
    if source.count(marker) != 1:
        raise ValueError("Missing texture queue")
    return source.replace(marker, "static_assert(sizeof(lutQ) == 512);\ndecltype(lutQ) lutQ {};\n\n" + marker)


def quality_layout(source):
    for flag in ("EnvMap", "SphMap", "TexturedSky", "TexFilter"):
        source = source.replace(f"b32 {flag};", f"i32 {flag};")
    return source


def globals_source(assembly):
    lines = ["// Generated from the pinned GPL-3.0 Open1560 data declarations.", "#include <type_traits>"]
    lines.extend(f'#include "{h}"' for h in sorted(set(VARIABLES.values()) | set(CLASS_POINTERS.values())))
    for name in (*VARIABLES, *CLASS_POINTERS, *STATIC_MEMBERS):
        mangled = "?" + "@".join(reversed(name.split("::"))) + "@@"
        start = assembly.index("PUBLIC " + mangled) + len("PUBLIC ")
        symbol, declaration, _ = assembly[start:start + 200].split("\n", 2)
        if not declaration.startswith(symbol + " "):
            raise ValueError(f"Missing storage definition for {symbol}")
        data = declaration[len(symbol)+1:]
        size = 4
        if data == "dd ?":
            value = ""
        elif re.fullmatch(r"(?:db|dd) [0-9A-F]+h?", data):
            value = str(literal(data[3:]))
            size = 1 if data.startswith("db") else 4
        elif re.fullmatch(r"db [0-9]+ dup \(\?\)", data):
            size = int(data.split()[1])
            value = ""
        else:
            raise ValueError(f"Unsupported storage for {name}: {data}")
        if name in CLASS_POINTERS or name in STATIC_MEMBERS:
            if data != "dd ?":
                raise ValueError("Unexpected class pointer initializer")
            cpp_type = STATIC_MEMBERS.get(name, name.split("::")[0] + "*")
            lines.append(f"{cpp_type} {name} {{}};")
        else:
            lines.append(f"static_assert(std::is_trivial_v<decltype({name})> && sizeof({name}) == {size});")
            lines.append(f"decltype({name}) {name} {{{value}}};")
    lines.extend(audio_settings(assembly))
    lines.extend(render_parameters(assembly))
    if "\n?lutQ@@3PAUlutQentry@@A db 512 dup (?)\n" not in assembly:
        raise ValueError("Unexpected texture queue layout")
    return "\n".join(lines) + "\n"
