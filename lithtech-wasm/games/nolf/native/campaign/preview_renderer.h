#pragma once

#include "../world_render.h"
#include "objects_v66.h"
#include <array>
#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

class LithRez;
struct WorldV66;

namespace nolf {
class PreviewRenderer {
  public:
    // Reset when replacing a level or reopening the same archive object.
    void reset();
    // Capture sky definitions and BSPs while the DAT is still in memory.
    void reset(const std::string &dat);
    bool draw(const LithRez &archives, const WorldV66 &world, Vec3 eye, float yaw, float pitch, int width,
              int height, float roll = 0.f, const std::vector<V66Geometry> &extra = {});

    // Packed RGBA, valid until the next draw or reset. Failed draws expose no frame.
    uint32_t *overlayPixels() { return frame_.empty() ? nullptr : frame_.data(); }
    const uint32_t *pixels() const { return frame_.empty() ? nullptr : frame_.data(); }
    size_t textureCount() const { return decoded_; }
    size_t skyModelCount() const { return skyCount_; }

  private:
    struct SkyModel {
        std::vector<WorldTri> faces;
        std::vector<std::string> names;
        std::vector<LithImage> images;
        std::vector<uint8_t> alphaRefs;
        bool visible = true;
        uint8_t opacity = 255;
    };
    bool loadSky(const std::string &dat);
    void loadTextures(const LithRez &archives, const std::vector<std::string> &names, uint32_t liveLayers);
    std::array<SkyModel, 31> skyModels_;
    Vec3 skyCenter_{}, skyHalf_{}, worldMin_{}, worldMax_{};
    size_t skyCount_ = 0;
    uint32_t liveLayers_ = 0;
    const LithRez *source_ = nullptr;
    std::vector<std::string> names_;
    std::vector<LithImage> textures_;
    std::vector<uint8_t> alphaRefs_;
    std::vector<uint32_t> frame_;
    size_t decoded_ = 0;
};
} // namespace nolf
