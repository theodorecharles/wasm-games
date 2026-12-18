"""Port the pinned Open1560 stack and binary replay diagnostics.

The startup source list already owns data7/global.cpp (including HexDump).
browser_host.cpp provides LookupAddress for the extracted WebAssembly PCs.
"""

SOURCES = ("memory/stack.cpp",)


def _once(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f"Unexpected Open1560 diagnostic source near {before!r}")
    return source.replace(before, after)


def _between(source, begin, end):
    if source.count(begin) != 1 or source.count(end) != 1 or source.index(begin) >= source.index(end):
        raise ValueError(f"Unexpected Open1560 diagnostic block near {begin!r}")
    return source[source.index(begin):source.index(end)]


def diagnostics(source):
    prefix = _between(source, "/*", '#include "core/minwin.h"')
    dump = _between(source, "void DumpStackTraceback(", "void LookupAddress(")
    dump = _once(dump, "i32* frames", "isize* frames")
    wrappers = _between(source, "ARTS_NOINLINE void StackTraceback(i32 depth)\n",
                        "static const char* GetExceptionCodeString")
    wrappers = _once(wrappers, "    isize frames[32];",
                     "    if (skipped < 0 || skipped >= 0x7fffffff) return;\n    isize frames[32];")
    stream = _between(source, "// ?DebugLogStream@@", "void DebugLogInit(")
    compare = _between(source, "        bool invalid = false;\n\n        if (tag != ftag)",
                       "        if (invalid)\n            Quitf(\"DebugLog mismatch, aborting.\");")
    # A size mismatch is already a failure. Never compare uninitialized bytes
    # or pass a null pointer to memcmp, including on zero-size marker records.
    compare = _once(compare, "if (std::memcmp(data, fbuffer, size))",
                    "if (size == fsize && size && std::memcmp(data, fbuffer, size))")
    compare = _once(compare, "        // FIXME: This won't work properly with ASLR\n", "")
    return prefix + HEADERS + dump + WASM_PARSER + TRACE + wrappers + stream + LOG + compare + END_LOG


PORTS = {
    "memory/stack.cpp": ("9b6a962b7ae3d2799ef759a7b0f705aa5ece4958b2f5a3912458098224fc08b0", diagnostics),
}


HEADERS = r"""#include "data7/global.h"
#include "stream/stream.h"
#include <emscripten/emscripten.h>
#include <cstring>
#include <string_view>

// The supplied format is two 32-bit words, the payload, and eight 32-bit PCs.
static_assert(sizeof(i32) == 4 && sizeof(isize) == 4);

"""

WASM_PARSER = r"""
namespace {
// V8 and SpiderMonkey both identify raw WebAssembly frames with
// wasm-function[function index]:0xmodule-offset. Ignore JS frames and
// reject incomplete offsets instead of manufacturing program counters.
bool wasmOffset(std::string_view line, u32& address)
{
    constexpr std::string_view marker = "wasm-function[";
    const auto pos = line.find(marker);
    if (pos == std::string_view::npos)
        return false;
    line.remove_prefix(pos + marker.size());
    const auto index = line.find_first_not_of("0123456789");
    if (!index || index == std::string_view::npos)
        return false;
    line.remove_prefix(index);
    if (line.substr(0, 4) != "]:0x" && line.substr(0, 4) != "]:0X")
        return false;
    line.remove_prefix(4);
    const auto end = line.find_first_of(") \r\t");
    const auto hex = line.substr(0, end);
    if (hex.empty() || hex.size() > 8)
        return false;
    u32 value = 0;
    for (char c : hex)
    {
        u32 digit;
        if (c >= '0' && c <= '9') digit = c - '0';
        else if (c >= 'a' && c <= 'f') digit = c - 'a' + 10;
        else if (c >= 'A' && c <= 'F') digit = c - 'A' + 10;
        else return false;
        value = value * 16 + digit;
    }
    address = value;
    return true;
}

i32 collectFrames(std::string_view trace, isize* frames, i32 depth, usize skip)
{
    i32 count = 0;
    while (count < depth && !trace.empty())
    {
        const auto end = trace.find('\n');
        u32 pc;
        if (wasmOffset(trace.substr(0, end), pc))
        {
            if (skip)
                --skip;
            else
                frames[count++] = static_cast<isize>(pc);
        }
        if (end == std::string_view::npos)
            break;
        trace.remove_prefix(end + 1);
    }
    return count;
}
} // namespace

"""

TRACE = r"""ARTS_NOINLINE i32 StackTraceback(i32 depth, isize* frames, i32 skipped)
{
    if (!frames || depth <= 0 || skipped < 0)
        return 0;
    // Allocation diagnostics can run during allocation. Use bounded stack
    // space, never the game heap, and discard a clipped final line.
    char buffer[8192] {};
    const int length = emscripten_get_callstack(EM_LOG_JS_STACK, buffer, sizeof(buffer));
    if (length <= 0)
        return 0;
    buffer[sizeof(buffer) - 1] = '\0';
    std::string_view trace(buffer);
    if (trace.size() == sizeof(buffer) - 1 || usize(length) > sizeof(buffer))
    {
        const auto last = trace.rfind('\n');
        if (last == std::string_view::npos)
            return 0;
        trace = trace.substr(0, last);
    }
    // The first WebAssembly frame is this noinline capture function.
    return collectFrames(trace, frames, depth, usize(skipped) + 1);
}

"""

LOG = r"""void DebugLogInit(b32 reading)
{
    if (DebugLogStream)
        return;
    // Absolute Emscripten VFS path, independent of the game's asset prefix.
    DebugLogStream = as_raw arts_fopen("/tmp/debug.log", reading ? "r" : "w");
    if (!DebugLogStream)
        Quitf("DebugLog: Cannot open /tmp/debug.log for %s", reading ? "reading" : "writing");
    DebugLogReading = reading;
}

void DebugLogShutdown()
{
    auto* stream = DebugLogStream;
    DebugLogStream = nullptr;
    DebugLogReading = false;
    delete stream;
}

namespace {
constexpr i32 MaxLogPayload = 256;

[[noreturn]] void logFailure(const char* message)
{
    DebugLogShutdown();
    Quitf("%s", message);
}

void readLog(void* out, isize bytes)
{
    if (bytes && DebugLogStream->Read(out, bytes) != bytes)
        logFailure("DebugLog: Truncated record or read error");
}
} // namespace

void DebugLog(i32 tag, void* data, i32 size)
{
    if (!DebugLogStream)
        return;
    if (size < 0 || size > MaxLogPayload || (size && !data))
        logFailure("DebugLog: Invalid input size or payload");

    isize addrs[8] {};
    StackTraceback(8, addrs, 1);

    if (DebugLogReading)
    {
        i32 ftag, fsize;
        readLog(&ftag, sizeof(ftag));
        readLog(&fsize, sizeof(fsize));
        if (fsize < 0 || fsize > MaxLogPayload)
            logFailure("DebugLog: Invalid stored payload size");
        u8 fbuffer[MaxLogPayload];
        readLog(fbuffer, fsize);
        isize faddrs[8];
        readLog(faddrs, sizeof(faddrs));

"""

END_LOG = r"""        if (invalid)
            logFailure("DebugLog mismatch, aborting.");
    }
    else
    {
        // The original Stream::Write may report a successful buffered write
        // even if a later flush is short. Submit each complete record directly
        // to the file stream and check the actual byte count.
        constexpr usize header = sizeof(tag) + sizeof(size);
        u8 record[header + MaxLogPayload + sizeof(addrs)];
        std::memcpy(record, &tag, sizeof(tag));
        std::memcpy(record + sizeof(tag), &size, sizeof(size));
        if (size)
            std::memcpy(record + header, data, size);
        std::memcpy(record + header + size, addrs, sizeof(addrs));
        const isize bytes = header + size + sizeof(addrs);
        if (DebugLogStream->RawWrite(record, bytes) != bytes)
            logFailure("DebugLog: Incomplete record write");
    }
}
"""
