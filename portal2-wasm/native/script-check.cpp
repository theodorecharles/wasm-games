// A private Squirrel harness with no file, OS or native game bindings.
// Only the local campaign order check evaluates an installed script.
#include <squirrel.h>
#include <cstring>
#include <cstdio>

static int line;
static void diagnostic(HSQUIRRELVM, const SQChar *, const SQChar *, SQInteger row, SQInteger) {
    line = row > 0 ? row : 1;
}
extern "C" int check_script(const char *text, int len) {
    if (!text || len < 1 || len > 1024 * 1024 || memchr(text, 0, len)) return -1;
    HSQUIRRELVM vm = sq_open(1024);
    if (!vm) return -2;
    sq_setcompilererrorhandler(vm, diagnostic);
    line = 0;
    const SQRESULT rc = sq_compilebuffer(vm, text, len, "input", SQTrue);
    sq_close(vm);
    return SQ_SUCCEEDED(rc) ? 0 : (line ? line : 1);
}
extern "C" int vm_smoke() {
    static const char probe[] =
        "local visits = [3, 5, 8]; local total = 0; "
        "foreach (v in visits) { total += v; } return total;";
    HSQUIRRELVM vm = sq_open(1024);
    if (!vm) return -1;
    SQInteger value = -1;
    if (SQ_SUCCEEDED(sq_compilebuffer(vm, probe, sizeof(probe)-1, "probe", SQTrue))) {
        sq_pushroottable(vm);
        if (SQ_SUCCEEDED(sq_call(vm, 1, SQTrue, SQTrue))) sq_getinteger(vm, -1, &value);
    }
    sq_close(vm);
    return value;
}

// Intercept changelevel requests inside the interpreter. All inputs and
// results stay in private memory. This never invokes an engine command.
static const char bindings[] = R"nut(
  ::probeFrom <- "sp_a1_intro1";
  ::probeTarget <- null;
  ::GetMapName <- function() { return ::probeFrom; };
  ::LoopSinglePlayerMaps <- function() { return false; };
  ::Entities <- { FindByName = function(previous, name) { return name; } };
  ::EntFire <- function(name, op, value, delay=0) {
    if (name == "@changelevel" && op == "Changelevel") ::probeTarget = value;
  };
  ::printl <- function(value) {};
  local route = "";
  for (local step=0; step<128; step+=1) {
    route += ::probeFrom + "\n";
    ::probeTarget = null;
    ::RealTransitionFromMap();
    if (::probeTarget == null) return route;
    ::probeFrom = ::probeTarget;
  }
  return null;
)nut";
static bool run(HSQUIRRELVM vm, const char *text, int size, SQBool result) {
    sq_setcompilererrorhandler(vm, diagnostic);
    if (SQ_FAILED(sq_compilebuffer(vm, text, size, "transition", SQTrue))) {
        fprintf(stderr, "Squirrel compile error at line %d\n", line);
        return false;
    }
    sq_pushroottable(vm);
    if (SQ_SUCCEEDED(sq_call(vm, 1, result, SQTrue))) return true;
    sq_getlasterror(vm);
    const char *error = nullptr;
    if (SQ_SUCCEEDED(sq_getstring(vm, -1, &error))) fprintf(stderr, "Squirrel call failed: %.160s\n",error);
    return false;
}
extern "C" int trace_route(const char *text, int len, char *output, int cap) {
    if (len < 1 || len > 1024*1024 || cap < 1 || memchr(text, 0, len)) return -1;
    HSQUIRRELVM vm = sq_open(1024);
    if (!vm) return -2;
    int result = -3;
    if (run(vm, text, len, SQFalse)) {
        result = -4;
        const char *value = nullptr;
        if (run(vm, bindings, sizeof(bindings)-1, SQTrue) &&
            SQ_SUCCEEDED(sq_getstring(vm, -1, &value))) {
            int n = sq_getsize(vm, -1);
            if (n > 0 && n < cap) {
                memcpy(output, value, n);
                result = n;
            }
        }
    }
    sq_close(vm);
    return result;
}
