#include "platform.h"
#include "buffered_file.h"
#include <cerrno>
#include <cstdlib>
#include <dirent.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

namespace plat {
namespace {
#include "fs.inc"
struct LinearMemory final : VirtualMemory {
    uint8_t* reserve(uint64_t bytes) override { return static_cast<uint8_t*>(calloc(1, bytes)); }
    bool commit(void*, uint64_t) override { return true; }
    bool make_inaccessible(void*, uint64_t) override { return false; }
};
struct WebExecution final : Execution {
    // Emscripten allocates the stack at link time.
    bool run_on_large_stack(uint64_t, void (*run)()) override { run(); return true; }
    bool start_sampler(uint32_t, void (*)()) override { return false; }
};
struct WebPaths final : HostPaths {
    std::string data_dir() override { return "/user"; }
    std::string log_dir() override { return "/tmp"; }
};
struct WebInfo final : HostInfo {
    bool is_steam_deck() override { return false; }
};
struct WebErrors final : CrashReporter {
    // Worker errors are handled by the browser.
    void install(void (*)(const Fault&)) override {}
    void write_backtrace(FILE*) override {}
};
struct StaticGuest final : Modules {
    void *open(const std::string&, std::string *error) override {
        if (error) *error = "The WebAssembly game is statically linked.";
        return nullptr;
    }
    void *symbol(void*, const char*) override { return nullptr; }
    const char *suffix() override { return ".wasm"; }
};
}
Host &host() {
    static LinearMemory memory;
    static WebExecution execution;
    static WebErrors errors;
    static PosixFileSystem files;
    static WebPaths paths;
    static WebInfo info;
    static StaticGuest modules;
    static Host browser{memory, execution, errors, files, paths, info, modules};
    return browser;
}
void register_launchers(const std::string&, const std::string&) {}
} // namespace plat
