#pragma once
#include "objects_v66.h"
#include <array>
#include <cstdint>
#include <vector>

struct WorldV66;
namespace nolf {
// One instance per scene. Load again when changing maps. The supplied
// WorldV66 static collision prefix is immutable for the life of the scene.
class ActorLight {
  public:
    using RGB = std::array<std::uint8_t, 3>;
    void load(const std::vector<WorldObject> &objects);
    RGB sample(const WorldV66 &world, const Vec3 &position);

  private:
    struct Lamp {
        Vec3 center{}, color{}, forward{};
        float radius = 0, cone = 0;
        bool spot = false, clip = true;
    };
    struct Axis {
        float origin = 0, stride = 1;
        unsigned count = 1;
        void init(float low, float high);
        unsigned cell(float value) const;
    };
    bool blocked(const WorldV66 &world, const Vec3 &origin, const Vec3 &target) const;
    void prepare(const WorldV66 &world);
    Vec3 ambient{};
    bool prepared = false, authored = false;
    std::vector<Lamp> lamps;
    Axis x, z;
    std::vector<std::vector<std::uint32_t>> bins;
    std::vector<std::uint32_t> large;
};
} // namespace nolf
