#pragma once

#include "lith_image.h"
#include "world_v66.h"

// Parse the DTX command header once at texture load. Zero means no cutout.
uint8_t v66_alpha_ref(const std::string &dtx);

// Borrowed world-space geometry for one draw. Null texture tables use the
// world's slots. Extra scene geometry participates in the regular depth pass.
struct V66Geometry {
  const WorldTri *faces = nullptr;
  size_t count = 0;
  const std::vector<LithImage> *textures = nullptr;
  const std::vector<uint8_t> *alphaRefs = nullptr;
};

struct V66SkyLayer {
  V66Geometry geometry;
  uint8_t opacity = 255;
};

struct V66Sky {
  float x = 0, y = 0, z = 0;
  std::vector<V66SkyLayer> layers; // Authored draw order, lowest index first.
};

// Positive roll turns camera right toward up about local +Z, in radians.
// Empty alphaRefs keeps the legacy viewer's opaque surfaces.
void render_v66(const WorldV66 &world, const std::vector<LithImage> &textures, float px, float py, float pz,
                float yaw, float pitch, uint32_t *pixels, int width, int height, float roll = 0.f,
                const std::vector<uint8_t> &alphaRefs = {}, const V66Sky *sky = nullptr,
                const std::vector<V66Geometry> &extra = {});
