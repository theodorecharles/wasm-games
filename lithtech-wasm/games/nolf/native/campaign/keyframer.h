#pragma once
#include "objects_v66.h"
#include <functional>
#include <memory>

namespace nolf {
// Transform target is the moved object, payload its controlling keyframer.
// Finished targets the controller. Commands go to CommandMgr, named messages
// to the target object. Loop sound starts/stops are paired by controller.
struct KeyEvent {
    enum Kind { Transform, Message, Command, Sound, StartSound, StopSound, Print, Finished } kind;
    std::string target;
    std::string payload;
    Vec3 position{};
    std::array<float, 4> rotation{0, 0, 0, 1}; // LT quaternion x, y, z, w
    float radius = 0;
    bool push = false, teleport = false;
};

class KeyFramer {
  public:
    KeyFramer();
    ~KeyFramer();
    KeyFramer(const KeyFramer &) = delete;
    KeyFramer &operator=(const KeyFramer &) = delete;

    // Consumes the DAT object table in file order. CinematicTrigger ordinals
    // start at 1 and include triggers without cameras or keyframers.
    bool load(const std::vector<WorldObject> &objects);
    // Set after load. A false lookup uses the object's DAT or last keyed pose.
    using TargetLookup = std::function<bool(const std::string &, Vec3 &)>;
    void setTargetLookup(TargetLookup lookup);
    bool send(const std::string &target, const std::string &message);
    bool tick(float seconds);
    std::vector<KeyEvent> drain();
    std::string save() const;
    bool restore(const std::string &data);

  private:
    struct State;
    std::unique_ptr<State> state;
};
} // namespace nolf
