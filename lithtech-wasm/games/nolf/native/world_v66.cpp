#include "world_v66.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <unordered_map>
#include <vector>

namespace {

struct Stream {
  const uint8_t *p = nullptr;
  size_t n = 0;
  size_t o = 0;
  bool fail = false;

  bool need(size_t k) {
    if (fail || o > n || k > n - o) {
      fail = true;
      return false;
    }
    return true;
  }
  uint8_t u8() {
    if (!need(1)) return 0;
    return p[o++];
  }
  uint16_t u16() {
    if (!need(2)) return 0;
    uint16_t v;
    std::memcpy(&v, p + o, 2);
    o += 2;
    return v;
  }
  uint32_t u32() {
    if (!need(4)) return 0;
    uint32_t v;
    std::memcpy(&v, p + o, 4);
    o += 4;
    return v;
  }
  float f32() {
    if (!need(4)) return 0;
    float v;
    std::memcpy(&v, p + o, 4);
    o += 4;
    return v;
  }
};

bool parse_bsp(const std::string &dat, size_t name_off, std::vector<WorldTri> *tris,
               std::vector<std::string> *textures,
               float *minx, float *miny, float *minz, float *maxx, float *maxy,
               float *maxz, size_t limit = std::string::npos) {
  const bool model = limit != std::string::npos;
  if (!model) limit = dat.size();
  if (limit > dat.size() || name_off < 2 || name_off >= limit) return false;
  Stream s;
  s.p = reinterpret_cast<const uint8_t *>(dat.data());
  s.n = limit;
  uint16_t nlen = 0;
  std::memcpy(&nlen, s.p + name_off - 2, 2);
  if (nlen == 0 || nlen > 64 || nlen > limit - name_off) return false;
  s.o = name_off + nlen;

  const uint32_t n_points = s.u32();
  const uint32_t n_planes = s.u32();
  const uint32_t n_surfaces = s.u32();
  const uint32_t n_portals = s.u32();
  const uint32_t n_polys = s.u32();
  const uint32_t n_leafs = s.u32();
  s.u32();  // n_verts
  s.u32();  // vis
  s.u32();  // leaf lists
  const uint32_t n_nodes = s.u32();
  s.u32();
  s.u32();
  // The M07S03 window uses four vertices and two faces. Small moving models
  // do not need the volume required of a complete world BSP.
  if (s.fail || n_points < (model ? 3u : 8u) || n_points > 200000 ||
      n_polys < (model ? 1u : 4u) || n_polys > 200000)
    return false;

  const float mn0 = s.f32(), mn1 = s.f32(), mn2 = s.f32();
  const float mx0 = s.f32(), mx1 = s.f32(), mx2 = s.f32();
  s.f32();
  s.f32();
  s.f32();
  const uint32_t tex_len = s.u32();
  const uint32_t tex_count = s.u32();
  if (!s.need(tex_len) || !tex_count || tex_count > 65536 || n_surfaces > 200000 ||
      n_nodes > 500000 || n_planes > 200000) return false;
  const size_t tex_end = s.o + tex_len;
  textures->clear();
  while (s.o < tex_end && textures->size() < tex_count) {
    const auto *end = static_cast<const uint8_t *>(std::memchr(s.p + s.o, 0, tex_end - s.o));
    if (!end) return false;
    std::string path(reinterpret_cast<const char *>(s.p + s.o));
    if (path.size() > 4 && path[path.size() - 4] == '.') path.resize(path.size() - 4);
    textures->push_back(path);
    s.o = size_t(end - s.p) + 1;
  }
  if (textures->size() != tex_count) return false;
  s.o = tex_end;

  // M13S01 includes 16-corner polygons with 19 extra split vertices.
  constexpr int maxCorners = 64;
  std::vector<uint8_t> counts(n_polys);
  for (uint32_t i = 0; i < n_polys; ++i) {
    const uint8_t c = s.u8();
    const uint8_t e = s.u8();
    if (c + e < 3 || c + e > maxCorners) return false;
    counts[i] = static_cast<uint8_t>(c + e);
  }

  for (uint32_t i = 0; i < n_leafs && !s.fail; ++i) {
    const uint16_t lc = s.u16();
    if (lc == 0xFFFF) {
      s.u16();
    } else {
      for (uint16_t k = 0; k < lc; ++k) {
        s.u16();
        const uint16_t sz = s.u16();
        if (!s.need(sz)) return false;
        s.o += sz;
      }
    }
    const uint32_t pc = s.u32();
    // Leaf references include polygons outside this individual BSP. Use
    // the remaining byte count to validate their span before multiplying.
    if (!s.need(4) || pc > (s.n - s.o - 4) / 4) return false;
    s.o += pc * 4u + 4u;
  }

  if (!s.need(n_planes * 16u)) return false;
  s.o += n_planes * 16u;

  struct Surface {
    float origin[3], p[3], q[3];
    uint16_t texture;
    uint32_t flags;
  };
  std::vector<Surface> surfaces(n_surfaces);
  for (auto &surface : surfaces) {
    if (!s.need(36 + 2 + 4 + 4 + 4 + 1)) return false;
    for (float &v : surface.origin) v = s.f32();
    for (float &v : surface.p) v = s.f32();
    for (float &v : surface.q) v = s.f32();
    surface.texture = s.u16();
    if (surface.texture >= tex_count) return false;
    s.u32(); // plane index
    surface.flags = s.u32();
    s.u32(); // texture effect
    const uint8_t use = s.u8();
    if (use == 1) {
      const uint16_t a = s.u16();
      if (!s.need(a)) return false;
      s.o += a;
      const uint16_t b = s.u16();
      if (!s.need(b)) return false;
      s.o += b;
    }
    s.u16();
  }

  struct Poly {
    uint8_t n = 0;
    uint16_t surface = 0;
    uint16_t idx[maxCorners] = {};
    uint8_t rgb[maxCorners][3] = {};
  };
  std::vector<Poly> polys(n_polys);
  for (uint32_t i = 0; i < n_polys && !s.fail; ++i) {
    if (!s.need(12 + 4 + 2)) return false;
    s.o += 12 + 4;
    const uint16_t unk_n = s.u16();
    if (!s.need(unk_n * 4u + 4u + counts[i] * 5u)) return false;
    s.o += unk_n * 4u;
    polys[i].surface = s.u16();
    if (polys[i].surface >= n_surfaces) return false;
    s.u16();
    polys[i].n = counts[i];
    for (uint8_t v = 0; v < counts[i]; ++v) {
      polys[i].idx[v] = s.u16();
      for (auto &channel : polys[i].rgb[v]) channel = s.u8();
    }
  }

  if (!s.need(n_nodes * 14u)) return false;
  s.o += n_nodes * 14u;
  for (uint32_t i = 0; i < n_portals && !s.fail; ++i) {
    const uint16_t ln = s.u16();
    // v66 portal records have a name, one DWORD, a 16-bit surface index,
    // and two vectors. A second DWORD would misalign all subsequent points.
    const size_t record = ln + 4 + 2 + 12 + 12;
    if (!s.need(record)) return false;
    s.o += record;
  }

  if (!s.need(n_points * 24u)) return false;
  std::vector<float> px(n_points), py(n_points), pz(n_points);
  for (uint32_t i = 0; i < n_points; ++i) {
    px[i] = s.f32();
    py[i] = s.f32();
    pz[i] = s.f32();
    if (!std::isfinite(px[i]) || !std::isfinite(py[i]) || !std::isfinite(pz[i])) return false;
    s.f32();
    s.f32();
    s.f32();
  }
  if (s.fail) return false;

  *minx = mn0;
  *miny = mn1;
  *minz = mn2;
  *maxx = mx0;
  *maxy = mx1;
  *maxz = mx2;

  for (const auto &poly : polys) {
    for (uint8_t i = 1; i + 1 < poly.n; ++i) {
      const uint16_t a = poly.idx[0], b = poly.idx[i], c = poly.idx[i + 1];
      if (a >= n_points || b >= n_points || c >= n_points) continue;
      WorldTri t;
      t.x[0] = px[a];
      t.y[0] = py[a];
      t.z[0] = pz[a];
      t.x[1] = px[b];
      t.y[1] = py[b];
      t.z[1] = pz[b];
      t.x[2] = px[c];
      t.y[2] = py[c];
      t.z[2] = pz[c];
      const auto &surface = surfaces[poly.surface];
      t.texture = surface.texture;
      t.flags = surface.flags;
      const int vertex[] = {0, i, i + 1};
      for (int k = 0; k < 3; ++k) {
        const float x = t.x[k] - surface.origin[0];
        const float y = t.y[k] - surface.origin[1];
        const float z = t.z[k] - surface.origin[2];
        t.u[k] = x * surface.p[0] + y * surface.p[1] + z * surface.p[2];
        t.v[k] = x * surface.q[0] + y * surface.q[1] + z * surface.q[2];
        if (!std::isfinite(t.u[k]) || !std::isfinite(t.v[k])) return false;
        std::memcpy(t.rgb[k], poly.rgb[vertex[k]], 3);
      }
      tris->push_back(t);
    }
  }
  return !tris->empty();
}

bool find_start(const std::string &dat, uint32_t obj_pos, WorldV66 *out) {
  if (obj_pos >= dat.size()) return false;
  const auto at = dat.find("GameStartPoint", obj_pos);
  if (at == std::string::npos) return false;
  const auto pos = dat.find("Pos", at);
  if (pos == std::string::npos || pos > at + 80 || pos + 22 > dat.size()) return false;
  const auto *p = reinterpret_cast<const uint8_t *>(dat.data());
  // LTString "Pos" is already consumed; next is u8 type, u32 flags, u16 len, payload.
  size_t k = pos + 3;
  k += 1 + 4;
  uint16_t len = 0;
  std::memcpy(&len, p + k, 2);
  k += 2;
  if (len != 12 || k + 12 > dat.size()) return false;
  float v[3];
  std::memcpy(v, p + k, 12);
  if (!std::isfinite(v[0]) || !std::isfinite(v[1]) || !std::isfinite(v[2])) return false;
  out->start_x = v[0];
  out->start_y = v[1];
  out->start_z = v[2];
  const auto rot = dat.find("Rotation", pos);
  if (rot != std::string::npos && rot < pos + 80 && rot + 28 < dat.size()) {
    size_t r = rot + 8;
    r += 1 + 4;
    uint16_t rlen = 0;
    std::memcpy(&rlen, p + r, 2);
    r += 2;
    if (rlen >= 16 && r + 16 <= dat.size()) {
      float q[4];
      std::memcpy(q, p + r, 16);
      // NOLF stores yaw-like euler in the second float (~4.71 = 270 deg).
      if (std::isfinite(q[1]) && std::fabs(q[1]) > 0.01f && std::fabs(q[1]) < 8.0f)
        out->start_yaw = q[1];
    }
  }
  return true;
}

}  // namespace

bool world_v66_model(const std::string &dat, size_t name, size_t end,
                     std::vector<WorldTri> *faces, std::vector<std::string> *textures) {
  if (!faces || !textures) return false;
  float x, y, z, X, Y, Z;
  return parse_bsp(dat, name, faces, textures, &x, &y, &z, &X, &Y, &Z, end);
}

bool world_v66_load(const std::string &dat, WorldV66 *out) {
  if (!out || dat.size() < 80) return false;
  *out = WorldV66{};
  const auto *p = reinterpret_cast<const uint8_t *>(dat.data());
  uint32_t ver = 0, obj_pos = 0;
  std::memcpy(&ver, p, 4);
  std::memcpy(&obj_pos, p + 4, 4);
  if (ver != 66) return false;
  out->version = ver;

  uint32_t info_len = 0;
  std::memcpy(&info_len, p + 44, 4);
  if (info_len > 0 && info_len < 4096 && 48 + info_len <= dat.size()) {
    out->info.assign(dat.data() + 48, info_len);
    if (!out->info.empty() && out->info.back() == 0) out->info.pop_back();
  }
  if (dat.size() >= 97) {
    std::memcpy(&out->minx, p + 73, 4);
    std::memcpy(&out->miny, p + 77, 4);
    std::memcpy(&out->minz, p + 81, 4);
    std::memcpy(&out->maxx, p + 85, 4);
    std::memcpy(&out->maxy, p + 89, 4);
    std::memcpy(&out->maxz, p + 93, 4);
  }

  const bool started = find_start(dat, obj_pos, out);

  const auto vis = dat.find("VisBSP");
  const auto physics = dat.find("PhysicsBSP");
  if (vis == std::string::npos || physics == std::string::npos ||
      !parse_bsp(dat,vis,&out->tris,&out->textures,
                 &out->minx,&out->miny,&out->minz,&out->maxx,&out->maxy,&out->maxz))
    return false;
  std::vector<std::string> names;
  float minx, miny, minz, maxx, maxy, maxz;
  if (!parse_bsp(dat,physics,&out->collision,&names,&minx,&miny,&minz,&maxx,&maxy,&maxz))
    return false;
  out->minx=std::min(out->minx,minx); out->maxx=std::max(out->maxx,maxx);
  out->miny=std::min(out->miny,miny); out->maxy=std::max(out->maxy,maxy);
  out->minz=std::min(out->minz,minz); out->maxz=std::max(out->maxz,maxz);
  // The visibility model can contain only a sky volume. Static detail
  // geometry in the physics model also carries texture axes and lighting.
  // Both use local texture indices, so combine their tables before drawing.
  std::unordered_map<std::string,uint16_t> index;
  const auto key = [](std::string name) {
    for (char &ch : name) ch = std::toupper(static_cast<unsigned char>(ch));
    return name;
  };
  for (size_t i=0; i<out->textures.size(); ++i)
    index.emplace(key(out->textures[i]),static_cast<uint16_t>(i));
  std::vector<uint16_t> remap;
  for (const auto &name : names) {
    const auto entry = index.emplace(key(name),static_cast<uint16_t>(out->textures.size()));
    if (entry.second) {
      if (out->textures.size() >= 65536) return false;
      out->textures.push_back(name);
    }
    remap.push_back(entry.first->second);
  }
  for (auto &face : out->collision) face.texture = remap[face.texture];

  if (!started) {
    out->start_x = (out->minx + out->maxx) * 0.5f;
    out->start_y = out->miny + 64;
    out->start_z = (out->minz + out->maxz) * 0.5f;
  }
  out->ok = !out->tris.empty();
  return out->ok;
}

namespace {

constexpr float kRadius = 14;
constexpr float kStep = 18;
constexpr float kEye = 103;
constexpr float kHeight = 112;

// Test a cylinder at the new position against the DAT geometry. A bounded
// drop keeps a viewer from becoming stranded at the bottom of a shaft.
bool stand_at(const WorldV66 &world, float x, float z, float &eye, bool settle = false,
              size_t *faceIndex = nullptr) {
  const float feet = eye - kEye;
  float ground = feet - (settle ? 192 : 64), ceiling = world.maxy;
  const float maxGround = settle ? world.start_y : feet+kStep;
  bool supported = false;
  for (const auto &t : world.collision) {
    if (!(t.flags & 1u) ||
        x+kRadius < std::min({t.x[0],t.x[1],t.x[2]}) ||
        x-kRadius > std::max({t.x[0],t.x[1],t.x[2]}) ||
        z+kRadius < std::min({t.z[0],t.z[1],t.z[2]}) ||
        z-kRadius > std::max({t.z[0],t.z[1],t.z[2]})) continue;
    const float ax = t.x[1]-t.x[0], ay = t.y[1]-t.y[0], az = t.z[1]-t.z[0];
    const float bx = t.x[2]-t.x[0], by = t.y[2]-t.y[0], bz = t.z[2]-t.z[0];
    const float nx = ay*bz-az*by, ny = az*bx-ax*bz, nz = ax*by-ay*bx;
    if (ny != 0 && ny*ny >= nx*nx + nz*nz) {
      // Intersect the vertical line through the camera with floors and
      // ceilings, using triangle winding for the front face.
      const float dx = x-t.x[0], dz = z-t.z[0];
      const float u = (dz*bx-dx*bz) / ny, v = (dx*az-dz*ax) / ny;
      if (u < -.0001f || v < -.0001f || u+v > 1.0001f) continue;
      const float y = t.y[0]+ay*u+by*v;
      if (ny < 0 && y > feet) ceiling = std::min(ceiling,y);
      if (ny > 0 && y >= ground && y <= maxGround) {
        ground = y;
        supported = true;
        if (faceIndex) *faceIndex = static_cast<size_t>(&t - world.collision.data());
      }
      continue;
    }
    if (settle) continue;
    // Clip the entire wall polygon between the step and eye clearance
    // planes. The new horizontal edges also stop wide, tall walls.
    struct Point { float x,y,z; };
    Point face[6] = {{t.x[0],t.y[0],t.z[0]}, {t.x[1],t.y[1],t.z[1]}, {t.x[2],t.y[2],t.z[2]}};
    int count = 3;
    for (int pass=0; pass<2; ++pass) {
      const float limit = feet+(pass ? kHeight : kStep);
      Point next[6];
      int n = 0;
      for (int i=0; i<count; ++i) {
        const Point a = face[i], b = face[(i+1)%count];
        const bool insideA = pass ? a.y < limit : a.y > limit;
        const bool insideB = pass ? b.y < limit : b.y > limit;
        if (insideA) next[n++] = a;
        if (insideA != insideB) {
          const float p = (limit-a.y)/(b.y-a.y);
          next[n++] = {a.x+p*(b.x-a.x), limit, a.z+p*(b.z-a.z)};
        }
      }
      count = n;
      std::copy_n(next,count,face);
    }
    for (int i=0; i<count; ++i) {
      const Point a = face[i], b = face[(i+1)%count];
      const float dx = b.x-a.x, dz = b.z-a.z;
      const float len2 = dx*dx + dz*dz;
      const float k = len2 > 0 ? std::clamp(((x-a.x)*dx+(z-a.z)*dz)/len2,0.f,1.f) : 0;
      const float rx = a.x+k*dx-x, rz = a.z+k*dz-z;
      if (rx*rx + rz*rz < kRadius*kRadius) return false;
    }
  }
  if (!supported || (!settle && ground+kHeight > ceiling)) return false;
  eye = ground+kEye;
  return true;
}

} // namespace

bool world_v66_support(const WorldV66 &world, float x, float eye, float z, size_t *face) {
  const float previous = eye;
  return face && stand_at(world, x, z, eye, false, face) && std::abs(previous - eye) < .1f;
}

bool world_v66_place(const WorldV66 &world, float &x, float &eye, float &z) {
  // GameStartPoint refers to the object center. Many levels place it
  // above the floor or on a mover. Settle onto the nearest standing space
  // in the static map instead of leaving the camera suspended in midair.
  constexpr int directions[][2] = {{0,0},{1,0},{-1,0},{0,1},{0,-1},{1,1},{-1,1},{1,-1},{-1,-1}};
  for (int radius : {0,8,16,32,64,96,128,192,256}) {
    for (const auto &d : directions) {
      if ((radius==0) != (!d[0] && !d[1])) continue;
      const float px = x+radius*d[0], pz = z+radius*d[1];
      float py = eye;
      if (stand_at(world,px,pz,py,true) && stand_at(world,px,pz,py)) {
        x=px;
        eye=py;
        z=pz;
        return true;
      }
    }
  }
  return false;
}

void world_v66_walk(const WorldV66 &world, float &x, float &eye, float &z,
                    float dx, float dz) {
  // Small independent axis moves slide against walls and never tunnel
  // through a wall in a single long frame.
  const int steps = std::max(1,int(std::ceil(std::max(std::abs(dx),std::abs(dz))/6)));
  dx /= steps;
  dz /= steps;
  for (int i=0; i<steps; ++i) {
    if (dx && stand_at(world,x+dx,z,eye)) x += dx;
    if (dz && stand_at(world,x,z+dz,eye)) z += dz;
  }
}
