#include "tier0/platform.h"
#include "tier0/fasttimer.h"
#include <cstdio>
#include <cstring>

int main() {
    const auto &caps = GetCPUInformation();
    if (!caps.m_szProcessorID || std::strcmp(caps.m_szProcessorID,"WebAssembly") ||
        !caps.m_nLogicalProcessors || !caps.m_bSSE || !caps.m_bSSE2 ||
        caps.m_bRDTSC || caps.m_bMMX || caps.m_bSSE3 || caps.m_bSSE42) return 1;
    if (caps.m_Speed != 1000000000LL || g_ClockSpeed != 1000000000ULL) return 2;
    const double before = emscripten_get_now();
    CCycleCount t0, t1;
    t0.Sample();
    // A bounded wait is sufficient to cross a timer quantum under Node.
    for (int i=0; i<1000000 && emscripten_get_now()-before<3; ++i) {}
    t1.Sample();
    const double after = emscripten_get_now();
    const double elapsed = t1.GetMicrosecondsF() - t0.GetMicrosecondsF();
    if (!(elapsed>0 && elapsed<=(after-before)*1000+5)) return 3;
    std::printf("PASS WASM features, clock calibration and monotonic samples (%.1f us)\n",elapsed);
    return 0;
}
