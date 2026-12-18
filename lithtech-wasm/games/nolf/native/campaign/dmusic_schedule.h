#pragma once
#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

class LithRez;

namespace nolf {
struct DMusicNote {
    double start = 0, duration = 0; // seconds from the segment play start
    std::string bank; // Full REZ path including .DLS
    std::uint32_t patch = 0;
    int key = 0, velocity = 0, channel = 0;
    float volume = 1, pan = 0;
};

class DMusicSchedule {
  public:
    // Duration of a known timeline, including finite repeats. A positive
    // result does not imply its instrument and pattern data are playable.
    static double timing(const LithRez &archives, const std::string &segmentPath);
    bool load(const LithRez &archives, const std::string &segmentPath);
    double duration() const { return duration_; }
    const std::vector<DMusicNote> &notes() const { return notes_; }
    std::size_t skippedNotes() const { return skipped_; }
    // Number of commands with multiple eligible grooves resolved in file order.
    std::size_t patternChoices() const { return choices_; }

  private:
    std::vector<DMusicNote> notes_;
    double duration_ = 0;
    std::size_t skipped_ = 0, choices_ = 0;
};
} // namespace nolf
