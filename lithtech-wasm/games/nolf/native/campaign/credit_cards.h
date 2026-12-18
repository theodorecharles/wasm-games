#pragma once

#include <array>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

namespace nolf {
// Layout and named CRES TEXT resources are supplied at runtime. The clock
// belongs to the campaign, so a restored or paused scene retains its card.
class CreditCards {
  public:
    struct Card {
        std::vector<std::string> lines;
        std::string anchor;
        int x = 320, y = 240;
        bool big = false;
        float start = 0, hold = 0;
    };
    struct Frame {
        const Card *card = nullptr;
        float alpha = 0;
        unsigned index = 0; // One-based, zero after the last card.
    };
    bool load(std::string_view layout, std::string_view credits, std::string_view intro);
    Frame at(unsigned mode, float elapsed) const;
    const std::string &normalFont() const { return normal_; }
    const std::string &titleFont() const { return title_; }
    size_t count(unsigned mode) const;
    float duration(unsigned mode) const;

  private:
    struct Roll {
        std::vector<Card> cards;
        float duration = 0;
    };
    bool configure(std::string_view layout);
    bool parse(std::string_view text, Roll &out);
    std::string normal_, title_;
    std::array<std::array<int, 2>, 4> corners_{};
    float fadeIn_ = 0, fadeOut_ = 0, delay_ = 0, hold_ = 0;
    std::array<Roll, 2> rolls_;
};
} // namespace nolf
