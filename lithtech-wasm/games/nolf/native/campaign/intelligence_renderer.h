#pragma once
#include "../world_render.h"
#include "intelligence.h"
#include <memory>
#include <vector>

class LithRez;
namespace nolf {
// Render-only view of Intelligence::items(). Item positions already include
// MoveToFloor. Load on world entry and reset on exit, including after restores
// that replace the world. Returned geometry is borrowed until draw/load/reset.
class IntelligenceRenderer {
  public:
    IntelligenceRenderer();
    ~IntelligenceRenderer();
    void reset();
    bool load(const std::vector<WorldObject> &objects);
    std::vector<V66Geometry> draw(const LithRez &archives, const std::vector<Intelligence::Item> &items,
                                  const WorldV66 &world, const Vec3 &eye, float yaw, float pitch,
                                  float seconds = 0);

  private:
    struct State;
    std::unique_ptr<State> state;
};
} // namespace nolf
