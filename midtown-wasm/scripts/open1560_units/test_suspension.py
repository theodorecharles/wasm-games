"""Offline host tests with artificial transmission inputs and indexed faces."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import manager, suspension
    from .test_render_web import CODE, PORT, ROOT, method, section, stage_headers
else:
    import manager, suspension
    from test_render_web import CODE, PORT, ROOT, method, section, stage_headers

if __package__:
    from .test_paths import TEST_ROOT
else:
    from test_paths import TEST_ROOT

SCRATCH = TEST_ROOT / "suspension"


class SuspensionTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            suspension.generate("")
        for name, (_, transform) in suspension.PORTS.items():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "declaration"):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_transmission_and_damage(self):
        assembly = (CODE / "game.asm").read_bytes().decode("utf-8")
        source = suspension.generate(assembly)
        shifts = manager.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            for name, (digest, transform) in suspension.PORTS.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = stage / name
                self.assertTrue(target.is_symlink())
                # Replace our private link itself, never write through it.
                private = target.with_suffix(".private")
                with private.open("x") as fp:
                    fp.write(transform(raw.decode("utf-8")))
                private.replace(target)
            options = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=25)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + temp, "-I" + str(PORT), "-I" + str(ROOT / "vendor/hedley"),
                        "-I" + str(ROOT / "vendor/mem")]
            (stage / "vehicle.cpp").write_text(source)
            subprocess.run(compiler + ["-fsyntax-only", "vehicle.cpp", str(CODE / "mmbangers/banger.cpp")], **options)
            # Exercise the generated method bodies on the actual field declarations.
            # Record the external clock, save and base node calls locally in this fixture.
            transmission = section((CODE / "mmcar/transmission.h").read_text(), "    mmCarSim* CarSim;", "\n};")
            damage = (stage / "mmeffects/damage.h").read_text()
            test = "\n".join((
                PRELUDE, transmission, "};",
                section(source, "namespace {\nstruct GearTableType", "// game.asm 140440-"),
                section(source, "mmTransmission::mmTransmission()", "void mmTransmission::CopyTrans()"),
                method(source, "void mmTransmission::CopyTrans()"),
                method(shifts, "i32 mmTransmission::SetCurrentGear("),
                damage[damage.index("struct mmDamage"):].replace("private:", "public:"),
                source[source.index("mmDamage::mmDamage() = default;"):],
                CHECKS,
            ))
            for call, probe in (("CarSim->Car->IsDrivingDisabled()", "CarSim->disabled"),
                                ("CarSim->Save()", "++CarSim->saved"),
                                ("Sim()->GetUpdateDelta()", "CarSim->dt"),
                                ("asNode::Update()", "++CarSim->updates"),
                                ("asNode::Reset()", "++CarSim->resets")):
                self.assertEqual(test.count(call), 1)
                test = test.replace(call, probe)
            (stage / "fixture.cpp").write_text(test)
            subprocess.run(compiler + [
                "-Dsprintf_s(dst,...)=snprintf(dst,sizeof(dst),__VA_ARGS__)",
                "-Dvsprintf_s(dst,...)=vsnprintf(dst,sizeof(dst),__VA_ARGS__)",
                "fixture.cpp", str(CODE / "data7/miniparser.cpp"), "-o", "fixture"], **options)
            subprocess.run([str(stage / "fixture")], cwd=temp, check=True, timeout=5)


PRELUDE = r"""
#include "vector7/vector3.h"
#include "data7/metadefine.h"
#include "data7/miniparser.h"
#include <algorithm>
#include <cassert>
#include <limits>
#include <memory>
#include <string>
#include <type_traits>
#undef ArAssert
#define ArAssert(condition,message) assert(condition)

// Run the original MiniParser over an in-memory character stream.
char* arts_strdup(const char* value) { return ::strdup(value); }
void arts_free(void* value) { ::free(value); }
void Errorf(const char* format, ...)
{
    va_list args;
    va_start(args, format);
    vfprintf(stderr, format, args);
    va_end(args);
    std::abort();
}

struct GearStream final : MiniParser
{
    GearStream() : MiniParser("memory") {}
    std::string bytes;
    size_t index {};
    i32 RawGetCh() override { return index < bytes.size() ? bytes[index++] : -1; }
    void RawPutCh(i32 ch) override { bytes.push_back(char(ch)); }
};

struct TextureProbe { struct { char Name[32]; } Tex; };
struct agiMeshSet
{
    Vector3* Vertices;
    u16* VertexIndices;
    u16* SurfaceIndices;
    u8* TextureIndices;
    u32 SurfaceCount;
    u32 IndicesCount;
    u8 TextureCount;
    TextureProbe*** Textures;
};

struct mmCarSim
{
    struct { f32 RPM, Throttle; } Engine {};
    f32 dt = 0.125f;
    bool disabled {};
    int updates {}, resets {}, saved {};
};

struct mmTransmission
{
    mmTransmission();
    void Init(mmCarSim*);
    i32 SetCurrentGear(i32);
    i32 Upshift();
    i32 Downshift();
    void Reset();
    void Update();
    void CopyTrans();
"""


CHECKS = r"""
int main()
{
    mmCarSim car;
    mmTransmission gear;
    assert(gear.CurrentGear == 2 && std::abs(gear.TimeInGear - 0.4f) < 1e-7 && gear.Clutch == 1);
    assert(gear.GearChanged && gear.IsAutomatic && !gear.InPark && gear.NumGears == 6);
    gear.Init(&car);
    const f32 ratios[] = {-10, 14, 10, 8, 6.5f, 4, 0, 0};
    GearStream output;
    gearTable.Save(&output, gear.GearRatios);
    assert(output.bytes.front() == '[' && output.bytes.back() == ']');
    assert(gearTable.SizeOf() == sizeof(ratios));
    for (int count : {0, 1, 2})
    {
        auto* table = static_cast<float*>(gearTable.New(count));
        GearStream input;
        input.bytes = output.bytes;
        gearTable.Load(&input, table);
        assert(std::memcmp(table, ratios, sizeof(ratios)) == 0);
        gearTable.Delete(table, count);
    }
    for (int i = 0; i < 8; ++i)
    {
        assert(gear.ManualGearRatios[i] == ratios[i]);
        assert(gear.UpshiftRPM[i] == 6000 && gear.DownshiftRPM[i] == 2000);
    }
    gear.ManualNumGears = 5;
    gear.ManualGearRatios[4] = 7;
    gear.Init(&car);
    assert(gear.ManualGearRatios[4] == 7 && gear.ManualNumGears == 5);
    assert(gear.Upshift() == 2 && gear.Downshift() == 2);
    gear.IsAutomatic = false;
    for (int i : {3, 4, 4}) assert(gear.Upshift() == i);
    for (int i : {3, 2, 1, 0, 0}) assert(gear.Downshift() == i);
    gear.CopyTrans();
    assert(gear.ManualGearRatios[4] == 6.5f && gear.ManualNumGears == 6 && car.saved == 1);
    gear.Clutch = 0;
    gear.Reset();
    assert(gear.CurrentGear == 2 && gear.TimeInGear == 0 && gear.Clutch == 1 && car.resets == 1);
    gear.IsAutomatic = true;
    gear.GearChangeDelay = 0.25f;
    gear.TimeInGear = gear.GearChangeDelay;
    gear.GearChanged = false;
    car.Engine.RPM = 6100;
    car.disabled = true;
    gear.Update();
    assert(car.updates == 0 && gear.TimeInGear == 0.25f);
    car.disabled = false;
    gear.Update();
    assert(gear.CurrentGear == 2 && car.updates == 1 && gear.TimeInGear == 0.375f);
    gear.Update();
    assert(gear.CurrentGear == 3 && gear.GearChanged && gear.TimeInGear == car.dt);
    gear.TimeInGear = 1;
    gear.Update();
    assert(gear.CurrentGear == 3);
    auto automatic = [&](i32 start, f32 rpm, f32 throttle) {
        gear.SetCurrentGear(start);
        gear.GearChanged = false;
        gear.TimeInGear = 1;
        car.Engine = {rpm, throttle};
        gear.Update();
        return gear.CurrentGear;
    };
    assert(automatic(5, 6200, 1) == 5);
    assert(automatic(2, 1990, 1) == 2);
    assert(automatic(3, 2000, 0) == 3);
    assert(automatic(3, 6000, 0) == 3);
    assert(automatic(3, 1999, 0) == 2);
    assert(automatic(3, 3000, 0.79f) == 3);
    assert(automatic(3, 3000, 0.81f) == 2);

    static_assert(!std::is_copy_constructible_v<mmDamage> && !std::is_move_constructible_v<mmDamage>);
    TextureProbe normal {{"paint"}}, damaged {{"paint_DMG"}}, trim {{"trim"}};
    TextureProbe* textures[] {nullptr, &normal, &damaged, &trim};
    TextureProbe** layers[] {textures};
    u8 indices[] {2, 1, 3, 0};
    Vector3 points[] {{1, 0, 0}, {2, 2, 2}, {0, 4, 0}, {0, 1, 3}};
    u16 remap[] {0, 1, 2, 3, 0};
    u16 faces[] {1, 2, 3, 0, 1, 2, 3, 4, 0, 1, 2, 0, 0, 1, 2, 0};
    agiMeshSet mesh {points, remap, faces, indices, 4, 16, 3, layers};
    mmDamage body, second;
    second.Init(&mesh);
    for (int repeat = 0; repeat < 8; ++repeat)
    {
        body.Init(&mesh);
        auto check = [&](u8 triangle, u8 quad) {
            assert(body.surfaces_[0] == triangle && body.surfaces_[1] == quad);
            assert(body.surfaces_[2] == 3 && body.surfaces_[3] == 0);
            assert(second.surfaces_[0] == 1 && second.surfaces_[1] == 1);
            assert(indices[0] == 2 && indices[1] == 1);
        };
        Vector3 origin {};
        body.Apply(origin, 1);
        check(1, 1);
        body.Apply(origin, 1.01f);
        check(1, 2);
        body.Apply(points[2], .01f);
        check(2, 2);
        body.Reset(false);
        check(1, 1);
        body.Reset(true);
        check(2, 2);
    }
}
"""


if __name__ == "__main__":
    unittest.main()
