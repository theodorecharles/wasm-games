#include "world_render.h"

#include <algorithm>
#include <cmath>
#include <memory>
#include <string_view>

uint8_t v66_alpha_ref(const std::string &dtx) {
  // DtxHeader has a fixed 128-byte command field after its 36-byte prefix.
  // Never scan the first mip level for accidental command fragments.
  if (dtx.size() < 164) return 0;
  std::string_view commands(dtx.data() + 36, 128);
  commands = commands.substr(0, commands.find('\0'));
  constexpr std::string_view name = "alpharef";
  constexpr std::string_view space = " \t";
  while (!commands.empty()) {
    const auto end = commands.find_first_of(";\r\n");
    auto line = commands.substr(0, end);
    if (end == commands.npos)
      commands = {};
    else
      commands.remove_prefix(end + 1);
    const auto first = line.find_first_not_of(space);
    if (first == line.npos) continue;
    line.remove_prefix(first);
    if (line.find_first_of(space) != name.size() ||
        !std::equal(name.begin(), name.end(), line.begin(),
                    [](char a, char b) { return a == (b >= 'A' && b <= 'Z' ? b + ('a' - 'A') : b); }))
      continue;
    const auto digits = line.find_first_not_of(space, name.size());
    if (digits == line.npos) continue;
    unsigned value = 0;
    for (char c : line.substr(digits, line.find_last_not_of(space) + 1 - digits)) {
      if (c < '0' || c > '9') return 0;
      value = value * 10 + unsigned(c - '0');
      if (value > 255) return 0;
    }
    return uint8_t(value);
  }
  return 0;
}

namespace {

struct Vertex {
  float x, y, z, u, v, red, green, blue;
};

constexpr uint32_t background = 0xff76665cu;
// LithTech de_world.h surface bits. A cutout threshold is independent
// of whether a surface also requests texture alpha or additive light.
constexpr uint32_t transparent = 1u << 3, bright = 1u << 5, additive = 1u << 19;
constexpr float depthTolerance = 1.00001f;
enum class Pass { world, portal, sky, blend };

uint32_t mix_rgb(uint32_t dst, uint32_t src, unsigned alpha, bool add) {
  auto mix = [&](unsigned shift) {
    const unsigned old = (dst >> shift) & 255;
    const unsigned channel = (src >> shift) & 255;
    const unsigned amount = add ? 255 : 255 - alpha;
    return std::min(255u, (old * amount + channel * alpha + 127) / 255) << shift;
  };
  return mix(0) | mix(8) | mix(16);
}

// Windows and light planes can intersect, so a center-depth triangle
// sort cannot order them. Keep the nearest four layers at each covered
// pixel. The bound is independent of scene complexity. Larger targets
// use bands no larger than one 640 x 480 campaign frame.
struct LayerBuffer {
  static constexpr unsigned limit = 4;
  struct Sample {
    float depth;
    uint32_t color;
    bool add;
  };
  struct Stack {
    Sample samples[limit];
    unsigned count = 0;
  };
  static constexpr int capacity = 640 * 480, pageSize = 256;
  // Allocate only the spans glass actually covers and reuse them across frames.
  std::unique_ptr<Stack[]> pages[capacity / pageSize];
  std::vector<int> touched;
  int top = 0, bottom = 0, offset = 0;

  Stack &atPixel(int index) {
    const int local = index - offset;
    auto &page = pages[local / pageSize];
    if (!page) page = std::make_unique<Stack[]>(pageSize);
    return page[local % pageSize];
  }

  void begin(int row, int width, int rows) {
    top = row;
    bottom = row + rows - 1;
    offset = row * width;
  }

  void insert(int index, float depth, uint32_t rgb, unsigned alpha, bool add) {
    if (!alpha) return;
    auto &stack = atPixel(index);
    unsigned at = 0;
    while (at < stack.count && stack.samples[at].depth > depth * depthTolerance) ++at;
    // Shared edges, clipped fans and duplicated BSP faces should only
    // contribute once. Retain the first sample at a given plane.
    if (at == limit || (at < stack.count && depth <= stack.samples[at].depth * depthTolerance)) return;
    if (!stack.count) touched.push_back(index);
    if (stack.count < limit) ++stack.count;
    for (unsigned i = stack.count - 1; i > at; --i) stack.samples[i] = stack.samples[i - 1];
    stack.samples[at] = {depth, rgb | (alpha << 24), add};
  }

  void resolve(uint32_t *dst, const float *zbuf) {
    for (int index : touched) {
      auto &stack = atPixel(index);
      uint32_t color = dst[index];
      while (stack.count) {
        const auto &s = stack.samples[--stack.count];
        if (s.depth > zbuf[index] * depthTolerance)
          color = mix_rgb(color, s.color, s.color >> 24, s.add);
      }
      dst[index] = color | 0xff000000u;
    }
    touched.clear();
  }
};

Vertex intersect_near(const Vertex &a, const Vertex &b, float near_z) {
  const float t = (near_z - a.z) / (b.z - a.z);
  const auto lerp = [t](float from, float to) { return from + t * (to - from); };
  return {lerp(a.x, b.x),         lerp(a.y, b.y),      near_z,
          lerp(a.u, b.u),         lerp(a.v, b.v),      lerp(a.red, b.red),
          lerp(a.green, b.green), lerp(a.blue, b.blue)};
}

int repeat(float value, int size) {
  // Extreme or invalid texture coordinates cannot be converted directly
  // to an integer. Fold large values first, retaining negative wrapping.
  if (!(std::abs(value) < 2147483648.f)) {
    if (!std::isfinite(value)) return 0;
    value = std::fmod(value, float(size));
  }
  // Truncation agrees with floor except for negative fractions.
  int pixel = static_cast<int>(value);
  if (float(pixel) > value) --pixel;
  if ((size & (size - 1)) == 0) return int(unsigned(pixel) & unsigned(size - 1));
  pixel %= size;
  return pixel < 0 ? pixel + size : pixel;
}

template <Pass pass>
void triangle(const Vertex &a, const Vertex &b, const Vertex &c, const LithImage *image, uint8_t alphaRef,
              uint32_t *dst, float *zbuf, int w, int h, uint32_t flags = 0, uint8_t opacity = 255,
              LayerBuffer *layers = nullptr) {
  const float det = (b.y - c.y) * (a.x - c.x) + (c.x - b.x) * (a.y - c.y);
  if (!std::isfinite(det) || std::fabs(det) < 0.001f) return;
  const float left = std::max(0.f, std::min({a.x, b.x, c.x}));
  const float right = std::min(float(w), std::max({a.x, b.x, c.x}));
  const float top = std::max(0.f, std::min({a.y, b.y, c.y}));
  const float bottom = std::min(float(h), std::max({a.y, b.y, c.y}));
  // Reject outside the viewport before any float-to-int conversion.
  if (left >= right || top >= bottom) return;
  const int minX = int(left), maxX = std::min(w - 1, int(right));
  int minY = int(top), maxY = std::min(h - 1, int(bottom));
  if constexpr (pass == Pass::blend) {
    minY = std::max(minY, layers->top);
    maxY = std::min(maxY, layers->bottom);
  }
  const float inv = 1.f / det;
  for (int y = minY; y <= maxY; ++y) {
    const float dy = y + 0.5f - c.y;
    for (int x = minX; x <= maxX; ++x) {
      const float dx = x + 0.5f - c.x;
      const float wa = ((b.y - c.y) * dx + (c.x - b.x) * dy) * inv;
      const float wb = ((c.y - a.y) * dx + (a.x - c.x) * dy) * inv;
      const float wc = 1.f - wa - wb;
      if (wa < 0 || wb < 0 || !(wc >= 0)) continue;
      // Projected z contains reciprocal depth. Use it to interpolate both
      // the texture coordinates and baked corner colors in world space.
      const float qa = wa * a.z, qb = wb * b.z, qc = wc * c.z;
      const float depth = qa + qb + qc;
      const int index = y * w + x;
      if constexpr (pass == Pass::sky) {
        // Sky objects are ordered layers. Paint only pixels for which the
        // closest regular surface was a portal. Preserve scene depth.
        if (dst[index] >> 24) continue;
      } else {
        // Keep the first surface where both BSPs describe the same plane.
        if (!(depth > zbuf[index] * depthTolerance)) continue;
        if constexpr (pass == Pass::portal) {
          // Output pixels are otherwise opaque. The high byte is available
          // as a temporary portal mask, including across translucent layers.
          dst[index] = background & 0xffffffu;
          zbuf[index] = depth;
          continue;
        }
      }
      const float scale = 1.f / depth;
      if (!std::isfinite(scale)) continue;
      const auto interp = [=](float p, float q, float r) { return (p * qa + q * qb + r * qc) * scale; };
      uint32_t texel = 0xffffffff;
      if (image) {
        int tx = repeat(interp(a.u, b.u, c.u), image->w);
        int ty = repeat(interp(a.v, b.v, c.v), image->h);
        texel = image->rgba[size_t(ty) * image->w + tx];
        // The world pass uses D3DCMP_GREATER. A discarded texel must
        // leave both color and depth untouched for geometry behind it.
        if (alphaRef && (texel >> 24) <= alphaRef) continue;
      }
      const uint32_t r = uint32_t((texel & 255) * interp(a.red, b.red, c.red) / 255.f);
      const uint32_t g = uint32_t(((texel >> 8) & 255) * interp(a.green, b.green, c.green) / 255.f);
      const uint32_t bl = uint32_t(((texel >> 16) & 255) * interp(a.blue, b.blue, c.blue) / 255.f);
      const uint32_t rgb = r | (g << 8) | (bl << 16);
      if constexpr (pass == Pass::sky) {
        const bool translucent = (flags & transparent) || opacity < 255;
        const unsigned alpha = translucent ? ((texel >> 24) * opacity + 127) / 255 : 255;
        dst[index] = mix_rgb(dst[index], rgb, alpha, flags & additive);
      } else {
        if constexpr (pass == Pass::blend) {
          const unsigned alpha = (flags & transparent) ? texel >> 24 : 255;
          if (alpha < 255 || (flags & additive)) {
            layers->insert(index, depth, rgb, alpha, flags & additive);
            continue;
          }
        }
        // Opaque texels on a translucent face also occlude farther layers.
        dst[index] = rgb | 0xff000000u;
        zbuf[index] = depth;
      }
    }
  }
}

} // namespace

void render_v66(const WorldV66 &world, const std::vector<LithImage> &textures, float px, float py, float pz,
                float yaw, float pitch, uint32_t *pixels, int width, int height, float roll,
                const std::vector<uint8_t> &alphaRefs, const V66Sky *sky,
                const std::vector<V66Geometry> &extra) {
  if (!pixels || width <= 0 || height <= 0 || width > 8192 || height > 8192) return;
  std::fill_n(pixels, size_t(width) * height, background);
  if (!std::isfinite(px) || !std::isfinite(py) || !std::isfinite(pz) || !std::isfinite(yaw) ||
      !std::isfinite(pitch) || !std::isfinite(roll))
    return;
  static std::vector<float> depth;
  depth.assign(size_t(width) * height, 0);
  const float s = std::sin(yaw), c = std::cos(yaw);
  const float sp = std::sin(pitch), cp = std::cos(pitch);
  const float sr = std::sin(roll), cr = std::cos(roll);
  const float focal = width * 0.72f;
  const bool hasSky = sky && !sky->layers.empty() && std::isfinite(sky->x) && std::isfinite(sky->y) &&
                      std::isfinite(sky->z);
  bool portalDrawn = false, hasBlend = false;
  static LayerBuffer layers;
  auto draw = [&](const V66Geometry &geometry, Pass pass, uint8_t opacity = 255) {
    const bool skyPass = pass == Pass::sky;
    const float eyeX = skyPass ? sky->x : px, eyeY = skyPass ? sky->y : py, eyeZ = skyPass ? sky->z : pz;
    if (!geometry.faces || !opacity) return;
    const auto &images = geometry.textures ? *geometry.textures : textures;
    // A batch with its own textures must never inherit an unrelated
    // world's cutout threshold just because a slot number is reused.
    const auto *refs = geometry.alphaRefs;
    if (!refs && !geometry.textures) refs = &alphaRefs;
    // An empty reference table keeps the legacy opaque viewer path.
    // Campaign material slots include a zero entry even without AlphaRef.
    const bool materials = refs && !refs->empty();
    const float near_z = skyPass ? .01f : 2.f;
    for (size_t face = 0; face < geometry.count; ++face) {
      const auto &t = geometry.faces[face];
      const bool portal = t.flags & 16u;
      if (portal ? (!hasSky || skyPass) : (t.flags & 4u) != 0) continue;
      if (!skyPass && t.skyLayer) continue;
      if (!skyPass) {
        const bool blend = materials && !portal && (t.flags & (transparent | additive));
        if (blend != (pass == Pass::blend)) {
          if (blend) hasBlend = true;
          continue;
        }
      }
      const float ax = t.x[1] - t.x[0], ay = t.y[1] - t.y[0], az = t.z[1] - t.z[0];
      const float bx = t.x[2] - t.x[0], by = t.y[2] - t.y[0], bz = t.z[2] - t.z[0];
      if ((ay * bz - az * by) * (eyeX - t.x[0]) + (az * bx - ax * bz) * (eyeY - t.y[0]) +
              (ax * by - ay * bx) * (eyeZ - t.z[0]) <=
          0)
        continue;
      Vertex camera[3];
      for (int i = 0; i < 3; ++i) {
        const float dx = t.x[i] - eyeX, dy = t.y[i] - eyeY, dz = t.z[i] - eyeZ;
        const float forward = dx * s + dz * c;
        // A few maps (including the M16S04 spawn) rely entirely on lightmaps.
        // Retain a small ambient term where the stored vertex lighting is black.
        const float ambient = std::max(0, 32 - int(std::max({t.rgb[i][0], t.rgb[i][1], t.rgb[i][2]})));
        const float x = dx * c - dz * s, y = dy * cp - forward * sp;
        camera[i] = {
            roll ? x * cr + y * sr : x, roll ? y * cr - x * sr : y, dy * sp + forward * cp, t.u[i], t.v[i],
            ambient + t.rgb[i][0],      ambient + t.rgb[i][1],      ambient + t.rgb[i][2]};
        if ((skyPass || materials) && (t.flags & bright))
          camera[i].red = camera[i].green = camera[i].blue = 255;
      }
      Vertex cut[4];
      Vertex *clipped = camera;
      int count = 3;
      if (std::min({camera[0].z, camera[1].z, camera[2].z}) < near_z) {
        if (std::max({camera[0].z, camera[1].z, camera[2].z}) < near_z) continue;
        count = 0;
        clipped = cut;
        for (int i = 0; i < 3; ++i) {
          const auto &a = camera[i];
          const auto &b = camera[(i + 1) % 3];
          if (a.z >= near_z) clipped[count++] = a;
          if ((a.z >= near_z) != (b.z >= near_z)) clipped[count++] = intersect_near(a, b, near_z);
        }
      }
      for (int i = 0; i < count; ++i) {
        auto &p = clipped[i];
        p.z = 1.f / p.z;
        p.x = width * .5f + p.x * focal * p.z;
        p.y = height * .5f - p.y * focal * p.z;
      }
      const LithImage *image = t.texture < images.size() ? &images[t.texture] : nullptr;
      if (image && (image->w <= 0 || image->h <= 0 || uint64_t(image->w) * image->h > image->rgba.size()))
        image = nullptr;
      if (skyPass && !image) continue;
      const uint8_t alphaRef = refs && t.texture < refs->size() ? (*refs)[t.texture] : 0;
      for (int i = 2; i < count; ++i) {
        if (portal) {
          portalDrawn = true;
          triangle<Pass::portal>(clipped[0], clipped[i - 1], clipped[i], nullptr, 0, pixels, depth.data(),
                                 width, height);
        } else if (skyPass) {
          triangle<Pass::sky>(clipped[0], clipped[i - 1], clipped[i], image, alphaRef, pixels, depth.data(),
                              width, height, t.flags, opacity);
        } else if (pass == Pass::blend) {
          triangle<Pass::blend>(clipped[0], clipped[i - 1], clipped[i], image, alphaRef, pixels,
                                depth.data(), width, height, t.flags, 255, &layers);
        } else {
          triangle<Pass::world>(clipped[0], clipped[i - 1], clipped[i], image, alphaRef, pixels,
                                depth.data(), width, height);
        }
      }
    }
  };
  auto scene = [&](Pass pass) {
    for (const auto *model : {&world.tris, &world.collision}) draw({model->data(), model->size()}, pass);
    for (const auto &geometry : extra) draw(geometry, pass);
  };
  scene(Pass::world);
  if (portalDrawn) {
    auto end = pixels + size_t(width) * height;
    auto first = std::find_if(pixels, end, [](uint32_t p) { return !(p >> 24); });
    if (first != end) {
      for (const auto &layer : sky->layers) draw(layer.geometry, Pass::sky, layer.opacity);
      for (auto p = first; p != end; ++p) *p |= 0xff000000u;
    }
  }
  if (hasBlend) {
    const int rows = LayerBuffer::capacity / width;
    for (int y = 0; y < height; y += rows) {
      layers.begin(y, width, std::min(rows, height - y));
      scene(Pass::blend);
      layers.resolve(pixels, depth.data());
    }
  }
}
