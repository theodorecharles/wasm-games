#include "Utils/AlignedAlloc.h"
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <limits>
#include <new>

int main()
{
    // UE script layouts end at the last field, including trailing bytes;
    // parameterless functions also need a valid frame base address.
    const std::size_t cases[][2]={{1,0},{1,1},{2,7},{4,52},{4,127},{8,9},{16,33}};
    for(const auto& test:cases) {
        void* memory=AlignedAlloc(test[0],test[1]);
        if(!memory || reinterpret_cast<std::uintptr_t>(memory)%test[0]) {
            std::fprintf(stderr,"Allocation failed: alignment=%zu size=%zu\n",test[0],test[1]);
            return 1;
        }
        std::memset(memory,0x5a,test[1]);
        for(std::size_t i=0;i<test[1];++i) if(static_cast<unsigned char*>(memory)[i]!=0x5a) return 2;
        AlignedFree(memory);
    }
    bool rejected=false;
    try { AlignedFree(AlignedAlloc(16,std::numeric_limits<std::size_t>::max())); }
    catch(const std::bad_alloc&) { rejected=true; }
    if(!rejected) return 3;
    std::puts("Aligned allocation regression passed");
}
