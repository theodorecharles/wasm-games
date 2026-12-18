#pragma once

#include <emscripten/heap.h>
#include <cstdint>

// Environment number in the pinned dx6/include/eax.h. The original
// audio setup still expects the engine's audio manager implementation.
inline constexpr int EAX_ENVIRONMENT_CITY = 16;

namespace mm1 {
void nextFrame();
void complete();
// Returns -1 without a browser pointer provider, 0 with no change, 1 for a sample.
int pollPointer(float* sample);
void reportFrame(bool driving);
inline bool containsRange(const void* address, std::size_t size)
{
    const auto offset = reinterpret_cast<std::uintptr_t>(address);
    const auto length = emscripten_get_heap_size();
    return offset != 0 && offset < length && size <= length - offset;
}
}
