"""Tests for collecting the real engine target independently of stale objects."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from object_inventory import inventory


class InventoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.build = Path(tmp.name)
        self.rsp = self.build / "CMakeFiles/mm1_engine_link.dir/objects1.rsp"
        self.rsp.parent.mkdir(parents=True)
        self.names = (
            "CMakeFiles/mm1_startup.dir/open1560/units/crt.cpp.o",
            "CMakeFiles/mm1_engine_link.dir/open1560/stream/vfsystem.cpp.o",
            "CMakeFiles/mm1_portability.dir/open1560/vector7/vector3.cpp.o",
        )
        self.rsp.write_text(" ".join(self.names))
        for name in self.names + ("CMakeFiles/mm1_startup.dir/open1560/units/stale.cpp.o",):
            path = self.build / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

    def test_actual_objects_and_demangled_names(self):
        with patch("object_inventory.subprocess.check_output") as read:
            read.side_effect = [
                "0002 T GameStaticInit()\n  U MetaClass* GetMetaClass<A>()\n"
                "  U MetaType const* CreateMetaType_<signed char>()\n U strcmp\n",
                "0007 T MetaClass* GetMetaClass<A>()\n U GameStaticInit()\n U platform symbol\n",
                "0003 T MetaType const* CreateMetaType_<signed char>()\n U platform symbol\n",
            ]
            result = inventory(self.build, "llvm-nm", link=True)
            names = [call.args[0][-1] for call in read.call_args_list]
            self.assertEqual(names, [str(self.build / item) for item in self.names])
            self.assertEqual(result["externalCount"], 2)
            self.assertEqual(result["startup"], {"definitionCount": 3, "registrationReferences": 1,
                                                 "codecReferences": 1, "externalReferences": ["strcmp"]})
            self.assertEqual(result["externalReferences"]["platform symbol"],
                             ["open1560/stream/vfsystem.cpp", "open1560/vector7/vector3.cpp"])

    def test_no_stale_fallback(self):
        for value in ("", "CMakeFiles/mm1_asset_probe.dir/foo.cpp.o",
                      "CMakeFiles/mm1_startup.dir/missing.cpp.o", "../arbitrary.cpp.o"):
            with self.subTest(response=value), self.assertRaises(ValueError):
                self.rsp.write_text(value)
                inventory(self.build, "llvm-nm", link=True)
        self.rsp.unlink()
        with self.assertRaises(ValueError):
            inventory(self.build, "llvm-nm", link=True)

    def test_link_attribution_and_comparison(self):
        log = self.build / "link.log"
        old = self.build / "prior.txt"
        old.write_text("GameStaticInit()\nPrior::Import()\nGone()\n")
        failure = "em++: error: '/emsdk/wasm-ld @/tmp/rsp' failed (returned 1)\n"
        error = "wasm-ld: error: {}: undefined symbol: {}\n"
        first = error.format(self.names[0], "Prior::Import()")
        second = error.format(self.names[2], "New::Call(int, bool)")
        log.write_text(first * 2 + second + failure)
        with patch("object_inventory.subprocess.check_output") as read:
            read.side_effect = ["0001 T GameStaticInit()\nU Prior::Import()", "",
                                "U New::Call(int, bool)\nU toolchain"] * 6
            result = inventory(self.build, "llvm-nm", link=True, link_log=log, previous=old)["strictLink"]
            self.assertEqual(result["missingCount"], 2)
            self.assertEqual(result["referencedBy"]["Prior::Import()"], ["open1560/units/crt.cpp"])
            self.assertEqual(result["comparison"], {
                "priorCount": 3, "defined": ["GameStaticInit()"], "stillMissing": ["Prior::Import()"],
                "noLongerReportedWithoutDefinition": ["Gone()"], "newlyReported": ["New::Call(int, bool)"],
            })
            for invalid in (first, first + "wasm-ld: error: too many errors\n" + failure,
                            error.format(self.names[1], "Prior::Import()") + failure,
                            first + failure + first, error.format("stale.cpp.o", "Prior::Import()") + failure):
                with self.subTest(log=invalid), self.assertRaises(ValueError):
                    log.write_text(invalid)
                    inventory(self.build, "llvm-nm", link=True, link_log=log)

    def test_duplicate_and_absent_startup(self):
        with patch("object_inventory.subprocess.check_output", return_value="0001 T unrelated()"):
            with self.assertRaisesRegex(ValueError, "Missing ordered startup"):
                inventory(self.build, "llvm-nm", link=True)
            self.rsp.write_text(" ".join(self.names * 2))
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                inventory(self.build, "llvm-nm", link=True)


if __name__ == "__main__":
    unittest.main()
