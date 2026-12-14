// Four bounded read slots. The archive offset is independent of the staging address.
#include <stdint.h>

#define EXPOSE(name) __attribute__((export_name(#name)))
enum { SLOTS = 4, CAPACITY = 65536, FREE = 0, WRITING = 1, READY = 2 };
_Static_assert(sizeof(void *) == 8, "This probe requires wasm64.");

static struct {
    uint32_t state;
    uint32_t size;
    uint64_t offset;
    uint8_t data[CAPACITY];
} slots[SLOTS];

EXPOSE(reserve)
uint32_t reserve(uint32_t slot, uint64_t offset, uint32_t count, uint64_t length) {
    if (slot >= SLOTS || count == 0 || offset >= length) return 0;
    uint32_t expected = FREE;
    if (!__atomic_compare_exchange_n(&slots[slot].state, &expected, WRITING, 0,
                                     __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return 0;
    if (count > CAPACITY) count = CAPACITY;
    if (length - offset < count) count = (uint32_t)(length - offset);
    slots[slot].offset = offset;
    slots[slot].size = count;
    return count;
}

EXPOSE(buffer)
uintptr_t buffer(uint32_t i) {
    return i < SLOTS ? (uintptr_t)slots[i].data : 0;
}

EXPOSE(publish)
uint32_t publish(uint32_t i, uint32_t size) {
    if (i >= SLOTS || __atomic_load_n(&slots[i].state, __ATOMIC_RELAXED) != WRITING
        || slots[i].size != size) return 0;
    __atomic_store_n(&slots[i].state, READY, __ATOMIC_RELEASE);
    return 1;
}

EXPOSE(matches)
uint32_t matches(uint32_t i, uint64_t offset) {
    if (i >= SLOTS || __atomic_load_n(&slots[i].state, __ATOMIC_ACQUIRE) != READY) return 0;
    return slots[i].offset == offset ? slots[i].size : 0;
}

EXPOSE(checksum)
uint32_t checksum(uint32_t i) {
    if (i >= SLOTS || __atomic_load_n(&slots[i].state, __ATOMIC_ACQUIRE) != READY) return 0;
    uint32_t hash = 2166136261u;
    for (uint32_t n = 0; n < slots[i].size; ++n)
        hash = (hash ^ slots[i].data[n]) * 16777619u;
    return hash;
}

// Only the current owner may recycle its slot, including an interrupted reservation.
EXPOSE(release)
void release(uint32_t i) {
    if (i < SLOTS) __atomic_store_n(&slots[i].state, FREE, __ATOMIC_RELEASE);
}
