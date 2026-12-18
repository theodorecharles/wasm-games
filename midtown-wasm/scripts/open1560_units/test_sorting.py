"""In-memory checks for Open1560 texture sheets and draw batch transitions."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import sorting, textures
else:
    import sorting
    import textures

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"
SCRATCH = TEST_ROOT / "sorting"


class SortingTests(unittest.TestCase):
    def test_source_guard(self):
        with self.assertRaisesRegex(ValueError, "sorting source"):
            sorting.generate("?Load@agiTexSheet@@QAEXPAD@Z PROC PUBLIC")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_sheet_and_batches(self):
        source = (CODE / "game.asm").read_text()
        cpp = sorting.generate(source)
        # Include the actual name allocator and the texture pool unit's matching
        # Kill method. The only backing stream is our in-memory fixture.
        pool = textures.generate(source)
        start = pool.index("void agiTexSheet::Kill()")
        cpp += pool[start:pool.index("\n}", start) + 2] + "\n"
        string = (CODE / "core/string.cpp").read_text()
        start = string.index("ARTS_NOINLINE char* arts_strdup")
        cpp += string[start:string.index("\n}", start) + 2] + "\n"
        cpp = '#undef arts_strtok\n#include "wasm_strings.h"\n' + cpp.replace('#include "stream/stream.h"', STREAM)
        SCRATCH.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            exe = Path(tmp) / "check"
            # Match the coordinator's setupdata.h and case-comparison ports.
            (Path(tmp) / "guiddef.h").write_text('#include "platform_types.h"\n')
            subprocess.run(["c++", "-m32", "-std=c++17", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                            "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                            "-I" + tmp, "-I" + str(PORT), "-I" + str(CODE), "-I" + str(ROOT / "vendor/hedley"),
                            "-I" + str(ROOT / "vendor/mem"), "-ffunction-sections", "-fdata-sections",
                            "-Wl,--gc-sections", "-x", "c++", "-", "-o", str(exe)],
                           cwd=tmp, env=dict(os.environ, TMPDIR=tmp), input=cpp + CHECKS,
                           text=True, check=True, timeout=25)
            subprocess.run([str(exe)], cwd=tmp, check=True, timeout=5)


STREAM = r'''
#include <cassert>
#include <string>
#include <vector>
static int names, streams;
static std::vector<std::string> lines;
static std::string errors;
static bool failOpen, failSeek;

class Stream
{
    usize head {};
public:
    Stream() { ++streams; }
    ~Stream() { --streams; }
    isize Gets(char* line, isize capacity)
    {
        assert(capacity == 256);
        if (head == lines.size()) return 0;
        const auto& text = lines[head++];
        assert(text.size() < usize(capacity));
        std::memcpy(line, text.c_str(), text.size() + 1);
        return text.size();
    }
    i32 Seek(i32 offset)
    {
        assert(offset == 0);
        head = 0;
        return failSeek ? -1 : 0;
    }
};

Owner<Stream> arts_fopen(const char* path, const char* mode)
{
    assert(!std::strcmp(path, "test.tsh") && !std::strcmp(mode, "r"));
    if (failOpen) return nullptr;
    return arnew Stream;
}

void* arts_malloc(usize n) { ++names; return std::malloc(n); }
void arts_free(void* p) { assert(p && names > 0); --names; std::free(p); }
void Errorf(const char* fmt, ...)
{
    char buffer[256];
    std::va_list args;
    va_start(args, fmt);
    std::vsnprintf(buffer, sizeof(buffer), fmt, args);
    va_end(args);
    errors += buffer;
}
struct SheetFailure {};
[[noreturn]] void Quitf(const char*, ...) { throw SheetFailure {}; }
'''


CHECKS = r'''
agiRendState agiCurState {};
i32 agiTexSorter::TotalTris {};
dxiRendererInfo_t dxiInfo[16] {};
i32 dxiRendererChoice = 2;

void testSheet()
{
    char csv[] = ",,last";
    assert(!std::strcmp(mystrtok(csv, ","), ""));
    assert(!std::strcmp(mystrtok(nullptr, ","), ""));
    assert(!std::strcmp(mystrtok(nullptr, ","), "last"));
    assert(!mystrtok(nullptr, ",") && !mystrtok(nullptr, ","));
    agiTexSheet sheet {};
    assert(!sheet.Lookup(nullptr) && !sheet.GetVariationCount("missing"));
    sheet.Load("test.tsh");
    assert(!sheet.GetPropCount() && !streams);
    const char flags[] = "wglstknduvcUVe";
    int bit = 0;
    for (char flag : flags)
    {
        if (!flag) continue;
        lines = {"heading\n", std::string("test,,-1,258,3,") + flag + ",,,65537,-1,ffffffff\r\n"};
        sheet.Load("test.tsh");
        const auto* p = sheet.Lookup("test");
        assert(p && p->Flags == (0x40000000u | (1u << bit++)));
        assert(p->High == 255 && p->Medium == 2 && p->Width == 1 && p->Height == 65535);
        assert(p->Color == 0x7fffffffu);
        sheet.Kill();
    }
    assert(bit == 14 && !names && !streams);
    lines = {"heading\r\n", "zeta,,0,1,2,g,,MISSING,64,32,ff00cc\r\n",
             "aBc,abcd,1,2,3,UVcdegklnstuvw,NightName,BetA,1024,512,008899AA\n",
             "BETA,,4,5,6,,betaDark,,64,32,0"};
    sheet.Load("test.tsh");
    assert(sheet.GetPropCount() == 3 && names == 7 && !streams && errors.empty());
    assert(sheet.GetVariationCount("abc") == 2 && sheet.GetVariationCount("zeta") == 1);
    auto* a = sheet.Lookup("Abc");
    assert(a && !std::strcmp(a->Name, "ABC") && !std::strcmp(a->Palette, "abc"));
    assert(a->Flags == 0x40003fffu && a->Width == 1024 && a->Height == 512 && a->Color == 0x008899aau);
    assert(a->High == 1 && a->Medium == 2 && a->Low == 3);
    assert(!std::strcmp(a->Sibling, "BETA") && !std::strcmp(a->AlternateName, "NIGHTNAME"));
    assert(!std::strcmp(sheet.RemapName("abc", 1), "BETA"));
    assert(sheet.Lookup("abc", 99) == sheet.Lookup("beta") && sheet.Lookup("abc", -1) == sheet.Lookup("beta"));
    assert(!sheet.Lookup("zeta", 1) && !std::strcmp(sheet.RemapName("absent", 1), "absent"));
    sheet.SetUseAlternate(true);
    char* old = sheet.RemapName("abc", 1);
    assert(!std::strcmp(old, "BETADARK") && !std::strcmp(sheet.RemapName("ABC", 0), "NIGHTNAME"));
    lines = {"heading\n", "broken\n", "zz,,1,2,3,xu,,,1,2,ff\n", "aaa,,0,0,0"};
    sheet.Load("test.tsh");
    assert(sheet.GetPropCount() == 5 && names == 9 && !streams);
    assert(errors == "Row 2 of 'test.tsh': Incomplete texture recordRow 3 of 'test.tsh': Unknown flag 'x'");
    assert(sheet.RemapName("abc", 1) == old && sheet.Lookup("zz")->Flags == 0x40000100u);
    assert(sheet.Lookup("aaa")->Width == 0 && !sheet.Lookup("aaa")->Palette[0]);
    assert(sheet.Lookup("zeta")->Color == 0xff00ccu);
    for (bool* failure : {&failOpen, &failSeek})
    {
        *failure = true;
        try { sheet.Load("test.tsh"); assert(false); }
        catch (const SheetFailure&) {}
        *failure = false;
        assert(!streams && sheet.GetPropCount() == 5 && sheet.RemapName("abc", 1) == old);
    }
    sheet.Kill();
    sheet.Kill();
    assert(!sheet.GetPropCount() && !names && !sheet.Lookup("abc"));
    lines = {"heading\n", "cycle,,0,1,2,,,cycle\n"};
    sheet.Load("test.tsh");
    assert(!sheet.Lookup("cycle", 0x7fffffff) && sheet.GetVariationCount("cycle") == 0);
    sheet.Kill();
    assert(!names && !streams);
}

struct Batch
{
    agiTexDef* Textures[2];
    agiScreenVtx* Verts;
    agiScreenVtx2* Verts2;
    u16* Indices;
    i32 BaseIndex, VertCount, IndexCount, MultiTex;
};

struct Probe
{
    Batch& batch;
    agiRendState observed {};
    i32 calls {};
    void Mesh(agiVtxType type, agiVtx* verts, i32 count, u16* indices, i32 num)
    {
        assert(!batch.MultiTex && type == agiVtxType::Screen && verts == reinterpret_cast<agiVtx*>(batch.Verts));
        record(count, indices, num);
    }
    void Mesh2(agiScreenVtx2* verts, i32 count, u16* indices, i32 num)
    {
        assert(batch.MultiTex && verts == batch.Verts2);
        record(count, indices, num);
    }
    void record(i32 count, u16* indices, i32 num)
    {
        assert(count == 3 && num == batch.IndexCount && batch.BaseIndex == 2 && indices == batch.Indices);
        observed = agiCurState;
        ++calls;
    }
};

void testDraw()
{
    using T = agiTexSorter;
    assert(T::MaxOpaqueSetCount == 64 && T::MaxAlphaSetCount == 32 && T::MaxVertsPerSet == 128);
    assert(T::MaxIndicesPerSet == 384 && T::InitialZMode == 1 && EnableTexSorting == 1);
    agiScreenVtx verts[3] {};
    agiScreenVtx2 verts2[3] {};
    u16 indices[1500] = {0, 1, 2};
    // Only pointer equality is used in the state snapshots.
    auto* first = reinterpret_cast<agiTexDef*>(verts);
    auto* second = reinterpret_cast<agiTexDef*>(verts2);
    int draws = 0;
    for (bool additive : {false, true})
    for (bool multi : {false, true})
    for (bool depth : {false, true})
    for (u32 flags : {0u, 2u, 4u, 0x40u, 0x80u, 0xc6u})
    {
        Batch b {{first, second}, verts, verts2, indices, 2, 3, 3, multi};
        Probe probe {b};
        auto& state = agiCurState;
        state = {};
        state.SetZWrite(true);
        state.SetZEnable(true);
        state.SetFogMode(agiFogMode::Vertex);
        state.SetBlendSet(agiBlendSet::SrcAlpha_One);
        state.SetDrawMode(depth ? agiDrawDepth : agiDrawTextured);
        state.SetTexEnv(agiTexEnv::Modulate);
        GetRendererInfo().AdditiveBlending = additive;
        submitTexture(b, probe, flags);
        assert(probe.calls == 1 && b.BaseIndex == 0 && b.VertCount == 0 && b.IndexCount == 0);
        assert(state.GetBlendSet() == agiBlendSet::SrcAlpha_InvSrcAlpha && state.GetTexEnv() == agiTexEnv::Modulate);
        assert(state.GetFogMode() == agiFogMode::Vertex && !state.GetAlphaEnable() && state.GetZWrite());
        assert(state.GetZEnable() == !depth && !state.GetTexture2());
        auto& seen = probe.observed;
        const bool glow = !depth && (flags & agiTexProp::AlphaGlow);
        assert(seen.GetTexture() == (depth ? nullptr : first));
        assert(seen.GetTexture2() == (multi && !(flags & 0x80u) ? second : nullptr));
        assert(seen.GetAlphaEnable() == (depth || glow) && seen.GetZWrite() == !(depth || glow));
        assert(seen.GetFogMode() == (glow ? agiFogMode::None : agiFogMode::Vertex));
        assert(seen.GetBlendSet() == (depth || (glow && additive) ? agiBlendSet::One_One :
            !glow && (flags & 4) ? agiBlendSet::SrcAlpha_InvSrcAlpha : agiBlendSet::SrcAlpha_One));
        assert(seen.GetTexEnv() == (!depth && flags == 0x40u ? agiTexEnv::Replace : agiTexEnv::Modulate));
        ++draws;
        assert(T::TotalTris == draws && T::GeometryCalls == draws);
    }
    // This count distinguishes the supplied coefficient from division by
    // three. Check the original wrapping 32-bit totals in a long session.
    Batch b {{nullptr, nullptr}, verts, verts2, indices, 2, 3, 1500, 0};
    Probe probe {b};
    agiCurState.SetDrawMode(agiDrawSolid);
    T::TotalTris = T::GeometryCalls = std::numeric_limits<i32>::max();
    submitTexture(b, probe, 0);
    assert(!probe.observed.GetTexture() && T::GeometryCalls == std::numeric_limits<i32>::min());
    assert(T::TotalTris == std::numeric_limits<i32>::min() + 500);
}

int main()
{
    testSheet();
    testDraw();
}
'''


if __name__ == "__main__":
    unittest.main()
