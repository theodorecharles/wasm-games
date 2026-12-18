"""Tiny synthetic numeric tests against the original pinned vector headers."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from .rotate import generate
else:
    from rotate import generate

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "rotate"


class RotateTests(unittest.TestCase):
    def test_unexpected_input(self):
        with self.assertRaisesRegex(ValueError, "rotation source"):
            generate("?RotateAbs@Matrix34@@QAEXABVVector3@@M@Z PROC PUBLIC\n")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires the pinned source and C++")
    def test_matrix(self):
        source = generate((CODE / "game.asm").read_text(encoding="utf-8"))
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            run = Path(tmp) / "check"
            subprocess.run(["c++", "-std=c++17", "-ffp-contract=off", "-DARTS_STANDALONE",
                            "-DARTS_TARGET_BUILD=1560", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                            "-I" + str(CODE), "-I" + str(ROOT / "vendor/hedley"), "-I" + str(ROOT / "vendor/mem"),
                            "-x", "c++", "-", "-o", str(run)], cwd=tmp, env=dict(os.environ, TMPDIR=tmp),
                           input=source + CHECKS, text=True, check=True, timeout=25)
            subprocess.run([str(run)], cwd=tmp, check=True, timeout=5)


CHECKS = r'''
#include <cassert>
int main()
{
    assert(MathSpeed == 0 && ZAXIS == Vector3(0, 0, 1));
    assert(TRIGMATH_COSTABLE[0] == 1 && TRIGMATH_COSTABLE[1024] == 1);
    assert(invsqrtf_fast(0.0f) == 0.0f);
    for (int i = 0; i < 512; ++i)
    {
        const f32 a = 1.0f + f32(i) / 128;
        assert(std::fabs(invsqrtf_fast(a) * std::sqrt(double(a)) - 1) < 2e-7);
    }
    const Vector3 original {17, -11, 9};
    Matrix34 m;
    m.m3 = original;
    const Vector3 axes[] = {
        {2, 0, 0}, {-3, 0, 0}, {0, 4, 0}, {0, -5, 0}, ZAXIS, {0, 0, -6},
        {0, -3, 4}, {3, 0, 4}, {-3, 4, 0}, {1, -2, 3}, {-3, 2, 1}, {1e-9f, 0, 0}
    };
    for (MathSpeed = 0; MathSpeed <= 2; ++MathSpeed)
    {
        const double tolerance = MathSpeed == 2 ? 0.007 : MathSpeed == 1 ? 0.00002 : 0.000001;
        for (int i = -128; i <= 128; ++i)
        {
            const f32 angle = f32(i) * 0.125f;
            const double c = std::cos(double(angle)), s = std::sin(double(angle));
            for (int axis = 0; axis < 3; ++axis)
            {
                Vector3 value = original;
                value.Rotate(angle, "xyz"[axis]);
                const double v[3] {original.x, original.y, original.z};
                const double r[3] {value.x, value.y, value.z};
                const int a = (axis + 1) % 3, b = (axis + 2) % 3;
                assert(r[axis] == v[axis]);
                assert(std::fabs(r[a] - (v[a] * c - v[b] * s)) < 30 * tolerance);
                assert(std::fabs(r[b] - (v[b] * c + v[a] * s)) < 30 * tolerance);
            }
        }
        Vector3 unchanged = original;
        unchanged.Rotate(0.75f, 'Z');
        unchanged.Rotate(-1.5f, 0);
        assert(unchanged == original);
        if (MathSpeed == 2)
        {
            Vector3 edge = {1, 0, 0};
            edge.Rotate(0.0f, 'z');
            assert(edge.x == 1 && edge.y == TRIGMATH_COSTABLE[255] && edge.z == 0);
        }
        for (Vector3 axis : axes)
        {
            const double x = axis.x, y = axis.y, z = axis.z;
            const double len = std::sqrt(x * x + y * y + z * z);
            const double u[] = {x / len, y / len, z / len};
            for (f32 angle : {0.0f, 0.1f, -1.5f, 1.57079637f, 7.0f, -12.37f})
            {
                m.m1 = axis;  // The native method permits an alias of the destination.
                m.RotateAbs(m.m1, angle);
                assert(m.m3 == original);
                const double c = std::cos(double(angle)), s = std::sin(double(angle));
                const Vector3 rows[] = {m.m0, m.m1, m.m2};
                for (int i = 0; i < 3; ++i)
                {
                    const double row[] = {rows[i].x, rows[i].y, rows[i].z};
                    for (int j = 0; j < 3; ++j)
                    {
                        const double skew = i == j ? 0 : (j == (i + 1) % 3 ? 1 : -1) * u[3 - i - j];
                        const double expected = (i == j ? c : 0) + (1 - c) * u[i] * u[j] + s * skew;
                        assert(std::fabs(row[j] - expected) < tolerance);
                    }
                }
            }
        }
        for (Vector3 small : {Vector3{}, Vector3{1e-8f, 0, 1e-8f}})
        {
            m.RotateAbs(small, 0.7f);
            assert(m.m0 == IDENTITY.m0 && m.m1 == IDENTITY.m1 && m.m2 == IDENTITY.m2);
        }
        m.RotateAbs(ZAXIS, std::numeric_limits<f32>::quiet_NaN());
        assert(m.m0 == IDENTITY.m0 && m.m1 == IDENTITY.m1 && m.m2 == IDENTITY.m2 && m.m3 == original);
    }
}
'''


if __name__ == "__main__":
    unittest.main()
