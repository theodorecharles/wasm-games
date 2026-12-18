"""Exercise the v1560 replay format and call-stack parser entirely in memory."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import diagnostics
else:
    import diagnostics

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"
SCRATCH = TEST_ROOT / "diagnostics"


class DiagnosticsTests(unittest.TestCase):
    def test_guard(self):
        with self.assertRaises(ValueError):
            diagnostics.diagnostics("/*\n#include \"core/minwin.h\"")

    @unittest.skipUnless((CODE / "memory/stack.cpp").is_file(), "requires the pinned Open1560 source")
    def test_replay(self):
        path = "memory/stack.cpp"
        digest, transform = diagnostics.PORTS[path]
        source = (CODE / path).read_bytes()
        self.assertEqual(hashlib.sha256(source).hexdigest(), digest)
        cpp = transform(source.decode())
        self.assertNotIn("void LookupAddress(", cpp)
        self.assertNotIn("void HexDump(", cpp)
        self.assertIn("emscripten_get_callstack(", cpp)
        self.assertNotIn("DbgHelp", cpp)
        self.assertNotIn("StackWalk", cpp)
        self.assertNotIn("core/minwin", cpp)
        with self.assertRaises(ValueError):
            transform(source.decode().replace("std::memcmp(data, fbuffer, size)", "changed"))
        if not shutil.which("c++"):
            self.skipTest("requires native C++ with 32-bit support")
        # Use the real address formatter, PCH, and original HexDump. Only the
        # unavailable browser stack, filesystem and process exits are simulated.
        host = (PORT / "browser_host.cpp").read_text()
        lookup = host[host.index("void LookupAddress("):host.index("\n}", host.index("void LookupAddress(")) + 2]
        cpp = cpp.replace('#include "stack.h"', 'struct _EXCEPTION_POINTERS;\n#include "memory/stack.h"')
        cpp = cpp.replace('#include "stream/stream.h"', FIXTURE)
        cpp = cpp.replace('#include <emscripten/emscripten.h>', lookup)
        SCRATCH.mkdir(mode=0o700, exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            exe = Path(tmp) / "replay"
            env = dict(os.environ, TMPDIR=tmp)
            subprocess.run(["c++", "-m32", "-std=c++17", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                            "-include", "cstring", "-include", "cstdio", "-include", str(CODE / "arts_pch.h"),
                            "-I" + str(CODE), "-I" + str(ROOT / "vendor/hedley"), "-I" + str(ROOT / "vendor/mem"),
                            "-x", "c++", "-", "-o", str(exe)], input=cpp + CHECK, text=True,
                           cwd=tmp, env=env, check=True, timeout=25)
            output = subprocess.check_output([str(exe)], cwd=tmp, env=env, text=True, timeout=5)
        self.assertEqual(output.splitlines(), [
            "00000000: 41 00 7e " + "   " * 13 + "A.~" + " " * 13,
            "00000000: 40 00 7e " + "   " * 13 + "@.~" + " " * 13,
        ])


FIXTURE = r"""
#include <cassert>
#include <string>
#include <vector>
#include "data7/global.cpp"

static std::string trace;
static std::vector<u8> logBytes;
static std::string errors;
static std::string display;
static bool shortWrite, failOpen;
static int live, calls;
constexpr int EM_LOG_JS_STACK = 16;

int emscripten_get_callstack(int flags, char* buffer, int capacity)
{
    assert(flags == EM_LOG_JS_STACK);
    ++calls;
    return std::snprintf(buffer, capacity, "%s", trace.c_str()) + 1;
}

class Stream
{
    isize position = 0;
public:
    Stream() { ++live; }
    ~Stream() { --live; }
    isize RawWrite(const void* data, isize bytes)
    {
        if (shortWrite) --bytes;
        const auto* p = static_cast<const u8*>(data);
        logBytes.insert(logBytes.end(), p, p + bytes);
        return bytes;
    }
    isize Read(void* out, isize bytes)
    {
        assert(bytes > 0 && bytes <= 256);
        bytes = std::min(bytes, isize(logBytes.size()) - position);
        if (bytes) std::memcpy(out, logBytes.data() + position, bytes);
        position += bytes;
        return bytes;
    }
};

Owner<Stream> arts_fopen(const char* path, const char* mode)
{
    assert(std::string(path) == "/tmp/debug.log");
    if (failOpen) return nullptr;
    if (!std::strcmp(mode, "w")) logBytes.clear();
    else assert(!std::strcmp(mode, "r"));
    return arnew Stream;
}

void Errorf(const char* format, ...) { errors += format; }
void Displayf(const char* format, ...)
{
    char text[300];
    std::va_list va;
    va_start(va, format);
    std::vsnprintf(text, sizeof(text), format, va);
    va_end(va);
    display += text;
}

struct LogFailure {};
[[noreturn]] void Quitf(const char* format, ...)
{
    char text[300];
    std::va_list va;
    va_start(va, format);
    std::vsnprintf(text, sizeof(text), format, va);
    va_end(va);
    errors += text;
    throw LogFailure{};
}
"""


CHECK = r"""
template<class Func>
void rejected(const char* issue, Func attempt)
{
    errors.clear();
    display.clear();
    try
    {
        attempt();
        assert(false);
    }
    catch (LogFailure&)
    {
        assert(errors.find(issue) != std::string::npos);
        assert(!live && !DebugLogReading && !DebugLogStream);
    }
}

int main()
{
    isize pcs[4] = {-1, -1, -1, -1};
    u32 address = 123;
    for (const char* bad : {"", "file.js:13:0x54", "wasm-function[]:0x8",
            "wasm-function[2]:0x", "wasm-function[x]:0x1",
            "wasm-function[7]:0x100000000", "wasm-function[8]:0x41Z"})
        assert(!wasmOffset(bad, address) && address == 123);
    assert(wasmOffset("anon@wasm-function[0]:0XfFFFffff\r", address) && address == 0xffffffffu);
    trace = "at getCallstack (app.js:123:4)\n"
            "at capture (wasm://wasm/a:wasm-function[32]:0x45)\n"
            "at log (wasm://wasm/a:wasm-function[33]:0x46)\n"
            "other@http://local/a.wasm:wasm-function[88]:0xabc\n"
            "at wasm-function[90]:0xffff1234";
    assert(StackTraceback(2, pcs, 1) == 2);
    assert(pcs[0] == 0xabc && u32(pcs[1]) == 0xffff1234u && pcs[2] == -1);
    assert(StackTraceback(2, pcs, 5) == 0);
    assert(StackTraceback(1, pcs, 0) == 1 && pcs[0] == 0x46);
    assert(!StackTraceback(2, nullptr, 0) && !StackTraceback(0, pcs, 0));
    assert(!StackTraceback(2, pcs, -1));
    const std::string goodTrace = trace;
    trace += "\n" + std::string(9000, 'x');
    assert(StackTraceback(4, pcs, 1) == 2);
    trace = goodTrace;

    const int prior = calls;
    DebugLog(1, nullptr, 0);
    assert(calls == prior);
    u8 small[] = {0x41, 0, 0x7e};
    u8 full[256] {};
    DebugLogInit(false);
    DebugLogInit(true);
    assert(live == 1 && !DebugLogReading);
    DebugLog(7, small, 3);
    assert(logBytes.size() == 43 && logBytes[0] == 7 && logBytes[4] == 3);
    assert(logBytes[8] == 0x41 && logBytes[11] == 0xbc && logBytes[12] == 0x0a);
    const auto valid = logBytes;
    DebugLog(8, nullptr, 0);
    DebugLog(9, full, 256);
    assert(logBytes.size() == 43 + 40 + 296);
    DebugLogShutdown();
    DebugLogShutdown();
    assert(!live && !DebugLogReading && !DebugLogStream);
    DebugLogInit(true);
    DebugLog(7, small, 3);
    DebugLog(8, nullptr, 0);
    DebugLog(9, full, 256);
    assert(errors.empty());
    DebugLogShutdown();

    auto replay = [&] { DebugLogInit(true); DebugLog(7, small, 3); };
    for (usize cut = 0; cut < valid.size(); ++cut)
    {
        logBytes.assign(valid.begin(), valid.begin() + cut);
        rejected("Truncated", replay);
    }
    for (i32 size : {-1, 257, 0x7fffffff})
    {
        logBytes = valid;
        std::memcpy(logBytes.data() + 4, &size, sizeof(size));
        rejected("Invalid stored", replay);
        rejected("Invalid input", [&] { DebugLogInit(false); DebugLog(7, full, size); });
    }
    rejected("Invalid input", [&] { DebugLogInit(false); DebugLog(7, nullptr, 1); });
    logBytes = valid;
    rejected("Current size", [&] { DebugLogInit(true); DebugLog(7, full, 256); });
    assert(errors.find("Current data") == std::string::npos);
    rejected("Current size", [&] { DebugLogInit(true); DebugLog(7, nullptr, 0); });
    logBytes[0] ^= 1;
    rejected("Current tag", replay);
    logBytes = valid;
    logBytes[8] ^= 1;
    rejected("Current data", replay);
    logBytes = valid;
    logBytes.back() ^= 1;
    rejected("Stack backtrace", replay);
    assert(display.find("wasm:0x00000abc") != std::string::npos);
    shortWrite = true;
    rejected("Incomplete record", [&] { DebugLogInit(false); DebugLog(7, small, 3); });
    failOpen = true;
    rejected("Cannot open", [&] { DebugLogInit(true); });
}
"""

if __name__ == "__main__":
    unittest.main()
