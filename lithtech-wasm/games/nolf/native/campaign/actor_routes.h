#pragma once
#include "runtime.h"
#include "actor_animation.h"
#include <functional>

namespace nolf {

// Script-facing state only. The owner supplies the level objects and the text
// of ATTRIBUTES/AIBUTES. The host retains audio, collision and event dispatch.
struct ActorPose {
    Vec3 position{};
    float yaw = 0;
    bool moving = false;
    std::string waypoint;
    std::string mood;
    std::string animation;
    uint32_t animationDurationMs = 0;
    bool visible = true, running = false, swimming = false, senses = true;
    double elapsedMs = 0;
    bool seated = false, speaking = false;
    double postureMs = -1;
    bool drowsy = false, asleep = false, interruptible = true, canActivate = false;
    bool forceGround = false, rayEnabled = true;
};

class ActorRoutes {
  public:
    ActorRoutes();
    ~ActorRoutes();
    ActorRoutes(ActorRoutes &&) noexcept;
    ActorRoutes &operator=(ActorRoutes &&) noexcept;
    bool load(const std::vector<WorldObject> &objects, const std::string &aiButes = {},
              const ActorAnimationCatalog::ReadModel &readModel = {});
    bool send(const std::string &target, const std::string &message);
    // The mover pass supplies a unit look direction and the nearest wall or
    // door. Only interact with a nearer visible dialogue receiver.
    bool activate(const Vec3 &eye, const Vec3 &direction, float reach);
    float distance(const Vec3 &eye, const Vec3 &direction, float reach) const;
    bool tick(float seconds);
    using FloorProjection = std::function<float(const Vec3 &waypoint, float currentY)>;
    void setFloorProjection(FloorProjection);
    using GroundProbe = std::function<float(const Vec3 &position, float halfHeight)>;
    void setGroundProbe(GroundProbe);
    using Pathfinder = std::function<bool(const Vec3 &, const Vec3 &, std::vector<Vec3> &)>;
    void setPathfinder(Pathfinder);
    using DynamicPath = std::function<bool(const Vec3 &, const Vec3 &, std::vector<Vec3> &, bool &)>;
    void setDynamicPath(DynamicPath);
    void invalidatePaths();
    bool pose(const std::string &name, ActorPose &out) const;
    bool pose(size_t index, ActorPose &out) const;
    bool consumeTeleport(const std::string &name);
    void setSpeakers(const std::vector<std::string> &names);
    void setPlayerPosition(const Vec3 &position);
    bool transform(const Event &event);
    bool position(const std::string &name, Vec3 &out) const;
    // Sound carries the authored file, speaker position and radius. Message
    // is an outgoing MSG command for the host to route after this update.
    std::vector<Event> drain();
    std::string save() const;
    bool restore(const std::string &bytes);

  private:
    size_t nearestReceiver(const Vec3 &eye, const Vec3 &direction, float &reach) const;
    struct State;
    std::unique_ptr<State> state;
};
} // namespace nolf
