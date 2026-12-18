"""Contact solve, matrix operations and quaternion interpolation from the pinned Open1560 vector7 code."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 contact solver source")
    return _CPP


_CPP = r'''// Generated from pinned GPL-3.0 Open1560 vector7 procedures.
#include "data7/printer.h"
#include "vector7/algmath.h"
#include "vector7/const.h"
#include "vector7/matrix34.h"
#include "vector7/quat.h"
#include "vector7/trigmath.h"
#include <cmath>
#include <cstring>
#include <limits>

static_assert(sizeof(Vector3) == 12 && sizeof(Matrix34) == 48);

void TransformVertList(Vector3* output, const Vector3* input, i32 count, const Matrix34& matrix)
{
    if (count <= 0) return;
    const Vector3 offset = matrix.m3;
    for (i32 i = 0; i < count; ++i)
    {
        // 566BA2 reads all three components before the first write.
        const double x = input[i].x, y = input[i].y, z = input[i].z;
        output[i] = {
            f32(y * matrix.m1.x + z * matrix.m2.x + x * matrix.m0.x + offset.x),
            f32(y * matrix.m1.y + z * matrix.m2.y + x * matrix.m0.y + offset.y),
            f32(x * matrix.m0.z + y * matrix.m1.z + z * matrix.m2.z + offset.z)
        };
    }
}

namespace {
f32 component(const Vector3& v, int i)
{
    return i == 0 ? v.x : i == 1 ? v.y : v.z;
}

// Preserve the order of the x87 sums and round the stored cofactors to f32.
double dotZYX(const Vector3& a, const Vector3& b)
{
    return double(a.z) * b.z + double(a.y) * b.y + double(a.x) * b.x;
}

Vector3 cofactor(const Vector3& a, const Vector3& b)
{
    return {
        f32(double(a.y) * b.z - double(a.z) * b.y),
        f32(double(a.z) * b.x - double(a.x) * b.z),
        f32(double(a.x) * b.y - double(a.y) * b.x)
    };
}

struct Pivot
{
    f32 magnitude {};
    int row {}, col {};

    void scan(const Vector3 (&matrix)[3])
    {
        for (int i = 0; i < 3; ++i)
            for (int j = 0; j < 3; ++j)
            {
                const f32 value = std::fabs(component(matrix[i], j));
                if (value > magnitude) *this = {value, i, j};
            }
    }
};

Vector3 scaledDirection(const Vector3& axis, double amount)
{
    const double inv = 1.0 / dotZYX(axis, axis);
    // The products go through single-precision scratch slots before scaling.
    return {
        f32(f32(amount * axis.x) * inv),
        f32((f32(amount) * axis.y) * inv),
        f32((f32(amount) * axis.z) * inv)
    };
}
} // namespace

Vector3 Matrix34::SolveSVD(const Vector3& rhs) const
{
    // The native convention is solution * matrix = rhs, ignoring translation.
    const Vector3 rows[] {m0, m1, m2};
    Pivot pivot;
    pivot.scan(rows);
    if (pivot.magnitude == 0) return {};

    const f32 tolerance = f32(pivot.magnitude * 0.0001); // dbl_621BC0
    const Vector3 cof[] {cofactor(m1, m2), cofactor(m2, m0), cofactor(m0, m1)};
    Pivot minor;
    minor.scan(cof);

    const double det = dotZYX(m0, cof[0]);
    const auto above = [tolerance](const Vector3& v) {
        return std::fabs(v.x) > tolerance || std::fabs(v.y) > tolerance || std::fabs(v.z) > tolerance;
    };
    // 56803F and 56805B both test the first and third cofactor rows, even
    // when the largest element is in the third row.
    if (std::fabs(det) > double(tolerance) * tolerance &&
        std::fabs(det) > double(minor.magnitude) * tolerance &&
        above(cof[pivot.row == 0 ? 1 : 0]) && above(cof[2]))
    {
        const double inv = 1.0 / f32(det);
        return {f32(dotZYX(cof[0], rhs) * inv), f32(dotZYX(cof[1], rhs) * inv),
                f32(dotZYX(cof[2], rhs) * inv)};
    }

    const Vector3 columns[] {{m0.x, m1.x, m2.x}, {m0.y, m1.y, m2.y}, {m0.z, m1.z, m2.z}};
    if (minor.magnitude > tolerance)
    {
        // 568134 projects onto the two independent rows, solves the largest
        // 2x2 minor and removes the component normal to the retained columns.
        const Vector3& normal = cof[minor.row];
        const Vector3 projected = rhs - scaledDirection(normal, dotZYX(normal, rhs));
        const int first = minor.col == 0 ? 1 : 0;
        const int last = minor.col == 2 ? 1 : 2;
        const Vector3& rowA = rows[minor.row == 0 ? 1 : 0];
        const Vector3& rowB = rows[minor.row == 2 ? 1 : 2];
        const double a = component(rowA, first), b = component(rowA, last);
        const double c = component(rowB, first), d = component(rowB, last);
        const double x = component(projected, first), y = component(projected, last);
        const f32 inv = f32(1.0 / (a * d - b * c));
        const f32 u = f32((x * d - y * c) * inv);
        const f32 v = f32((y * a - x * b) * inv);
        const Vector3 result = minor.row == 0 ? Vector3{0, u, v} :
                               minor.row == 1 ? Vector3{u, 0, v} : Vector3{u, v, 0};
        const Vector3 axis = cofactor(columns[first], columns[last]);
        const double distance = double(axis.x) * result.x + double(axis.z) * result.z + double(axis.y) * result.y;
        return result - scaledDirection(axis, distance);
    }

    // 56852E uses the row and column through the first largest element.
    const Vector3& row = rows[pivot.row];
    const double product = double(row.x) * rhs.x + double(row.y) * rhs.y + double(row.z) * rhs.z;
    const Vector3 projected = scaledDirection(row, product);
    return scaledDirection(columns[pivot.col], component(projected, pivot.col));
}

u32 Vector3::Equal(const Vector3& other, f32 tolerance) const
{
    return !(std::fabs(double(x) - other.x) > tolerance ||
             std::fabs(double(y) - other.y) > tolerance ||
             std::fabs(double(z) - other.z) > tolerance);
}

u32 Matrix34::RotEqual(const Matrix34& other, f32 tolerance) const
{
    return other.m0.Equal(m0, tolerance) && other.m1.Equal(m1, tolerance) && other.m2.Equal(m2, tolerance);
}

Vector3 Matrix34::RotateNoTrans(const Vector3& value) const
{
    Vector3 result;
    result.Dot3x3(value, *this);
    return result;
}

Matrix34 Matrix34::Transpose() const
{
    Matrix34 result;
    result.Transpose(*this);
    return result;
}

void Matrix34::ScaleAbs(f32 x, f32 y, f32 z)
{
    m0 = {x, 0, 0};
    m1 = {0, y, 0};
    m2 = {0, 0, z};
}

void Matrix34::ScaleFullAbs(f32 x, f32 y, f32 z)
{
    ScaleAbs(x, y, z);
    m3 = {};
}

namespace {
// quat.h only exposes the 16-byte storage. Keep the original x,y,z,w order
// without imposing a float alignment or aliasing requirement on that buffer.
struct QuatValues
{
    f32 v[4];
};
static_assert(sizeof(Quaternion) == sizeof(QuatValues));

QuatValues unpack(const Quaternion& rotation)
{
    QuatValues value;
    std::memcpy(&value, rotation.gap0, sizeof(value));
    return value;
}

void pack(Quaternion& rotation, const QuatValues& value)
{
    std::memcpy(rotation.gap0, &value, sizeof(value));
}

double quaternionSin(double angle, bool spill = false)
{
    if (MathSpeed == 0)
        return std::fabs(angle) < 0x1p63 ? std::sin(angle) : angle;
    // 621D10 and 621D14 shift the original cosine table by a quarter turn.
    const double phase = std::fabs(angle - 0x1.921fb6p+0f) * 0x1.45f306p+7f;
    if (!std::isfinite(phase)) return std::numeric_limits<double>::quiet_NaN();
    const double whole = std::trunc(phase);
    const unsigned index = unsigned(std::fmod(whole, 1024.0));
    const double value = TRIGMATH_COSTABLE[index];
    if (MathSpeed != 1) return value;
    return value + (TRIGMATH_COSTABLE[index+1] - value) * ((spill ? f32(phase) : phase) - whole);
}
} // namespace

void Quaternion::Init(f32 x, f32 y, f32 z, f32 angle)
{
    const double length2 = double(x) * x + double(y) * y + double(z) * z;
    if (!(length2 >= 1.0e-9f))
    {
        pack(*this, {0, 0, 0, 1});
        return;
    }
    const f32 half = angle * .5f;
    const double factor = MathSpeed ? double(f32(quaternionSin(half))) * invsqrtf_fast(f32(length2)) :
                                     quaternionSin(half) / std::sqrt(double(f32(length2)));
    const double c = std::fabs(half) < 0x1p63 ? std::cos(double(half)) : half;
    pack(*this, {f32(factor * x), f32(factor * y), f32(factor * z), f32(c)});
}

void Quaternion::FromMatrix(const Matrix34& matrix)
{
    const Vector3 rows[] {matrix.m0, matrix.m1, matrix.m2};
    const double diagonal[] {matrix.m0.x, matrix.m1.y, matrix.m2.z};
    const double trace = diagonal[0] + diagonal[2] + diagonal[1];
    if (trace > 0)
    {
        const double root = std::sqrt(trace + 1.);
        const double scale = .5 / root;
        pack(*this, {
            f32((double(matrix.m1.z) - matrix.m2.y) * scale),
            f32((double(matrix.m2.x) - matrix.m0.z) * scale),
            f32((double(matrix.m0.y) - matrix.m1.x) * scale),
            f32(root * .5)
        });
        return;
    }

    int i = diagonal[1] > diagonal[0] ? 1 : 0;
    if (diagonal[2] > diagonal[i]) i = 2;
    const int j = (i + 1) % 3, k = (j + 1) % 3;
    const double root = std::sqrt(diagonal[i] - (diagonal[k] + diagonal[j]) + 1.);
    const double scale = root == 0. ? 0. : .5 / root;
    const auto element = [&](int r, int c) { return double(component(rows[r], c)); };
    QuatValues q;
    q.v[i] = f32(.5 * root);
    q.v[j] = f32((element(i, j) + element(j, i)) * scale);
    q.v[k] = f32((element(i, k) + element(k, i)) * scale);
    q.v[3] = f32((element(j, k) - element(k, j)) * scale);
    pack(*this, q);
}

void Matrix34::FromQuaternion(const Quaternion& rotation)
{
    auto q = unpack(rotation);
    // 621C1C is the original single-precision square root of two.
    for (auto& value : q.v) value *= 0x1.6a09e6p+0f;
    const double x = q.v[0], y = q.v[1], z = q.v[2], w = q.v[3];
    m0 = {f32(1. - (z*z + y*y)), f32(w*z + y*x), f32(z*x - w*y)};
    m1 = {f32(y*x - w*z), f32(1. - (z*z + x*x)), f32(w*x + z*y)};
    m2 = {f32(w*y + z*x), f32(z*y - w*x), f32(1. - (y*y + x*x))};
    m3 = {};
}

f32 Quaternion::Mag() const
{
    const auto q = unpack(*this);
    const double x = q.v[0], y = q.v[1], z = q.v[2], w = q.v[3];
    const double squared = y*y + z*z + w*w + x*x;
    if (!MathSpeed) return f32(std::sqrt(squared));
    return MathSpeed == 1 ? invsqrtf_fast(f32(squared)) * f32(squared) : sqrtf_faster(f32(squared));
}

void Quaternion::Normalize()
{
    const f32 length = Mag();
    if (length == 0 || std::isnan(length))
    {
        Warningf("Quaternion::operator~()- Magnitude=0");
        return;
    }
    auto q = unpack(*this);
    const double inverse = 1. / length;
    for (auto& value : q.v) value = f32(value * inverse);
    pack(*this, q);
}

f32 Quaternion::Angle(const Quaternion& other) const
{
    const auto a = unpack(*this), b = unpack(other);
    const double dot = double(a.v[1]) * b.v[1] + double(a.v[2]) * b.v[2] +
                       double(a.v[3]) * b.v[3] + double(a.v[0]) * b.v[0];
    return dot > -1. && f32(dot) < 1.f ? f32(std::acos(double(f32(dot)))) : 0.f;
}

void Quaternion::Lerp(f32 amount, const Quaternion& from, const Quaternion& to)
{
    const double angle = from.Angle(to);
    const double sine = quaternionSin(angle);
    if (sine == 0. || std::isnan(sine))
    {
        *this = from;
        return;
    }
    const f32 inverse = f32(1. / sine);
    const f32 part = f32(amount * angle);
    const double left = quaternionSin(angle - part) * inverse;
    const double right = quaternionSin(part, true) * inverse;
    auto a = unpack(from);
    const auto b = unpack(to);
    for (int i = 0; i < 4; ++i) a.v[i] = f32(a.v[i] * left + b.v[i] * right);
    pack(*this, a);
    Normalize();
}

i32 Matrix34::Approach(const Matrix34& target, f32 speed, f32 turnRate, f32 dt)
{
    Quaternion from, to;
    from.FromMatrix(*this);
    to.FromMatrix(target);
    auto a = unpack(from);
    const auto b = unpack(to);
    if (double(a.v[0]) * b.v[0] + double(a.v[3]) * b.v[3] +
        double(a.v[2]) * b.v[2] + double(a.v[1]) * b.v[1] < 0.)
    {
        for (auto& value : a.v) value = -value;
        pack(from, a);
    }

    Vector3 position = m3;
    const f32 angle = to.Angle(from);
    if (angle != 0.f)
    {
        const double fraction = double(dt) * turnRate / angle;
        from.Lerp(fraction < 1. ? f32(fraction) : 1.f, from, to);
    }
    const i32 arrived = position.Approach(target.m3, speed, dt, nullptr);
    FromQuaternion(from);
    m3 = position;
    return arrived;
}

'''
