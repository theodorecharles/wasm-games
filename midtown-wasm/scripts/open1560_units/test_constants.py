"""Check generated BSS and initialized data against the local pinned source."""
from hashlib import sha256
import re
import struct
import unittest

if __package__:
    from . import constants
else:
    import constants

if __package__:
    from .test_paths import ENGINE_ROOT
else:
    from test_paths import ENGINE_ROOT

CODE = ENGINE_ROOT / "code/midtown"


class ConstantGuards(unittest.TestCase):
    def test_reject_unknown_source(self):
        with self.assertRaisesRegex(ValueError, "constants source"):
            constants.generate("?BoneScale@@3MA dd 03F99999Ar")
        for invalid in ("dd 1", "dd ?", "dd 03F99999Ah", "dd 03F99999Ar\n    dd 03F99999Ar"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                constants._floats(invalid, 1)
        for _, patch in constants.PORTS.values():
            with self.assertRaises(ValueError):
                patch("")


@unittest.skipUnless((CODE / "game.asm").is_file(), "requires pinned local source")
class PinnedConstants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asm = (CODE / "game.asm").read_text()
        cls.cpp = constants.generate(cls.asm)

    def test_position_flag(self):
        for path, (digest, patch) in constants.PORTS.items():
            original = (CODE / path).read_bytes()
            self.assertEqual(sha256(original).hexdigest(), digest)
            result = patch(original.decode())
            self.assertIn("extern i32 DontClearPositions;", result)
            self.assertIn("dword ptr [?DontClearPositions@@3HA]", self.asm)
            with self.assertRaises(ValueError):
                patch(result)

    def test_bss_and_object_exclusions(self):
        self.assertIn("ARTS_IMPORT extern b32 JoinViaZone;", (CODE / "mmgame/interface.cpp").read_text())
        self.assertEqual(constants._data(self.asm, "JoinViaZone", "3HA"), "dd ?")
        self.assertEqual(self.cpp.count("b32 JoinViaZone = false;"), 1)
        for name in ("sym_705990", "sym_6A6EC0", "sym_7058B4"):
            self.assertIn(f"\n{name} dd ?\n", self.asm)
            self.assertIn(f'extern "C" {{ void* volatile {name} = nullptr; }}', self.cpp)
        sizes = {name: int(size) for name, size in re.findall(r"static_assert\(sizeof\((\w+)\) == (\d+)\);", self.cpp)}
        names = set(re.findall(r"^.*? ([A-Za-z:]+) \{\};$", self.cpp, re.M))
        self.assertEqual(names, {
            "BangerProjectile", "DontClearPositions", "EggFriction", "IsSnowing", "LocPlayerName",
            "MakeTableStats", "TexBytesPaged", "TexsPaged", "TextureSuffix", "mmBangerDataManager::Instance",
            "mmBangerManager::Instance", "mmShardManager::NumInstances",
        })
        for name in names:
            label = "?" + "@".join(reversed(name.split("::"))) + "@@"
            declaration = self.asm.split("\n" + label, 1)[1].split("\n", 1)[0].split(" ", 1)[1]
            self.assertEqual(declaration, "db 20 dup (?)" if name == "LocPlayerName" else "dd ?")
            if "::" not in name:
                self.assertEqual(sizes[name], 20 if name == "LocPlayerName" else 4)
        for symbol in ("AIMAP", "MMCURRPLAYER", "GameStaticInit"):
            self.assertNotIn(symbol, self.cpp)

    def test_float_bits_and_quad_winding(self):
        numbers = [float.fromhex(value) for value in re.findall(r"(-?0x[\da-f.]+p[+-]\d+)f", self.cpp)]
        self.assertEqual(len(numbers), 17)
        self.assertEqual(struct.pack("<f", numbers[0]), struct.pack("<I", 0x3f99999a))
        self.assertEqual(numbers[1:], [-1, -1, 0, 0, 1, -1, 1, 0, 1, 1, 1, 1, -1, 1, 0, 1])
        words = self.asm.split("\n?DefaultQuad@agiMeshSet@@2PAUagiMeshCardVertex@@A ", 1)[1].split("\n\n", 1)[0]
        packed = b"".join(struct.pack("<I", int(w, 16)) for w in re.findall(r"dd 0([0-9A-F]+)r", words))
        self.assertEqual(struct.pack("<16f", *numbers[1:]), packed)


if __name__ == "__main__":
    unittest.main()
