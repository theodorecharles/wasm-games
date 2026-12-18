#include "credit_raster.h"
#include "../lith_rez.h"
#include <algorithm>
#include <cmath>
#include <utility>

namespace nolf {
namespace {
constexpr int fullWidth = 640, fullHeight = 480;
constexpr int glyphs = 94;

bool readFont(const LithRez &rez, const std::string &path, LithFont &font) {
    std::string bytes;
    if (path.empty() || path.find('\0') != path.npos || !rez.read_path(path.c_str(), "PCX", &bytes) ||
        !lith_decode_font(bytes, &font))
        return false;
    // LithBitmapFont::FindOffset splits the inclusive transparent gap at its
    // midpoint. Convert tight ink rectangles to SDK cells, retaining bearings.
    int left = 0;
    for (int i = 0; i < glyphs; ++i) {
        const int right =
            i + 1 == glyphs ? font.atlas.w : (font.starts[i] + font.widths[i] + font.starts[i + 1] - 1) / 2;
        font.starts[i] = left;
        font.widths[i] = right - left;
        left = right;
    }
    return true;
}

std::string printable(std::string_view text) {
    // The two supplied fonts span ASCII ! through ~. Preserve attribution
    // marks after localization has converted Windows-1252 to UTF-8.
    std::string out;
    while (!text.empty()) {
        const unsigned char ch = text.front();
        text.remove_prefix(1);
        if (ch == 0xc2 && !text.empty() && static_cast<unsigned char>(text.front()) == 0xa9) {
            text.remove_prefix(1);
            out += "(C)";
        } else if (ch >= ' ' && ch <= '~') {
            out += char(ch);
        } else {
            out += '?';
            while (!text.empty() && (text.front() & 0xc0) == 0x80)
                text.remove_prefix(1);
        }
    }
    return out;
}
} // namespace

bool CreditRaster::load(const LithRez &rez, const std::string &normalPath, const std::string &titlePath) {
    CreditRaster next;
    if (!readFont(rez, normalPath, next.normal_) || !readFont(rez, titlePath, next.title_))
        return false;
    *this = std::move(next);
    return true;
}

bool CreditRaster::draw(uint32_t *rgba, int width, int height, const std::vector<std::string> &lines,
                        bool big, int x, int y, std::string_view anchor, float alpha) const {
    const LithFont &font = big ? title_ : normal_;
    const auto &atlas = font.atlas;
    const int step = width == fullWidth ? 1 : 2;
    const bool center = anchor.empty(), right = anchor == "UR" || anchor == "LR";
    const bool bottom = anchor == "LL" || anchor == "LR";
    if (!rgba || !atlas.h || width != fullWidth / step || height != fullHeight / step ||
        (!center && !right && !bottom && anchor != "UL") || !std::isfinite(alpha) || lines.size() > 20)
        return false;
    const int fade = int(255.f * std::clamp(alpha, 0.f, 1.f));
    if (!fade || lines.empty())
        return true;

    // CCredit::CreateSurface aligns each line separately. The atlas cells
    // cover the entire row, so their integer average supplies the space width.
    auto advance = [&](char c) { return c == ' ' ? atlas.w / glyphs : font.widths[c - '!']; };
    struct Row {
        std::string text;
        int width = 0;
    };
    std::vector<Row> rows;
    rows.reserve(lines.size());
    int w = 0, h = int(lines.size()) * atlas.h;
    for (const auto &line : lines) {
        if (line.size() > 512)
            return false;
        Row row{printable(line)};
        for (char c : row.text)
            row.width += advance(c);
        w = std::max(w, row.width);
        rows.push_back(std::move(row));
    }
    if (!w || x < -w - 1 || x > fullWidth + w || y < -h - 1 || y > fullHeight + h)
        return true;
    auto left = [&](int size) { return x - (center ? size / 2 : right ? size : 0); };
    const int top = y - (center ? h / 2 : bottom ? h : 0);

    // Only allocate the visible tile plus one source pixel above and left.
    // An off-screen glyph may still cast its one-pixel shadow on screen.
    const int x0 = std::max(0, left(w)) / step * step, y0 = std::max(0, top) / step * step;
    const int x1 = std::min(fullWidth, left(w) + w + step) / step * step;
    const int y1 = std::min(fullHeight, top + h + step) / step * step;
    if (x1 <= x0 || y1 <= y0)
        return true;
    const int stride = x1 - x0 + 1;
    std::vector<uint8_t> mask(size_t(stride) * (y1 - y0 + 1));
    int py = top;
    for (const auto &row : rows) {
        int px = left(row.width);
        for (char c : row.text) {
            const int next = px + advance(c);
            if (c != ' ' && next >= x0 && px < x1) {
                for (int v = std::max(py, y0 - 1); v < std::min(py + atlas.h, y1); ++v) {
                    const int at = (v - py) * atlas.w + font.starts[c - '!'];
                    for (int u = std::max(px, x0 - 1); u < std::min(next, x1); ++u) {
                        const int ink = atlas.rgba[at + (u - px)] & 255;
                        mask[(v - y0 + 1) * stride + (u - x0 + 1)] = uint8_t((ink * fade + 127) / 255);
                    }
                }
            }
            px = next;
        }
        py += atlas.h;
    }

    // CCredit::Draw first masks the destination at (+1,+1), then adds
    // white at the original position. Average the *composited* samples so
    // clipping to white and the offset shadow survive half-size rendering.
    const int count = step * step;
    for (int v = y0; v < y1; v += step) {
        for (int u = x0; u < x1; u += step) {
            auto &pixel = rgba[v / step * width + u / step];
            int sum[3] = {};
            for (int dy = 0; dy < step; ++dy) {
                for (int dx = 0; dx < step; ++dx) {
                    const int index = (v + dy - y0) * stride + (u + dx - x0);
                    const int keep = 255 - mask[index], add = mask[index + stride + 1];
                    for (int i = 0; i < 3; ++i) {
                        const int bg = (pixel >> (8 * i)) & 255;
                        sum[i] += std::min(255, (bg * keep + 127) / 255 + add);
                    }
                }
            }
            pixel &= 0xff000000u;
            for (int i = 0; i < 3; ++i)
                pixel |= uint32_t((sum[i] + count / 2) / count) << (8 * i);
        }
    }
    return true;
}
} // namespace nolf
