#pragma once

#include "DiskUtils.h"
#include <algorithm>
#include <array>
#include <atomic>
#include <cstring>
#include <emscripten.h>
#include <emscripten/threading.h>
#include <stdexcept>

namespace Ps2Disc {
constexpr uint32 BlockBytes = 256 * 1024;
constexpr uint64 MaxBytes = 16ULL * 1024 * 1024 * 1024;
constexpr const char* Path = "/dev/ps2-media.iso";
inline thread_local uint64 discBytes = 0;

// The VM thread waits. The main thread stays available to fetch the requested
// bytes, pump GS commands, service input, and present audio. A late response
// can write only to this permanent transfer slot and only for its own ticket.
inline std::array<uint8, BlockBytes> transfer;
inline std::atomic<int32_t> pending{0};
inline unsigned ticketCounter = 0;

inline void readBlock(uint64 start, uint32 count, uint8* destination) {
    if (emscripten_is_main_runtime_thread()) throw std::logic_error("Disc read on the main thread.");
    const int ticket = 1 + (ticketCounter++ & 0x3fffffff);
    pending.store(ticket);
    MAIN_THREAD_ASYNC_EM_ASM({
        const word = $0 >>> 2;
        const dest = $1 >>> 0;
        const start = $2;
        const size = $3;
        const ticket = $4;
        Promise.resolve().then(() => Module['readDiscChunk'](start, size)).then(bytes => {
            if (!(bytes instanceof Uint8Array) || bytes.length !== size) {
                throw new Error('Invalid disc block.');
            }
            if (Atomics.compareExchange(HEAP32, word, ticket, -2) !== ticket) return;
            HEAPU8.set(bytes, dest);
            Atomics.store(HEAP32, word, 0);
            Atomics.notify(HEAP32, word, 1);
        }).catch(error => {
            console.error('[ps2] Disc I/O failed', error);
            if (Atomics.compareExchange(HEAP32, word, ticket, -1) === ticket) {
                Atomics.notify(HEAP32, word, 1);
            }
        });
    }, &pending, transfer.data(), static_cast<double>(start), count, ticket);
    const double end = emscripten_get_now() + 30000;
    for (;;) {
        int status = pending.load();
        if (!status) break;
        if (status == -1) throw std::runtime_error("Unable to read the disc.");
        if (emscripten_get_now() >= end && status == ticket &&
            pending.compare_exchange_strong(status, -1)) {
            throw std::runtime_error("Disc read timed out.");
        }
        emscripten_futex_wait(&pending, status, 250);
    }
    std::memcpy(destination, transfer.data(), count);
}

class Stream final : public Framework::CStream {
    struct Block {
        uint64 offset = MaxBytes;
        std::array<uint8, BlockBytes> data;
    };
    std::array<Block, 8> cache;
    uint64 position = 0;
    const uint64 size;

public:
    explicit Stream(uint64 size) : size(size) {
        if (!size || size > MaxBytes || size % 2048) throw std::invalid_argument("Invalid ISO length.");
    }
    void Seek(int64 delta, Framework::STREAM_SEEK_DIRECTION whence) override {
        int64 base;
        switch (whence) {
        case Framework::STREAM_SEEK_SET: base = 0; break;
        case Framework::STREAM_SEEK_CUR: base = position; break;
        case Framework::STREAM_SEEK_END: base = size; break;
        default: throw std::invalid_argument("Invalid ISO seek origin.");
        }
        if (delta < -base || delta > static_cast<int64>(size) - base) {
            throw std::out_of_range("ISO seek outside the disc.");
        }
        position = base + delta;
    }
    uint64 Tell() override { return position; }
    uint64 GetLength() override { return size; }
    bool IsEOF() override { return position == size; }
    uint64 Write(const void*, uint64) override { throw std::runtime_error("Read-only ISO."); }

    uint64 Read(void* buffer, uint64 requested) override {
        const uint64 count = std::min(requested, size - position);
        auto* output = static_cast<uint8*>(buffer);
        for (uint64 done = 0; done < count;) {
            const uint64 blockStart = position - position % BlockBytes;
            auto& block = cache[(position / BlockBytes) % cache.size()];
            if (block.offset != blockStart) {
                const auto length = static_cast<uint32>(std::min<uint64>(BlockBytes, size - blockStart));
                readBlock(blockStart, length, block.data.data());
                block.offset = blockStart;
            }
            const auto offset = static_cast<uint32>(position % BlockBytes);
            const auto length = static_cast<uint32>(std::min<uint64>(count - done, BlockBytes - offset));
            std::memcpy(output + done, block.data.data() + offset, length);
            position += length;
            done += length;
        }
        return count;
    }
};

inline std::unique_ptr<Framework::CStream> open(const fs::path& path) {
    if (path != Path) return {};
    return std::make_unique<Stream>(discBytes);
}

inline void mount(uint64 size) {
    discBytes = size;
    DiskUtils::imageStreamFactory = open;
}
}
