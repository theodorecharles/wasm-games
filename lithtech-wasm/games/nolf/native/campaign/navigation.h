#pragma once
#include "objects_v66.h"
#include <cstddef>
#include <functional>

namespace nolf {
// Ground navigation. The host supplies current lock state and projects
// walking heights to the floor. The graph retains no mutable route state.
class Navigation {
  public:
    using DoorLocked = std::function<bool(const std::string &name)>;

    // Packed worlds use their named v66 models. Without a DAT, explicit Pos
    // and half-extents Dims can describe a volume. Failed loads are atomic.
    bool load(const std::vector<WorldObject> &objects, const std::string &dat = {});
    std::size_t size() const { return volumes.size(); }
    bool contains(const Vec3 &point) const { return containing(point) < volumes.size(); }

    // Actor and destination use world coordinates. Excludes the start, includes
    // the exact destination. An unreachable leg returns false and clears points.
    // Supply a stable lookup for this query to avoid entering volumes with
    // locked AI doors. Omitting the lookup requests static geometry only.
    // blockedByDoor is true only for an otherwise reachable, blocked route.
    bool route(const Vec3 &from, const Vec3 &to, std::vector<Vec3> &points,
               const DoorLocked &locked = {}, bool *blockedByDoor = nullptr) const;

  private:
    struct Link {
        std::size_t index;
        Vec3 middle;
    };
    struct Volume {
        Vec3 low, high;
        bool stairs;
        std::size_t component = 0;
        std::vector<Link> links;
        std::array<std::string, 2> doors;
    };
    std::size_t containing(const Vec3 &point) const;
    std::vector<Volume> volumes;
};
} // namespace nolf
