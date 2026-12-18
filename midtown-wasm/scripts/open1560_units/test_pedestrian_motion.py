"""Low-memory 32-bit host tests for pedestrian motion on artificial roads."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import cells, city_animation, city_objects, pedestrian, pedestrian_motion, rotate, startup, views
    from .test_cells import math_source
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import cells, city_animation, city_objects, pedestrian, pedestrian_motion, rotate, startup, views
    from test_cells import math_source
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "pedestrian_motion"


class PedestrianMotionTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            pedestrian_motion.generate("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_motion(self):
        assembly = (CODE / "game.asm").read_bytes().decode("utf-8")
        source = pedestrian_motion.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            ports = {**pedestrian.PORTS, **{name: startup.PORTS[name] for name in
                     ["mmai/aiPedestrian.h", "mmai/aiPath.h", "mmai/aiMap.h", "mmai/arraylist.h"]}}
            for name, (digest, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = stage / name
                private = target.with_suffix(".private")
                with private.open("x") as fp:
                    fp.write(transform(raw.decode("utf-8")))
                private.replace(target)
            options = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=45)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + temp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem")]
            (stage / "motion.cpp").write_text(source)
            subprocess.run(compiler + ["-fsyntax-only", "motion.cpp"], **options)

            # Test access only in the temporary header, after checking the unmodified visibility.
            header = stage / "mmai/aiPedestrian.h"
            self.assertFalse(header.is_symlink())
            header.write_text(header.read_text().replace("private:", "public:"))
            path = startup.generate(assembly)
            ped = pedestrian.generate(assembly)
            test = "\n".join((
                '#include <cassert>\n#include <cstdlib>\n#define Displayf(...) std::abort()\n#define Warningf(...) std::abort()\n#define Quitf(...) std::abort()',
                source,
                method((CODE / "mmai/aiPath.cpp").read_text(), "Vector3* aiPath::VertXDir("),
                method((CODE / "mmai/aiPath.cpp").read_text(), "Vector3* aiPath::VertZDir("),
                math_source(assembly),
                rotate.generate(assembly),
                method(cells.generate(assembly), "f32 sqrtf_faster("),
                method(city_animation.generate(assembly), "Vector4 Matrix44::operator^("),
                method(city_objects.generate(assembly), "f32 Vector3::Dist("),
                method(views.generate(assembly), "f32 Vector3::InvMag()"),
                path[path.index("aiPath::aiPath("):path.index("void aiPath::Reset(")],
                ped[ped.index("namespace {\nagiMeshSet* pedestrianShadow;"):ped.index("void aiPedestrian::Reset(")],
                CHECKS,
            ))
            (stage / "fixture.cpp").write_text(test)
            subprocess.run(compiler + ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                                       "fixture.cpp", "-o", "checks"], **options)
            subprocess.run([str(stage / "checks")], cwd=temp, check=True, timeout=4)


CHECKS = r"""
int main()
{
    MathSpeed = 0;
    assert(reactionState(true, .99f, .1f) == 0);
    assert(reactionState(true, 1.f, .74f) == 2);
    assert(reactionState(true, 1.f, .75f) == 1);
    assert(reactionState(false, 1.f, .74f) == 1);
    assert(reactionState(false, 2.f, 2.31f) == 0);
    assert(diveSequence(true, -.9f, -1) == WalkLDive);
    assert(diveSequence(true, .9f, 1) == WalkRDive);
    assert(diveSequence(false, .1f, -1) == AnticRDive);
    assert(diveSequence(false, 0, 1) == AnticLDive);
    for (i32 i=0; i<20; ++i) sequenceIds[i] = 19 - i;
    assert(inDive(sequenceIds[LDive]) && !inDive(sequenceIds[Backup]));
    mmAnimation animation;
    mmAnimationSequence sequences[20]{};
    animation.Count = 20;
    animation.Sequences = sequences;
    mmAnimInstState state{};
    state.Anim = &animation;
    sequences[sequenceIds[WalkLDive]].Next = sequenceIds[LDive];
    sequences[sequenceIds[WalkLDive]].SpeedX = 2;
    selectSequence(state, WalkLDive);
    assert(state.CurrentSequence == sequenceIds[WalkLDive] && state.NextSequence == sequenceIds[LDive]);
    state.Frame = 7;
    assert(diveSpeed(state,.1f,0) == 1);
    state.Frame = 8;
    assert(diveSpeed(state,.1f,0) == 3 && diveSpeed(state,1,0) == 1);
    selectSequence(state, LDive);
    assert(diveSpeed(state,2,0) == 4);
    selectSequence(state, RDiveStand);
    assert(diveSpeed(state,2,0) == 5);
    selectSequence(state, Stand);
    startWalking(state);
    assert(state.NextSequence == sequenceIds[StandWalk]);

    mmIntersection wall;
    wall.field_74 = 1.25f * 1.25f;
    assert(!atWall(wall));
    wall.field_74 = 1.f;
    assert(atWall(wall));
    wall.Position = {1,4,3};
    Vector3 position{0,2,0};
    f32 heading{};
    backUp(state,position,heading,{1,0,0},wall);
    assert(std::abs(position.x - 1.2f) < 1.e-5f && position.y == 2 && position.z == 3);
    assert(std::abs(heading - 1.5707963f) < 1.e-5f);
    assert(state.CurrentSequence == sequenceIds[Backup] && state.Frame == 0);

    Matrix34 movement;
    movement.m3 = {1,2,3};
    pedestrianOrientation(movement, 0);
    sequences[0].SpeedX = 2;
    sequences[0].SpeedZ = 3;
    advancePedestrian(movement, sequences[0], 4, 2, .5f);
    assert(movement.m3 == Vector3(9,2,6));
    Matrix34 car;
    car.m0 = {1,0,0};
    car.m2 = {0,0,1};
    car.m3 = {7,0,1};
    Vector3 size{2,1,4};
    f32 distance{}, side{127};
    assert(!inPlayerCorridor({7,0,0},car,size,false,false,distance,side));
    assert(distance == 9999 && side == 127);
    assert(inPlayerCorridor({8,0,-3},car,size,false,false,distance,side));
    assert(distance == 4 && side == 1);
    assert(!inPlayerCorridor({10,0,-3},car,size,false,false,distance,side));
    assert(distance == 9999 && side == 3);
    assert(!inPlayerCorridor({8,0,-19},car,size,false,false,distance,side));
    assert(inPlayerCorridor({10,0,-19},car,size,false,true,distance,side));
    assert(distance == 20 && side == -3);
    assert(inPlayerCorridor({8,0,10},car,size,true,false,distance,side));
    assert(distance == 9 && side == -1);
    assert(!inPlayerCorridor({7,0,36},car,size,true,true,distance,side));
    assert(overlaps(-1,1,-2,2) && overlaps(-1,1,-.5f,.5f));
    assert(!overlaps(-1,1,1,2));
    aiPath road(11);
    aiPedestrian ped, second, third;
    aiPath blocked(5), open(9);
    blocked.IsBlocked = 1;
    blocked.OncomingPath = &open;
    blocked.HasBridge = open.HasBridge = 0;
    i32 ids[] {9990,5,9};
    auto resolve = [&](i32 index) {
        assert(index == 1 || index == 2);
        return index == 1 ? &blocked : &open;
    };
    assert(pedestrianExit(true,2,3,ids,resolve) == &open);
    assert(pedestrianExit(false,2,3,ids,resolve) == &blocked);
    open.HasBridge = 1;
    assert(!pedestrianExit(true,2,3,ids,resolve));
    assert(pedestrianExit(false,0,3,ids,resolve) == &open);
    open.IsPedBlocked = 1;
    assert(!pedestrianExit(false,0,3,ids,resolve));
    ids[1] = ids[2] = 9990;
    assert(!pedestrianExit(true,2,3,ids,resolve));

    road.Peds = nullptr;
    road.AddPedestrian(&ped);
    road.AddPedestrian(&second);
    road.AddPedestrian(&third);
    assert(road.Peds == &third && third.NextAvailable == &second && second.NextAvailable == &ped);
    road.RemovePedestrian(&second);
    assert(third.NextAvailable == &ped && second.NextAvailable == &ped);
    road.RemovePedestrian(&third);
    road.RemovePedestrian(&ped);
    assert(!road.Peds);

    Vector3 a{1,3,10}, b{9,5,-2}, c{4,4,0}, d{-4,6,8}, out{0,123,0};
    ped.ComputeCurve(a, b, c, d);
    ped.SolvePosition(out, 0);
    assert(out == Vector3(1,123,10));
    ped.SolvePosition(out, 1);
    assert(out == Vector3(9,123,-2));
    ped.SolvePosition(out, .5f);
    assert(out == Vector3(6,123,3));

    road.VertexCount = 5;
    road.NumLanes = 1;
    road.SubSectionOffsets = new f32[10]{0,2,4,5,6,0,4,10,18,20};
    assert(road.SubSectionLength(6,8) == 14 && road.SubSectionLength(8,6) == -14);
    road.LaneVertices = new Vector3[10]{};
    road.VertXDirs = new Vector3[5]{};
    road.LaneVertices[5] = {1,0,0};
    road.LaneVertices[7] = {0,0,-6};
    assert(road.Index(-2,1) == 2 && road.Index(6.000005f,1) == 2);
    assert(road.Index(6.001f,1) == 3 && road.Index(1000,1) == 4);
    assert(std::abs(road.GetHeading(-2,1) - 1.5707963f) < 1.e-6f);
    assert(road.GetHeading(1,1) == 0);
    ped.Path = &road;
    ped.Matrix.m3.y = 17;
    ped.InverseLength = .25f;
    ped.Segment = 1;
    ped.SolveTargetPoint(2);
    assert(ped.Target == Vector3(6,17,3));
    ped.Segment = 3;
    ped.SolveTargetPoint(6);
    assert(ped.Target == Vector3(1,17,10));
    ped.Segment = 4;
    ped.SolveTargetPoint(18);
    assert(ped.Target == Vector3(9,17,-2));

    road.VertXDirs[2] = {1,0,0};
    ped.Segment = 2;
    ped.field_0 = 1;
    ped.field_24 = 2;
    ped.Matrix.m3 = {0,0,0};
    second.Matrix.m3 = {.2f,0,-4};
    second.field_24 = 6;
    third.Matrix.m3 = {-.1f,0,-2};
    third.field_24 = 4;
    road.AddPedestrian(&ped);
    road.AddPedestrian(&second);
    road.AddPedestrian(&third);
    aiPedestrian* nearest{};
    assert(ped.DetectPedCollision(0,&nearest,&distance));
    assert(distance == 2 && nearest == &third);
    third.Matrix.m3.x = -.5f;
    assert(ped.DetectPedCollision(0,&nearest,&distance));
    assert(distance == 4 && nearest == &second);
    ped.field_0 = -1;
    assert(!ped.DetectPedCollision(0,&nearest,&distance));
    assert(!nearest && distance == 9999);
    second.field_24 = 1;
    assert(ped.DetectPedCollision(0,&nearest,&distance) && distance == 1);

    road.VertZDirs = new Vector3[5]{};
    road.SubSectionDirs = new Vector3[5]{};
    for (int i=0; i<5; ++i)
    {
        road.VertXDirs[i] = {1,0,0};
        road.VertZDirs[i] = {0,0,1};
        road.SubSectionDirs[i] = {0,0,-1};
    }
    road.LaneVertices[8] = {0,0,-14};
    ped.field_0 = 1;
    ped.Segment = 2;
    ped.NextPath = &road;
    ped.CalcCurve(1,2,4);
    ped.SolvePosition(out, .5f);
    assert(std::abs(out.x + 1.8f) < 1.e-5f && out.z == -3);
    ped.Matrix.m3 = {1,0,-5};
    assert(ped.RoadDistance() == 5 && ped.Segment == 2);
    ped.Matrix.m3 = {1,0,-7};
    assert(ped.RoadDistance() == 7 && ped.Segment == 3 && ped.SideOffset == -1);
    ped.SolveTargetPoint(10);
    assert(ped.Target == Vector3(1,0,-10));
    ped.field_0 = -1;
    ped.Matrix.m3 = {4,0,-5};
    assert(ped.RoadDistance() == 5 && ped.Segment == 2 && std::abs(ped.SideOffset + 1.8f) < 1.e-5f);
    ped.Segment = 4;
    ped.CalcCurve(3,4,0);
    ped.SolvePosition(out, .5f);
    assert(out == Vector3(0,123,-7));
    ped.Matrix.m3 = {0,0,-13};
    assert(ped.RoadDistance() == 15);
    ped.Segment = 2;
    ped.field_0 = 1;
    pedestrianOrientation(ped.Matrix, 0);
    ped.Matrix.m3 = {0,0,0};
    ped.Heading = 0;
    Vector3 object {0,0,2};
    ped.AvoidObstacle(object, 1);
    assert(ped.Target == Vector3(1,0,2) && std::abs(ped.Heading - .15f) < 1.e-5f);
    ped.field_24 = 2;
    ped.AvoidObstacle(object, 3);
    assert(ped.field_0 == -1 && ped.Target.x == -3);

    // An adjacent path is considered only while crossing an intersection.
    aiPath neighbor(12);
    road.Peds = &ped;
    ped.NextAvailable = nullptr;
    neighbor.Peds = &second;
    second.NextAvailable = nullptr;
    second.Path = &neighbor;
    second.Segment = 1;
    second.Matrix.m3 = {.1f,0,2};
    ped.NextPath = &neighbor;
    assert(!ped.DetectPedCollision(0,&nearest,&distance));
    ped.Segment = 1;
    assert(ped.DetectPedCollision(0,&nearest,&distance));
    assert(nearest == &second && distance == 2);
    second.Matrix.m3.z = -2;
    assert(!ped.DetectPedCollision(0,&nearest,&distance));
}
"""


if __name__ == "__main__":
    unittest.main()
