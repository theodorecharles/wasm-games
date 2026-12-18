#pragma once

#include <cstddef>
#include <cstdint>

namespace mm1 {
struct WaveView {
    // Owned little-endian WAVEFORMATEX. PCM has no extension bytes.
    std::uint8_t format[18] {};
    // Borrowed from the supplied RIFF block. Offset is relative to its start.
    const std::uint8_t* samples {};
    std::uint32_t bytes {};
    std::uint32_t offset {};
};

// format must point to at least 16 readable bytes. bytes counts PCM data.
bool validWaveFormat(const std::uint8_t* format, std::uint32_t bytes) noexcept;

// Reads one complete PCM wave from a bounded block. On failure out is empty.
bool parseWave(const void* data, std::size_t size, WaveView& out) noexcept;
}
