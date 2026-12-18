#include "web_wave.h"

#include <cstring>
#include <limits>

namespace mm1 {
namespace {
std::uint32_t read16(const std::uint8_t* p) noexcept
{
    return std::uint32_t(p[0]) | (std::uint32_t(p[1]) << 8);
}

std::uint32_t read32(const std::uint8_t* p) noexcept
{
    return read16(p) | (read16(p + 2) << 16);
}
}

bool validWaveFormat(const std::uint8_t* format, std::uint32_t bytes) noexcept
{
    if (!format || !bytes || read16(format) != 1) return false;
    const auto channels = read16(format + 2);
    const auto rate = read32(format + 4);
    const auto bits = read16(format + 14);
    if ((channels != 1 && channels != 2) || (bits != 8 && bits != 16) ||
        rate < 8000 || rate > 96000) return false;
    const auto frame = channels * (bits / 8);
    return read16(format + 12) == frame && read32(format + 8) == rate * frame &&
           bytes % frame == 0;
}

bool parseWave(const void* data, std::size_t size, WaveView& out) noexcept
{
    out = {};
    const auto* src = static_cast<const std::uint8_t*>(data);
    if (!src || size < 12 || std::memcmp(src, "RIFF", 4) || std::memcmp(src + 8, "WAVE", 4))
        return false;
    const auto declared = read32(src + 4);
    if (declared < 4 || declared > size - 8 ||
        declared > std::numeric_limits<std::uint32_t>::max() - 8) return false;
    const std::size_t end = declared + 8;
    const std::uint8_t* format = nullptr;
    WaveView view;
    for (std::size_t pos = 12; pos < end;) {
        if (end - pos < 8) return false;
        const auto* tag = src + pos;
        const auto length = read32(tag + 4);
        pos += 8;
        if (length > end - pos) return false;

        if (!std::memcmp(tag, "fmt ", 4)) {
            // PCM is stored as a 16-byte base or with a zero extension count.
            if (format || (length != 16 && length < 18)) return false;
            format = src + pos;
            if (length >= 18 && read16(format + 16) != 0) return false;
        } else if (!std::memcmp(tag, "data", 4)) {
            if (view.samples || !validWaveFormat(format, length)) return false;
            std::memcpy(view.format, format, 16);
            view.samples = src + pos;
            view.bytes = length;
            view.offset = static_cast<std::uint32_t>(pos);
        }

        pos += length;
        // Some writers omit the final pad after an odd 8-bit mono payload.
        // Between chunks RIFF always places the next header on a word boundary.
        if ((length & 1u) && pos < end) ++pos;
    }
    if (!view.samples) return false;
    out = view;
    return true;
}
}
