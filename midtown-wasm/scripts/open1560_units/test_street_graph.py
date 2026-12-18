"""Low-memory 32-bit host tests for street graph construction without assets."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import ai_sound, draw, effects, pedestrian, portals, rotate, startup, street_graph, views
    from .test_cells import math_source
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import ai_sound, draw, effects, pedestrian, portals, rotate, startup, street_graph, views
    from test_cells import math_source
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "street_graph"


class StreetGraphTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            street_graph.generate("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_roads(self):
        assembly = (CODE / "game.asm").read_bytes().decode("utf-8")
        source = street_graph.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            ports = {"mmcity/portal.h": portals.PORTS["mmcity/portal.h"],
                     "mmai/aipedaudiomanager.h": ai_sound.PORTS["mmai/aipedaudiomanager.h"],
                     "dyna7/gfx.h": draw.PORTS["dyna7/gfx.h"], **pedestrian.PORTS,
                     **{name: startup.PORTS[name] for name in
                        ["mmai/aiPath.h", "mmai/aiMap.h", "mmai/arraylist.h", "mmai/aiPedestrian.h"]}}
            ports["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;"))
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
            (stage / "roads.cpp").write_text(source)
            subprocess.run(compiler + ["-fsyntax-only", "roads.cpp"], **options)

            startup_source = startup.generate(assembly)
            portal_source = portals.generate(assembly)
            test = "\n".join((
                '#include <cassert>\n#include <cstdlib>\n#include <new>',
                '#define Abortf(...) std::abort()',
                source,
                math_source(assembly),
                rotate.generate(assembly),
                method(effects.generate(assembly), "void Matrix34::Rotate("),
                method(views.generate(assembly), "f32 Vector3::InvMag()"),
                method((CODE / "vector7/vector3.cpp").read_text(), "void Vector3::Dot3x3("),
                method(portal_source, "asPortalEdge::~asPortalEdge("),
                method(portal_source, "asPortalCell::~asPortalCell("),
                startup_source[startup_source.index("CArrayList::CArrayList("):startup_source.index("i32 aiMap::FindRoad(")],
                startup_source[startup_source.index("aiPath::aiPath("):startup_source.index("void aiPath::Reset(")],
                startup_source[startup_source.index("void aiPath::AllwaysStop("):startup_source.index("void aiMap::AllwaysGreen(")],
                startup_source[startup_source.index("aiIntersection::aiIntersection("):startup_source.index("aiIntersection::~aiIntersection(")],
                CHECKS,
            ))
            (stage / "fixture.cpp").write_text(test)
            subprocess.run(compiler + ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                                       "fixture.cpp", "-o", "checks"], **options)
            subprocess.run([str(stage / "checks")], cwd=temp, check=True, timeout=4)


CHECKS = r"""
Vector3 XAXIS{1,0,0}, YAXIS{0,1,0};

struct SampleGraph
{
    aiPath* Road;
    aiIntersection** Intersections;
    aiPath* Path(i32 id)
    {
        assert(id == 9);
        return Road;
    }
};

struct SampleVisibility
{
    i32 MaxCells = 4;
    asPortalCell cells[4] {};
    i32 calls = 0, neighbors = 0;
    f32 expected = 250;
    asPortalCell* GetCell(i32 index) { return index == 3 ? nullptr : &cells[index]; }
    i32 GetCellNeighbors(i32 index, asPortalCell** found, i32 capacity)
    {
        ++neighbors;
        assert(capacity == 80);
        if (index == 0)
        {
            found[0] = found[1] = &cells[1];
            return 2;
        }
        if (index == 2)
        {
            found[0] = &cells[1];
            found[1] = &cells[2];
            return 2;
        }
        assert(index == 1);
        found[0] = &cells[2];
        return 1;
    }
    i32 BuildVisibilityList(Vector3& pos, asPortalCell** found, i32 capacity, f32 distance)
    {
        assert(distance == expected && capacity == 300);
        assert(pos.x == 1 || pos.x == 2);
        ++calls;
        found[0] = &cells[1];
        found[1] = &cells[2];
        found[2] = &cells[1];
        return 3;
    }
};

int main()
{
    for (i16 slot = 0; slot < 6; ++slot)
    {
        const f32 threshold = (slot+1) * .25f;
        const u8 variant = slot % 2;
        f32 elapsed = threshold;
        i16 previous = -1;
        assert(pedestrianVoiceIndex(elapsed,1-variant,false,previous) == -1);
        assert(previous == -1 && elapsed == threshold);
        assert(pedestrianVoiceIndex(elapsed,variant,false,previous) == slot && previous == slot);
        assert(std::abs(elapsed - (slot < 2 ? 1.5f : threshold + .2f)) < .000001f);
        elapsed = threshold;
        const i16 repeat = slot < 4 ? slot+2 : slot-2;
        assert(pedestrianVoiceIndex(elapsed,variant,false,previous) == repeat && previous == repeat);
        elapsed = threshold;
        assert(pedestrianVoiceIndex(elapsed,variant,true,previous) == variant && previous == repeat);
    }
    i16 previous = -1;
    f32 elapsed = -.1f;
    assert(pedestrianVoiceIndex(elapsed,0,false,previous) == -1);
    elapsed = 0;
    assert(pedestrianVoiceIndex(elapsed,0,false,previous) == 0);
    elapsed = 1.51f;
    assert(pedestrianVoiceIndex(elapsed,1,true,previous) == -1);

    MathSpeed = 0;
    SampleVisibility web;
    for (i32 i = 0; i < 4; ++i) web.cells[i].CellIndex = u16(i);
    asPortalCell* visible[4]{};
    i32 views = 0;
    const auto count = visibilitySweep({10,20,30}, visible, 4, [&](Matrix34& camera, asPortalCell** result) {
        assert(camera.m3 == Vector3(10,21,30));
        if (views == 0) assert(camera.m0 == XAXIS);
        if (views == 2) assert(std::abs(camera.m0.x) < .00001f);
        result[0] = &web.cells[views % 3];
        result[1] = &web.cells[1];
        ++views;
        return 2;
    });
    // Accumulating 45-degree f32 increments leaves the eighth sum just below 2*pi.
    assert(views == 9 && count == 3);
    for (i32 i=0; i<3; ++i) assert(visible[i] == &web.cells[i]);

    aiPath road(9), other(8), untouched(7);
    // The paths, pointer arrays and intersections are borrowed test data.
    alignas(aiIntersection) unsigned char storage[2][sizeof(aiIntersection)];
    auto* a = new (storage[0]) aiIntersection(0);
    auto* b = new (storage[1]) aiIntersection(1);
    a->Pos = {1,2,3};
    b->Pos = {2,3,4};
    aiIntersection* junctions[] {a,b};
    aiPath* sources[] {&road,&other,&untouched};
    a->NumSourcePaths = 3;
    a->SourcePaths = sources;
    road.Sink = a;
    road.Source = b;
    road.IntersectionType = 0;
    other.IntersectionType = 1;
    untouched.IntersectionType = 2;
    road.AlwaysStop = other.AlwaysStop = untouched.AlwaysStop = 0;
    road.StopDestinationSources(true);
    assert(road.AlwaysStop && other.AlwaysStop && !untouched.AlwaysStop);
    road.StopDestinationSources(false);
    assert(!road.AlwaysStop && !other.AlwaysStop);

    SampleGraph graph{&road, junctions};
    road.NumSidewalks = 1;
    PtlPath street{9,1}, intersection{0,2}, second{8,1};
    PtlPath* firstRoom[] {&street};
    PtlPath* secondRoom[] {&intersection, &second};
    web.cells[1].NumPtlPaths = 1;
    web.cells[1].PtlPaths = firstRoom;
    web.cells[2].NumPtlPaths = 1;
    web.cells[2].PtlPaths = secondRoom;
    CArrayList* roads = nullptr;
    auto collect = [&](CArrayList* list, i32 id, asPortalCell** cells, i32 length) {
        assert(id == 0 || id == 1);
        appendVisibleRoads(*list, cells, length, [&](i32 value) {
            for (i32 i=0; i<list->Count; ++i) if (list->Indices[i] == value) return true;
            return false;
        });
    };
    buildApproachRoads(graph, web, roads, 250, collect);
    assert(web.neighbors == 2 && web.calls == 4);
    for (i32 i=0; i<3; ++i) assert(roads[i].Count == 1 && roads[i].Indices[0] == 9);
    assert(roads[3].Count == 0);

    web.expected = 50;
    web.calls = web.neighbors = 0;
    road.NumSidewalks = 0;
    buildApproachRoads(graph, web, roads, 50, collect);
    assert(web.calls == 5 && web.neighbors == 4 && !roads[3].Count);
    web.cells[2].NumPtlPaths = 2;
    appendVisibleRoads(roads[0],visible,3,[](i32 id) { return id == 9; });
    assert(roads[0].Count == 2 && roads[0].Indices[1] == 8);
    delete[] roads;
}
"""


if __name__ == "__main__":
    unittest.main()
