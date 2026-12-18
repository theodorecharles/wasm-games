// CryCommon.cpp is compiled once per engine module. Keep one clock
// implementation for all modules and use the same epoch for both queries.
#include <emscripten/emscripten.h>
#include <emscripten/threading.h>
__attribute__((weak)) bool QueryPerformanceFrequency(LARGE_INTEGER *freq) {
    if(!freq) return false;
    freq->QuadPart=1000000;
    return true;
}
__attribute__((weak)) bool QueryPerformanceCounter(LARGE_INTEGER *counter) {
    if(!counter) return false;
    counter->QuadPart=static_cast<long long>(emscripten_get_now()*1000.0);
    return true;
}
__attribute__((weak)) void OutputDebugString(const char *s) {
    if(s) fputs(s, stderr);
}
__attribute__((weak)) void DebugBreak() { __builtin_trap(); }
__attribute__((weak)) DWORD GetCurrentThreadId() {
    return (DWORD)(uintptr_t)pthread_self();
}
__attribute__((weak)) DWORD Sleep(DWORD ms) {
    emscripten_thread_sleep(ms);
    return 0;
}
