#pragma once
#include <cstdint>
#include <map>
#include <string>
#include <utility>
#include <vector>

class LithRez;

namespace nolf {
// Deterministic primary score routing. The campaign dispatches player music
// triggers only while locked. Automatic mood changes use the same command
// interface while unlocked. The audio consumer calls advance() at cue end.
class Music {
  public:
    bool load(const LithRez &archives, const std::string &dat);
    bool command(const std::string &message);
    bool advance();

    bool locked() const { return moodLocked; }
    bool eventLocked() const { return eventsLocked; }
    int intensity() const { return current; }
    int volume() const { return gain; }
    const std::string &control() const { return file; }
    // REZ paths include extensions. A DirectMusic segment is distinct from
    // a stand-alone WAV. Empty asset() means no simple waveform is playable.
    const std::string &segment() const;
    const std::string &asset() const;
    std::uint32_t generation() const { return revision; }
    std::string save() const;
    bool restore(const std::string &state);

  private:
    struct Level {
        int repeat = 0, next = 0;
        std::vector<std::string> names;
    };
    std::map<int, Level> levels;
    std::map<std::pair<int, int>, std::string> bridges;
    std::map<std::string, std::string> waves;
    std::string file;
    std::uint32_t revision = 0, scoreId = 0;
    int current = 0, resume = 0, ordinal = 0, pass = 0, bridgeFrom = 0, gain = 0;
    bool moodLocked = false, eventsLocked = false;

    bool parse(const LithRez &archives, const std::string &text);
    bool select(int id, bool transition);
};
} // namespace nolf
