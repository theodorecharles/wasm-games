"""Isolated Open1560 path math and standalone ABI checks. No scenes, audio or assets."""
from pathlib import Path
import shutil
import tempfile
import unittest

if __package__:
    from . import cells, city_animation, dof, rotate, startup, statics, views
    from .test_dof import patch_header, run_fixture
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import method, stage_headers
else:
    import cells, city_animation, dof, rotate, startup, statics, views
    from test_dof import patch_header, run_fixture
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "city_animation"


def numeric_type(source, owner, fields, methods):
    # Exercise production method bodies without creating a sound, viewport or city.
    members = [method(source, f"void {owner}::{key}(").replace(owner + "::", "") for key in methods]
    return "\n".join([f"struct {owner}Fixture {{", fields, *members, "};"])


class AnimationTests(unittest.TestCase):
    def test_source_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            city_animation.generate("")
        for transform in [city_animation.train_layout, city_animation.plane_layout,
                          *(op for _, op in city_animation.PORTS.values())]:
            with self.assertRaisesRegex(ValueError, "layout"):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned Open1560 and C++")
    def test_path_math(self):
        asm = (CODE / "game.asm").read_text()
        source = city_animation.generate(asm)
        constants = statics.generate(asm)
        numeric = cells.generate(asm)
        SCRATCH.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            patches = dict(city_animation.PORTS)
            for name in ("mmanim/plane.h", "mmanim/train.h"):
                patches[name] = startup.PORTS[name]
            patches["arts7/dof.h"] = dof.PORTS["arts7/dof.h"]
            for name, patch in patches.items():
                patch_header(stage, name, *patch)
            (stage / "city.cpp").write_text(source + ABI)
            for name in city_animation.SOURCES:
                shutil.copy(CODE / name, stage / name)
            fixture = "\n".join([
                source[:source.index("void mmAnimTrain::ComputeXZCurve(")],
                "#include <cassert>",
                *(line for line in constants.splitlines() if line.startswith((
                    "decltype(TrainHermite)", "decltype(CatmullBasis)", "decltype(_Hermite)", "decltype(YAXIS)"))),
                rotate.generate(asm),
                method(numeric, "double cellDot("), method(numeric, "f32 sqrtf_faster("),
                method(numeric, "f32 Vector3::Mag()"), method(views.generate(asm), "f32 Vector3::InvMag()"),
                numeric_type(source, "mmAnimTrain", FIELDS + "Vector4 *CurveX, *CurveY, *CurveZ; i32* Segment;",
                             ["ComputeXZCurve", "CalculateCubics", "GetStart", "PreCalcCubics", "SolveXZCurve"]),
                numeric_type(source, "mmAnimPlane", FIELDS + "Vector4 *CurveX, *CurveY, *CurveZ; i32 Segment;",
                             ["CalculateCubics", "PreCalcCubics", "SolveVector", "AdjustPhaseOffsets"]),
                numeric_type(source, "mmBoat", FIELDS + "Vector4 CurveX, CurveY, CurveZ; i32 Segment;",
                             ["ComputeXZCurve", "CalculateCubics", "SolveXZCurve", "SetPathSpeed", "ReverseCalcPathSpeed"]),
                numeric_type(source, "mmAnimTrainCar", "i32 Segment, StartSegment; f32 Progress, StartProgress;",
                             ["SetStart", "Reset"]),
                CHECKS,
            ])
            run_fixture(stage, "paths", fixture, ("city.cpp", *city_animation.SOURCES))


ABI = """
static_assert(sizeof(mmAnimTrain) == 0x100 && sizeof(mmAnimPlane) == 0x108);
static_assert(sizeof(mmAnimTrainCar) == 0x58);
static_assert(sizeof(mmBoat) == sizeof(asNode) + sizeof(asDofCS)*2 + sizeof(asForm) + 0xcc);
static_assert(sizeof(mmBoat) == 0x384);
"""

FIELDS = """
    Vector3* Points;
    i32 PointCount;
    f32* Lengths;
    f32 Length, Speed, Duration, Phase, Progress;
"""

CHECKS = r"""
bool closePoint(Vector3 a, Vector3 b)
{
    return (a - b).Mag() < 0.00005f;
}

int main()
{
    MathSpeed = 0;
    const Vector3 points[] = {{0, 0, 0}, {3, 0, 0}, {3, 0, 4}, {0, 0, 4}, {0, 0, 0}};
    mmAnimTrainFixture train{};
    train.PointCount = 4;
    pathInit(train.Points, train.Lengths, train.Length, points, 4, 4);
    assert(train.Length == 14 && train.Lengths[3] == 4 && train.Points != points);
    train.PreCalcCubics();
    i32 segment = 0;
    train.Segment = &segment;
    f32 progress = 0;
    train.GetStart(-1, segment, progress);
    assert(segment == 3 && progress == 0.75f);
    train.GetStart(3, segment, progress);
    assert(segment == 1 && progress == 0);
    mmAnimTrainCarFixture car{};
    car.SetStart(3, .75f);
    car.Segment = car.Progress = 0;
    car.Reset();
    assert(car.Segment == 3 && car.Progress == .75f);
    mmBoatFixture boat{};
    boat.Points = train.Points;
    boat.PointCount = 4;
    boat.Lengths = train.Lengths;
    boat.Length = train.Length;
    boat.Duration = 7;
    boat.SetPathSpeed();
    assert(boat.Speed == 2);
    boat.Speed = 4;
    boat.ReverseCalcPathSpeed();
    assert(boat.Duration == 3.5f);
    Vector3 pos, slope, bPos, bSlope;
    for (segment = 0; segment < 4; ++segment)
    {
        boat.Segment = segment;
        boat.CalculateCubics(segment);
        train.SolveXZCurve(pos, slope, 0);
        assert(closePoint(pos, points[segment]));
        assert(std::fabs(slope.Mag() - train.Lengths[segment]) < .00001f);
        for (int i = 0; i <= 32; ++i)
        {
            train.SolveXZCurve(pos, slope, i / 32.f);
            boat.SolveXZCurve(bPos, bSlope, i / 32.f);
            assert(closePoint(pos, bPos) && closePoint(slope, bSlope));
        }
        assert(closePoint(pos, points[segment + 1]));
    }
    Matrix34 m;
    pathFrame(m, {0, 0, -2});
    assert(closePoint(m.m0, {1, 0, 0}) && closePoint(m.m1, {0, 1, 0}));
    assert(closePoint(m.m2, {0, 0, 1}));
    mmAnimPlaneFixture plane{};
    plane.PointCount = 5;
    pathInit(plane.Points, plane.Lengths, plane.Length, points, 5, 4);
    plane.PreCalcCubics();
    assert(plane.Length == 14);
    plane.Phase = .5f;
    plane.AdjustPhaseOffsets();
    assert(plane.Segment == 2 && plane.Progress == 0);
    for (int i = 0; i < 4; ++i)
    {
        plane.Segment = i;
        plane.SolveVector(1.5f, pos, slope);
        plane.Segment = (i + 1) % 4;
        plane.SolveVector(-.5f, bPos, bSlope);
        assert(closePoint(pos, bPos) && closePoint(slope, bSlope));
    }
    assert(closePoint(bPos, {.5f, 0, 4.f / 6}) && closePoint(bSlope, {1.5f, 0, -2}));
    segment = 3;
    progress = .75f;
    assert(pathAdvance(train.Lengths, 4, 4, true, 2.5, segment, progress));
    assert(segment == 0 && progress == .5f);
    segment = 3;
    progress = .75f;
    assert(pathAdvance(plane.Lengths, 5, 4, true, 2.5, segment, progress));
    assert(segment == 0 && progress == .5f);
    f32 lengths[] = {2, 0, 0, 4};
    progress = 1;
    assert(pathAdvance(lengths, 4, 4, true, 2, segment, progress));
    assert(segment == 3 && progress == .5f);
    std::fill_n(lengths, 4, 0.f);
    assert(!pathAdvance(lengths, 4, 4, true, 2, segment, progress));
    assert(closePoint(pathUnit({0, 0, 0}), {0, 0, 0}));
    delete[] train.Points;
    delete[] train.Lengths;
    delete[] train.CurveX;
    delete[] train.CurveY;
    delete[] train.CurveZ;
    delete[] plane.Points;
    delete[] plane.Lengths;
    delete[] plane.CurveX;
    delete[] plane.CurveY;
    delete[] plane.CurveZ;
}
"""

if __name__ == "__main__":
    unittest.main()
