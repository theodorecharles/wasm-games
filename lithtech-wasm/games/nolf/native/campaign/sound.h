#pragma once

#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>

class LithRez;

namespace nolf {
// One synchronous stream per sound. Decode on the loading thread, then queue
// the returned interleaved, signed 16-bit frames for the playback device.
class Sound {
  public:
    Sound();
    ~Sound();
    Sound(Sound &&) noexcept;
    Sound &operator=(Sound &&) noexcept;
    Sound(const Sound &) = delete;
    Sound &operator=(const Sound &) = delete;

    // Accept a REZ path with or without .wav. A failed load clears the stream.
    bool load(const LithRez &archives, const std::string &asset);
    // Pass the transmission sound ID, distinct from the localized text ID.
    bool loadTransmission(const LithRez &archives, std::uint32_t soundId);
    unsigned channels() const;
    unsigned sampleRate() const;
    // Provide space for frames * channels() samples. A short read ends the
    // stream. Use failed() to distinguish a decoding or I/O error from EOF.
    std::size_t read(std::int16_t *out, std::size_t frames);
    bool rewind();
    bool eof() const;
    bool failed() const;
    void close();

  private:
    struct Stream;
    std::unique_ptr<Stream> stream;
};
} // namespace nolf
