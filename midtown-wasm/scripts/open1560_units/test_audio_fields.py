"""Check the five source-pinned audio registrations without playing anything."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import audio_fields
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import audio_fields
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class AudioFieldTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaisesRegex(ValueError, "Expected pinned"):
            audio_fields.generate("")
        for _, transform in audio_fields.PORTS.values():
            with self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless(ASM.is_file(), "requires pinned Open1560 source")
    def test_metadata(self):
        assembly = ASM.read_text()
        rows = list(audio_fields.records(assembly))
        self.assertEqual([(slot, name, len(fields)) for slot, name, fields in rows], [
            (46, "mmOpponentCarAudio", 2),
            (55, "mmPlayerCarAudio", 4),
            (58, "mmNetworkCarAudio", 3),
            (59, "EngineAudioOpponent", 8),
            (60, "EngineAudio", 16),
        ])
        self.assertEqual(rows[1][2], [
            ("m_pcHornWaveName", 0xFC, "char*", "m_pcHornWaveName"),
            ("m_bFlags", 0xCE, "u8", "m_bFlags"),
            ("m_fHornVolume", 0xE4, "f32", "m_fHornVolume"),
            ("m_EngineAudio", 0x28, "EngineAudio", "m_EngineAudio"),
        ])
        self.assertEqual([offset for _, offset, _, _ in rows[-1][2]], [
            0x84, 0x88, 0x8C, 0x44, 0x54, 0x20, 0x48, 0x58, 0x24,
            0x3C, 0x4C, 0x28, 0x40, 0x50, 0x2C, 0x6C,
        ])
        cpp = audio_fields.generate(assembly)
        self.assertEqual(cpp.count("MetaClass::DeclareNamedTypedField("), 33)
        for _, name, fields in rows:
            self.assertIn(f'{name}MetaClass {{"{name}", sizeof({name}), MetaNew<{name}>', cpp)
            self.assertIn(f"MetaDelete<{name}>, {name}::DeclareFields, GetMetaClass<asNode>()", cpp)
            self.assertEqual(cpp.count(f"MetaClass* {name}::GetClass()"), 1)
            for label, _, _, member in fields:
                self.assertIn(f'DeclareNamedTypedField("{label}", offsetof({name}, {member})', cpp)
        for path, (digest, transform) in audio_fields.PORTS.items():
            data = (CODE / path).read_bytes()
            self.assertEqual(sha256(data).hexdigest(), digest)
            with self.assertRaises(ValueError):
                transform(transform(data.decode()))

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_compile_registration(self):
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            for path, (digest, transform) in audio_fields.PORTS.items():
                data = (CODE / path).read_bytes()
                self.assertEqual(sha256(data).hexdigest(), digest)
                target = stage / path
                private = target.with_suffix(".private")
                with private.open("x") as handle:
                    handle.write(transform(data.decode()))
                private.replace(target)
            source = audio_fields.generate(ASM.read_text())
            compiler = ["c++", "-std=c++17", "-m32", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem")]
            subprocess.run(compiler + ["-x", "c++", "-c", "-", "-o", "audio.o"], input=source,
                           cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=25)
            if shutil.which("nm"):
                symbols = subprocess.check_output(["nm", "-C", "audio.o"], cwd=tmp, text=True)
                for name in audio_fields.LAYOUT:
                    self.assertIn(f" T {name}::DeclareFields()", symbols)
                    self.assertIn(f" T {name}::GetClass()", symbols)
                    self.assertIn(f" U {name}::{name}()", symbols)
                    self.assertNotIn(f" T {name}::~{name}()", symbols)
                    if name != "mmOpponentCarAudio":  # This class has a virtual destructor and subclasses.
                        self.assertIn(f" U {name}::~{name}()", symbols)


if __name__ == "__main__":
    unittest.main()
