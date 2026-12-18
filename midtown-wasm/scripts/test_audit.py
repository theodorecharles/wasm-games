import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from subprocess import CompletedProcess

import audit


class MidtownAudit(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_pin_and_owner_data_are_independent(self):
        game = audit.PROJECT / "games/midtown-madness-2"
        name = self.root / "midtown/midtown-madness-2/game.dat"
        result = audit.check(game, self.root, self.root, None)
        self.assertEqual(result["worktree"], "absent")
        self.assertEqual(result["ownerFiles"], [])
        name.parent.mkdir(parents=True)
        name.write_bytes(b"abc")
        (self.root / result["repository"] / ".git").mkdir(parents=True)
        with patch.object(audit, "git", return_value=CompletedProcess([], 0, "wrong")):
            result = audit.check(game, self.root, self.root, None)
        self.assertEqual(result["worktree"], "unresolved-or-wrong-pin")
        self.assertEqual(result["ownerFiles"], [{
            "name": "game.dat", "bytes": 3,
            "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        }])

    def test_mm2_rejects_an_incomplete_checkout_even_with_matching_head(self):
        game = audit.PROJECT / "games/midtown-madness-2"
        spec = json.loads((game / "sources.json").read_text())["repositories"][0]
        repo = self.root / Path(spec["repository"]).stem
        (repo / ".git").mkdir(parents=True)
        head = CompletedProcess([], 0, spec["commit"] + "\n")
        with patch.object(audit, "git", side_effect=[head, CompletedProcess([], 1)]):
            result = audit.check(game, self.root, self.root, None)
        self.assertEqual(result["worktree"], "modified-or-incomplete")
        self.assertNotIn("archiveReader", result)

    def test_export_inventory_includes_unmapped_symbols(self):
        code = self.root / "code/midtown"
        code.mkdir(parents=True)
        (code / "game.asm").write_text("A PROC PUBLIC\nB PROC PRIVATE\nPUBLIC C\n")
        (code / "a.h").write_text("// A\nARTS_IMPORT void Foo();\n// C\nvoid Implemented();\n")
        report = self.root / "symbols.tsv"
        result = audit.mm1_symbols(self.root, report)
        self.assertEqual(result, {
            "publicProcedures": 1, "otherPublicSymbols": 1, "matchedImportAnnotations": 1,
        })
        with report.open() as source:
            rows = list(csv.DictReader(source, delimiter="\t"))
        self.assertEqual([row["symbol"] for row in rows], ["A", "C"])
        self.assertEqual(rows[0]["importLocations"], "code/midtown/a.h:2")
        self.assertEqual(rows[1]["importLocations"], "")

    def test_counts_comments_and_headers_separately_from_real_cpp(self):
        model = self.root / "src/model"
        model.mkdir(parents=True)
        (model / "package.cpp").write_text('/* Windows.h */\n#include "package.h"\n')
        (model / "package.h").write_text('#include "hooking.h"\n')
        (model / "other.cpp").write_text('int foo() { return 1; } // extern_var\n')
        self.assertEqual(audit.mm2_subsystems(self.root), {
            "model": {"files": 3, "cppFiles": 2, "includeOnlyCpp": 1, "directWindowsOrHookReferences": 1}
        })


if __name__ == "__main__":
    unittest.main()
