"""Synthetic 32-bit cache, relocation and lookup probes for Open1560 bounds."""

import os
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import math_source

if __package__:
    from . import bound_loader, physics, views, cells, rotate
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import bound_loader
    import cells
    import rotate
    import physics
    import views
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "bound_loader"


def method(source, signature):
    start = source.index(signature)
    return source[start:source.index("\n}", start) + 2] + "\n"


class LoaderTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "bound loader assembly"):
            bound_loader.generate("")

    @unittest.skipUnless((CODE / "game.asm").is_file(), "requires the pinned Open1560 source")
    def test_cache(self):
        assembly = (CODE / "game.asm").read_text()
        original = bound_loader.generate(assembly)
        deps = physics.generate(assembly)
        source = original.replace("void mmBoundTemplate::DoPageIn()", PROBES +
                                  "\nvoid mmBoundTemplate::DoPageIn()")
        # Record just the pager read and cache boundaries. Real page decoding,
        # field assignments, callback, ownership wrapper and types are used.
        source = source.replace("PagerInfo.Read(", "readPage(PagerInfo, ").replace("CACHE.", "arena.")
        source += deps[deps.index("i32 mmBoundTemplate::MaxPerBucket"):deps.index("void mmViewCS::Update()")]
        source += method(deps, "mmBoundTemplate::mmBoundTemplate()")
        lookup = method(original, "RcOwner<mmBoundTemplate> mmBoundTemplate::GetBoundTemplate(")
        source += lookup.replace("mmBoundTemplates.", "registry.").replace(
            "mmBoundTemplate", "Item").replace("Name.get()", "Name.c_str()").replace(
            "Ptr<Item>", "std::unique_ptr<Item>")
        source += "\n" + math_source(assembly) + rotate.generate(assembly)
        numeric = cells.generate(assembly)
        source += method(numeric, "double cellDot(") + method(numeric, "f32 sqrtf_faster(")
        source += method(numeric, "f32 Vector3::Mag()")
        projection = views.generate(assembly)
        source += method(projection, "f32 Vector3::InvMag()")
        source += method(projection, "void GetBoundInfo(")
        source += projection[projection.index("f32 QuadCoplanarTolerance ="):projection.index("namespace {\nbool renderable(")]
        source += method((CODE / "mmdyna/bndtmpl2.cpp").read_text(), "void mmBoundTemplate::ComputeBounds(")
        source += "Vector3* mmBoundTemplate::VertPtr {};\n"
        source = source.replace('Warningf("mmBoundTemplate::ComputeEdgeNormals', 'assert(false && "mmBoundTemplate::ComputeEdgeNormals')
        source += "b32 DevelopmentMode {true};\n"
        polygon = (CODE / "mmdyna/poly.cpp").read_text()
        source += polygon[polygon.index("f32 mmPolygon::CheckCellXSide"):] + "\n"
        source = source.replace("Abortf(", "assert(false && ").replace("Errorf(", "std::fprintf(stderr, ")
        source = source.replace("Displayf(", "std::fprintf(stderr, ")
        source += CHECKS
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            tmp = Path(tmp)
            (tmp / "mmdyna").mkdir()
            header = (CODE / "mmdyna/bndtmpl.h").read_text()
            self.assertEqual(header.count("private:"), 1)
            (tmp / "mmdyna/bndtmpl.h").write_text(header.replace("private:", "private:\n    friend struct PageProbe;"))
            (tmp / "agi").mkdir()
            (tmp / "agi/dlptmpl.h").write_text(views.PORTS["agi/dlptmpl.h"][1](
                (CODE / "agi/dlptmpl.h").read_text()))
            (tmp / "mmdyna/poly.h").write_text((CODE / "mmdyna/poly.h").read_text().replace(
                "class mmPolygon\n{", "class mmPolygon\n{\n    friend class mmBoundTemplate;"))
            compiler = ["c++", "-m32", "-std=c++17", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                        "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I.", "-I" + str(CODE), "-I" + str(CODE / "agi"), "-I" + str(CODE / "mmdyna"), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem"), "-ffunction-sections", "-Wl,--gc-sections",
                        "-x", "c++", "-"]
            for body, options in ((original, ["-fsyntax-only"]), (source, ["-o", "test"])):
                subprocess.run(compiler + options, cwd=tmp, input=body, env=dict(os.environ, TMPDIR=str(tmp)),
                               text=True, check=True, timeout=30)
            subprocess.run([str(tmp / "test")], cwd=tmp, check=True, timeout=5)


PROBES = r'''
#include <cassert>
#include <map>
#include <memory>
#include <new>
std::vector<u8> blob;
struct PageProbe {
    static void grid(mmBoundTemplate& t, int x, int z) {
        t.DoMakeTable(x, 1, z);
    }
    static void load(mmBoundTemplate& t) {
        t.PageState = 1;
        t.PagerInfo.Size = blob.size();
        t.DoPageIn();
    }
};
void readPage(const PagerInfo_t& info, void* data, u32 offset, u32 size)
{
    assert(offset == 16 && size == 0 && info.Size == blob.size());
    std::memcpy(data, blob.data() + offset, info.Size - offset);
}
struct TestArena {
    alignas(8) u8 bytes[4096];
    DataCacheCallback callback {};
    void* context {};
    u32 total = 0, used = 0;
    bool locked = false, reject = false;
    int calls = 0;
    bool BeginObject(i32* handle, DataCacheCallback cb, void* ctx, u32 maxSize) {
        ++calls;
        assert(!locked && maxSize < sizeof(bytes) / 2);
        if (reject) return false;
        total = maxSize;
        used = 0;
        locked = true;
        callback = cb;
        context = ctx;
        *handle = 17;
        std::memset(bytes, 0xcd, sizeof(bytes));
        return true;
    }
    void* Allocate(i32 handle, u32 count) {
        assert(locked && handle == 17 && used + count <= total);
        if (!count) return nullptr;
        u8* address = bytes + used;
        used += (count + 7u) & ~7u;
        return address;
    }
    void EndObject(i32 handle) {
        assert(locked && handle == 17 && used == total);
        locked = false;
    }
} arena;
struct Item {
    std::string Name;
    i32 references = 0;
    static inline int destroyed = 0, loads = 0;
    static RcOwner<Item> GetBoundTemplate(const char*,const char*,Vector3*,i32,i32,i32,i32,i32);
    bool Load(char* name, char*, Vector3*, i32 resident, i32 x, i32 y, i32 z, i32 zero, i32 edges) {
        ++loads;
        assert(resident == 7 && x == 8 && y == 9 && z == 10 && !zero && edges == 11);
        return std::strcmp(name, "missing") != 0;
    }
    void AddRef() { ++references; }
    void Release() { if (--references == 0) delete this; }
    ~Item() { ++destroyed; }
};
struct Registry {
    std::map<std::string,Item*> items;
    void* Access(const char* key) {
        const auto p = items.find(key);
        return p == items.end() ? nullptr : p->second;
    }
    void Insert(const char* key, Item* item) { assert(items.emplace(key, item).second); }
} registry;
'''


CHECKS = r'''
template <typename T>
void push(T value)
{
    const auto* bytes = reinterpret_cast<const u8*>(&value);
    blob.insert(blob.end(), bytes, bytes + sizeof(T));
}

void prepare(bool grid)
{
    blob.assign(16, 0xec);
    BoundPageHeader h {};
    h.vertices = 3;
    h.polygons = 1;
    h.hot2 = 1;
    h.edges = 1;
    h.center = {1,2,3};
    h.radius = 4;
    h.radiusSquared = 16;
    h.low = {-1,-2,-3};
    h.high = {5,6,7};
    h.cacheSize = 40 + 152 + 16 + 8 + 8 + 16 + 8 + 8 + 8;
    if (grid)
    {
        h.x = 2; h.y = h.z = 1;
        h.xScale = 0.5f; h.zScale = 1; h.heightScale = 2;
        h.bucketEntries = 3;
        h.cacheSize += 8 * 4;
    }
    push(h);
    for (i32 i = 0; i < 3; ++i) push(Vector3 {f32(i), 1, 2});
    std::vector<u8> polys(2 * sizeof(mmPolygon));
    polys[sizeof(mmPolygon)] = 63;
    blob.insert(blob.end(), polys.begin(), polys.end());
    push(Vector3 {11,12,13});
    push(u32(1)); push(u32(2));
    push(Vector3 {0,1,0}); push(-14.f);
    if (grid)
    {
        push(u32(0));
        push(u16(1)); push(u16(2));
        push(u16(0)); push(u16(0x8001)); push(u16(0x8001));
        push(u8(41)); push(u8(43));
    }
}

struct MemoryFile {
    std::vector<u8> bytes;
    u32 cursor = 0;
    i32 Size() { return i32(bytes.size()); }
    isize Write(const void* p, isize n) {
        const auto* data = static_cast<const u8*>(p);
        bytes.insert(bytes.end(), data, data + n);
        return n;
    }
    isize Read(void* p, isize n) {
        if (cursor + n > bytes.size()) return 0;
        std::memcpy(p, bytes.data() + cursor, n);
        cursor += n;
        return n;
    }
    template <typename T> T* ReadMapped(isize count) {
        T* data = reinterpret_cast<T*>(bytes.data() + cursor);
        assert(cursor % alignof(T) == 0);
        cursor += count * sizeof(T);
        assert(cursor <= bytes.size());
        return data;
    }
};

void checkFile(mmBoundTemplate& bound, bool grid)
{
    alignas(mmBoundTemplate) u8 storage[sizeof(mmBoundTemplate)];
    auto& restored = *new (storage) mmBoundTemplate();
    mmBoundTemplate::NumIndexs = grid ? 3 : 0;
    const Vector3 offset {0, 2, -1};
    MemoryFile file;
    assert(writeBound(bound, file, offset));
    assert(file.bytes.size() == blob.size());
    assert(std::memcmp(file.bytes.data() + 16, blob.data() + 16, blob.size() - 16) == 0);
    assert(!readBound(restored, file, {0.001f, 2, -1}));
    file.cursor = 0;
    assert(readBound(restored, file, {0.000999f, 2, -1}));
    assert(file.cursor == file.bytes.size());
    assert(restored.Verts[1] == bound.Verts[1] && restored.Polygons[1].RoomId == 63);
    assert(restored.HotVerts[0] == bound.HotVerts[0]);
    assert(restored.EdgePlaneDs[0] == -14 && !restored.field_70[1] && !restored.field_74[1]);
    if (grid) assert(restored.FixedHeights[1] == 43 && restored.RowBuckets[2] == 0x8001);
    else assert(!restored.RowOffsets && !restored.FixedHeights);
    delete[] restored.field_70;
    delete[] restored.field_74;
    file.cursor = 0;
    file.bytes[0] ^= 1;
    assert(!readBound(restored, file, offset));
    file.cursor = 0;
    file.bytes[0] ^= 1;
    const i32 extra = 11;
    std::memcpy(file.bytes.data() + 16 + offsetof(BoundPageHeader, hot1), &extra, sizeof(extra));
    assert(readBound(restored, file, offset));
    assert(!restored.NumHotVerts1 && restored.NumHotVerts2 == 1);
    delete[] restored.field_70;
    delete[] restored.field_74;
    file.cursor = 0;
    file.bytes.pop_back();
    assert(!readBound(restored, file, offset));
}

void checkGeometry()
{
    alignas(mmBoundTemplate) u8 storage[sizeof(mmBoundTemplate)];
    auto& b = *new (storage) mmBoundTemplate();
    Vector3 points[] {{-1,0,-2}, {1,0,2}};
    buildBox(b, 2, points);
    assert(b.NumVerts == 8 && b.NumPolys == 6 && b.NumEdges == 12);
    assert(b.BBMin == Vector3(-1,-0.1f,-2) && b.BBMax == Vector3(1,0.1f,2));
    const Vector3 normals[] {{0,1,0}, {1,0,0}, {0,0,1}, {-1,0,0}, {0,0,-1}, {0,-1,0}};
    for (i32 i = 1; i <= 6; ++i)
    {
        const auto& p = b.Polygons[i];
        assert(p.IsQuad() && p.PlaneD < 0 && (p.PlaneN ^ normals[i - 1]) > 0.99999f);
        for (i32 j = 0; j < 4; ++j)
            assert(p.PlaneEdges[j].z < 0);
    }
    for (i32 i = 0; i < 12; ++i)
    {
        assert(std::fabs(b.EdgePlaneDs[i] - std::sqrt(0.5f)) < 1e-5f);
        assert((b.EdgePlaneNs[i] ^ b.Verts[b.EdgeVerts1[i]]) > 0);
        assert((b.EdgePlaneNs[i] ^ b.Verts[b.EdgeVerts2[i]]) > 0);
    }
    auto checkGrid = [&](bool sparse) {
        const int nx = 13, nz = 9;
        boundBucketCounts.assign(nx * nz, 0);
        PageProbe::grid(b, nx, nz);
        assert(!b.ConstructionTable && !boundOverflow && b.HeightScale > 0);
        int count = 1, empty = 0;
        for (int row = 0; row < nz; ++row)
        {
            assert(b.RowOffsets[row] == u32(count - 1));
            for (int col = 0; col < nx; ++col)
            {
                const int cell = row * nx + col;
                const u32 start = b.BucketOffsets[cell];
                if (!start)
                {
                    assert(sparse && !b.FixedHeights[cell] && !boundBucketCounts[cell]);
                    ++empty;
                    continue;
                }
                assert(count == int(b.RowOffsets[row] + start));
                int mask = 0, entries = 0;
                for (;;)
                {
                    assert(count < b.NumIndexs);
                    const u16 slot = b.RowBuckets[count++];
                    const int id = slot & 0x7fff;
                    assert(id > 0 && id <= b.NumPolys && !(mask & (1 << id)));
                    mask |= 1 << id;
                    ++entries;
                    if (slot & 0x8000) break;
                }
                assert(entries == boundBucketCounts[cell]);
                if (!sparse)
                {
                    assert((mask & 0x42) == 0x42);
                    assert(b.FixedHeights[cell] == 255);
                    assert(double(b.HeightScale) * b.FixedHeights[cell] <= 0.1f);
                }
            }
        }
        assert(count == b.NumIndexs && sparse == (empty > 0));
    };
    checkGrid(false);
    b.NumPolys = 0;
    for (i32 i = 1; i <= 6; ++i) b.Polygons[i] = mmPolygon();
    b.AddTriangle(0, 0, 1, 1, 2);
    assert(!b.NumPolys);
    b.AddQuad(0, 0, 1, 2, 5, 6);
    assert(b.NumPolys == 1 && !b.Polygons[1].IsQuad() && b.Polygons[1].RoomId == 5);
    checkGrid(true);
    delete[] b.FixedHeights;
    delete[] b.RowBuckets;
    delete[] b.BucketOffsets;
    delete[] b.RowOffsets;
    b.AddQuad(0, 1, 2, 7, 8, 9);
    assert(b.NumPolys == 3 && (b.Polygons[3].Flags & 8) && b.Polygons[3].MtlIndex == 9);
    delete[] b.Polygons;
    delete[] b.Verts;
    delete[] b.field_70;
    delete[] b.field_74;
    delete[] b.EdgeVerts1;
    delete[] b.EdgeVerts2;
    delete[] b.EdgePlaneNs;
    delete[] b.EdgePlaneDs;
}

int main()
{
    checkGeometry();
    alignas(mmBoundTemplate) u8 storage[sizeof(mmBoundTemplate)];
    auto& bound = *new (storage) mmBoundTemplate();
    for (bool grid : {true, false})
    {
        prepare(grid);
        const i32 oldBytes = BoundBytesPaged;
        PageProbe::load(bound);
        assert(bound.PageState == 2 && bound.Handle == 17 && !arena.locked);
        assert(i32(blob.size()) - 16 == BoundBytesPaged - oldBytes);
        assert(bound.Center == Vector3(1,2,3) && bound.Radius == 4 && bound.RadiusSqr == 16);
        assert(bound.BBMin == Vector3(-1,-2,-3) && bound.BBMax == Vector3(5,6,7));
        for (i32 i = 0; i < 2; ++i)
        {
            assert(bound.Verts[2] == Vector3(2,1,2) && bound.Polygons[1].RoomId == 63);
            assert(bound.HotVerts[0] == Vector3(11,12,13));
            assert(bound.EdgeVerts1[0] == 1 && bound.EdgeVerts2[0] == 2);
            assert(bound.EdgePlaneNs[0] == Vector3(0,1,0) && bound.EdgePlaneDs[0] == -14);
            assert(!bound.field_70[1] && !bound.field_74[1]);
            if (grid) {
                assert(bound.RowOffsets[0] == 0 && bound.BucketOffsets[1] == 2);
                assert(bound.RowBuckets[1] == 0x8001 && bound.FixedHeights[1] == 43);
            } else
                assert(!bound.RowOffsets && !bound.BucketOffsets && !bound.RowBuckets && !bound.FixedHeights);
            if (!i) {
                std::memcpy(arena.bytes + 2048, arena.bytes, arena.used);
                std::memset(arena.bytes, 0x79, arena.used);
                arena.callback(arena.context, 2048);
                assert(bound.PageState == 2);
            }
        }
        checkFile(bound, grid);
        arena.callback(arena.context, 0);
        assert(!bound.PageState && !bound.Verts && !bound.Polygons && !bound.HotVerts && !bound.EdgeVerts1);
        assert(!bound.EdgeVerts2 && !bound.EdgePlaneNs && !bound.EdgePlaneDs && !bound.RowOffsets);
        assert(!bound.BucketOffsets && !bound.RowBuckets && !bound.FixedHeights && !bound.field_70 && !bound.field_74);
    }
    assert(BoundsPaged == 2);
    prepare(true);
    arena.reject = true;
    PageProbe::load(bound);
    assert(!bound.PageState && !arena.locked && arena.calls == 3);
    arena.reject = false;
    blob.pop_back();
    PageProbe::load(bound);
    assert(!bound.PageState && arena.calls == 3);
    prepare(true);
    std::memset(blob.data() + 16 + offsetof(BoundPageHeader, cacheSize), 0, 4);
    PageProbe::load(bound);
    assert(!bound.PageState && arena.calls == 3);
    prepare(true);
    const i32 extra = 23;
    std::memcpy(blob.data() + 16 + offsetof(BoundPageHeader, hot1), &extra, sizeof(extra));
    PageProbe::load(bound);
    assert(bound.PageState == 2 && !bound.NumHotVerts1 && bound.NumHotVerts2 == 1);
    arena.callback(arena.context, 0);
    blob.resize(12);
    PageProbe::load(bound);
    assert(!bound.PageState && arena.calls == 4);
    {
        auto a = Item::GetBoundTemplate("city", nullptr, nullptr, 7,8,9,10,11);
        assert(a->Name == "city_(null)" && a->references == 1);
        auto b = Item::GetBoundTemplate("city", nullptr, nullptr, 7,8,9,10,11);
        assert(b.get() == a.get() && b->references == 2 && Item::loads == 1);
        auto c = Item::GetBoundTemplate("city", "wall", nullptr, 7,8,9,10,11);
        assert(c->Name == "city_wall" && c->references == 1 && Item::loads == 2);
        assert(!Item::GetBoundTemplate("missing", "wall", nullptr, 7,8,9,10,11));
        assert(Item::destroyed == 1 && registry.items.size() == 2);
    }
    assert(Item::destroyed == 3);
}
'''


if __name__ == "__main__":
    unittest.main()
