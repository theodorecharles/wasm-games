#pragma once
#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>

class LithRez;

namespace nolf {
// A single finite DirectMusic segment, using only its REZ schedule and DLS
// samples. The caller handles segment sequencing, repeats and master gain.
class DMusicStream {
  public:
    DMusicStream();
    ~DMusicStream();
    DMusicStream(DMusicStream &&) noexcept;
    DMusicStream &operator=(DMusicStream &&) noexcept;
    DMusicStream(const DMusicStream &) = delete;
    DMusicStream &operator=(const DMusicStream &) = delete;

    // Failed loads clear any prior segment. Successful loads require no more
    // archive I/O and can be rewound even after the archives are closed.
    bool load(const LithRez &archives, const std::string &segment);
    unsigned sampleRate() const;
    std::size_t skippedNotes() const; // Unresolved schedule or DLS bindings.
    std::size_t patternChoices() const; // Deterministically resolved groove choices.
    // Provide space for 2 * frames signed interleaved stereo samples.
    // Returns a frame count, zero at EOF, negative on error.
    int read(std::int16_t *out, int frames);
    bool rewind();

  private:
    struct State;
    std::unique_ptr<State> state;
};
} // namespace nolf
