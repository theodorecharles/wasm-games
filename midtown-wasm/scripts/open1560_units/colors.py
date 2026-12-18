"""Portable AGI color models and palette from the pinned Open1560 game.asm.

The existing agi/cmodel*.cpp files implement the base overloads, model search,
all GetPixel methods, and indexed SetPixel. Keep those in their original units.
"""

from hashlib import sha256
import re


_DIGEST = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"
_MODELS = ("RGB555", "RGB565", "RGB555_Rev", "RGB565_Rev", "RGB888",
           "RGB888_Rev", "RGBA5551", "RGBA4444", "ARGB", "ABGR")
_FIELDS = ("PixelSize", "BitCountR", "BitCountG", "BitCountB", "BitCountA",
           "ShiftR", "ShiftG", "ShiftB", "ShiftA")


def _method(source, symbol):
    _, start, body = source.partition(symbol + " PROC PUBLIC\n")
    code, end, _ = body.partition(symbol + " ENDP")
    if not start or not end or " PROC " in code:
        raise ValueError(f"Missing AGI method {symbol}")
    return code


def _integer(value):
    return int(value[:-1], 16) if value.endswith("h") else int(value)


def _layout(source, name):
    # The indexed constructor has intentionally unusual channel metadata.
    # Read the actual stores instead of inferring fields from the format name.
    suffix = "PAVagiPalette@@@Z" if name == "8" else "XZ"
    body = _method(source, f"??0agiColorModel{name}@@QAE@{suffix}")
    registers, values = {}, {}
    for line in body.splitlines():
        line = line.strip()
        if match := re.fullmatch(r"xor (e[cd]x), \1", line):
            registers[match[1]] = 0
        elif match := re.fullmatch(r"mov (e[cd]x), ([0-9A-F]+h?)", line):
            registers[match[1]] = _integer(match[2])
        elif match := re.fullmatch(r"mov dword ptr \[eax\+([0-9A-F]+h?)\], (\w+)", line):
            offset = _integer(match[1])
            if offset == 0x2C and name == "8":
                continue  # Palette argument
            value = match[2]
            values[offset] = registers[value] if value in registers else _integer(value)
    if set(values) != set(range(4, 44, 4)) or values[40] != 1:
        raise ValueError(f"Unknown color model constructor {name}")
    # The original header initializes the private RefCount at +0x28 to one.
    return tuple(values[offset] for offset in range(4, 40, 4))


def _constructor(name, fields):
    cls = "agiColorModel" + name
    arg = "agiPalette* palette" if name == "8" else ""
    assignments = "".join(f"    {field} = {value};\n" for field, value in zip(_FIELDS, fields))
    if name == "8":
        assignments += "    Palette = palette;\n"
    return f"{cls}::{cls}({arg})\n{{\n{assignments}}}\n"


def _model(source, name):
    cls = "agiColorModel" + name
    fields = _layout(source, name)
    size = fields[0]
    if f"?ColorModel{name}@@3V{cls}@@A db 44 dup (?)" not in source:
        raise ValueError(f"Missing color model storage {name}")
    get = _method(source, f"?GetColor@{cls}@@UAEIUagiRgba@@@Z")
    find = _method(source, f"?FindColor@{cls}@@UAEIUagiRgba@@@Z")
    store = _method(source, f"?SetPixel@{cls}@@UAEXPAVagiSurfaceDesc@@HHI@Z")
    if get != find or size not in (2, 4) or not re.search(rf"\[ecx\+e[ad]x\*{size}\]", store):
        raise ValueError(f"Unknown packed color model {name}")
    pack, average = [], []
    for channel, bits, shift in zip("RGBA", fields[1:5], fields[5:]):
        if bits:
            pack.append(f"((u32(color.{channel}) >> {8 - bits}) << {shift})")
            average.append(f"agiAverageChannel<{shift}, {(1 << bits) - 1}>(a, b, c, d)")
    if _method(source, f"?Filter@{cls}@@UAEIIIII@Z").count(", 2\n") < len(average):
        raise ValueError(f"Unknown four-pixel filter {name}")
    pixel = "u16" if size == 2 else "u32"
    join = " |\n        "
    return _constructor(name, fields) + f"""
u32 {cls}::GetColor(agiRgba color)
{{
    return {join.join(pack)};
}}

u32 {cls}::FindColor(agiRgba color)
{{
    return GetColor(color);
}}

u32 {cls}::Filter(u32 a, u32 b, u32 c, u32 d)
{{
    return {join.join(average)};
}}

void {cls}::SetPixel(agiSurfaceDesc* surface, i32 x, i32 y, u32 color)
{{
    auto* row = static_cast<u8*>(surface->Surface) + y * surface->Pitch;
    const auto pixel = static_cast<{pixel}>(color);
    std::memcpy(row + x * {size}, &pixel, sizeof(pixel));
}}

static_assert(sizeof({cls}) == sizeof(agiColorModel));
{cls} ColorModel{name};
"""


_HEADER = """// Generated from the pinned GPL-3.0 Open1560 AGI color routines.
#include "agi/cmodel8.h"
#include "agi/cmodelx.h"
#include "agi/palette.h"
#include "agi/rgba.h"
#include "agi/surface.h"
#include <cstddef>
#include <cstring>

static_assert(sizeof(agiRgba) == 4 && sizeof(agiPalette) == 0x410);
static_assert(offsetof(agiPalette, ColorCount) == 0x408);
static_assert(offsetof(agiPalette, ChangeCount) == 0x40C);
static_assert(sizeof(agiColorModel) == 0x2C && sizeof(agiColorModel8) == 0x30);
static_assert(offsetof(agiSurfaceDesc, Pitch) == 0x10);
static_assert(offsetof(agiSurfaceDesc, Surface) == 0x24);

namespace {
// Average the four quantized channel values separately, including alpha.
// Division truncates even for the one-bit alpha of RGBA5551.
template<unsigned Shift, unsigned Mask>
u32 agiAverageChannel(u32 a, u32 b, u32 c, u32 d)
{
    const u32 sum = ((a >> Shift) & Mask) + ((b >> Shift) & Mask)
        + ((c >> Shift) & Mask) + ((d >> Shift) & Mask);
    return (sum >> 2) << Shift;
}
}
"""


_PALETTE = """
agiPalette::agiPalette()
{
    Kill();
    ChangeCount = 1;
}

void agiPalette::Kill()
{
    for (u32& color : Colors)
        color = 0;
    ColorCount = field_404 = field_400 = 1;
    ChangeCount = static_cast<i32>(static_cast<u32>(ChangeCount) + 1u);
}

u32 agiPalette::GetColor(agiRgba color)
{
    // Entry zero is transparent. Exact allocation always uses opaque alpha.
    color.A = 255;
    const u32 value = color.ToABGR();
    for (i32 i = 0; i < ColorCount; ++i)
        if (Colors[i] == value)
            return static_cast<u32>(i);
    if (ColorCount == 256)
        return FindColor(color);
    const u32 index = static_cast<u32>(ColorCount++);
    Colors[index] = value;
    ChangeCount = static_cast<i32>(static_cast<u32>(ChangeCount) + 1u);
    return index;
}

u32 agiPalette::FindColor(agiRgba color)
{
    // The original RGB-distance comparison ignores alpha and takes the first tie.
    i32 best = 0x3F804;
    u32 index = 0;
    for (i32 i = 0; i < ColorCount; ++i)
    {
        const agiRgba candidate = agiRgba::FromABGR(Colors[i]);
        const i32 r = i32(candidate.R) - color.R;
        const i32 g = i32(candidate.G) - color.G;
        const i32 b = i32(candidate.B) - color.B;
        const i32 distance = r * r + g * g + b * b;
        if (distance < best)
        {
            index = static_cast<u32>(i);
            best = distance;
        }
    }
    return index;
}

agiPalette agiPal;

u32 agiColorModel8::GetColor(agiRgba color)
{
    return Palette->GetColor(color);
}

u32 agiColorModel8::FindColor(agiRgba color)
{
    return Palette->FindColor(color);
}

u32 agiColorModel8::Filter(u32 a, u32 b, u32 c, u32 d)
{
    const u32* colors = Palette->Colors;
    const auto average = [=](unsigned shift) {
        const u32 sum = ((colors[a] >> shift) & 255u) + ((colors[b] >> shift) & 255u)
            + ((colors[c] >> shift) & 255u) + ((colors[d] >> shift) & 255u);
        return static_cast<u8>(sum >> 2);
    };
    // Virtual slot +8 is FindColor, so filtering never grows the palette.
    return FindColor(agiRgba {average(0), average(8), average(16), 255});
}
"""


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != _DIGEST:
        raise ValueError("Expected the pinned Open1560 color routines")
    # Keep method extraction local to the contiguous AGI color block.
    start = assembly.index("??0agiColorModel8@@QAE@PAVagiPalette@@@Z PROC PUBLIC")
    end = assembly.index("?SetPixel@agiColorModelABGR@@UAEXPAVagiSurfaceDesc@@HHI@Z ENDP", start)
    source = assembly[start:end + 80]
    globals_start = assembly.index("?agiPal@@3VagiPalette@@A db 1040 dup (?)")
    globals_block = assembly[globals_start:globals_start + 4096]
    source += "\n" + globals_block
    return "\n".join([_HEADER, _constructor("8", _layout(source, "8")), _PALETTE,
                      *(_model(source, name) for name in _MODELS)])
