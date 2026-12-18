#pragma once
#include "../lith_image.h"
#include <string_view>

class LithRez;
namespace nolf {
class CreditRaster {
  public:
    bool load(const LithRez &rez, const std::string &normalPath, const std::string &titlePath);
    // Coordinates are in the original 640 x 480 space at either resolution.
    bool draw(uint32_t *rgba, int width, int height, const std::vector<std::string> &lines, bool big, int x,
              int y, std::string_view anchor, float alpha) const;

  private:
    LithFont normal_, title_;
};
} // namespace nolf
