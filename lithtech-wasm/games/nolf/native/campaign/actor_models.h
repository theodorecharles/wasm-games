#pragma once
#include "../world_render.h"
#include <memory>
#include <string>

class LithRez;
namespace nolf {
class Campaign;

// Per-map owner model cache. Geometry is borrowed until the next draw or
// reset. No mesh, image or motion is persisted into the campaign checkpoint.
class ActorModels {
  public:
    ActorModels();
    ~ActorModels();
    void reset();
    bool load(const LithRez &archives, const std::string &world);
    const std::vector<V66Geometry> &geometry(const Campaign &campaign);
    size_t actorCount() const;
    size_t modelCount() const;
    size_t movingCount() const;
    size_t triangleCount() const;

  private:
    struct State;
    std::unique_ptr<State> state;
};
} // namespace nolf
