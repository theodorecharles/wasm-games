#include "web_wave.h"

#include <cstdio>
#include <cstring>
#include <vector>

namespace {
using Bytes = std::vector<std::uint8_t>;

#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "line %d: %s\n", __LINE__, #expr); return 1; } } while (false)

void put32(Bytes& b, std::size_t offset, std::uint32_t n)
{
    for (int i = 0; i < 4; ++i) b[offset + i] = static_cast<std::uint8_t>(n >> (8 * i));
}

Bytes format(unsigned channels, unsigned bits, unsigned hz)
{
    Bytes result(16);
    result[0] = 1;
    result[2] = static_cast<std::uint8_t>(channels);
    result[14] = static_cast<std::uint8_t>(bits);
    result[12] = static_cast<std::uint8_t>(channels * bits / 8);
    put32(result, 4, hz);
    put32(result, 8, hz * result[12]);
    return result;
}

Bytes header()
{
    return {'R', 'I', 'F', 'F', 4, 0, 0, 0, 'W', 'A', 'V', 'E'};
}

std::size_t chunk(Bytes& b, const char (&id)[5], const Bytes& payload)
{
    b.insert(b.end(), id, id + 4);
    b.resize(b.size() + 4);
    put32(b, b.size() - 4, payload.size());
    const auto offset = b.size();
    b.insert(b.end(), payload.begin(), payload.end());
    if (payload.size() & 1u) b.push_back(0);
    put32(b, 4, b.size() - 8);
    return offset;
}

bool rejected(const void* ptr, std::size_t size)
{
    static const std::uint8_t sentinel = 9;
    mm1::WaveView out {{7}, &sentinel, 11, 99};
    if (mm1::parseWave(ptr, size, out) || out.samples || out.bytes || out.offset) return false;
    for (auto b : out.format)
        if (b) return false;
    return true;
}

bool rejected(const Bytes& b) { return rejected(b.data(), b.size()); }
}

int main()
{
    mm1::WaveView out;
    CHECK(rejected(nullptr, 128));
    CHECK(!mm1::validWaveFormat(nullptr, 4));
    for (unsigned channels : {1u, 2u}) {
        for (unsigned bits : {8u, 16u}) {
            for (unsigned rate : {8000u, 11025u, 22050u, 44100u, 48000u, 96000u}) {
                auto fmt = format(channels, bits, rate);
                const auto frame = fmt[12];
                Bytes pcm(3 * frame, 0x80);
                CHECK(mm1::validWaveFormat(fmt.data(), pcm.size()));
                CHECK(!mm1::validWaveFormat(fmt.data(), 0));
                if (frame > 1) CHECK(!mm1::validWaveFormat(fmt.data(), pcm.size() - 1));
                for (auto length : {16u, 18u}) {
                    fmt.resize(length);
                    auto b = header();
                    chunk(b, "JUNK", {1, 2, 3});
                    const auto start = chunk(b, "fmt ", fmt);
                    chunk(b, "fact", {});
                    const auto offset = chunk(b, "data", pcm);
                    chunk(b, "LIST", {4, 5});
                    const auto riffSize = b.size();
                    b.push_back(0xaa); // Bytes in the archive beyond the RIFF.
                    b.insert(b.begin(), 0xcc); // Force a non-aligned slice.
                    auto* src = b.data() + 1;
                    CHECK(mm1::parseWave(src, riffSize + 1, out));
                    CHECK(out.offset == offset && out.samples == src + offset && out.bytes == pcm.size());
                    CHECK(std::memcmp(out.samples, pcm.data(), pcm.size()) == 0);
                    CHECK(std::memcmp(out.format, fmt.data(), length) == 0 && !out.format[16] && !out.format[17]);
                    for (std::size_t end = 0; end < riffSize; ++end) CHECK(rejected(src, end));
                    src[start] = 0;
                    src[offset] = 0x41;
                    CHECK(out.format[0] == 1 && out.samples[0] == 0x41);
                }
            }
        }
    }

    // The last byte of an odd mono sample sometimes ends the RIFF directly.
    auto odd = header();
    chunk(odd, "fmt ", format(1, 8, 8000));
    chunk(odd, "data", {0, 128, 255});
    odd.pop_back();
    put32(odd, 4, odd.size() - 8);
    CHECK(mm1::parseWave(odd.data(), odd.size(), out) && out.bytes == 3 && out.samples[2] == 255);

    const auto fmt = format(2, 16, 44100);
    const Bytes pcm {0, 0x80, 0xff, 0x7f};
    auto b = header();
    CHECK(rejected(b));
    chunk(b, "fmt ", fmt);
    CHECK(rejected(b));
    auto bad = b;
    chunk(bad, "data", {});
    CHECK(rejected(bad));
    bad = b;
    chunk(bad, "data", {1, 2, 3});
    CHECK(rejected(bad));
    bad = b;
    chunk(bad, "fmt ", fmt);
    chunk(bad, "data", pcm);
    CHECK(rejected(bad));
    bad = header();
    chunk(bad, "data", pcm);
    chunk(bad, "fmt ", fmt);
    CHECK(rejected(bad));
    chunk(b, "data", pcm);
    CHECK(mm1::parseWave(b.data(), b.size(), out) && out.offset == 44);
    bad = b;
    chunk(bad, "data", pcm);
    CHECK(rejected(bad));
    for (int pos : {0, 8, 12, 36}) {
        bad = b;
        bad[pos] = 0;
        CHECK(rejected(bad));
    }
    for (int pos : {4, 16, 40}) {
        for (auto length : {0u, 3u, 0xfffffff8u, 0xffffffffu}) {
            bad = b;
            put32(bad, pos, length);
            CHECK(rejected(bad));
        }
    }
    for (unsigned n = 1; n < 8; ++n) {
        bad = b;
        bad.resize(bad.size() + n);
        put32(bad, 4, bad.size() - 8);
        CHECK(rejected(bad)); // Incomplete trailing header inside the RIFF.
    }
    bad = b;
    const auto tail = chunk(bad, "JUNK", {});
    put32(bad, tail - 4, 0xffffffffu);
    CHECK(rejected(bad));
    for (unsigned n : {0u, 14u, 15u, 17u, 18u}) {
        auto shortFormat = fmt;
        shortFormat.resize(n, 1);
        bad = header();
        chunk(bad, "fmt ", shortFormat);
        chunk(bad, "data", pcm);
        CHECK(rejected(bad));
    }
    for (auto rate : {0u, 7999u, 96001u, 0xffffffffu})
        CHECK(!mm1::validWaveFormat(format(1, 8, rate).data(), 4));
    for (unsigned channels : {0u, 3u, 4u})
        CHECK(!mm1::validWaveFormat(format(channels, 8, 48000).data(), 12));
    for (unsigned bits : {0u, 4u, 24u, 32u})
        CHECK(!mm1::validWaveFormat(format(1, bits, 44100).data(), 12));
    for (int pos : {0, 1, 3, 8, 11, 12, 13, 15}) {
        auto changed = fmt;
        changed[pos] ^= 2;
        CHECK(!mm1::validWaveFormat(changed.data(), 4));
        bad = header();
        chunk(bad, "fmt ", changed);
        chunk(bad, "data", pcm);
        CHECK(rejected(bad));
    }
    return 0;
}
