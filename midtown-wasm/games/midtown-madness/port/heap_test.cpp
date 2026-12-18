#include <mem/cmd_param-inl.h>
#include "memory/allocator.h"
#include "memory/stub.h"
#include "memory/valloc.h"

int main()
{
    if (CURHEAP != StaticAllocator() || !CURHEAP->IsInitialized()) return 1;
    for (int count : {1, 2}) {
        ALLOCATOR.SetDebug(count == 2);
        CURHEAP = &ALLOCATOR;
        SAFEHEAP.Init(130000, count);
        if (ALLOCATOR.GetHeapSize() != 131072) return 2;
        auto* first = ALLOCATOR.GetHeapStart();
        const auto baseline = ALLOCATOR.GetHeapUsed();
        for (unsigned step = 0; step < 4; ++step) {
            auto* data = static_cast<unsigned char*>(arts_calloc(32, 8));
            if (!data || arts_msize(data) < 256) return 3;
            for (unsigned i = 0; i < 256; ++i) {
                if (data[i]) return 4;
                data[i] = static_cast<unsigned char>(i);
            }
            auto* bigger = static_cast<unsigned char*>(arts_realloc(data, 5000));
            if (!bigger) return 5;
            for (unsigned i = 0; i < 256; ++i)
                if (bigger[i] != static_cast<unsigned char>(i)) return 6;
            void* aligned = arts_aligned_alloc(1027, 64);
            if (!aligned || reinterpret_cast<usize>(aligned) % 64) return 7;
            arts_free(bigger);
            arts_aligned_free(aligned, 64);
            ALLOCATOR.SanityCheck();
            if (ALLOCATOR.GetHeapUsed() != baseline) return 8;
            if (arts_calloc(SIZE_MAX, 2)) return 9;
            SAFEHEAP.Restart();
            if ((ALLOCATOR.GetHeapStart() == first) != ((step + 1) % count == 0)) return 10;
        }
        SAFEHEAP.Kill();
        if (ALLOCATOR.IsInitialized() || CURHEAP != StaticAllocator()) return 11;
    }
    return 0;
}
