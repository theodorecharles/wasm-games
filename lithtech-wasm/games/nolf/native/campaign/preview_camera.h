#pragma once
#include "runtime.h"

namespace nolf {
// View angles are in render_v66 radians. Positive pitch looks up, and
// positive roll about local +Z rotates the camera's right axis toward up.
// The player retains an independent view during authored camera sequences.
class PreviewCamera {
  public:
    bool load(const std::vector<WorldObject> &objects);
    void handle(const Event &event);
    void tick(float seconds);
    bool active() const;
    bool allowsMovement() const;
    Vec3 position(Vec3 eye) const;
    float yaw() const;
    float pitch() const;
    float roll() const;
    void look(float yawDelta, float pitchDelta);
    void setLook(float yaw, float pitch);
    std::string save() const;
    bool restore(const std::string &bytes);

  private:
    struct View {
        std::string name;
        Vec3 pos{};
        float yaw = 0, pitch = 0, roll = 0, duration = 0, remaining = 0;
        bool live = false, oneTime = false, removed = false, allowMovement = false;
        void turn(bool on);
    };
    const View *current() const;
    std::vector<View> cameras;
    float playerYaw = 0, playerPitch = 0, playerRoll = 0;
    uint32_t identity = 0;
    bool loaded = false;
};
} // namespace nolf
