"""Port Open1560's absolute rotations and their direct scalar dependencies.

The build supplies game.asm. Emit only the exact cosine/reciprocal tables
used here, from the same checked revision as the translated procedures.
"""
from hashlib import sha256
import re
import struct


_DIGEST = "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c"


def _float(word):
    if not re.fullmatch(r"[0-9A-F]{8,9}r", word):
        raise ValueError("Unexpected Open1560 float encoding")
    return struct.unpack("<f", int(word[:-1], 16).to_bytes(4, "little"))[0].hex() + "f"


def _tables(assembly):
    def block(name):
        start = assembly.index("\n" + name + " ") + len(name) + 2
        return assembly[start:assembly.index("\n\n", start)].splitlines()

    cosines = []
    for line in block("?TRIGMATH_COSTABLE@@3PAMA"):
        directive, word = line.split()
        if directive != "dd":
            raise ValueError("Unexpected Open1560 cosine table entry")
        cosines.append(_float(word))
    inverse = bytearray()
    for line in block("byte_65A1F8"):
        directive, word = line.split()
        if directive not in ("db", "dd") or not re.fullmatch("[0-9A-F]+h", word):
            raise ValueError("Unexpected Open1560 reciprocal square root table entry")
        inverse.extend(int(word[:-1], 16).to_bytes(1 if directive == "db" else 4, "little"))
    if len(cosines) != 1034 or len(inverse) != 256:
        raise ValueError("Unexpected Open1560 table length")
    return cosines, [str(v) for v in inverse]


def _rows(values, width):
    return "\n".join("    " + ", ".join(values[i:i + width]) + ","
                     for i in range(0, len(values), width))


def generate(assembly: str) -> str:
    # Pin the full procedures, their branch targets, constants, BSS
    # definitions and the _$E534 initializer together.
    if sha256(assembly.encode("utf-8")).hexdigest() != _DIGEST:
        raise ValueError("Unexpected Open1560 rotation source")
    cosines, inverse = _tables(assembly)
    source = _CPP.replace("@COSINES@", _rows(cosines, 4)).replace("@INVERSE@", _rows(inverse, 16))
    for address in ("621BDC", "621BE0", "621BE4", "621BE8", "621BEC"):
        key = "\nflt_" + address + " dd "
        start = assembly.index(key) + len(key)
        source = source.replace("@" + address + "@", _float(assembly[start:assembly.index("\n", start)]))
    return source


_CPP = r'''// Generated from pinned GPL-3.0 Open1560 vector7 procedures and tables.
#include "vector7/matrix34.h"
#include "vector7/const.h"
#include "vector7/trigmath.h"
#include "vector7/algmath.h"
#include <cmath>
#include <cstddef>
#include <cstring>
#include <limits>

static_assert(sizeof(f32) == 4 && sizeof(u32) == 4 && std::numeric_limits<f32>::is_iec559);
static_assert(sizeof(Vector3) == 12 && offsetof(Vector3, y) == 4 && offsetof(Vector3, z) == 8);
static_assert(sizeof(Matrix34) == 48 && offsetof(Matrix34, m0) == 0 &&
              offsetof(Matrix34, m1) == 12 && offsetof(Matrix34, m2) == 24 &&
              offsetof(Matrix34, m3) == 36);

Vector3 ZAXIS {0.0f, 0.0f, 1.0f};
i32 MathSpeed {};
f32 TRIGMATH_COSTABLE[1034] {
@COSINES@
};

namespace {
constexpr unsigned char inverseTable[256] {
@INVERSE@
};

// Keep the x87 return register wide when ArbitraryRotation consumes it.
double inverseRoot(f32 value)
{
    u32 bits;
    std::memcpy(&bits, &value, sizeof(bits));
    const u32 exponent = (bits >> 23) & 255u;
    const u32 mantissa = inverseTable[(bits >> 16) & 255u];
    bits = ((0x5f000000u - (exponent << 22)) & 0xff800000u) | (mantissa << 15);
    if (value == 0.0f) bits = 0;
    f32 seed;
    std::memcpy(&seed, &bits, sizeof(seed));
    const double half = 0.5 * value;
    const double first = (1.5 - (double(seed) * seed) * half) * seed;
    return (1.5 - (half * first) * first) * first;
}

// The x87 C3 bit is set both on equality and on an unordered comparison.
bool zeroOrUnordered(f32 v)
{
    return v == 0.0f || std::isnan(v);
}

void clearRotation(Matrix34& m)
{
    m.m0 = IDENTITY.m0;
    m.m1 = IDENTITY.m1;
    m.m2 = IDENTITY.m2;
}

double lookupCosine(double angle, bool spillPhase)
{
    const double phase = std::fabs(angle) * @621BE8@;
    if (!std::isfinite(phase)) return std::numeric_limits<f32>::quiet_NaN();
    // Truncate before applying the original ten-bit table mask. Reduce
    // large finite angles in double before the bounded integer conversion.
    const double whole = std::trunc(phase);
    const unsigned index = static_cast<unsigned>(std::fmod(whole, 1024.0));
    const double base = TRIGMATH_COSTABLE[index];
    if (MathSpeed != 1) return static_cast<f32>(base);
    const double fraction = (spillPhase ? static_cast<f32>(phase) : phase) - whole;
    return (TRIGMATH_COSTABLE[index + 1] - base) * fraction + base;
}

struct RotationPair { f32 c, s; };

RotationPair rotationPair(f32 angle, bool arbitrary)
{
    if (MathSpeed == 0)
    {
        // Outside the x87 trigonometric range FSIN and FCOS retain ST(0).
        if (std::fabs(double(angle)) >= 0x1p63) return {angle, angle};
        return {static_cast<f32>(std::cos(double(angle))), static_cast<f32>(std::sin(double(angle)))};
    }
    // The arbitrary-axis sine interpolation retains the phase in ST(0).
    return {f32(lookupCosine(angle, true)), f32(lookupCosine(double(angle) - @621BEC@, !arbitrary))};
}
} // namespace

f32 invsqrtf_fast(f32 value)
{
    return static_cast<f32>(inverseRoot(value));
}

void Vector3::Rotate(f32 angle, i32 axis)
{
    // The original procedure accepts lowercase ASCII axes only. Unlike
    // RotateAbs, the x87 products keep the unrounded sine and cosine.
    double c, s;
    if (MathSpeed == 0)
    {
        const bool outside = std::fabs(double(angle)) >= 0x1p63;
        c = outside ? double(angle) : std::cos(double(angle));
        s = outside ? double(angle) : std::sin(double(angle));
    }
    else
    {
        // flt_621B64 / flt_621B60 are bit-identical to 621BE8 / 621BEC.
        c = lookupCosine(angle, true);
        s = lookupCosine(double(angle) - @621BEC@, false);
    }
    const auto rotatePlane = [c, s](f32& a, f32& b)
    {
        const double first = a, second = b;
        a = f32(first * c - second * s);
        b = f32(second * c + first * s);
    };
    if (axis == 'z') rotatePlane(x, y);
    else if (axis == 'x') rotatePlane(y, z);
    else if (axis == 'y') rotatePlane(z, x);
}

void Matrix34::RotateAbs(const Vector3& axis, f32 angle)
{
    if (zeroOrUnordered(angle))
    {
        clearRotation(*this);
        return;
    }
    const bool x = !zeroOrUnordered(axis.x);
    const bool y = !zeroOrUnordered(axis.y);
    const bool z = !zeroOrUnordered(axis.z);
    if ((z && (x || y)) || (x && y))
    {
        ArbitraryRotation(axis, angle);
        return;
    }
    auto [c, s] = rotationPair(angle, false);
    if (!x && !y && !z)
    {
        c = 1.0f;
        s = 0.0f;
    }
    if (z)
    {
        if (axis.z < 0) s = -s;
        m0 = {c, s, 0};
        m1 = {-s, c, 0};
        m2 = {0, 0, 1};
    }
    else if (y)
    {
        if (axis.y < 0) s = -s;
        m0 = {c, 0, -s};
        m1 = {0, 1, 0};
        m2 = {s, 0, c};
    }
    else
    {
        if (axis.x < 0) s = -s;
        m0 = {1, 0, 0};
        m1 = {0, c, s};
        m2 = {0, -s, c};
    }
}

void Matrix34::ArbitraryRotation(const Vector3& axis, f32 angle)
{
    // The caller can pass a row of this matrix as its axis.
    double x = axis.x, y = axis.y, z = axis.z;
    const f32 length2 = static_cast<f32>((y * y + z * z) + x * x);
    if (!(length2 >= @621BDC@))
    {
        clearRotation(*this);
        return;
    }
    if (length2 > @621BE0@ || length2 < @621BE4@)
    {
        const double scale = MathSpeed == 0 ? 1.0 / std::sqrt(double(length2)) : inverseRoot(length2);
        x = static_cast<f32>(x * scale);
        y = static_cast<f32>(y * scale);
        z = static_cast<f32>(z * scale);
    }
    const auto [c, s] = rotationPair(angle, true);
    const double t = 1.0f - c;
    // Match the branch-specific binary32 spills in 568F3F..569104.
    const auto f = [](double value) { return static_cast<f32>(value); };
    const double tz = f(t * z);
    if (x == 0)
    {
        m0 = {c, f(z * s), f(-y * s)};
        m1 = {f(-z * s), f((t * y) * y + c), f(y * tz)};
        m2 = {f(y * s), f(y * tz), f(z * tz + c)};
    }
    else if (y == 0)
    {
        m0 = {f((t * x) * x + c), f(z * s), f(x * tz)};
        m1 = {f(-z * s), c, f(x * s)};
        m2 = {f(x * tz), f(-x * s), f(z * tz + c)};
    }
    else if (z == 0)
    {
        const double ty = f(t * y);
        m0 = {f((t * x) * x + c), f(x * ty), f(-y * s)};
        m1 = {f(x * ty), f(y * ty + c), f(x * s)};
        m2 = {f(y * s), f(-x * s), c};
    }
    else
    {
        const double xy = x * (t * y), xz = f(x * tz), yz = y * tz;
        const double xs = x * s, ys = f(y * s), zs = f(z * s);
        m0 = {f((t * x) * x + c), f(xy + zs), f(xz - ys)};
        m1 = {f(f(xy) - zs), f(y * (t * y) + c), f(xs + f(yz))};
        m2 = {f(xz + ys), f(yz - f(xs)), f(z * tz + c)};
    }
}
'''
