#pragma once
#include "objects_v66.h"
#include <string_view>

class LithRez;
namespace nolf {
// AI model and texture references are extensionless REZ keys. CAI assigns
// body to slot 0 and head to slot 1. A piece may use just the first slot.
struct AbcMaterial {
    std::string modelName, style, model;
    std::array<std::string, 2> skins;
    std::array<bool, 2> skinAvailable{};
    bool visible = true, moveToFloor = true;
    Vec3 dimensions{}, scale{1, 1, 1};
    uint32_t version = 0;

    // Resolve paths and initial DAT flags without opening ABC or DTX files.
    // dimensions initially holds editor half-extents, or zero if absent.
    bool load(const WorldObject &object, const LithRez &archives);
    // Use the caller's cached ABC bytes to get animation user half-extents
    // in model units. An empty clip selects the first binding. Both methods
    // leave the previous state intact on failure.
    bool dimensionsFrom(std::string_view abc, std::string_view clip = {});
};
} // namespace nolf
