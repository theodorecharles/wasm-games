"""Check asNetObject's ABI and virtual dispatch without a network engine."""

from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from .peer_motion import generate
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from peer_motion import generate
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "peer_motion"


class PeerMotionTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaises(ValueError):
            generate("unexpected")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and C++")
    def test_dispatch(self):
        source = generate((CODE / "game.asm").read_text())
        declaration = (CODE / "mmnetwork/netobject.h").read_text()
        declaration = declaration[declaration.index("class asInertialCS;"):declaration.index("check_size(")]
        probe = source.replace('#include "mmnetwork/netobject.h"', OBSERVERS + declaration)
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            exe = Path(tmp) / "probe"
            # Match the portable callback declaration in stage_engine.py.
            callback = (CODE / "data7/callback.h").read_bytes()
            self.assertEqual(sha256(callback).hexdigest(),
                             "d1c028ce6e6301853f010b477084fc8f9778abd5050da6ae284c1f158aabd18f")
            (Path(tmp) / "data7").mkdir()
            (Path(tmp) / "data7/callback.h").write_text(callback.decode().replace(
                "#else\n#    error This optimisation might not be valid",
                "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))
            compiler = ["c++", "-std=c++17", "-m32", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                        "-D__wasm__", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + tmp, "-I" + str(CODE), "-I" + str(CODE / "data7"), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-"]
            args = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), timeout=20, text=True, check=True)
            subprocess.run(compiler + ["-fsyntax-only"], input=source + '\n#include "mmgame/netobject.h"\n', **args)
            subprocess.run(compiler + ["-o", str(exe)], input=probe + CHECKS, **args)
            subprocess.run([str(exe)], cwd=tmp, check=True, timeout=4)


OBSERVERS = r'''
#include <cassert>
struct asNode
{
    virtual ~asNode() = default;
    int updates {};
    virtual void Update() { ++updates; }
};
struct asInertialCS {};
struct OriginalError { const char* text; };
[[noreturn]] void Quitf(const char* text, ...) { throw OriginalError{text}; }
'''


CHECKS = r'''
struct Observer final : asNetObject
{
    int samples {};
    void SetLocalData() override { ++samples; }
};

int main()
{
    Observer peer;
    assert(peer.PlayerID == 0 && peer.ICS == nullptr);
    asInertialCS motion;
    peer.ICS = &motion;
    peer.PlayerID = 23;
    asNode& node = peer;
    node.Update();
    assert(peer.updates == 1 && peer.samples == 0);
    asNetObject& base = peer;
    Matrix34 matrix = IDENTITY;
    try
    {
        base.PositionUpdate(&matrix, {1, 2, 3}, .5f, .25f, 4);
        assert(false);
    }
    catch (OriginalError e)
    {
        assert(!std::strcmp(e.text, "asNetwork lib: NetObject::PositionUpdate() - should never be called"));
    }
    assert(peer.PlayerID == 23 && peer.ICS == &motion && peer.updates == 1 && peer.samples == 0);
}
'''


if __name__ == "__main__":
    unittest.main()

