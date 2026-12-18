"""Compile the supplied commentary interfaces and exercise pure cue selection."""
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from . import commentary, startup
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, section, stage_headers
else:
    import commentary, startup
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, section, stage_headers

sys.path.insert(0, str(Path(startup.__file__).resolve().parents[1]))
from open1560_math import state_layout

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class CommentaryTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            commentary.generate("")
        for _, patch in commentary.PORTS.values():
            with self.assertRaises(ValueError):
                patch("")
        with self.assertRaises(ValueError):
            commentary._switch("TOD", "", "event", 4)

    @unittest.skipUnless(ASM.is_file(), "requires the pinned checkout")
    def test_owner_coverage(self):
        source = commentary.generate(ASM.read_text())
        header = (CODE / "mmaudio/mmvoicecommentary.h").read_text()
        declarations = re.findall(r"ARTS_IMPORT (?:char\* |void )?(\w+)\(", header)
        definitions = re.findall(r"^(?:char\* |void )?mmVoiceCommentary::(\w+)\(", source, re.M)
        self.assertEqual(len(declarations), 40)
        self.assertCountEqual(definitions, declarations)
        self.assertNotIn("mmVoiceCommentary::PlayLap(", source)
        self.assertNotIn("@", source)
        update = method(source, "void mmVoiceCommentary::Update(")
        self.assertEqual(re.findall(r"dispatch\((0x\w+), &mmVoiceCommentary::Play(\w+)\)", update),
                         [("0x40", "SemiUnlocked"), ("0x08", "BusUnlocked"), ("0x04", "GTUnlocked"),
                          ("0x20", "CopCarUnlocked"), ("0x01", "NextRacesUnlocked"), ("0x80", "BulletUnlocked")])

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned checkout and C++")
    def test_32bit_imports_and_selection(self):
        source = commentary.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            ports = dict(commentary.PORTS)
            ports["mmai/aiMap.h"] = startup.PORTS["mmai/aiMap.h"]
            ports["mmcityinfo/state.h"] = (
                "0e83469d7d1ba0da9cc8a9166eb853937ebf752bcbaee9acc7f66c2b283b8d5a", state_layout)
            ports["mmaudio/manager.h"] = (
                "e4d2a66de68185b15c9a225bba74fa12b1581060018e9c604f480b0283f079cc",
                lambda s: s.replace("#include <guiddef.h>\n\n#include <eax.h>", "struct EAX_REVERBPROPERTIES;"))
            for name, (digest, transform) in ports.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                path = stage / name
                private = path.with_suffix(".private")
                with private.open("x") as handle:
                    handle.write(transform(raw.decode()))
                private.replace(path)
            compiler = ["c++", "-std=c++17", "-m32", "-Wno-invalid-offsetof",
                        "-ffp-contract=off", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            options = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=25)
            subprocess.run(compiler + ["-c", "-o", "voice.o"], input=source, **options)
            if shutil.which("nm"):
                symbols = subprocess.check_output(["nm", "-C", "voice.o"], cwd=tmp, text=True)
                for name in ("AudStream", "GetFreqChange2DFlags", "IsPlaying", "Load", "PlayOnce",
                             "SetFrequency", "SetVolume", "Stop", "Update"):
                    self.assertIn(f" U AudStream::{name}(", symbols)
                for name in ("GetVoiceCommentaryPtr", "SetVoiceCommentaryPtr"):
                    self.assertIn(f" T AudManager::{name}(", symbols)
                self.assertNotIn(" T AudStream::", symbols)
            # A separate aggregate exercises only pure methods. No audio
            # implementation, device, stream object, engine or assets are linked.
            header = (stage / "mmaudio/mmvoicecommentary.h").read_text()
            shape = section(header, "class mmVoiceCommentary", "check_size(mmVoiceCommentary,")
            selected = "\n".join([
                shape.replace("ARTS_IMPORT mmVoiceCommentary();", ""),
                section(source, "i32 difference(", "\n}\n\nvoid Random::Seed"),
                method(source, "void Random::Seed("),
                method(source, "f32 Random::Number("),
                method(source, "f32 roll("),
                method(source, "char* cue("),
                method(source, "void mmVoiceCommentary::ValidateCity("),
                method(source, "void mmVoiceCommentary::PlayUnlock("),
                section(source, "char* mmVoiceCommentary::CatName(", "void mmVoiceCommentary::Play("),
                source[source.index("char* mmVoiceCommentary::GetRandomPreBlitz("):],
            ]).replace("mmVoiceCommentary", "CueFixture").replace("MMSTATE", "settings").replace(
                "AIMAP", "opponents").replace("std::time(nullptr)", "moment")
            subprocess.run(compiler + ["-o", "selectors"], input=HEAD + selected + CHECKS, **options)
            subprocess.run(["./selectors"], **options)


HEAD = r"""
#include <cassert>
#include <cstdio>
#include <cstring>
#include <limits>
#include "vector7/random.h"
#include "mmcityinfo/state.h"
static mmStatePack settings {};
static struct { i16 NumOpponents; } opponents { 5 };
static i32 moment;
"""

CHECKS = r"""
static void expect(char* name, const char* expected)
{
    assert(name && !std::strcmp(name, expected));
    delete[] name;
}

int main()
{
    Random rng {};
    for (int seed : {1, -1})
    {
        rng.Seed(seed);
        assert(rng.First == 0 && rng.Second == 31);
        assert(rng.Number() > .2982f && rng.Values[1] == 298227348);
        rng.Number();
        assert(rng.Values[2] == 715119168);
        for (int i = 2; i < 56; ++i)
            rng.Number();
        assert(rng.First == 1 && rng.Second == 32);
        assert(rng.Values[55] == 492852909 && rng.Values[1] == 777229147);
    }
    rng.Seed(std::numeric_limits<i32>::min());
    rng.Number();
    assert(rng.Values[1] == 598124554);
    rng.Seed(1700000000);
    rng.Number();
    assert(rng.Values[1] == 133923850);

    CueFixture voice {};
    char valid[] = "chicago", other[] = "Chicago", extra[] = "chicago2";
    settings.GameMode = mmGameMode::Checkpoint;
    voice.PlayUnlock(0xFF);
    assert(voice.Pending == 0x2D);
    voice.ValidateCity(valid);
    assert(voice.ValidCity && voice.Pending == 0);
    settings.GameMode = mmGameMode::Circuit;
    voice.PlayUnlock(2);
    settings.GameMode = mmGameMode::Blitz;
    voice.PlayUnlock(2);
    assert(voice.Pending == 0xC0);
    voice.ValidateCity(other);
    assert(!voice.ValidCity && voice.Pending == 0);
    voice.ValidateCity(extra);
    assert(!voice.ValidCity);

    moment = 3;
    char prefix[] = "FIXTURE";
    expect(voice.CatName(prefix, 3, 8), "FIXTURE11.11K");
    assert(!std::strcmp(voice.Previous, "FIXTURE11"));
    expect(voice.CatName(prefix, 3, 8), "FIXTURE09.11K");
    expect(voice.CatName(prefix, 1, 0), "FIXTURE01.11K");
    expect(voice.CatName(prefix, 1, 0), "FIXTURE01.11K");
    settings.EventId = -1;
    assert(!voice.GetRandomPreBlitz() && !voice.GetRandomPreCircuit());
    assert(!voice.GetRandomRedCR(-1) && !voice.GetRandomCop(4));
    moment = 2;
    expect(voice.GetRandomPreCheckPoint(), "APRERACE05.11K");
    expect(voice.GetRandomRedCR(3), "AROBROB10.11K");
    expect(voice.GetRandomBlueCR(2), "AROBROB17.11K");
    expect(voice.GetRandomRobber(0), "ACOPS15.11K");
    expect(voice.GetRandomCop(1), "ACOPS35.11K");
    settings.TimeOfDay = mmTimeOfDay::Sunset;
    expect(voice.GetRandomPreRace(), "ATIMESUN01.11K");
    settings.GameMode = mmGameMode::Circuit;
    settings.EventId = 9;
    expect(voice.GetRandomPreRace(), "ACIRCUIT901.11K");
    settings.GameMode = mmGameMode::Blitz;
    settings.TimeOfDay = mmTimeOfDay::Morning;
    settings.Weather = mmWeather::Fog;
    moment = 1;
    expect(voice.GetRandomPreRace(), "AWEACLOUD04.11K");
    expect(voice.GetRandomResults(0), "ARESULTWIN06.11K");
    expect(voice.GetRandomResults(5), "ARESULTPOOR06.11K");
    expect(voice.GetRandomResults(2), "ARESULTMID04.11K");
    moment = 9;
    std::strcpy(settings.CarName, "vppanozgt");
    expect(voice.GetRandomPreRace(), "AGTR102.11K");
    moment = 4;
    expect(voice.GetRandomResults(2), "AESPARMID02.11K");
    expect(voice.GetRandomResults(0), "AGTRWIN02.11K");
    expect(voice.GetRandomResults(5), "AGTRLOSE01.11K");
    settings.EventId = 11;
    settings.GameMode = mmGameMode::Checkpoint;
    expect(voice.GetRandomPreRace(), "AWINTER302.11K");
}
"""

if __name__ == "__main__":
    unittest.main()
