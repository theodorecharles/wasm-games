"""Round-trip synthetic roadway records through the local engine's MiniParser."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import road_info
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import road_info
    from test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "road_info"


class RoadInfoTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "road assembly"):
            road_info.generate("")
        for digest, patch in road_info.PORTS.values():
            with self.assertRaisesRegex(ValueError, "road declaration"):
                patch("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned source and C++")
    def test_parser(self):
        source = road_info.generate((CODE / "game.asm").read_text())
        self.assertEqual(source.count("MetaClass::DeclareNamedTypedField"), 33)
        self.assertEqual(source.count("roadArray<"), 6)
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            stage = Path(tmp)
            for name, (digest, patch) in road_info.PORTS.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                (stage / name).parent.mkdir(exist_ok=True)
                (stage / name).write_text(patch(raw.decode()))
            args = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wno-invalid-offsetof",
                    "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                    "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                    "-I" + tmp, "-I" + str(CODE), "-I" + str(CODE / "mmcityinfo"), "-I" + str(CODE / "data7"),
                    "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                    "-ffunction-sections", "-fdata-sections", "-x", "c++", "-"]
            options = dict(cwd=tmp, text=True, env=dict(os.environ, TMPDIR=tmp), check=True, timeout=30)
            subprocess.run(args + ["-c", "-o", "road.o"], input=source, **options)
            options_cpp = ["-Dsprintf_s(dst,...)=snprintf(dst,sizeof(dst),__VA_ARGS__)",
                           "-Dvsprintf_s(dst,...)=vsnprintf(dst,sizeof(dst),__VA_ARGS__)",
                           "-Dstrcpy_s(dst,src)=strcpy(dst,src)", "-Wl,--gc-sections", "-o", "roads"]
            subprocess.run(args + options_cpp, input=HOST + source + CHECKS, **options)
            subprocess.run([str(stage / "roads")], cwd=tmp, check=True, timeout=5)


HOST = r"""
#include <cassert>
#include <cstdlib>
#include <string>
#undef ArAssert
#define ArAssert(condition, message) assert(condition)
static int liveStrings {}, parserErrors {};
char* arts_strdup(const char* value) { ++liveStrings; return ::strdup(value); }
void arts_free(void* value) { --liveStrings; std::free(value); }
void Errorf(const char*, ...) { ++parserErrors; }
#include "data7/base.cpp"
#include "data7/metatype.cpp"
#include "data7/metaclass.cpp"
#include "data7/miniparser.cpp"
#include "vector7/vector3.cpp"
#include "mmcityinfo/infobase.cpp"
"""

CHECKS = r"""
struct RoadStream final : MiniParser
{
    RoadStream() : MiniParser("road fixture") {}
    std::string bytes;
    usize index {};
    usize eofReads {};
    i32 RawGetCh() override
    {
        if (index < bytes.size()) return bytes[index++];
        assert(++eofReads <= 1 && "MiniParser read repeatedly after EOF");
        return EndToken;
    }
    void RawPutCh(i32 c) override { bytes.push_back(char(c)); }
};

template<class T>
void roundTrip(T& input, T& output)
{
    RoadStream sink;
    auto* cls = input.GetClass();
    assert(cls == GetMetaClass<T>() && cls->GetParent() == GetMetaClass<mmInfoBase>());
    assert(cls->GetSize() == sizeof(T));
    cls->Save(&sink, &input);
    RoadStream source;
    source.bytes = sink.bytes + "\n";
    cls->Load(&source, &output);
    assert(!source.GetErrorCount() && !sink.GetErrorCount());
}

void checkLists()
{
    mmMapData map, copy;
    char one[] = "First St";
    char two[] = "Lake Shore Drive";
    map.NewItems(3);
    map.SetItem(0, one);
    map.SetItem(2, two);
    map.SetItem(-1, one);
    assert(map.GetNumItems() == 3 && !map.GetItem(-1) && !map.GetItem(3));
    roundTrip(map, copy);
    assert(copy.GetNumItems() == 3 && !copy.GetItem(1));
    assert(!std::strcmp(one, copy.GetItem(0)) && !std::strcmp(two, copy.GetItem(2)));
    copy.SetItem(2, copy.GetItem(2) + 5);
    assert(!std::strcmp(copy.GetItem(2), "Shore Drive"));
    map.NewItems(1);
    map.SetItem(0, two);
    roundTrip(map, copy);
    assert(!std::strcmp(copy.GetItem(0), two) && !copy.GetItem(1));
    mmRoadSide side, other;
    assert(mem::bit_cast<u32>(side.Curb) == 0x3e19999a && side.Sidewalk == 5);
    side.Bldgs.NewItems(1);
    side.Bldgs.SetItem(0, one);
    side.Bldgs.Spacing = 2.75f;
    roundTrip(side, other);
    assert(other.Bldgs.NumThings == 1 && other.Bldgs.Spacing == 2.75f);
    assert(!std::strcmp(other.Bldgs.Things[0].get(), one) && !other.Trees.Things);
}

void checkStreet()
{
    mmRoadSect road, copy;
    assert(road.field88 == 10 && !std::strcmp(road.field8C.get(), "none"));
    assert(!std::strcmp(road.GetStopLightName(1), "tplttrafc") && !road.GetStopLightName(2));
    road.NumVertexs = 2;
    road.TotalVertexs = 10;
    road.NumLanes[0] = 2; road.NumLanes[1] = 1;
    road.NumSidewalks[0] = road.NumSidewalks[1] = 1;
    road.Vertexs.reset(new Vector3[10] {});
    for (i32 i = 0; i != 10; ++i) road.Vertexs[i].x = f32(i);
    road.Normals.reset(new Vector3[2] {{0,1,0}, {1,0,0}});
    road.RoomIds.reset(new u32[2] {42, 245});
    road.IntersectionType[1] = 3;
    road.StopLightPos[2] = {1,2,3}; road.StopLightPos[3] = {8,9,10};
    road.StopLightName[1] = "light";
    road.Divided = road.PedBlocked[0] = road.Blocked[1] = 1;
    roundTrip(road, copy);
    assert(copy.GetVertex(1,1,0)->x == 3 && copy.GetVertex(0,0,1)->x == 4);
    assert(copy.GetSidewalkVertex(1,0,0)->x == 7 && copy.GetSidewalkVertex(1,0,1)->x == 9);
    assert(!copy.GetVertex(-1,0,0) && !copy.GetSidewalkVertex(2,0,1) && !copy.GetNormal(2));
    assert(copy.GetNormal(1)->x == 1 && copy.RoomIds[1] == 245 && copy.GetIntersectionType(1) == 3);
    assert(copy.IsBlocked(1) && copy.IsPedBlocked(0) && copy.IsDivided() && !copy.IsAlley());
    Vector3 a,b;
    copy.GetStopLightPos(1, a, b);
    assert(a == Vector3(1,2,3) && b == Vector3(8,9,10) && !std::strcmp(copy.GetStopLightName(1), "light"));
}

int main()
{
    MetaClass::FixupClasses();
    const auto initial = liveStrings;
    {
        RoadStream number;
        number.bytes = "1234";
        assert(number.IntVal() == 1234 && number.NextToken() == 0);
        RoadStream identifier;
        identifier.bytes = "Street";
        assert(identifier.NextToken() == MiniParser::IdentToken);
        assert(!std::strcmp(identifier.GetBuffer(), "Street") && identifier.NextToken() == 0);
    }
    checkLists();
    checkStreet();
    assert(!parserErrors && liveStrings == initial);
    for (auto* cls : {&mmPropInfoMetaClass, &mmRoadSideMetaClass, &mmRoadSectMetaClass, &mmMapDataMetaClass})
    {
        void* rows = cls->Allocate(3);
        cls->Free(rows, 3);
        assert(liveStrings == initial);
    }
    {
        mmMapData map;
        RoadStream source;
        source.bytes = "mmMapData :0 { NumStreets 400000000 Street [ \"a\" ] }\n";
        map.GetClass()->Load(&source, &map);
        assert(parserErrors == 1 && !map.Street);
    }
    assert(liveStrings == initial);
}
"""
if __name__ == "__main__":
    unittest.main()
