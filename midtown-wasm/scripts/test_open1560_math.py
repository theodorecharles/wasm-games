"""Source-only contracts for the Open1560 translation boundary."""

import unittest

from open1560_math import Method, literal, state_layout


class SourceTranslation(unittest.TestCase):
    def translate(self, body):
        symbol = "?Reset@asBenchStats@@QAEXXZ"
        source = f"{symbol} PROC PUBLIC\n{body}\n{symbol} ENDP\n"
        return Method(symbol).translate(source)

    def test_object_stores_use_compile_time_offsets(self):
        result = self.translate("xor eax, eax\nmov dword ptr [ecx+40h], eax\nretn")
        self.assertIn("store<u32, 64>(this, 0u);", result)
        self.assertNotIn("reinterpret_cast", result)

    def test_instructions_are_checked(self):
        for body in ("call other\nretn", "jmp elsewhere\nretn", "ret", "nop\nretn",
                     "mov dword ptr [ecx+1], 0\nretn", "mov dword ptr [eax], 0\nretn"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.translate(body)

    def test_stack_balance_and_return_size(self):
        for body in ("push esi\nretn", "pop ebp\nretn", "retn 4", "fld dword ptr [ecx]\nretn",
                     "fstp st\nretn", "fxch st(1)\nretn", "xor eax, eax", "retn\nretn"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.translate(body)

    def test_numeric_literals(self):
        self.assertEqual(literal("140h"), 320)
        self.assertEqual(literal("-0Ch"), -12)
        self.assertEqual(literal("12"), 12)
        with self.assertRaises(ValueError):
            literal("numeric_value")

    def test_incomplete_state_layout(self):
        with self.assertRaises(ValueError):
            state_layout("    b32 AutoTransmission;")


if __name__ == "__main__":
    unittest.main()
