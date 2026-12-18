#pragma once
#include <array>
#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

class LithRez;

namespace nolf {
// Authored DLS1 ART1 connections, retaining the signed 16.16 scale.
struct DlsConnection {
    std::uint16_t source = 0, control = 0, destination = 0, transform = 0;
    std::int32_t scale = 0;
};

struct DlsRegion {
    std::uint32_t patch = 0;
    std::uint16_t keyLow = 0, keyHigh = 0, velocityLow = 0, velocityHigh = 0;
    std::uint16_t keyGroup = 0, options = 0;
    const std::int16_t *samples = nullptr; // Mono PCM owned by the bank.
    std::uint32_t frames = 0, sampleRate = 0;
    std::uint32_t loopStart = 0, loopLength = 0; // Zero length means one shot.
    std::uint16_t unityNote = 0;
    std::int16_t fineTune = 0; // cents
    std::int32_t attenuation = 0; // signed 16.16 tenths of a decibel
    std::vector<DlsConnection> connections;

    // Source frames per output frame. Fractional keys allow pitch modulation.
    double step(double key, unsigned outputRate) const;
    double gain() const; // Linear sample-level multiplier, before envelopes.
    // Constant (source/control/transform zero) ART1 scale in DLS units.
    double parameter(std::uint16_t destination, double fallback = 0) const;
};

// One DLS collection. Moving the bank retains sample pointers. Reloading,
// including a failed reload, invalidates all prior pointers into that bank.
class DlsBank {
  public:
    DlsBank() = default;
    DlsBank(DlsBank &&) noexcept = default;
    DlsBank &operator=(DlsBank &&) noexcept = default;
    DlsBank(const DlsBank &) = delete;
    DlsBank &operator=(const DlsBank &) = delete;

    bool load(const LithRez &archives, const std::string &asset);
    bool parse(std::string_view data);
    // A DirectMusic bins.dwPatch is already encoded. Only convert raw INSH.
    static constexpr std::uint32_t patch(std::uint32_t bank, std::uint32_t program) {
        return (bank & 0x80000000u) | ((bank & 0x7f7fu) << 8) | program;
    }
    const DlsRegion *find(std::uint32_t patch, int key, int velocity) const;
    const std::vector<DlsRegion> &regions() const { return regions_; }
    std::size_t waveCount() const { return waveCount_; }
    std::size_t sampleCount() const { return samples_.size(); }
    bool hasGuid() const { return hasGuid_; }
    const std::array<std::uint8_t, 16> &guid() const { return guid_; }

  private:
    std::vector<std::int16_t> samples_;
    std::vector<DlsRegion> regions_;
    std::size_t waveCount_ = 0;
    bool hasGuid_ = false;
    std::array<std::uint8_t, 16> guid_{};
};
} // namespace nolf
