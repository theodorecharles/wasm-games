#pragma once
#include "actor_routes.h"
#include "cinematic_timeline.h"
#include "event_counters.h"
#include "intelligence.h"
#include "keyframer.h"
#include "navigation.h"

namespace nolf {
class Scene {
  public:
    bool load(const std::vector<WorldObject> &, const std::string &attributes, const std::string &dat,
              const LithRez *archives);
    bool send(const std::string &target, const std::string &message);
    bool tick(float seconds);
    bool movementBlocked() const;
    bool canSkipCamera() const;
    Campaign::Interaction interaction(const Vec3 &eye, const Vec3 &direction, float reach,
                                      float &distance) const;
    bool activate(const Vec3 &eye, const Vec3 &direction, float reach);
    void placeDocuments(const Intelligence::FloorHit &hit);
    const Intelligence &documents() const { return intel; }
    bool skipCamera();
    void setDoorLookup(Navigation::DoorLocked fn) { locked = std::move(fn); }
    void doorsChanged() { actors.invalidatePaths(); }
    void setFloorProjection(ActorRoutes::FloorProjection fn) { actors.setFloorProjection(std::move(fn)); }
    void setGroundProbe(ActorRoutes::GroundProbe fn) { actors.setGroundProbe(std::move(fn)); }
    bool dialogueFinished(const std::string &name, uint8_t choice, uint32_t decision);
    bool dialogueAudioEnded(const std::string &name, uint8_t slot);
    std::vector<Event> currentDialogue() const;
    bool actorPosition(const std::string &name, Vec3 &out) const { return actors.position(name, out); }
    bool actorPose(const std::string &name, ActorPose &out) const { return actors.pose(name, out); }
    bool actorPose(size_t index, ActorPose &out) const { return actors.pose(index, out); }
    bool consumeTeleport(const std::string &name) { return actors.consumeTeleport(name); }
    void setPlayerPosition(const Vec3 &pos) { actors.setPlayerPosition(pos); }
    std::vector<Event> drain();
    std::string save() const;
    bool restore(const std::string &);

  private:
    struct Clip {
        std::string name, controller;
        CinematicTimeline timeline;
        bool blocksPlayer = false;
        bool voiced = false;
    };
    std::vector<Clip> clips;
    void syncSpeakers();
    Navigation navigation;
    Navigation::DoorLocked locked;
    ActorRoutes actors;
    Intelligence intel, initialIntel;
    KeyFramer tracks;
    EventCounters counters, initialCounters;
};
} // namespace nolf
