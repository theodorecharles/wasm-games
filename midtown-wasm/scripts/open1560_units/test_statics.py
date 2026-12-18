"""Check table coverage and the emitted data without starting the game."""

from collections import Counter
import re
import struct
import unittest

if __package__:
    from . import statics
else:
    import statics

if __package__:
    from .test_paths import ENGINE_ROOT
else:
    from test_paths import ENGINE_ROOT

ROOT = ENGINE_ROOT / "code/midtown"


class GuardTests(unittest.TestCase):
    def test_reject_unknown_input(self):
        with self.assertRaisesRegex(ValueError, "pinned"):
            statics.generate("___xc_a dd 0\n___xc_z dd 0\n")
        for value in ("7F800000h", "100000000h", "symbol", "NaN"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                statics._float(value)

    def test_nonliteral_store_rejected(self):
        sample = ("    mov dword ptr [?XAXIS@@3VVector3@@A], 3F800000h\n"
                  "    mov dword ptr [?XAXIS@@3VVector3@@A+4], 0\n"
                  "    mov dword ptr [?XAXIS@@3VVector3@@A+8], 0\n    retn\n")
        for invalid in ("+9", "+4", ""):
            with self.assertRaises(ValueError):
                list(statics._vectors(sample.replace("+8", invalid)))
        with self.assertRaises(ValueError):
            list(statics._vectors(sample.replace("3F800000h", "eax")))
        with self.assertRaises(ValueError):
            list(statics._vectors(sample.replace("retn", "jmp somewhere")))


@unittest.skipUnless((ROOT / "game.asm").is_file(), "requires pinned local source")
class PinnedStatics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assembly = (ROOT / "game.asm").read_bytes().decode()
        cls.rows = list(statics.inventory(cls.assembly, ROOT))
        cls.cpp = statics.generate(cls.assembly)
        declarations = re.findall(r"^decltype\((\w+)\) \1 \{(.*)\};$", cls.cpp, re.M)
        cls.values = {name: [float.fromhex(v) for v in re.findall(r"(-?0x[\da-f.]+p[+-]\d+)f", fields)]
                      for name, fields in declarations}

    def test_ordered_table(self):
        lines = self.assembly.splitlines()
        begin = lines.index("___xc_a dd 0")
        end = lines.index("___xc_z dd 0")
        self.assertEqual(end - begin - 1, 222)
        self.assertEqual([row["entry"].split(":")[0] for row in self.rows],
                         [line.split()[-1] for line in lines[begin + 1:end]])
        for index, row in enumerate(self.rows, 1):
            self.assertEqual(row["tableLine"], begin + index + 1)
            for column in ("entry", "initializer", "registration", "cleanup", "newDeleteDeclare"):
                for item in row[column].split():
                    if item != "0":
                        symbol, line = item.split(":")
                        self.assertTrue(lines[int(line) - 1].startswith(symbol + " PROC "))
        self.assertEqual(sum(bool(row["cleanup"]) for row in self.rows), 152)
        classes = [row for row in self.rows if row["kind"] == "class registration"]
        self.assertEqual(len(classes), 118)
        self.assertEqual(sum(row["newDeleteDeclare"].startswith("0 ") for row in classes), 7)
        self.assertEqual(classes[0]["classBytes"], 0x5C)
        self.assertIn("mmGameManagerMetaClass", classes[0]["initSymbols"])
        self.assertTrue(all("??1MetaClass" in row["cleanupSymbols"] for row in classes))
        self.assertEqual(sum(row["status"] == "generated storage" for row in self.rows), 31)

    def test_storage_only(self):
        self.assertNotIn("GameStaticInit", self.cpp)
        self.assertNotIn("ZAXIS", self.cpp)
        self.assertEqual(len(self.values), 64)
        self.assertEqual(Counter(map(len, self.values.values())), {3: 50, 16: 14})
        headers = [ROOT / name for name in re.findall(r'^#include "([^"]+)"', self.cpp, re.M)]
        source = "\n".join(header.read_text() for header in headers)
        symbols = set(re.findall(r"ARTS_IMPORT extern (?:Vector3|Matrix44|f32) (\w+)(?:\[16\])?;", source))
        self.assertFalse(self.values.keys() - symbols)

    def test_every_vector_word(self):
        words = {}
        for match in re.finditer(r"^_\$E(\d+) PROC PRIVATE\n(.*?)^_\$E\1 ENDP", self.assembly, re.S | re.M):
            if int(match[1]) not in statics.VECTOR_SLOTS:
                continue
            stores = re.findall(r"mov dword ptr \[\?(\w+)@@3VVector3@@A(?:\+(\d+))?\], (-?[\dA-F]+)h?", match[2])
            for name, offset, value in stores:
                words[name, int(offset or 0)] = int(value, 16) & 0xFFFFFFFF
        self.assertEqual(len(words), 150)
        for (name, offset), expected in words.items():
            self.assertEqual(struct.pack("<f", self.values[name][offset // 4]), struct.pack("<I", expected))
        self.assertEqual(self.values["XAXIS"], [1, 0, 0])
        self.assertEqual(self.values["YAXIS"], [0, 1, 0])
        self.assertEqual(self.values["ORIGIN"], [0, 0, 0])

    def test_matrix_order_and_bits(self):
        matrices = self.values
        self.assertEqual(matrices["Identity"], [float(i % 5 == 0) for i in range(16)])
        self.assertEqual(matrices["TrainHermite"], matrices["_Hermite"])
        self.assertEqual(matrices["HermiteBasis"], [2, -2, 1, 1, -3, 3, -2, -1, 0, 0, 1, 0, 1, 0, 0, 0])
        self.assertEqual(matrices["BezierBasis"], [-1, 3, -3, 1, 3, -6, 3, 0, -3, 3, 0, 0, 1, 0, 0, 0])
        for basis in ("Hermite", "Bezier"):
            transpose = [matrices[basis + "Basis"][j * 4 + i] for i in range(4) for j in range(4)]
            self.assertEqual(matrices[basis + "Transpose"], transpose)
        self.assertEqual(struct.pack("<16f", *matrices["CatmullBasis"]),
                         struct.pack("<16f", -1/6, .5, -.5, 1/6, .5, -1, .5, 0, -.5, 0, .5, 0, 1/6, 2/3, 1/6, 0))
        for pairs in statics.MATRIX_SLOTS.values():
            for array, matrix in pairs:
                self.assertEqual(matrices[array], matrices[matrix])


if __name__ == "__main__":
    unittest.main()
