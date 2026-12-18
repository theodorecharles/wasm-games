#pragma once
#include <cstdint>
#include <string>

namespace nolf {
struct WorldObject;

// Passive CAI dialogue receiver. The caller owns state eligibility, mixed
// command dispatch and the checkpoint binding to the original level text.
struct ActorActivation {
    bool load(const WorldObject &object);
    bool configure(const std::string &singleCommand);
    bool enabled(bool stateAllows = true) const;
    // True means a toggle was accepted. Its new side may have no command.
    // A nonempty result is the complete authored string, including separators.
    bool activate(std::string &out, bool stateAllows = true);
    uint8_t flags() const { return bits; }
    bool restore(uint8_t flags);

  private:
    enum : uint8_t { On = 1, Off = 2, Activated = 4, Always = 8, Preserve = 16 };
    std::string on, off;
    uint8_t bits = 0;
};
} // namespace nolf
