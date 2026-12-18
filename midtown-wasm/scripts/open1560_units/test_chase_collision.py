"""Offline chase tests with the original Follow method and vehicle projections."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import chase_collision, placement, startup, traffic
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import chase_collision, placement, startup, traffic
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class ChaseCollisionTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            chase_collision.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires Open1560 and 32-bit c++")
    def test_chase(self):
        asm = ASM.read_text()
        source = chase_collision.generate(asm)
        geometry = placement.generate(asm)
        original = (CODE / "mmai/aiGoalChase.cpp").read_text()
        body = "\n".join((FIXTURE, method(geometry, "f32 aiPath::CenterLength("),
                          method(geometry, "void aiPath::AmbientCenterDistance("),
                          method(original, "void aiGoalChase::Follow("),
                          source[source.index("namespace\n{"):], CHECKS))
        root = TEST_ROOT / "chase_collision"
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            work = Path(directory)
            stage_headers(work)
            ports = {**traffic.PORTS, "mmai/aiPath.h": startup.PORTS["mmai/aiPath.h"]}
            for name, (digest, transform) in ports.items():
                data = (CODE / name).read_bytes()
                self.assertEqual(sha256(data).hexdigest(), digest)
                target = work / name
                private = target.with_suffix(".private")
                with private.open("x") as stream:
                    stream.write(transform(data.decode()))
                private.replace(target)
            options = dict(cwd=directory, env=dict(os.environ, TMPDIR=directory), check=True, text=True, timeout=30)
            compiler = ["c++", "-std=c++17", "-m32", "-msse2", "-mfpmath=sse", "-ffp-contract=off",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-Wno-invalid-offsetof",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + directory, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            subprocess.run(compiler + ["-fsyntax-only"], input=source, **options)
            subprocess.run(compiler + ["-fsanitize=undefined", "-fno-sanitize-recover=all", "-o", "check"],
                           input=body, **options)
            subprocess.run(["./check"], **options)


FIXTURE = r"""
#include "vector7/vector3.h"
#include <algorithm>
#include <cassert>
#include <cmath>

f32 CopSteerBoost1=0.5f;

struct aiVehicleSpline {
    struct Frame {Vector3 m0{1,0,0}, m2{0,0,1}, m3{};} frame, *Matrix=&frame;
    struct {f32 FrontBumperDist=2,BackBumperDist=2,LSideDist=1,RSideDist=1;} RailSet;
    aiVehicleSpline *Next[4]{}, *Prev[4]{};
    void Place(float along,float side) {frame.m3={-side,0,-along};}
};
struct aiPath {
    i16 NumLanes=2,VertexCount=4,NumVehicles[4]{};
    f32 RoadLength=100,CenterOffsets[4]{0,0,100,100},LaneLengths[10]{0,4,0,8,0,12,0,16};
    Vector3 verts[4]{{},{},{0,0,-100},{}},xs[4]{{},{1,0,0},{1,0,0},{}},zs[4]{{},{0,0,1},{0,0,1},{}};
    Vector3 *CenterVerts=verts,*VertXDirs=xs,*VertZDirs=zs;
    aiVehicleSpline *Vehicles[4]{}, *Splines[4]{};
    aiPath *OncomingPath=this;
    f32 CenterLength(i32,i32);
    void AmbientCenterDistance(aiVehicleSpline*,f32*,f32*,f32*,f32*);
    void Add(aiVehicleSpline* car,int lane=0) {
        auto*& tail=Splines[lane];
        if(tail) tail->Prev[lane]=car;
        car->Next[lane]=tail;
        tail=car;
        Vehicles[lane]=car;
        ++NumVehicles[lane];
    }
};
struct aiRailSet {
    aiPath *CurLink, *NextLink=nullptr;
    int state=1,targets=0;
    float LSideDist=1,RSideDist=1,TurnCenterPtOffset=0,RoadDist=0,chosen=999,along=0;
    int CalcRailState(float d){assert(d==RoadDist);return state;}
    float CalcRailLength(){return 100;}
    int CalcCopRailPosition(Vector3& target,Vector3& from,f32 distance,f32 side) {
        ++targets; chosen=side; along=distance; target=from; target.y=123;
        return 1;
    }
};
struct TestCar {
    struct {struct {struct {Vector3 m3{0,4,0};} Matrix;} ICS; float Speed=25;} Sim;
} player;
struct {TestCar* PlayerCar=&player;} AIMAP;
struct aiGoalChase {
    aiPath current,next,opposite;
    aiRailSet rail{&current}, *RailSet=&rail;
    TestCar car,*PoliceCar=&car;
    Vector3 target,*TargetPos=&target;
    i16 NumCloseObs=0,NumFarObs=0;
    f32 NearObstacles[12][2]{},FarObstacles[12][2]{};
    f32 DistToSide=0,TargetOffset=30,speed=0,Dist2Perp=25,Offset=0,PerpRoadDist=0,PerpDistToSide=0;
    int CurMapCompIdx=1,PerpMapCompIdx=2,CurMapCompType=1;
    void CalcSpeed(f32 value){speed=value;}
    void Follow();
    int DetectAmbientCollision(int*);
    void AddToBlockedRange(f32,f32,f32);
    void ProcessCollision(int);
    void AvoidAmbientCollision(int);
};
"""

CHECKS = r"""
int main() {
    int result=-1;
    {
        aiGoalChase g;
        g.AddToBlockedRange(-2,2,34);
        g.AddToBlockedRange(-1,5,34);
        g.AddToBlockedRange(-5,-1,34);
        assert(g.NumCloseObs==1 && g.NearObstacles[0][0]==-5 && g.NearObstacles[0][1]==5);
        g.AddToBlockedRange(5,6,34);
        g.AddToBlockedRange(-1,1,34);
        g.AddToBlockedRange(-7,7,34);
        assert(g.NumCloseObs==4);
        g.AddToBlockedRange(1,3,35);
        assert(g.NumFarObs==1);
        g.DistToSide=0.75f;
        g.ProcessCollision(2);
        assert(g.rail.chosen==0.75f && g.rail.along==30 && g.speed==99999);
    }
    {
        aiGoalChase g;
        aiVehicleSpline v;
        g.current.Add(&v);
        g.rail.RoadDist=7;
        g.rail.state=2;
        v.Place(8,0);
        assert(!g.DetectAmbientCollision(&result) && !result && !g.NumCloseObs);
        v.Place(42,0);
        assert(g.DetectAmbientCollision(&result) && result==2 && g.NumFarObs==1);
        assert(g.FarObstacles[0][0]==-1 && g.FarObstacles[0][1]==1);
        g.AvoidAmbientCollision(result);
        assert(g.rail.chosen==3 && g.rail.along==37);
        v.Place(77,0);
        assert(!g.DetectAmbientCollision(&result) && !result);
        v.Place(40,0);
        assert(g.DetectAmbientCollision(&result) && result==1 && g.NumCloseObs==1);
        g.AvoidAmbientCollision(result);
        assert(g.rail.chosen==4);
        g.current.NumLanes=1;
        g.ProcessCollision(1);
        assert(g.rail.chosen==-4);
        g.current.NumLanes=2;
        CopSteerBoost1=0.25f;
        g.ProcessCollision(1);
        assert(g.rail.chosen==-3);
        v.Place(20,-2.25f);
        assert(!g.DetectAmbientCollision(&result));
        CopSteerBoost1=0.5f;
        assert(g.DetectAmbientCollision(&result));
        v.Matrix=nullptr;
        assert(!g.DetectAmbientCollision(&result) && !result);
    }
    {
        aiGoalChase g;
        aiVehicleSpline a,b,c;
        g.rail.NextLink=&g.next;
        g.rail.RoadDist=80;
        g.next.OncomingPath=&g.opposite;
        g.opposite.Add(&a,1);
        g.opposite.Add(&b,1);
        a.Prev[1]=&b; b.Prev[1]=nullptr; g.opposite.Splines[1]=&a;
        a.Place(18,9); b.Place(20,0);
        g.current.Add(&c);
        c.Place(90,0);
        assert(g.DetectAmbientCollision(&result) && result==1 && g.NumFarObs==2 && g.NumCloseObs==1);
        g.rail.state=2;
        assert(g.DetectAmbientCollision(&result) && result==2 && !g.NumCloseObs);
        g.rail.NextLink=nullptr;
        assert(g.DetectAmbientCollision(&result) && result==1);
    }
    {
        aiGoalChase g;
        aiVehicleSpline c;
        g.rail.state=2;
        g.rail.NextLink=&g.next;
        g.next.CenterVerts[2]={-100,0,0};
        g.current.Add(&c);
        c.Place(90,3);
        assert(g.DetectAmbientCollision(&result) && !result && g.rail.TurnCenterPtOffset==6);
        g.AvoidAmbientCollision(result);
        assert(g.speed==35 && g.target.y==4 && g.rail.targets==1);
        c.Place(85,3);
        assert(!g.DetectAmbientCollision(&result) && !result && !g.rail.TurnCenterPtOffset);
        g.next.CenterVerts[2]={100,0,0};
        g.next.OncomingPath=&g.opposite;
        aiVehicleSpline opposite;
        opposite.Place(90,3);
        g.opposite.Add(&opposite);
        assert(g.DetectAmbientCollision(&result) && !result && g.rail.TurnCenterPtOffset==4);
        g.next.OncomingPath=&g.next;
        assert(!g.DetectAmbientCollision(&result) && !g.rail.TurnCenterPtOffset);
        g.current.NumLanes=5;
        assert(!g.DetectAmbientCollision(&result));
    }
    {
        aiGoalChase g;
        for(int i=0;i<20;++i) {
            g.AddToBlockedRange(10*i-1,10*i+1,3);
            g.AddToBlockedRange(10*i-1,10*i+1,60);
        }
        assert(g.NumCloseObs==12 && g.NumFarObs==12);
        g.current.LaneLengths[3]=150;
        for(int i=0;i<12;++i) {
            g.DistToSide=float(i*10);
            g.ProcessCollision(1);
            assert(g.rail.chosen==(i==0 ? -4 : i==11 ? 114 : i*10+5));
        }
        g.NumFarObs=g.NumCloseObs=0;
        g.ProcessCollision(0);
        assert(g.rail.chosen==g.DistToSide);
    }
}
"""


if __name__ == "__main__":
    unittest.main()
