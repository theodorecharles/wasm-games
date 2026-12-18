"""Offline 32-bit chase steering probes using synthetic paths and transforms."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import chase_drive, placement, startup, traffic
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import chase_drive, placement, startup, traffic
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class ChaseDriveTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            chase_drive.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned Open1560 and 32-bit C++")
    def test_driving(self):
        assembly = ASM.read_text()
        body = chase_drive.generate(assembly)
        geometry = placement.generate(assembly)
        fixture = "\n".join((
            FIXTURE,
            method(geometry, "f32 aiPath::CenterLength("),
            method(geometry, "void aiRailSet::CalcTurnIntersection("),
            body[body.index("namespace {"):],
            CHECKS,
        ))
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT, prefix="chase-drive-") as temp:
            work = Path(temp)
            stage_headers(work)
            for name, (digest, transform) in {**startup.PORTS, **traffic.PORTS}.items():
                data = (CODE / name).read_bytes()
                self.assertEqual(sha256(data).hexdigest(), digest)
                target = work / name
                private = target.with_suffix(".private")
                with private.open("x") as stream:
                    stream.write(transform(data.decode()))
                private.replace(target)
            compiler = ["c++", "-std=c++17", "-m32", "-msse2", "-mfpmath=sse", "-ffp-contract=off",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-Wno-invalid-offsetof",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + temp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            run = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, text=True, timeout=35)
            subprocess.run(compiler + ["-fsyntax-only"], input=body + LAYOUT, **run)
            subprocess.run(compiler + ["-fsanitize=undefined", "-fno-sanitize-recover=all", "-o", "check"],
                           input=fixture, **run)
            subprocess.run(["./check"], **run)


LAYOUT = r"""
static_assert(offsetof(aiGoalChase, ApprehendState) - offsetof(aiGoalChase, TargetPos) == 164 - 116);
static_assert(offsetof(aiGoalChase, SeparationDist) - offsetof(aiGoalChase, TargetPos) == 188 - 116);
static_assert(offsetof(aiGoalChase, Throttle) - offsetof(aiGoalChase, TargetPos) == 196 - 116);
static_assert(offsetof(aiGoalChase, DistToSide) - offsetof(aiGoalChase, TargetPos) == 208 - 116);
static_assert(offsetof(mmCarSim, Speed) - offsetof(mmCarSim, Brakes) == 6272 - 6228);
static_assert(offsetof(mmCarSim, BackRight) - offsetof(mmCarSim, BackLeft) == sizeof(mmWheel));
static_assert(offsetof(mmCarSim, ResetRotation) - offsetof(mmCarSim, Dimensions) == 12);
static_assert(offsetof(asInertialCS, AngularMomentum) - offsetof(asInertialCS, LinearMomentum) == 352 - 340);
"""


FIXTURE = r"""
#include "vector7/vector3.h"
#include <cassert>
#include <cmath>
f32 CopSteerBoost1=.5f, CopSteerBoost2=.85f, CopBrakeBoost=.95f;
int diagnostics;
void Displayf(const char* text, ...) {
    assert(!std::strcmp(text,"ERROR: Unknown Apprehend State."));
    ++diagnostics;
}
struct aiPath {
    i16 VertexCount{6}, NumLanes{1};
    Vector3 CenterVerts[6]{}, VertXDirs[6]{}, VertZDirs[6]{}, Boundaries[12]{}, LBoundaries[6]{};
    f32 LaneLengths[10]{}, LaneWidths[5]{}, CenterOffsets[6]{};
    Vector3* CenterVertice(int i) { return CenterVerts+i; }
    Vector3* VertXDir(int i) { return VertXDirs+i; }
    Vector3* VertZDir(int i) { return VertZDirs+i; }
    f32 CenterLength(i32,i32);
};
struct aiRailSet {
    aiPath *CurLink{}, *NextLink{};
    f32 TurnCenterPtOffset{}, RoadDist{};
    void CalcTurnIntersection(Vector3&,i32,aiPath*,aiPath*);
};
struct mmCar {
    struct {
        f32 Brakes{}, Speed{};
        Vector3 Dimensions{2,2,5};
        struct { f32 FricMultiplier{1}; } BackLeft, BackRight;
        struct {
            struct { Vector3 m0{1,0,0}, m2{0,0,1}, m3{}; } Matrix;
            Vector3 LinearMomentum{100,0,0}, AngularMomentum{0,100,0};
        } ICS;
    } Sim;
};
struct { mmCar* PlayerCar{}; } AIMAP;
struct aiPoliceForce {
    int slot{};
    mmCar *expectedOwn{}, *expectedTarget{};
    i32 Find(mmCar* own,mmCar* target) {
        assert(own==expectedOwn && target==expectedTarget);
        return slot;
    }
};
struct aiGoalChase {
    aiRailSet* RailSet{};
    mmCar* PoliceCar{};
    mmCar** TargetCar{};
    aiPoliceForce* PoliceForce{};
    Vector3* TargetPos{};
    bool* StopId{};
    i16 PerpMapCompType{}, CurMapCompType{}, PrevMapCompIdx{}, CurMapCompIdx{}, ApprehendState{};
    f32 DistToSide{}, Dist2Perp{}, Angle{}, Throttle{}, Brake{}, SideDist{}, ForwardDist{}, PerpRoadDist{};
    f32 SeparationDist{-10};
    void CalcSpeed(f32);
    void CloseInRoad();
    void CloseInOpenArea();
    void Barricade();
    void Block();
    void Push();
};
"""


CHECKS = r"""
int main()
{
    aiPath current, next;
    aiRailSet rail;
    aiPoliceForce force;
    mmCar cop, other, player;
    mmCar* target=&other;
    AIMAP.PlayerCar=&player;
    force.expectedOwn=&cop;
    force.expectedTarget=&other;
    Vector3 point;
    bool stop=true;
    aiGoalChase goal{&rail,&cop,&target,&force,&point,&stop};
    auto& sim=cop.Sim;
    auto& own=sim.ICS.Matrix;
    auto& chased=other.Sim.ICS.Matrix;
    auto close=[](f32 a, f32 b) { return std::abs(a-b)<1e-5f; };
    auto position=[&](f32 x,f32 y,f32 z) { assert(point.Dist2({x,y,z}) < 1e-6f); };
    auto controls=[&](f32 throttle,f32 brake) {
        assert(close(goal.Throttle,throttle) && close(goal.Brake,brake));
    };
    sim.Speed=10;
    goal.CalcSpeed(11);
    controls(.3367f,0);
    assert(!stop);
    goal.CalcSpeed(8);
    controls(0,.6734f);
    assert(close(sim.ICS.LinearMomentum.x,95));
    player.Sim.Brakes=1;
    player.Sim.Speed=6;
    goal.CalcSpeed(14);
    controls(0,1);
    player.Sim.Brakes=0;
    other.Sim.Speed=20;
    chased.m3={0,2,-12};
    goal.Dist2Perp=51;
    goal.CloseInRoad();
    position(-3,2,-15);
    controls(1,0);
    assert(close(goal.Angle, std::atan2(-3.f,15.f)));
    force.slot=1;
    goal.Dist2Perp=11;
    sim.Speed=15;
    goal.CloseInRoad();
    position(3,2,-15);
    controls(0,1);
    force.slot=2;
    goal.CloseInOpenArea();
    position(0,2,-18);
    controls(1,0);
    assert(goal.Angle==0);
    goal.Dist2Perp=10;
    goal.CloseInOpenArea();
    controls(0,1);

    goal.ApprehendState=1;
    sim.Speed=26;
    own.m3={-3,2,-12};
    goal.Push();
    position(-3,2,-12);
    controls(0,.5f);
    assert(goal.ApprehendState==2);
    sim.Speed=25;
    goal.Push();
    position(3,2,-12);
    controls(1,0);
    assert(goal.ApprehendState==2);
    own.m3=point;
    goal.Push();
    assert(goal.ApprehendState==1);
    goal.ApprehendState=0;
    goal.Push();
    assert(diagnostics==1);

    own.m3={0,0,0};
    chased.m3={0,2,0};
    goal.SideDist=-2;
    goal.ForwardDist=3;
    sim.Speed=46;
    goal.Block();
    assert(goal.ApprehendState==3 && goal.SeparationDist==-10);
    position(6,2,-25);
    controls(0,1);
    goal.SideDist=2;
    goal.Block();
    position(-6,2,-25);
    goal.ForwardDist=2;
    goal.Block();
    position(0,2,-25);
    chased.m3.z=11;
    rail.RoadDist=8;
    goal.PerpRoadDist=1;
    goal.Block();
    assert(goal.ApprehendState==4 && goal.SeparationDist==-2);
    position(0,2,-9);
    controls(0,.5f);
    goal.PerpRoadDist=2;
    chased.m3.z=3;
    goal.Block();
    controls(1,0);
    assert(goal.ApprehendState==4);
    chased.m3.z=2;
    goal.Block();
    assert(goal.ApprehendState==3);

    goal.Barricade();
    assert(goal.ApprehendState==5);
    controls(0,.33670032f);
    position(-4,2,-23);
    sim.Speed=44;
    goal.SideDist=-2;
    goal.Barricade();
    controls(.33670032f,0);
    position(4,2,-23);
    chased.m3.z=11;
    goal.PrevMapCompIdx=3;
    goal.CurMapCompIdx=4;
    sim.ICS.LinearMomentum={100,50,0};
    goal.Barricade();
    assert(goal.ApprehendState==6 && goal.Angle==-9 && goal.SeparationDist==-2);
    position(-2,0,0);
    controls(0,1);
    assert(close(sim.BackLeft.FricMultiplier,.15f) && close(sim.BackRight.FricMultiplier,.15f));
    assert(sim.ICS.LinearMomentum.x==20 && sim.ICS.AngularMomentum.y==10);
    goal.SideDist=3;
    goal.CurMapCompIdx=3;
    goal.Barricade();
    assert(goal.Angle==9 && sim.ICS.LinearMomentum.x==20 && sim.ICS.AngularMomentum.y==10);
    position(3,0,0);

    rail.CurLink=&current;
    rail.NextLink=&next;
    goal.CurMapCompType=1;
    current.CenterOffsets[4]=200;
    current.CenterVerts[4]={0,0,100};
    current.VertXDirs[4]={1,0,0};
    current.VertZDirs[4]={0,0,-1};
    current.LaneLengths[1]=6;
    next.CenterVerts[2]={0,0,5};
    sim.Speed=20;
    sim.ICS.AngularMomentum.y=100;
    goal.CalcSpeed(19);
    controls(0,.33670032f);
    assert(close(sim.ICS.AngularMomentum.y,85));
    goal.CalcSpeed(20);
    controls(1,0);
    next.CenterVerts[2]={5,0,0};
    next.VertZDirs[1]={-1,0,0};
    next.LBoundaries[1]={0,0,100};
    goal.CalcSpeed(19);
    controls(1,.33670032f);
    assert(close(sim.ICS.AngularMomentum.y,72.25f));
    sim.Speed=40;
    rail.RoadDist=0;
    goal.CalcSpeed(45);
    controls(1,0);
    rail.RoadDist=175;
    goal.CalcSpeed(45);
    controls(0,1);
    assert(close(sim.ICS.AngularMomentum.y,61.4125f));
    sim.Speed=0;
    goal.CalcSpeed(45);
    controls(1,0);
}
"""


if __name__ == "__main__":
    unittest.main()

