"""Small offline graph fixtures using the pinned 32-bit portal types."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import portals
else:
    import portals

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "portals"


class PortalTests(unittest.TestCase):
    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_airport_heap_restart(self):
        source = portals.generate((CODE / "game.asm").read_text())
        # Reuse the production list, insertion, removal and city teardown.
        # The engine discards the entire arena between the two cities.
        def block(first, after):
            start = source.index(first)
            return source[start:source.index(after, start)]

        fixture = '\n'.join((
            '#include <algorithm>\n#include <cassert>\n#include <vector>',
            'struct mmRunwayLight;',
            block('std::vector<mmRunwayLight*> runwayLights;', '\n'),
            'struct mmRunwayLight { mmRunwayLight() {',
            block('runwayLights.push_back(this);', '\n'),
            '} ~mmRunwayLight() {',
            block('auto it = std::find(runwayLights.begin()', '\n}'),
            '} }; int main() { for(int race = 0; race < 3; ++race) {',
            'new mmRunwayLight(); new mmRunwayLight(); assert(runwayLights.size() == 2);',
            block('while (!runwayLights.empty())', 'delete[] heap.HeapBase;'),
            'assert(runwayLights.capacity() == 0); } }',
        ))
        with tempfile.TemporaryDirectory() as directory:
            exe = str(Path(directory) / 'restart')
            subprocess.run(['c++', '-std=c++17', '-x', 'c++', '-', '-o', exe],
                           check=True, input=fixture, text=True)
            subprocess.run([exe], check=True, timeout=5)

    def test_guards(self):
        with self.assertRaises(ValueError):
            portals.generate("")
        for path, (digest, patch) in portals.PORTS.items():
            with self.assertRaises(ValueError):
                patch("")
            if (CODE / path).exists():
                raw = (CODE / path).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                self.assertNotEqual(patch(raw.decode()), raw.decode())

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_graph(self):
        source = portals.generate((CODE / "game.asm").read_text())
        graph = source[:source.index('#include "agi/physlib.h"')]
        fade = source[source.index("void setFadeRange("):source.index("\n}\n}\n\nvoid fix_clip()") + 2]
        rows = source[source.index("struct BangerRecord"):source.index("template<class Row, class Consumer>")]
        snow = source[source.index("f32 snowFriction("):source.index("\n}\n}\n\nvoid mmCullCity::InitSnowTextures()") + 2]
        lights = source[source.index("struct LightAngles"):source.index("Rc<agiTexDef> environmentTexture")]
        SCRATCH.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            temp = Path(tmp)
            for path, (_, patch) in portals.PORTS.items():
                target = temp / path
                target.parent.mkdir(exist_ok=True)
                target.write_text(patch((CODE / path).read_text()))
            # The real standalone build uses this checked WebAssembly callback path.
            callback = (CODE / "data7/callback.h").read_bytes()
            self.assertEqual(sha256(callback).hexdigest(),
                             "d1c028ce6e6301853f010b477084fc8f9778abd5050da6ae284c1f158aabd18f")
            (temp / "data7").mkdir()
            (temp / "data7/callback.h").write_text(callback.decode().replace(
                "#else\n#    error This optimisation might not be valid",
                "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))
            source = graph + "\nf32 FadeScale {}, FadeConstant {};\n" + fade + PRELUDE + rows + snow + lights + CHECKS
            subprocess.run(["c++", "-std=c++17", "-m32", "-ffp-contract=off",
                            "-DARTS_STANDALONE", "-D__wasm__", "-DARTS_TARGET_BUILD=1560", "-include", "cstring",
                            "-include", str(CODE / "arts_pch.h"), "-I" + tmp, "-I" + str(CODE), "-I" + str(CODE / "data7"),
                            "-I" + str(Path(__file__).resolve().parents[2] / "games/midtown-madness/port"),
                            "-I" + str(ROOT / "vendor/hedley"), "-I" + str(ROOT / "vendor/mem"),
                            "-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                            "-x", "c++", "-", "-o", "check"], cwd=tmp, env=dict(os.environ, TMPDIR=tmp),
                           input=source, text=True, check=True, timeout=25)
            subprocess.run([str(temp / "check")], cwd=tmp, check=True, timeout=5)
            for bad in ("0", "-1", "256"):
                result = subprocess.run([str(temp / "check"), bad], cwd=tmp, timeout=5, capture_output=True, text=True)
                self.assertEqual(result.returncode, 1)
                self.assertIn("Invalid portal", result.stderr)


PRELUDE = r'''
#undef arts_strtok
#include "wasm_strings.h"
#include "agi/texdef.h"
#include <cmath>
#include <cstdlib>
'''


CHECKS = r'''
#include "data7/quitf.cpp"
#include <cassert>
#include <cstdio>
#include <cstdlib>
void (*Printer)(i32, const char*, std::va_list) =
    [](i32, const char* format, std::va_list args) { std::vfprintf(stderr, format, args); };

struct Bytes
{
    const u8* data;
    usize left;
    isize Read(void* out, usize n)
    {
        const auto size = std::min(left, n);
        std::memcpy(out, data, size);
        data += size;
        left -= size;
        return size;
    }
    i32 GetCh()
    {
        u8 ch;
        return Read(&ch, 1) ? i32(ch) : -1;
    }
};

void checkCityData()
{
    u8 bytes[76] {};
    FacadeRecord row {};
    bytes[0] = 9;
    bytes[2] = 5;
    char name[32];
    std::memcpy(bytes + 44, "tower", 6);
    Bytes input {bytes, 50};
    assert(readObject(input, row, name) && !std::strcmp(name, "tower"));
    assert(row.room == 9 && row.flags == 5 && !input.left);
    input = {bytes, 43};
    assert(!readObject(input, row, name));
    input = {bytes, 49};
    assert(!readObject(input, row, name));
    std::memset(bytes + 44, 'A', 32);
    input = {bytes, sizeof(bytes)};
    assert(!readObject(input, row, name));

    assert(std::fabs(snowFriction(0) - 0.75f) < 1e-6);
    assert(std::fabs(snowFriction(30) - 0.625f) < 1e-6 && snowFriction(90) == 0.5f);
    for (u32 size : {1u, 2u})
    {
        u8 source[16] {}, dest[60] {};
        agiTexLock src {nullptr, 2, 2, 8, source}, dst {nullptr, 4, 4, 15, dest};
        source[8 + size] = 33;
        source[8 + size + 1] = 42;
        snowPixel(src, dst, 1, 1, 30, 30, size);
        for (u32 r : {1u, 3u})
            for (u32 c : {1u, 3u})
            {
                assert(dest[15*r + size*c] == 33);
                assert(dest[15*r + size*c + 1] == (size == 2 ? 42 : 0));
            }
        snowPixel(src, dst, 99, 999, 10, 10, size);
        assert(dest[14] == 0 && dest[59] == 0);
    }
    LightingRow info {};
    char mismatch[] = "1,3";
    assert(!lightingRow(mismatch, 2, 3, info));
    char match[] = "2,3,0,0,1,2,3,-2.5,0.5,4,5,6,2.5,0.25,7,8,9,10,11,12,180,1,2,3,255,4,5,6\r\n";
    assert(lightingRow(match, 2, 3, info));
    assert(info.sky == 0x010203 && info.shadow == 0xFF040506 && info.fog == 180);
    assert(info.ambient == Vector3(10, 11, 12) && info.colors[1] == Vector3(4, 5, 6));
    assert(lightDirection(info.lights[0]) == Vector3(1, 0, 0));
}

int main(int argc, char** argv)
{
    checkCityData();
    setFadeRange(250);
    assert(std::fabs(FadeScale + 5.1) < 1e-5 && std::fabs(FadeConstant - 1275) < 1e-3);
    for (unsigned pass = 0; pass < 128; ++pass)
    {
        asPortalCell* cells = nullptr;
        asPortalEdge* edges = nullptr;
        auto* a = addPortalCell(cells, nullptr, 0x10001, 33);
        auto* b = addPortalCell(cells, nullptr, 2, 44);
        auto* c = addPortalCell(cells, nullptr, 3, 55);
        if (argc > 1) addPortalEdge(edges, a, b, std::atoi(argv[1]));
        assert(cells == c && c->Next == b && b->Next == a && !a->Next);
        assert(a->VisitTag == 33 && b->VisitTag == 44 && c->VisitTag == 55);
        assert(a->CellIndex == 1 && !a->NumPtlPaths && !a->PtlPaths && !a->UseEdgeSorting());
        auto* ab = addPortalEdge(edges, a, b, 4);
        auto* bc = addPortalEdge(edges, b, c, 5);
        auto* cc = addPortalEdge(edges, c, c, 4);
        assert(edges == cc && cc->Next == bc && bc->Next == ab && !ab->Next);
        assert(ab->IsEnabled() && !ab->IsOpenArea() && !ab->Groups && !ab->Texture);
        assert(a->Edges->Edge == ab && !a->Edges->Next);
        assert(b->Edges->Edge == bc && b->Edges->Next->Edge == ab && !b->Edges->Next->Next);
        assert(c->Edges->Edge == cc && c->Edges->Next->Edge == bc && !c->Edges->Next->Next);
        assert(bc->NumEdges == 5 && bc->Cell1 == b && bc->Cell2 == c && ab->NumEdges == 4);
        for (i32 i = 0; i < bc->NumEdges; ++i) bc->Edges[i] = {f32(i), 1, 2};
        if (pass & 1)
        {
            delete c;
            assert(bc->Cell1 == b && !bc->Cell2 && bc->Edges[4].x == 4);
            delete a;
            assert(!ab->Cell1 && ab->Cell2 == b);
            delete b;
        }
        else
        {
            delete b;
            assert(!bc->Cell1 && bc->Cell2 == c && ab->Cell1 == a && !ab->Cell2);
            delete a;
            delete c;
        }
    }
}
'''


if __name__ == "__main__":
    unittest.main()
