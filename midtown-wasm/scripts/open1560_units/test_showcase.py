"""Low-memory 32-bit host tests for launcher menu setup and credits wrapping."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import controls, interface, menus, showcase
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import controls, interface, menus, showcase
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "showcase"


class ShowcaseTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaisesRegex(ValueError, "layout"):
            showcase.PORTS["mmui/about.h"][1]("")
        with self.assertRaisesRegex(ValueError, "assembly"):
            showcase.generate("")

    @unittest.skipUnless((CODE / "game.asm").exists() and shutil.which("c++"), "requires pinned sources and C++")
    def test_menus(self):
        assembly = (CODE / "game.asm").read_bytes().decode("utf-8")
        source = showcase.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            ports = {**showcase.PORTS, "mmwidget/menu.h": menus.PORTS["mmwidget/menu.h"],
                     "mmwidget/label.h": controls.PORTS["mmwidget/label.h"],
                     "mmwidget/manager.h": interface.PORTS["mmwidget/manager.h"],
                     "mmwidget/wstore.h": interface.PORTS["mmwidget/wstore.h"]}
            for name, (digest, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = stage / name
                private = target.with_suffix(".private")
                with private.open("x") as fp:
                    fp.write(transform(raw.decode("utf-8")))
                private.replace(target)
            (stage / "compat.h").write_text('#undef arts_strtok\n#include "wasm_strings.h"\n')
            options = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=45)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-include", "compat.h", "-I" + temp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem")]
            pins = {
                "mmui/vshow.cpp": "16f5c413c14e7bfa440308f8d75f95eb312648f981cdd44fbb7052134ae526ec",
                "mmui/about.cpp": "adc1f501aa082e55d5ca341e5c920b3bc3469a281de765526004f5a9a5c2bbf0",
            }
            self.assertEqual(tuple(pins), showcase.SOURCES)
            for name in showcase.SOURCES:
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), pins[name])
                with (stage / name).open("xb") as fp:
                    fp.write(raw)
            (stage / "showcase.cpp").write_text(source)
            subprocess.run(compiler + ["-fsyntax-only", "showcase.cpp", *showcase.SOURCES], **options)
            strings = menus.SAVE_NAME[:menus.SAVE_NAME.index("void string::DirFileExt(")]
            test = "\n".join((
                '#include <cassert>\n#include <string>\n#include <string_view>',
                source, strings, CHECKS,
            ))
            (stage / "fixture.cpp").write_text(test)
            subprocess.run(compiler + ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections",
                                       "fixture.cpp", "-o", "checks"], **options)
            subprocess.run([str(stage / "checks")], cwd=temp, check=True, timeout=4)


CHECKS = r"""
struct SampleVehicles
{
    struct Vehicle { const char* BaseName; };
    Vehicle entries[3] {{"A"}, {"B"}, {"vehicle_longer_than_the_original_buffer"}};
    i32 NumVehicles {};
    Vehicle* GetVehicleInfo(i32 id)
    {
        assert(id >= 0 && id < NumVehicles);
        return &entries[id];
    }
};

int main()
{
    SampleVehicles cars;
    string names;
    buildShowcaseNames(names, cars);
    assert(std::strcmp(names.get(), "") == 0);
    cars.NumVehicles = 3;
    buildShowcaseNames(names, cars);
    assert(std::strcmp(names.get(), "A_show|B_show|vehicle_longer_than_the_original_buffer_show") == 0);
    for (i32 i=0; i<3; ++i)
    {
        auto current = names.SubString(i+1);
        assert(std::string(current.get()) == std::string(cars.entries[i].BaseName) + "_show");
    }
    cars.NumVehicles = 1;
    buildShowcaseNames(names, cars);
    assert(std::strcmp(names.get(), "A_show") == 0);

    assert(creditsOffset(20.f, 20.f, 300) == 0);
    assert(creditsOffset(21.5f, 20.f, 300) == 0);
    assert(creditsOffset(22.5f, 20.f, 300) == 50);
    assert(creditsOffset(28.5f, 20.f, 300) == 50);
    assert(creditsOffset(29.5f, 20.f, 0) == 0);

    for (i32 offset=0; offset<300; ++offset)
    {
        i32 drawn = 0, calls = 0;
        copyCredits(offset,300,150,[&](i32 dst, i32 src, i32 height) {
            assert(dst == drawn);
            assert(src == (offset + drawn) % 300);
            assert(src + height <= 300 && height > 0);
            drawn += height;
            ++calls;
        });
        assert(drawn == 150 && calls == (offset <= 150 ? 1 : 2));
    }
    copyCredits(0,0,150,[](i32,i32,i32) { assert(false); });
}
"""


if __name__ == "__main__":
    unittest.main()
