#include "lith_image.h"

#include <algorithm>
#include <cstring>

namespace {

uint32_t pack_rgba(int r, int g, int b, int a = 255) {
  return uint32_t(r) | (uint32_t(g) << 8) | (uint32_t(b) << 16) | (uint32_t(a) << 24);
}

}  // namespace

bool lith_decode_pcx(const std::string &bytes, LithImage *out) {
  if (!out || bytes.size() < 128 || static_cast<uint8_t>(bytes[0]) != 10) return false;
  uint16_t xmin = 0, ymin = 0, xmax = 0, ymax = 0, bpl = 0;
  std::memcpy(&xmin, bytes.data() + 4, 2);
  std::memcpy(&ymin, bytes.data() + 6, 2);
  std::memcpy(&xmax, bytes.data() + 8, 2);
  std::memcpy(&ymax, bytes.data() + 10, 2);
  std::memcpy(&bpl, bytes.data() + 66, 2);
  const int w = int(xmax) - int(xmin) + 1;
  const int h = int(ymax) - int(ymin) + 1;
  const int bpp = static_cast<uint8_t>(bytes[3]);
  const int nplanes = static_cast<uint8_t>(bytes[65]);
  if (w <= 0 || h <= 0 || w > 2048 || h > 2048 || bpp != 8 || bpl < w ||
      bpl > 4096 || (nplanes != 1 && nplanes != 3)) return false;

  const uint8_t *pal = nullptr;
  size_t body_end = bytes.size();
  if (bytes.size() > 769 && static_cast<uint8_t>(bytes[bytes.size() - 769]) == 12) {
    pal = reinterpret_cast<const uint8_t *>(bytes.data() + bytes.size() - 768);
    body_end = bytes.size() - 769;
  }

  const uint8_t *body = reinterpret_cast<const uint8_t *>(bytes.data() + 128);
  const size_t body_n = body_end > 128 ? body_end - 128 : 0;
  std::vector<uint8_t> raw;
  raw.reserve(size_t(bpl) * size_t(nplanes) * size_t(h));
  const size_t need = size_t(bpl) * size_t(nplanes) * size_t(h);
  for (size_t i = 0; i < body_n && raw.size() < need; ++i) {
    const uint8_t b = body[i];
    if (b >= 0xC0) {
      if (i + 1 >= body_n) break;
      const int cnt = b & 0x3F;
      const uint8_t val = body[++i];
      raw.insert(raw.end(), size_t(cnt), val);
    } else {
      raw.push_back(b);
    }
  }
  if (raw.size() < need) return false;

  out->w = w;
  out->h = h;
  out->rgba.assign(size_t(w) * size_t(h), pack_rgba(0, 0, 0));
  if (nplanes == 1) {
    if (!pal) return false;
    for (int y = 0; y < h; ++y) {
      const uint8_t *row = raw.data() + size_t(y) * bpl;
      for (int x = 0; x < w; ++x) {
        const int idx = row[x] * 3;
        out->rgba[size_t(y) * w + x] =
            pack_rgba(pal[idx], pal[idx + 1], pal[idx + 2]);
      }
    }
    return true;
  }
  if (nplanes == 3) {
    for (int y = 0; y < h; ++y) {
      const uint8_t *base = raw.data() + size_t(y) * bpl * 3;
      for (int x = 0; x < w; ++x) {
        out->rgba[size_t(y) * w + x] =
            pack_rgba(base[x], base[bpl + x], base[2 * bpl + x]);
      }
    }
    return true;
  }
  return false;
}

namespace {

// DtxHeader::GetBPPIdent in the LithTech SDK aliases byte 0 to BPP_32.
enum class DtxFormat : uint8_t { BGRA = 3, DXT1 = 4, DXT3 = 5, DXT5 = 6, Palette32 = 7 };

uint16_t le16(const uint8_t *p) {
  return p[0] | (uint16_t(p[1]) << 8);
}

uint32_t le32(const uint8_t *p) {
  return le16(p) | (uint32_t(le16(p + 2)) << 16);
}

uint32_t rgb565(uint16_t c) {
  const int r = ((c >> 11) & 31) * 255 / 31;
  const int g = ((c >> 5) & 63) * 255 / 63;
  const int b = (c & 31) * 255 / 31;
  return pack_rgba(r, g, b);
}

void decode_dxt(const uint8_t *src, DtxFormat format, int stride, LithImage *out) {
  const int w = out->w, h = out->h;
  const int bw = (w + 3) / 4, bh = (h + 3) / 4;
  for (int by = 0; by < bh; ++by) {
    for (int bx = 0; bx < bw; ++bx) {
      const uint8_t *block = src + (by * bw + bx) * stride;
      // DXT3/5 prepend eight bytes of alpha to a four-color block.
      const uint8_t *color = block + (stride - 8);
      const uint16_t c0 = le16(color), c1 = le16(color + 2);
      uint32_t cols[4] = {rgb565(c0), rgb565(c1), 0, 0};
      const int r0 = cols[0] & 255, g0 = (cols[0] >> 8) & 255, b0 = (cols[0] >> 16) & 255;
      const int r1 = cols[1] & 255, g1 = (cols[1] >> 8) & 255, b1 = (cols[1] >> 16) & 255;
      if (format != DtxFormat::DXT1 || c0 > c1) {
        cols[2] = pack_rgba((2 * r0 + r1) / 3, (2 * g0 + g1) / 3, (2 * b0 + b1) / 3);
        cols[3] = pack_rgba((r0 + 2 * r1) / 3, (g0 + 2 * g1) / 3, (b0 + 2 * b1) / 3);
      } else {
        cols[2] = pack_rgba((r0 + r1) / 2, (g0 + g1) / 2, (b0 + b1) / 2);
        cols[3] = pack_rgba(0, 0, 0, 0);
      }
      uint8_t alpha[8];
      uint64_t selectors = 0;
      if (format == DtxFormat::DXT5) {
        alpha[0] = block[0];
        alpha[1] = block[1];
        const int steps = alpha[0] > alpha[1] ? 7 : 5;
        alpha[6] = 0;
        alpha[7] = 255;
        for (int i = 1; i < steps; ++i)
          alpha[i + 1] = ((steps - i) * alpha[0] + i * alpha[1]) / steps;
        selectors = le32(block + 2) | (uint64_t(le16(block + 6)) << 32);
      }
      for (int py = 0; py < 4; ++py) {
        for (int px = 0; px < 4; ++px) {
          const int x = bx * 4 + px, y = by * 4 + py;
          if (x >= w || y >= h) continue;
          const int index = py * 4 + px;
          uint32_t pixel = cols[(color[4 + py] >> (2 * px)) & 3];
          if (format == DtxFormat::DXT3) {
            const int shift = (index & 1) * 4;
            const uint32_t a = ((block[index / 2] >> shift) & 15) * 17;
            pixel = (pixel & 0x00ffffff) | (a << 24);
          } else if (format == DtxFormat::DXT5) {
            const uint32_t a = alpha[(selectors >> (3 * index)) & 7];
            pixel = (pixel & 0x00ffffff) | (a << 24);
          }
          out->rgba[size_t(y) * w + x] = pixel;
        }
      }
    }
  }
}

// BPP_32P stores one index per pixel. The ARGB palette follows all mips
// in a named section. "PALLETE32" is the original on-disk spelling.
const uint8_t *find_palette(const uint8_t *pix, size_t payload, int w, int h,
                            int mips, int sections) {
  size_t pos = 0;
  for (int i = 0; i < mips; ++i) {
    pos += size_t(w) * h;
    w = std::max(1, w / 2);
    h = std::max(1, h / 2);
  }
  if (pos > payload) return nullptr;
  for (int i = 0; i < sections; ++i) {
    if (payload - pos < 32) return nullptr;
    const uint8_t *section = pix + pos;
    const size_t size = le32(section + 28);
    pos += 32;
    if (size > payload - pos) return nullptr;
    if (std::memcmp(section, "PALLETE32", 10) == 0 && size >= 256 * 4)
      return pix + pos;
    pos += size;
  }
  return nullptr;
}

}  // namespace

bool lith_decode_dtx32(const std::string &bytes, LithImage *out) {
  constexpr size_t header_size = 164;
  if (!out || bytes.size() < header_size) return false;
  const auto *header = reinterpret_cast<const uint8_t *>(bytes.data());
  if (le32(header) != 0 || le32(header + 4) != uint32_t(-5)) return false;
  const int w = le16(header + 8), h = le16(header + 10), mips = le16(header + 12);
  if (!w || !h || w > 1024 || h > 1024 || !mips || mips > 8) return false;

  const auto format = header[26] ? DtxFormat(header[26]) : DtxFormat::BGRA;
  const uint8_t *pix = header + header_size;
  const size_t payload = bytes.size() - header_size;
  const size_t pixels = size_t(w) * h;
  const uint8_t *palette = nullptr;
  const int stride = format == DtxFormat::DXT1 ? 8 : 16;
  switch (format) {
    case DtxFormat::BGRA:
      if (payload < pixels * 4) return false;
      break;
    case DtxFormat::Palette32:
      palette = find_palette(pix, payload, w, h, mips, le16(header + 14));
      if (!palette) return false;
      break;
    case DtxFormat::DXT1:
    case DtxFormat::DXT3:
    case DtxFormat::DXT5:
      if (payload < size_t((w + 3) / 4) * ((h + 3) / 4) * stride) return false;
      break;
    default:
      return false;
  }

  out->w = w;
  out->h = h;
  out->rgba.resize(pixels);
  if (format == DtxFormat::BGRA) {
    for (size_t i = 0; i < pixels; ++i, pix += 4)
      out->rgba[i] = pack_rgba(pix[2], pix[1], pix[0], pix[3]);
  } else if (palette) {
    for (size_t i = 0; i < pixels; ++i) {
      const uint8_t *p = palette + pix[i] * 4;
      out->rgba[i] = pack_rgba(p[1], p[2], p[3], p[0]);
    }
  } else {
    decode_dxt(pix, format, stride, out);
  }
  return true;
}

static uint32_t blend(uint32_t base, uint32_t ink, int alpha) {
  const auto mix = [&](int shift) {
    return (((ink>>shift)&255)*alpha + ((base>>shift)&255)*(255-alpha) + 127)/255;
  };
  return pack_rgba(mix(0),mix(8),mix(16));
}

void lith_blit(uint32_t *dst, int dw, int dh, const LithImage &src, int dx, int dy,
               bool chroma_blue) {
  if (!dst || src.rgba.empty()) return;
  for (int y = 0; y < src.h; ++y) {
    const int oy = y + dy;
    if (oy < 0 || oy >= dh) continue;
    for (int x = 0; x < src.w; ++x) {
      const int ox = x + dx;
      if (ox < 0 || ox >= dw) continue;
      const uint32_t p = src.rgba[size_t(y) * src.w + x];
      const int r = int(p & 255), g = int((p >> 8) & 255), b = int((p >> 16) & 255);
      const int a = int((p >> 24) & 255);
      if (chroma_blue && b > 160 && b > r + 40 && b > g + 20) continue;
      auto &pixel = dst[oy * dw + ox];
      pixel = blend(pixel,p,chroma_blue ? 255 : a);
    }
  }
}

void lith_fill(uint32_t *dst, int dw, int dh, int x, int y, int w, int h,
               uint32_t rgba) {
  if (!dst) return;
  for (int yy = y; yy < y + h; ++yy) {
    if (yy < 0 || yy >= dh) continue;
    for (int xx = x; xx < x + w; ++xx) {
      if (xx < 0 || xx >= dw) continue;
      dst[yy * dw + xx] = rgba;
    }
  }
}

bool lith_decode_font(const std::string &bytes, LithFont *out) {
  if (!out || !lith_decode_pcx(bytes,&out->atlas)) return false;
  const auto &atlas = out->atlas;
  // Font_Title stores ASCII ! through ~ with black separator columns.
  int count=0, start=-1;
  for (int x=0; x<=atlas.w; ++x) {
    bool ink = false;
    if (x<atlas.w) for (int y=0; y<atlas.h; ++y)
      if (atlas.rgba[y*atlas.w+x]&255) { ink=true; break; }
    if (ink && start<0) start=x;
    else if (!ink && start>=0) {
      if (count>=94) return false;
      out->starts[count]=start;
      out->widths[count++]=x-start;
      start=-1;
    }
  }
  return count==94;
}

void lith_draw_text(uint32_t *dst, int dw, int dh, const LithFont &font,
                    const char *text, int x, int y, uint32_t rgba) {
  if (!dst || !text) return;
  const auto &atlas = font.atlas;
  for (const char *p=text; *p; ++p) {
    if (*p==' ') { x+=8; continue; }
    const int i=(*p>='!' && *p<='~' ? *p : '?')-'!';
    for (int yy=0; yy<atlas.h; ++yy) {
      if (y+yy<0 || y+yy>=dh) continue;
      for (int xx=0; xx<font.widths[i]; ++xx) {
        if (x+xx<0 || x+xx>=dw) continue;
        const int alpha=atlas.rgba[yy*atlas.w+font.starts[i]+xx]&255;
        auto &pixel=dst[(y+yy)*dw+x+xx];
        pixel=blend(pixel,rgba,alpha);
      }
    }
    x+=font.widths[i]+2;
  }
}

void lith_scale_blit(uint32_t *dst, int dw, int dh, const LithImage &src) {
  if (!dst || src.rgba.empty() || src.w <= 0 || src.h <= 0) return;
  for (int y = 0; y < dh; ++y) {
    const int sy = y * src.h / dh;
    for (int x = 0; x < dw; ++x) {
      const int sx = x * src.w / dw;
      dst[y * dw + x] = src.rgba[size_t(sy) * src.w + sx];
    }
  }
}
