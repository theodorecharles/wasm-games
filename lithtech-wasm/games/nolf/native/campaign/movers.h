#pragma once
#include "runtime.h"
#include "../world_v66.h"
#include <functional>
#include <unordered_map>
#include <utility>
namespace nolf {
// Volume object records contain the editor pivot. The matching world-model
// record contains the authored bounds, indexed by a case-insensitive name.
using WorldBounds = std::unordered_map<std::string, std::pair<Vec3, Vec3>>;
bool worldVolumeBounds(const std::string &dat, WorldBounds &bounds);
bool worldWaterBounds(const std::string &dat, WorldBounds &bounds);
bool worldFloorBelow(const WorldV66 &world, const Vec3 &origin, float drop, float &floor);
bool worldClearTo(const WorldV66 &world, const Vec3 &eye, const Vec3 &direction, float limit);

// Each model keeps its packed geometry and model-space attachments. A
// checkpoint stores only the mutable pose and the original door state.
class Movers {
  public:
    Movers();
    ~Movers();
    bool load(const std::string &dat, const std::vector<WorldObject> &);
    bool bind(WorldV66 &);
    bool visibility(const std::string &, const std::string &, WorldV66 &);
    bool canSwim(const WorldV66 &, Vec3 eye) const;
    bool locked(const std::string &name) const;
    bool send(const std::string &name, const std::string &message, float elapsed, const Vec3 &eye);
    Campaign::Interaction focus(const Vec3 &direction, const Vec3 &eye, const WorldV66 &,
                                Campaign::Interaction candidate, float candidateDistance) const;
    using ActorInteraction = std::function<bool(const Vec3 &, float)>;
    bool activate(const Vec3 &direction, float elapsed, const Vec3 &eye, const WorldV66 &,
                  const ActorInteraction &interact = {});
    void tick(float elapsed, float dt, WorldV66 &, Vec3 &eye, bool grounded);
    bool position(const std::string &, Vec3 &) const;
    bool transform(const Event &, WorldV66 &, Vec3 &eye, bool grounded);
    std::vector<Event> drain();
    void appendCurrentSounds(std::vector<Event> &out) const;
    std::string save() const;
    bool restore(const std::string &data, WorldV66 &);
    size_t count() const;

  private:
    struct State;
    std::unique_ptr<State> state;
};
} // namespace nolf
