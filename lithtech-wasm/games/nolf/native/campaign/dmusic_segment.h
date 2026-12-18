#pragma once

#include <array>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

class LithRez;

namespace nolf {
struct DMusicInstrument {
    // Only fields selected by flags are active. An empty file means the
    // instrument did not explicitly specify a DLS bank.
    std::uint32_t channel = 0, patch = 0, flags = 0, assignPatch = 0, priority = 0;
    std::array<std::uint32_t, 4> noteRanges{};
    std::uint8_t pan = 0, volume = 0;
    std::int16_t transpose = 0, pitchBendRange = 0;
    std::string file;
    std::array<std::uint8_t, 16> guid{};
};

struct DMusicBand {
    std::int32_t time = 0, physicalTime = 0;
    std::uint32_t group = 1;
    std::string name;
    std::array<std::uint8_t, 16> guid{};
    std::vector<DMusicInstrument> instruments;
    // Pass just the children of a RIFF DMBD, excluding the form identifier.
    bool parse(std::string_view children);
};

// Authored metadata only. No synthesis or selection of a substitute patch.
// Times are signed MUSIC_TIME ticks. Keep group masks when combining tracks.
struct DMusicSegment {
    static constexpr int ppq = 768;
    struct Track {
        std::string type;
        std::uint32_t position, group, flags, priority;
    };
    struct Tempo {
        std::int32_t time;
        double bpm;
        std::uint32_t group;
    };
    struct Meter {
        std::int32_t time;
        std::uint8_t beats;
        std::uint16_t beat, grids;
        std::uint32_t group;
        std::int64_t gridTicks(std::int32_t grid) const {
            return beat && grids ? std::int64_t(grid) * (4 * ppq) / (std::int64_t(beat) * grids) : 0;
        }
        std::int64_t measureTicks() const { return gridTicks(std::int32_t(beats) * grids); }
    };
    struct Style {
        std::int32_t time = 0;
        std::uint32_t group = 1;
        std::string file;
        std::array<std::uint8_t, 16> guid{};
    };
    struct Command {
        std::int32_t time;
        std::uint16_t measure;
        std::uint8_t beat, command, groove, range, repeat;
        std::uint32_t group;
    };
    struct Mute {
        std::int32_t time;
        std::uint32_t channel, map, group;
    };
    struct SubChord {
        std::uint32_t chordPattern, scalePattern, inversions, levels;
        std::uint8_t chordRoot, scaleRoot;
    };
    struct Chord {
        std::int32_t time;
        std::uint16_t measure;
        std::uint8_t beat;
        std::uint32_t group, scale;
        std::vector<SubChord> subChords;
    };
    std::int32_t length = 0, playStart = 0, loopStart = 0, loopEnd = 0;
    std::uint32_t repeats = 0, resolution = 0, flags = 0, reserved = 0;
    std::int64_t referenceLength = 0;
    std::string name;
    std::array<std::uint8_t, 16> guid{};
    std::vector<Track> tracks;
    std::vector<Tempo> tempos;
    std::vector<Meter> meters;
    std::vector<Style> styles;
    // Some authored strf entries carry a timestamp with no style object.
    std::vector<Style> styleMarkers;
    std::vector<DMusicBand> bands;
    std::vector<Command> commands;
    std::vector<Mute> mutes;
    std::vector<Chord> chords;
    std::uint32_t sequenceEvents = 0, sequenceCurves = 0;

    // Paths include MUSIC/ and the .SGT suffix. Failure clears stale state.
    bool parse(std::string_view bytes);
    bool load(const LithRez &archives, const std::string &path);
    // Elapsed seconds from tick zero, excluding repeats. Use the current
    // style tempo as fallback when a segment omits the initial tempo.
    double seconds(std::int32_t tick, double fallbackBpm = 120) const;
};
} // namespace nolf
