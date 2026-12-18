"""Offline chase routing, road projection, and pursuit roster regressions."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import chase_route, placement, siren, startup, traffic
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import chase_route, placement, siren, startup, traffic
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"
FORCE = "mmai/aiPoliceForce.cpp"


class ChaseRouteTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            chase_route.generate("")
        with self.assertRaisesRegex(ValueError, "roster source"):
            chase_route.PORTS[FORCE][1]("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires Open1560 and 32-bit c++")
    def test_routes_and_roster(self):
        asm = ASM.read_text()
        source = chase_route.generate(asm)
        geometry = placement.generate(asm)
        digest, transform = chase_route.PORTS[FORCE]
        data = (CODE / FORCE).read_bytes()
        self.assertEqual(sha256(data).hexdigest(), digest)
        police = transform(data.decode())
        header = (CODE / "mmai/aiPoliceForce.h").read_text()
        body = "\n".join((FIXTURE, header[header.index("class aiPoliceForce final"):],
                          police[police.index("aiPoliceForce::aiPoliceForce()"):], GRAPH,
                          method(geometry, "f32 aiPath::CenterLength("), method(geometry, "i32 aiPath::CenterDistance("),
                          method(geometry, "void aiPath::RoadDistance("),
                          method(geometry, "aiPath* aiMap::PredictIntersectionPath("),
                          source[source.index("void aiVehiclePolice::PerpEscapes("):], CHECKS))
        root = TEST_ROOT / "chase_route"
        root.mkdir(parents=True, mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            work = Path(directory)
            stage_headers(work)
            ports = {**traffic.PORTS, **siren.PORTS, "mmai/aiPath.h": startup.PORTS["mmai/aiPath.h"],
                     "mmai/aiMap.h": startup.PORTS["mmai/aiMap.h"]}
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
                        "-I" + directory, "-I" + str(work / "mmai"), "-I" + str(PORT),
                        "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                        "-x", "c++", "-"]
            subprocess.run(compiler + ["-fsyntax-only"], input=source + "\n" + police, **options)
            subprocess.run(compiler + ["-fsanitize=undefined", "-fno-sanitize-recover=all", "-o", "check"],
                           input=body, **options)
            subprocess.run(["./check"], **options)


FIXTURE = r"""
#include "vector7/vector3.h"
#include <algorithm>
#include <cassert>
#include <cmath>
struct {i16 value=3;template<class T>T get_or(T){return T(value);}} PARAM_maxcops;
struct RosterTimer {int resets=0;void Reset(){++resets;}};
#define Timer RosterTimer
struct Audio {
    int SirenFading=0;
    int explosions=0,stops=0;
    void PlayExplosion(){++explosions;}
    void StopSiren(){++stops;}
};
struct TestMatrix {Vector3 m2{0,0,1},m3{};};
#define Matrix34 TestMatrix
struct mmCar {
    struct {
        struct {int GetCurrentGear(){return 1;}} Trans;
        struct {Matrix34 Matrix;Vector3 GetPosition(){return Matrix.m3;}} ICS;
        Audio* PoliceCarAudio=nullptr;
    } Sim;
    auto* GetICS(){return &Sim.ICS;}
};
int displays=0;
#define Displayf(...) (++displays)
"""

GRAPH = r"""
struct aiPath;
struct aiIntersection {
    i16 Id=0, NumSourcePaths=0, NumSinkPaths=0;
    aiPath *sources[8]{}, *sinks[8]{}, **SourcePaths=sources, **SinkPaths=sinks;
    aiPath* SourcePath(int n){assert(n>=0 && n<NumSourcePaths);return SourcePaths[n];}
    aiPath* SinkPath(int n){assert(n>=0 && n<NumSinkPaths);return SinkPaths[n];}
    void sink(aiPath* road){sinks[NumSinkPaths++]=road;}
    void source(aiPath* road){sources[NumSourcePaths++]=road;}
};
struct aiPath {
    i16 Id=0, VertexCount=4, NumLanes=1, NumSidewalks=1;
    f32 RoadLength=100,CenterOffsets[4]{0,0,100,100};
    Vector3 CenterVerts[4]{{},{},{0,0,-100},{0,0,-110}}, *LaneVertices=CenterVerts;
    Vector3 VertXDirs[4]{{},{1,0,0},{1,0,0},{1,0,0}}, VertZDirs[4]{{},{0,0,1},{0,0,1},{0,0,1}};
    aiPath* OncomingPath=nullptr;
    aiIntersection* Sink=nullptr;
    void RoadDistance(Vector3&,i16*,f32*,i16,f32*);
    f32 CenterLength(i32,i32);
    i32 CenterDistance(Vector3&,i16*,f32*,f32*);
    f32 SubSectionLength(int a,int b){return CenterOffsets[b]-CenterOffsets[a];}
};
struct aiRailSet {aiPath *CurLink=nullptr, *NextLink=nullptr; f32 RoadDist=0;};
struct aiMap {
    i16 NumPaths=12, NumIntersections=10;
    aiPath* roads[12]{},**Paths=roads;
    aiIntersection* nodes[10]{},**Intersections=nodes;
    aiPoliceForce* PoliceForce=nullptr;
    mmCar* PlayerCar=nullptr;
    aiPath* Path(i32 i){assert(i>=0 && i<NumPaths);return Paths[i];}
    aiIntersection* Intersection(i32 i){assert(i>=0 && i<NumIntersections);return Intersections[i];}
    aiPath* PredictIntersectionPath(i32,Matrix34&);
} AIMAP;
struct aiVehiclePolice {
    mmCar Car, *TargetCar=nullptr;
    i16 State=3, LastState=-1;
    bool StopId=false;
    void PerpEscapes(u8);
};
struct aiGoalChase {
    aiRailSet rail,*RailSet=&rail;
    aiVehiclePolice police,*PoliceVehicle=&police;
    mmCar target,*PoliceCar=&police.Car,**TargetCar=&police.TargetCar;
    i16 PerpMapCompType=1,PerpMapCompIdx=0,CurMapCompType=1,CurMapCompIdx=0,CurRdVertIdx=0;
    bool StartedChase=true;
    float PerpRoadDist=0,DistToSide=0;
    i32 PlanRoute();
    i32 LocatePerpFromRoad(aiPath*,aiPath**,aiPath**);
    i32 LocatePerpFromInt(aiIntersection*,aiPath**);
    i32 FindPerp(i32,i32,aiPath*);
};
"""

CHECKS = r"""
void registration(){
    mmCar targets[4], cars[17];
    for (int cap:{-32768,-5,0,1,3,16,32767}) {
        PARAM_maxcops.value=cap;
        aiPoliceForce force;
        for(int i=0;i<17;++i) {
            const bool expected=i<std::clamp(cap,0,16);
            assert(force.RegisterPerp(&cars[i],&targets[0])==expected);
            assert(force.RegisterPerp(&cars[i],&targets[0])==expected);
        }
        assert(!force.RegisterPerp(nullptr,&targets[1]));
        assert(!force.RegisterPerp(&cars[1],nullptr));
        force.Reset();
        assert(force.Find(&cars[0],&targets[0])==-1);
    }
    PARAM_maxcops.value=3;
    int order[]{0,1,2};
    do {
        aiPoliceForce force;
        for(int i=0;i<3;++i)
            for(int j=0;j<=i;++j)
                assert(force.RegisterPerp(&cars[3*i+j],&targets[i]));
        assert(!force.RegisterPerp(&cars[16],&targets[3]));
        for (int n=0;n<3;++n) {
            int i=order[n];
            for(int j=0;j<=i;++j) {
                assert(force.UnRegisterCop(&cars[3*i+j],&targets[i]));
                assert(!force.UnRegisterCop(&cars[3*i+j],&targets[i]));
            }
            for(int k=n+1;k<3;++k) {
                int live=order[k];
                for(int j=0;j<=live;++j)
                    assert(force.Find(&cars[3*live+j],&targets[live])==0);
                assert(force.State(&cars[3*live],&targets[live],10)==3);
            }
            assert(force.RegisterPerp(&cars[16],&targets[3]));
            assert(force.UnRegisterCop(&cars[16],&targets[3]));
        }
    } while(std::next_permutation(order,order+3));
}
int main(){
    registration();
    aiPoliceForce force;
    AIMAP.PoliceForce=&force;
    aiGoalChase g;
    auto& rail=g.rail;
    auto& cop=g.police;
    cop.TargetCar=&g.target;
    Audio audio;
    cop.Car.Sim.PoliceCarAudio=&audio;
    aiIntersection nodes[10];
    aiPath roads[12];
    for(int i=0;i<10;++i){
        nodes[i].Id=i; AIMAP.nodes[i]=&nodes[i];
    }
    for(int i=0;i<12;++i){
        roads[i].Id=i;
        roads[i].Sink=&nodes[(i+1)%10];
        roads[i].OncomingPath=&roads[i^1];
        AIMAP.roads[i]=&roads[i];
    }
    g.CurMapCompType=0;
    assert(g.PlanRoute() && !rail.CurLink);
    g.CurMapCompType=9;
    assert(g.PlanRoute() && displays==1);
    g.CurMapCompType=1;
    g.PerpMapCompType=0;
    assert(g.PlanRoute() && !rail.CurLink);
    g.PerpMapCompType=1;
    rail.RoadDist=30;
    g.PerpRoadDist=30;
    assert(g.PlanRoute() && rail.CurLink==&roads[0] && !rail.NextLink);
    g.PerpRoadDist=29;
    assert(g.PlanRoute() && rail.CurLink==&roads[1]);
    g.PerpMapCompIdx=1;
    cop.Car.Sim.ICS.Matrix.m3={1,0,-20};
    assert(g.PlanRoute() && rail.CurLink==&roads[1] && rail.RoadDist==20 && g.DistToSide==-1);
    g.PerpRoadDist=10;
    assert(g.PlanRoute() && rail.CurLink==&roads[0] && g.CurRdVertIdx==2);
    nodes[1].sink(&roads[2]); nodes[1].sink(&roads[4]);
    roads[2].CenterVerts[2]={100,0,0};
    g.PerpMapCompType=2; g.PerpMapCompIdx=1;
    assert(g.PlanRoute() && rail.CurLink==&roads[0] && rail.NextLink==&roads[4]);
    g.target.Sim.ICS.Matrix.m2={-1,0,0};
    assert(g.PlanRoute() && rail.NextLink==&roads[2]);
    nodes[2].sink(&roads[6]);
    g.PerpMapCompIdx=2;
    assert(g.PlanRoute() && rail.CurLink==&roads[1] && rail.NextLink==&roads[6]);
    g.PerpMapCompType=1;
    g.PerpMapCompIdx=6;
    nodes[1].source(&roads[6]);
    assert(g.PlanRoute() && rail.CurLink==&roads[1] && rail.NextLink==&roads[6]);
    nodes[2].NumSinkPaths=0;
    assert(g.PlanRoute() && rail.CurLink==&roads[0] && rail.NextLink==&roads[7]);
    nodes[1].NumSourcePaths=0;
    nodes[3].sink(&roads[4]); nodes[5].sink(&roads[6]); nodes[7].sink(&roads[8]);
    g.PerpMapCompIdx=8;
    assert(!g.FindPerp(1,3,&roads[2]) && g.FindPerp(1,3,&roads[4]));
    assert(g.PlanRoute() && rail.NextLink==&roads[4]);
    g.CurMapCompType=2; g.CurMapCompIdx=1;
    assert(g.PlanRoute() && rail.NextLink==&roads[4]);
    g.PerpMapCompType=2;g.PerpMapCompIdx=1;
    assert(g.PlanRoute() && rail.NextLink==&roads[2]);
    g.PerpMapCompType=1;g.PerpMapCompIdx=10;
    nodes[1].source(&roads[10]);
    assert(g.PlanRoute() && rail.NextLink==&roads[2]);
    nodes[1].NumSourcePaths=0;
    nodes[5].sink(&roads[4]); // cycle cannot extend the bounded search
    assert(force.RegisterPerp(&cop.Car,&g.target));
    assert(!g.PlanRoute() && !g.StartedChase);
    assert(force.Find(&cop.Car,&g.target)==-1 && cop.StopId && cop.LastState==3 && !cop.State);
    assert(audio.SirenFading && audio.stops==1 && audio.explosions==0);
    cop.PerpEscapes(1);
    assert(audio.stops==2 && audio.explosions==1);
    cop.Car.Sim.PoliceCarAudio=nullptr;
    g.CurMapCompIdx=AIMAP.NumIntersections;
    assert(!g.PlanRoute());
    g.CurMapCompType=1; g.CurMapCompIdx=AIMAP.NumPaths;
    assert(!g.PlanRoute());
    assert(!g.FindPerp(1,3,nullptr));
}
"""


if __name__ == "__main__":
    unittest.main()
