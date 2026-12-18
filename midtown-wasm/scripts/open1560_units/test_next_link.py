"""Exercise the owner lane dispatcher and translated junction choices offline."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from .next_link import generate
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from next_link import generate
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"


class LinkTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file(), "requires Open1560")
    def test_owner_methods(self):
        source = generate((CODE / "game.asm").read_text())
        self.assertEqual(source.count("i32 aiMap::ChooseNext"), 5)
        self.assertIn("i32 aiRailSet::SolveTurnType(", source)
        self.assertIn("i32 aiMap::GoodRoadForCopStartPos(", source)
        self.assertNotIn("aiMap::ChooseNextLaneLink", source)
        self.assertNotIn("aiMap::ChooseNextRandomLink", source)

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and c++")
    def test_junctions(self):
        source = generate((CODE / "game.asm").read_text())
        original = (CODE / "mmai/aiMap.cpp").read_text()
        code = (FIXTURE + original[original.index("b32 aiMap::ChooseNextLaneLink("):] +
                source[source.index("namespace\n{"):] + CHECKS)
        root = TEST_ROOT / "next_link"
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as directory:
            binary = Path(directory) / "links"
            subprocess.run(["c++", "-std=c++17", "-ffp-contract=off", "-fsanitize=undefined",
                            "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", str(binary)], input=code,
                           cwd=directory, text=True, env=dict(os.environ, TMPDIR=directory), check=True, timeout=20)
            subprocess.run([str(binary)], cwd=directory, check=True, timeout=5)


FIXTURE = r"""
#include <cassert>
#include <cmath>
#include <cstddef>
#include <cstdint>
using i16=int16_t;
using i32=int32_t;
using u32=uint32_t;
using f32=float;
using b32=bool;
using usize=size_t;
#define ARTS_SIZE(x) (sizeof(x)/sizeof((x)[0]))
#define ArAssert(c,...) assert(c)
int warnings=0, draws=0;
void Warningf(const char*,...) {++warnings;}
f32 sample=0;
f32 frand(){++draws; return sample;}
struct Vector3 {
    f32 x=0,y=0,z=0;
    Vector3 operator-(const Vector3& o) const {return {x-o.x,y-o.y,z-o.z};}
    Vector3 operator-() const {return {-x,-y,-z};}
};
struct aiPath;
struct aiIntersection {
    i16 NumSourcePaths=0,NumSinkPaths=0;
    i32* PathIds=nullptr;
    aiPath* Path(i32);
};
struct aiPath {
    i16 NumLanes=3,VertexCount=4,Id=0;
    i32 EdgeIndex=0;
    bool IsBlocked=false,HasBridge=false;
    aiIntersection* Sink=nullptr;
    aiPath* OncomingPath=nullptr;
    Vector3 lane[16]{}, xdir[4]{}, zdir[4]{}, center[4]{};
    Vector3 *LaneVertices=lane,*CenterVerts=center,*VertXDirs=xdir,*VertZDirs=zdir;
};
struct aiRailSet {
    aiPath* CurLink=nullptr;
    aiPath* NextLink=nullptr;
    i16 CurLane=0, NextLane=-1;
    i32 SolveTurnType(aiPath*,aiPath*);
};
struct aiMap {
    aiPath** Paths=nullptr;
    i16 NumPaths=0,CopCount=0,CopPaths[6]{};
    i32 GoodRoadForCopStartPos(i32);
    b32 ChooseNextLaneLink(aiRailSet*);
    b32 ChooseNextRandomLink(aiRailSet*);
    i32 ChooseNextLeftStraightLink(aiRailSet*);
    i32 ChooseNextRightStraightLink(aiRailSet*);
    i32 ChooseNextStraightLink(aiRailSet*);
    i32 ChooseNextFreewayLink(aiRailSet*);
    i32 ChooseNextRightStraightFreewayLink(aiRailSet*);
} AIMAP;
aiPath* aiIntersection::Path(i32 i) {
    assert(i>=0 && i<NumSourcePaths+NumSinkPaths);
    assert(PathIds[i]>=0 && PathIds[i]<AIMAP.NumPaths);
    return AIMAP.Paths[PathIds[i]];
}
struct Crossroads {
    aiRailSet rail;
    aiPath roads[24];
    aiPath* table[24];
    i32 slots[24];
    aiIntersection junction, exit;
    Crossroads(int count=4){
        AIMAP.Paths=table;
        AIMAP.NumPaths=count;
        for (int i=0;i<count;++i) {
            slots[i]=i;
            table[i]=&roads[i];
            roads[i].Id=i;
            roads[i].Sink=&exit;
        }
        junction.NumSourcePaths=1;
        junction.NumSinkPaths=count-1;
        junction.PathIds=slots;
        roads[0].Sink=&junction;
        roads[0].xdir[2]={1,0,0};
        roads[0].zdir[2]={0,0,1};
        rail.CurLink=&roads[0];
    }
    void check(int lane, int id, int nextLane, f32 rng=0){
        sample=rng; rail.CurLane=lane;
        assert(AIMAP.ChooseNextLaneLink(&rail));
        assert(rail.NextLink==&roads[id] && rail.NextLane==nextLane);
    }
};
"""

CHECKS = r"""
int main(){
    {
        Crossroads c;
        auto& roads=c.roads;
        roads[0].NumLanes=2;
        roads[2].NumLanes=2;
        // Scan from the incoming edge, wrapping left through slot 3.
        roads[2].lane[1].x=-2.0f;
        c.check(0,3,0,0.75f);
        roads[2].lane[1].x=-1.99f;
        c.check(0,2,0,0.5f);
        c.check(0,3,0,0.49f);
        roads[2].lane[5].x=0;
        c.check(1,1,2,0.99f);
        roads[2].lane[5].x=-0.001f;
        c.check(1,2,1,0.99f);
        assert(draws==5);
        roads[1].IsBlocked=true;
        roads[3].HasBridge=true;
        c.check(0,2,0);
        c.check(1,2,1);
        roads[0].OncomingPath=&roads[2];
        assert(!AIMAP.ChooseNextLaneLink(&c.rail) && !c.rail.NextLink && c.rail.NextLane==0);
        assert(draws==7 && warnings==1);
        roads[0].OncomingPath=nullptr;
        roads[2].Sink=&c.junction;
        c.rail.CurLane=0;
        assert(!AIMAP.ChooseNextLaneLink(&c.rail) && warnings==2);
    }
    {
        Crossroads c(22);
        // More qualifying exits than the old eight-pointer scratch array.
        for (int i=1;i<22;++i) c.roads[i].lane[9].x=22-i;
        c.check(1,21,1);
        c.roads[15].lane[9].x=-1;
        c.check(1,15,1);
        c.roads[15].IsBlocked=true;
        c.roads[21].HasBridge=true;
        c.slots[20]=9990;
        c.slots[19]=-1;
        c.slots[18]=22;
        c.table[17]=nullptr;
        c.check(1,16,1);
        for (int i=1;i<22;++i) c.roads[i].NumLanes=2;
        c.check(1,1,0);
        c.junction.NumSinkPaths=0;
        assert(!AIMAP.ChooseNextLaneLink(&c.rail));
        assert(draws==7);
    }
    {
        Crossroads c;
        c.roads[0].NumLanes=4;
        c.roads[1].NumLanes=2;
        c.roads[2].NumLanes=4;
        c.roads[2].HasBridge=true;
        c.check(1,2,1);
        c.check(0,2,0);
        c.check(3,1,1,0.49f);
        c.check(3,2,3,0.5f);
        c.roads[2].NumLanes=2;
        c.check(0,3,0);
        c.check(1,3,1);
        c.check(3,1,1,0.8f);
        assert(draws==12);
    }
    {
        Crossroads c(2);
        c.roads[0].NumLanes=1;
        auto& next=c.roads[1];
        next.center[2]={-10,0,-1};
        c.check(0,1,2);
        next.center[2]={10,0,-1};
        c.check(0,1,0);
        // SolveTurnType uses rail links even when callers pass other arguments.
        for (int i=-1500;i<=1500;++i) {
            const float angle=float(i)*0.001f + 0.0001f;
            next.center[2]={-std::sin(angle),0,-std::cos(angle)};
            int expected=angle>0.5f ? 0 : angle < -0.5f ? 1 : 3;
            assert(c.rail.SolveTurnType(nullptr,nullptr)==expected);
        }
        next.VertexCount=2;
        assert(c.rail.SolveTurnType(nullptr,nullptr)==3);
        c.roads[0].NumLanes=3;
        c.rail.CurLane=1;
        c.roads[0].EdgeIndex=2;
        assert(!AIMAP.ChooseNextStraightLink(&c.rail));
        c.rail.CurLane=-1;
        assert(!AIMAP.ChooseNextFreewayLink(&c.rail));
        assert(!AIMAP.ChooseNextRightStraightLink(nullptr));
    }
    AIMAP.CopCount=0;
    assert(AIMAP.GoodRoadForCopStartPos(0));
    for (int i=0;i<6;++i) AIMAP.CopPaths[i]=i*3;
    AIMAP.CopCount=6;
    assert(!AIMAP.GoodRoadForCopStartPos(0) && !AIMAP.GoodRoadForCopStartPos(15));
    AIMAP.CopCount=99;
    assert(AIMAP.GoodRoadForCopStartPos(16));
}
"""


if __name__ == "__main__":
    unittest.main()
