"""Host-only checks using the supplied class layout and in-memory callback results."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import provider_caps
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import provider_caps
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class ProviderCaps(unittest.TestCase):
    def test_source_guard(self):
        with self.assertRaises(ValueError):
            provider_caps.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++") and shutil.which("nm"),
                         "requires supplied source and native multilib tools")
    def test_callbacks_and_flags(self):
        source = provider_caps.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as directory:
            root = Path(directory)
            stage_headers(root)
            header = root / "mmnetwork/network.h"
            raw = header.read_bytes()
            self.assertEqual(sha256(raw).hexdigest(),
                             "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e")
            staged = raw.decode().replace("#include <dplobby.h>", '#include "platform_types.h"')
            for field in ("in_session_", "in_lobby_"):
                staged = staged.replace("b32 " + field + ";", "i32 " + field + ";")
            private = header.with_suffix(".private")
            private.write_text(staged)
            private.replace(header)
            run = dict(cwd=root, env=dict(os.environ, TMPDIR=directory), text=True, check=True, timeout=25)
            flags = ["c++", "-std=c++17", "-m32", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                     "-D__wasm__", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                     "-I" + directory, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                     "-I" + str(ENGINE_ROOT / "vendor/mem"), "-fsanitize=undefined", "-fno-sanitize-recover=all"]
            subprocess.run(flags + ["-c", "-x", "c++", "-", "-o", "caps.o"], input=source, **run)
            symbols = subprocess.run(["nm", "-C", "caps.o"], stdout=subprocess.PIPE, **run).stdout
            for name in ("GetNetworkCaps()", "GetNumModems()"):
                self.assertIn(" T asNetwork::" + name, symbols)
            for name in ("QueryModems()", "GetProtocols()", "SetProtocol(int)",
                         "SetProtocol(int, NETCOMMPACK*)", "Disconnect()"):
                self.assertIn(" U asNetwork::" + name, symbols)
            self.assertIn(" B sym_6A8980", symbols)
            subprocess.run(flags + ["caps.o", "-x", "c++", "-", "-o", "probe"], input=FIXTURE, **run)
            subprocess.run(["./probe"], **run)


FIXTURE = r"""
#include "mmnetwork/network.h"
#include <cassert>
#include <string>

extern i32 sym_6A8980;
struct IDirectPlay4A {} token;
struct {
    std::string log;
    int bits, count;
    bool retained;
} state;

asNetwork::asNetwork() : dplay_(nullptr), caps_(0) {}
asNetwork::~asNetwork() = default;
void asNetwork::GetProtocols() { state.log += 'P'; }
i32 asNetwork::SetProtocol(i32 index)
{
    assert(index == 0);
    state.log += 'I';
    return state.bits & 1;
}
i32 asNetwork::SetProtocol(i32 index, NETCOMMPACK* probe)
{
    assert(index == 1 && probe);
    const NETCOMMPACK empty {};
    assert(!std::memcmp(probe, &empty, sizeof(empty)));
    state.log += 'T';
    return state.bits & 2;
}
i32 asNetwork::QueryModems()
{
    state.log += 'M';
    dplay_ = state.retained ? &token : nullptr;
    sym_6A8980 = state.count;
    return !state.count; // Deliberately opposite to the count.
}
void asNetwork::Disconnect()
{
    state.log += 'D';
    dplay_ = nullptr;
}

int main()
{
    assert(!sym_6A8980);
    for (int bits = 0; bits < 8; ++bits) {
        for (bool retained : {false, true}) {
            state = {"", bits, (bits & 4) ? 3 : 0, retained};
            asNetwork first;
            assert(first.GetNetworkCaps() == bits);
            assert(first.GetNumModems() == state.count);
            std::string expected = "PI";
            if (bits & 1) expected += 'D';
            expected += 'T';
            if (bits & 2) expected += 'D';
            expected += 'M';
            if (retained) expected += 'D';
            assert(state.log == expected);

            // A nonzero answer is cached per manager. Zero must retry.
            state = {"", 3, 2, false};
            assert(first.GetNetworkCaps() == (bits ? bits : 7));
            assert(state.log == (bits ? "" : "PIDTDM"));
            state.log.clear();
            asNetwork second;
            assert(second.GetNetworkCaps() == 7 && state.log == "PIDTDM");
            assert(first.GetNumModems() == 2 && second.GetNumModems() == 2);
        }
    }
}
"""


if __name__ == "__main__":
    unittest.main()
