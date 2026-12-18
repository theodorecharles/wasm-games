"""Common local-only roots for the optional Open1560 host tests."""

import os
from pathlib import Path


ENGINE_ROOT = Path(os.environ.get("OPEN1560_ROOT",
                   Path.home() / "Development/wasm-debian-20260816/midtown-madness1-wasm")).resolve()
TEST_ROOT = Path(os.environ.get("MM1_TEST_TMPDIR",
                 Path.home() / ".local/state/wasm-game-recovery/audits/midtown")).resolve()
if TEST_ROOT == ENGINE_ROOT or ENGINE_ROOT in TEST_ROOT.parents:
    raise ValueError("Set MM1_TEST_TMPDIR outside the source tree")
