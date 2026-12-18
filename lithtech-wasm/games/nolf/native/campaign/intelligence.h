#pragma once
#include "runtime.h"
#include <functional>

namespace nolf {
// Single-player Intelligence records in original object order. Model and skin
// are extensionless REZ keys. Dimensions are world-space half extents, with
// the model's World animation scale already applied.
class Intelligence {
  public:
    struct Item {
        std::string name, model, skin;
        Vec3 position{}, rotation{}, scale{1, 1, 1}, dimensions{};
        bool visible = true, photoOnly = false, collected = false, removed = false;
        bool moveToFloor = true, chrome = false, chromakey = false;
        bool rayHit = true;
        uint32_t infoId = 0;
        bool showPopup = true;
    };
    using FloorHit = std::function<bool(const Vec3 &center, const Vec3 &halfExtents, float &surfaceY)>;

    bool load(const std::vector<WorldObject> &objects, const LithRez *archives = nullptr);
    // Call once after binding world geometry. The callback reports the nearest
    // solid surface directly below the center, with a maximum drop of 10000.
    void placeOnFloor(const FloorHit &hit);
    bool send(const std::string &target, const std::string &message);
    // Unit direction, exclusive maximum distance to the nearest obstruction.
    // Returns maxDistance on a miss. Querying does not change the pickup state.
    float distance(const Vec3 &eye, const Vec3 &direction, float maxDistance) const;
    bool activate(const Vec3 &eye, const Vec3 &direction, float maxDistance);
    const std::vector<Item> &items() const { return entries; }
    uint32_t collected() const;
    std::vector<Event> drain();
    std::string save() const;
    bool restore(const std::string &bytes);

  private:
    struct Script {
        std::string popup, command;
    };
    std::vector<Item> entries;
    std::vector<Script> scripts;
    std::vector<Event> events;
    uint32_t identity = 2166136261u;
    bool bound = false, placed = false;
    size_t nearest(const Vec3 &eye, const Vec3 &direction, float &reach) const;
    bool pickup(size_t index);
};
} // namespace nolf
