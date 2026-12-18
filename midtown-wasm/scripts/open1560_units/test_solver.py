"""Isolated 32-bit matrix and quaternion checks against the supplied vector7 headers."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from .solver import generate
    from . import cells, rotate, vehicle_camera
    from .test_cells import math_source, method
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from solver import generate
    import cells, rotate, vehicle_camera
    from test_cells import math_source, method
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "solver"


class SolverTests(unittest.TestCase):
    def test_changed_source(self):
        with self.assertRaisesRegex(ValueError, "contact solver"):
            generate("?SolveSVD@Matrix34@@QBE?AVVector3@@ABV2@@Z PROC PUBLIC\n")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and C++")
    def test_matrix_and_quaternion(self):
        assembly = (CODE / "game.asm").read_text(encoding="utf-8")
        source = "\n".join((
            generate(assembly), math_source(assembly), rotate.generate(assembly),
            method((CODE / "vector7/vector3.cpp").read_text(), "void Vector3::Dot3x3("),
            method(cells.generate(assembly), "f32 sqrtf_faster("),
            method(vehicle_camera.generate(assembly), "i32 Vector3::Approach("),
        ))
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            run = Path(tmp) / "check"
            subprocess.run(["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-DARTS_STANDALONE",
                            "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-include", "cfloat", "-include", "cstring",
                            "-include", str(CODE / "arts_pch.h"), "-I" + str(CODE),
                            "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                            "-x", "c++", "-", "-o", str(run)], cwd=tmp, env=dict(os.environ, TMPDIR=tmp),
                           input=source + CHECKS, text=True, check=True, timeout=25)
            subprocess.run([str(run)], cwd=tmp, check=True, timeout=5)


CHECKS = r'''
#include <cassert>
static int warnings;
void Warningf(const char*, ...) { ++warnings; }

static void near(const Vector3& a, const Vector3& b)
{
    assert(std::fabs(a.x - b.x) < 1e-5f && std::fabs(a.y - b.y) < 1e-5f && std::fabs(a.z - b.z) < 1e-5f);
}

static Vector3 cycle(Vector3 v, int n)
{
    while (n-- > 0) v = {v.y, v.z, v.x};
    return v;
}

static Vector3 multiply(const Vector3& v, const Matrix34& m)
{
    return m.m0 * v.x + m.m1 * v.y + m.m2 * v.z;
}

int main()
{
    Matrix34 scaled {{1, 3, 5}, {2, 4, 6}, {3, 8, 7}, {-4, 9, 2}};
    const auto transposed = scaled.Transpose();
    assert(transposed.m0 == Vector3(1, 2, 3) && transposed.m1 == Vector3(3, 4, 8));
    assert(transposed.m2 == Vector3(5, 6, 7) && transposed.m3 == scaled.m3);
    assert(scaled.RotateNoTrans({-3, 1, 5}) == Vector3(14, 35, 26));
    scaled.ScaleAbs(2, 3, -5);
    assert(scaled.m3 == Vector3(-4, 9, 2));
    assert(scaled.RotateNoTrans({-3, 1, 5}) == Vector3(-6, 3, -25));
    auto other = scaled;
    other.ScaleFullAbs(2, 3, -5);
    assert(other.m3 == Vector3{} && other.RotEqual(scaled, 0));
    other.m2.x = .125f;
    assert(!other.RotEqual(scaled, .124f) && other.RotEqual(scaled, .125f));

    Quaternion zeroQ {};
    zeroQ.Normalize();
    assert(warnings == 1 && zeroQ.Mag() == 0);
    constexpr f32 pi = 3.1415927f;
    for (MathSpeed = 0; MathSpeed <= 2; ++MathSpeed)
    {
        const f32 tolerance = MathSpeed == 2 ? .025f : .0001f;
        Quaternion origin, rotated;
        origin.Init(0, 0, 0, 1.f);
        assert(origin.Mag() == 1.f);
        Matrix34 m = scaled;
        m.FromQuaternion(origin);
        assert(m.RotEqual(IDENTITY, 0) && m.m3 == Vector3{});
        // Exercise both positive trace and each of the three diagonal pivots.
        for (Vector3 axis : {Vector3{1,0,0}, {0,-2,0}, {0,0,3}, {1,-2,3}})
        for (f32 angle : {.5f, 2.8f, pi, -2.5f})
        {
            Matrix34 expected {};
            expected.RotateAbs(axis, angle);
            rotated.Init(axis.x, axis.y, axis.z, angle);
            m.FromQuaternion(rotated);
            assert(m.RotEqual(expected, tolerance));
            rotated.FromMatrix(expected);
            m.FromQuaternion(rotated);
            assert(m.RotEqual(expected, tolerance));
        }
        rotated.Init(0, 1, 0, pi / 2);
        assert(std::fabs(origin.Angle(rotated) - pi / 4) < tolerance);
        rotated.Lerp(.5f, origin, rotated);
        assert(std::fabs(rotated.Mag() - 1.f) < tolerance);
        Matrix34 quarter {};
        quarter.RotateAbs({0,1,0}, pi / 4);
        m.FromQuaternion(rotated);
        assert(m.RotEqual(quarter, tolerance));

        Matrix34 target = IDENTITY;
        target.RotateAbs({0,1,0}, pi / 2);
        target.m3 = {3, 4, 0};
        m = IDENTITY;
        assert(!m.Approach(target, 2.5f, pi / 8, 1));
        near(m.m3, {1.5f, 2, 0});
        assert(m.RotEqual(quarter, tolerance));
        assert(!m.Approach(target, 3, pi, 1));
        assert(m.m3 == target.m3 && m.RotEqual(target, tolerance));
        assert(m.Approach(target, 3, pi, 1));

        // A negative quaternion dot selects the short arc across 180 degrees.
        // Translation is already finished, which determines the return value.
        m.RotateAbs({0, 1, 0}, 5 * pi / 9);
        target.RotateAbs({0, 1, 0}, -5 * pi / 9);
        Matrix34 back {};
        back.RotateAbs({0, 1, 0}, pi);
        assert(m.Approach(target, 0, 2 * pi / 9, 1));
        assert(m.RotEqual(back, tolerance));
    }
    MathSpeed = 0;

    const Vector3 rhs {7, -9, 5};
    const Matrix34 zero {{}, {}, {}, rhs};
    assert(zero.SolveSVD(rhs) == Vector3{});

    // Rotate rows and columns independently, moving both pivots to every position.
    for (int i = 0; i < 3; ++i)
    for (int j = 0; j < 3; ++j)
    {
        const Vector3 p = cycle({1, -2, 3}, i), u = cycle({0, 1, 2}, i);
        const Vector3 q = cycle({-4, 1, 2}, j), v = cycle({1, 2, -1}, j);
        const Matrix34 one {q * p.x, q * p.y, q * p.z, rhs};
        near(one.SolveSVD(rhs), p * ((q ^ rhs) / ((p ^ p) * (q ^ q))));

        // The solution lies in the column span. Adding a vector perpendicular
        // to both rows leaves this minimum-norm solution unchanged.
        const Matrix34 two {one.m0 + v * u.x, one.m1 + v * u.y, one.m2 + v * u.z, rhs};
        const Vector3 x = p * 3 - u;
        near(two.SolveSVD(multiply(x, two) + (q % v) * 5), x);
        near(two.SolveSVD(q % v), {});

        const Vector3 rows[] {cycle({2, -3, 4}, j), cycle({1, 5, 1}, j), cycle({-3, 2, 2}, j)};
        const Matrix34 full {rows[i], rows[(i+1)%3], rows[(i+2)%3], rhs};
        near(full.SolveSVD(multiply(rhs, full)), rhs);
    }

    // Strict cutoffs at scale * 1e-4, including the native third-row test.
    const auto diagonal = [](f32 a, f32 b, f32 c) {
        return Matrix34{{a, 0, 0}, {0, b, 0}, {0, 0, c}, {}};
    };
    for (f32 small : {0.0001f, 0.00011f})
    {
        const auto two = diagonal(1, -small, 0);
        const auto three = diagonal(1, -1, small);
        near(two.SolveSVD(multiply(rhs, two)), {rhs.x, small > .0001f ? rhs.y : 0, 0});
        near(three.SolveSVD(multiply(rhs, three)), {rhs.x, rhs.y, small > .0001f ? rhs.z : 0});
    }
    const auto smallTie = diagonal(-1e-5f, 1e-5f, 1e-5f);
    near(smallTie.SolveSVD(multiply(rhs, smallTie)), {rhs.x, 0, 0});
    for (const auto full : {diagonal(1, .0002f, .0002f), diagonal(.0002f, 1, .0002f)})
        near(full.SolveSVD(multiply(rhs, full)), rhs);
    const auto last = diagonal(.0002f, .0002f, 1);
    near(last.SolveSVD(multiply(rhs, last)), {0, rhs.y, rhs.z});

    const Matrix34 m {{2, -3, 4}, {1, 5, 1}, {-3, 2, 2}, {-3, 7, 9}};
    Vector3 src[] {{}, {1, 2, -4}, {-2, 3, 5}}, dst[] {rhs, {}, {}, {}, rhs};
    TransformVertList(nullptr, nullptr, 0, m);
    TransformVertList(dst + 1, src, 3, m);
    assert(dst[0] == rhs && dst[4] == rhs && dst[1] == m.m3);
    assert(dst[2] == Vector3(13, 6, 7) && dst[3] == Vector3(-19, 38, 14));
    TransformVertList(src, src, 3, m);
    for (int i = 0; i < 3; ++i) assert(src[i] == dst[i+1]);
}
'''


if __name__ == "__main__":
    unittest.main()
