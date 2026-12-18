#pragma once

#include "dmusic_segment.h"
#include <array>
#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

class LithRez;

namespace nolf {
// Authored DirectMusic style metadata. Times are signed ticks at 768 PPQ
// except gridStart, which is in the owning part's grid units.
struct DMusicStyle {
    using Guid = std::array<uint8_t, 16>;
    static constexpr int ppq = 768;
    struct Meter {
        uint8_t beats = 0;
        uint16_t beat = 0, grids = 0;
        int64_t gridTicks(int32_t grid) const {
            return beat && grids ? int64_t(grid) * (4 * ppq) / (int64_t(beat) * grids) : 0;
        }
        int64_t measureTicks() const { return gridTicks(int32_t(beats) * grids); }
    };
    struct Note {
        int32_t gridStart = 0, duration = 0;
        uint32_t variation = 0;
        int16_t timeOffset = 0;
        uint16_t musicValue = 0;
        uint8_t velocity = 0, timeRange = 0, durationRange = 0, velocityRange = 0;
        uint8_t inversion = 0, playMode = 0, flags = 0;
    };
    struct Curve {
        int32_t gridStart = 0, duration = 0, resetDuration = 0;
        uint32_t variation = 0;
        int16_t timeOffset = 0, startValue = 0, endValue = 0, resetValue = 0;
        uint8_t type = 0, shape = 0, controller = 0, flags = 0;
        uint16_t paramType = 0, mergeIndex = 0;
    };
    struct Part {
        Guid guid{};
        Meter meter;
        std::array<uint32_t, 32> variationChoices{};
        uint16_t measures = 0;
        uint8_t playMode = 0, invertUpper = 0, invertLower = 0;
        uint32_t flags = 0;
        std::vector<Note> notes;
        std::vector<Curve> curves;
    };
    struct Ref {
        std::string name;
        Guid guid{};
        std::size_t part = 0; // Resolved index in parts, never an inferred channel.
        uint32_t channel = 0;
        uint16_t logicalPart = 0;
        uint8_t variationLock = 0, subChordLevel = 0, priority = 0, randomVariation = 0;
    };
    struct Pattern {
        std::string name;
        Meter meter;
        uint8_t grooveBottom = 0, grooveTop = 0, destGrooveBottom = 0, destGrooveTop = 0;
        uint16_t embellishment = 0, measures = 0;
        uint32_t flags = 0;
        bool motif = false;
        uint32_t repeats = 0, resolution = 0;
        int32_t playStart = 0, loopStart = 0, loopEnd = 0;
        std::vector<uint32_t> rhythm;
        std::vector<Ref> refs;
    };
    Guid guid{};
    std::string name;
    Meter meter;
    double tempo = 0;
    std::vector<DMusicBand> bands;
    std::vector<Part> parts;
    std::vector<Pattern> patterns;

    // Paths include the MUSIC/ prefix and .STY suffix. Failure clears output.
    bool load(const LithRez &archives, const std::string &path);
    bool parse(std::string_view bytes);
};
} // namespace nolf
