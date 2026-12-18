#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

struct WorldTri {
  float x[3], y[3], z[3];
  float u[3], v[3];
  uint8_t rgb[3][3];
  uint8_t skyLayer = 0;
  uint16_t texture;
  uint32_t flags;
};

struct WorldV66 {
  uint32_t version = 0;
  std::string info;
  float minx = -512, miny = 0, minz = -512;
  float maxx = 512, maxy = 256, maxz = 512;
  float start_x = 0, start_y = 64, start_z = 0, start_yaw = 0;
  std::vector<WorldTri> tris;
  std::vector<WorldTri> collision;
  std::vector<std::string> textures;
  bool ok = false;
  // Moving world models are appended after this immutable prefix. Without
  // bound movers, every collision triangle belongs to the static world.
  std::size_t staticCollisionFaces = SIZE_MAX;
};

bool world_v66_load(const std::string &dat, WorldV66 *out);
bool world_v66_place(const WorldV66 &world, float &x, float &eye, float &z);
// Additional v66 model records have an absolute end offset in the DAT.
bool world_v66_model(const std::string &dat, size_t name, size_t end,
                     std::vector<WorldTri> *faces, std::vector<std::string> *textures);
bool world_v66_support(const WorldV66 &world, float x, float eye, float z, size_t *face);

// Move a standing camera through the solid surfaces of the static PhysicsBSP.
void world_v66_walk(const WorldV66 &world, float &x, float &eye, float &z,
                    float dx, float dz);
