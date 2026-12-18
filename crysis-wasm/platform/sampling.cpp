// Development only, linked out when coverage instrumentation is disabled.
#include <emscripten.h>
#include <cstdint>
extern "C" void __sanitizer_cov_trace_pc_guard_init(uint32_t *a,uint32_t *b) {
    for(;a<b;++a)*a=1;
}
extern "C" void __sanitizer_cov_trace_pc_guard(uint32_t *p) {
    static thread_local uint32_t counter;
    static thread_local double previous;
    if(++counter%500000==0){
        double t=emscripten_get_now();
        if(t-previous>800){
            previous=t;
            EM_ASM({console.warn('Render sample',new Error().stack);});
        }
    }
}
