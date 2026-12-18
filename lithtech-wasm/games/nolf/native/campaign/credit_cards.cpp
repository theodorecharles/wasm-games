#include "credit_cards.h"
#include <algorithm>
#include <charconv>
#include <cmath>
#include <utility>

namespace nolf {
namespace {
using View = std::string_view;
constexpr std::array<View, 4> anchors{"UL", "UR", "LL", "LR"};
View trim(View s) {
    const size_t start = s.find_first_not_of(" \t\r\n");
    return start == s.npos ? View{} : s.substr(start, s.find_last_not_of(" \t\r\n") - start + 1);
}
View line(View &s) {
    const auto result = s.substr(0, s.find_first_of("\r\n"));
    const size_t next = s.find_first_not_of("\r\n", result.size());
    s = next == s.npos ? View{} : s.substr(next);
    return result;
}
bool pos(View s, int &n, int bound) {
    s = trim(s);
    if (s.empty())
        return false;
    auto r = std::from_chars(s.data(), s.data() + s.size(), n);
    return r.ptr == s.data() + s.size() && r.ec == std::errc() && n >= 0 && n <= bound;
}
// The mounted layout and TIME directives use unsigned decimal seconds.
// Use the same grammar on native and Wasm, independent of the C locale.
bool seconds(View s, float &out) {
    s = trim(s);
    if (s.empty() || s.size() > 12)
        return false;
    double value = 0, divisor = 1;
    bool dot = false;
    for (char c : s) {
        if (c == '.' && !dot) {
            dot = true;
        } else if (c >= '0' && c <= '9') {
            value = value * 10 + (c - '0');
            if (dot)
                divisor *= 10;
        } else
            return false;
    }
    value /= divisor;
    if (value > 600 || s == ".")
        return false;
    out = float(value);
    return true;
}
bool font(View v, std::string &out) {
    if (!out.empty() || v.size() < 7 || v.size() > 260 || v.front() != '"' || v.back() != '"')
        return false;
    for (char c : v.substr(1, v.size() - 2)) {
        if (c >= 'a' && c <= 'z')
            c = char(c - 'a' + 'A');
        if (c == '\\')
            c = '/';
        out += c;
    }
    if (out.rfind("INTERFACE/FONTS/", 0) != 0 || out.find("..") != out.npos ||
        out.compare(out.size() - 4, 4, ".PCX"))
        return false;
    out.resize(out.size() - 4);
    return true;
}
} // namespace

bool CreditCards::configure(View layout) {
    if (layout.size() > 1024 * 1024 || layout.find('\0') != layout.npos)
        return false;
    View section;
    unsigned fields = 0;
    while (!layout.empty()) {
        auto row = trim(line(layout));
        if (row.empty() || row.front() == ';')
            continue;
        if (row.front() == '[') {
            section = row;
            continue;
        }
        const auto split = row.find('=');
        if (split == row.npos)
            continue;
        const auto key = trim(row.substr(0, split)), value = trim(row.substr(split + 1));
        if (section == "[Miscellaneous]") {
            if (key == "MsgForeFont" && !font(value, normal_))
                return false;
            if (key == "TitleFont" && !font(value, title_))
                return false;
        }
        if (section != "[Credits]")
            continue;
        constexpr std::array<View, 4> names{"FadeInTime", "HoldTime", "FadeOutTime", "DelayTime"};
        float *const times[] = {&fadeIn_, &hold_, &fadeOut_, &delay_};
        for (unsigned i = 0; i < 4; ++i) {
            if (key == names[i]) {
                if ((fields & (1u << i)) || !seconds(value, *times[i]))
                    return false;
                fields |= 1u << i;
            } else if (key.size() == 10 && key.substr(0, 8) == "Position" && key.substr(8) == anchors[i]) {
                auto comma = value.find(',');
                if ((fields & (16u << i)) || comma == value.npos || value.front() != '(' ||
                    value.back() != ')' || !pos(value.substr(1, comma - 1), corners_[i][0], 640) ||
                    !pos(value.substr(comma + 1, value.size() - comma - 2), corners_[i][1], 480))
                    return false;
                fields |= 16u << i;
            }
        }
    }
    return fields == 255 && hold_ > 0 && !normal_.empty() && !title_.empty();
}
bool CreditCards::parse(View text, Roll &out) {
    if (text.size() > 256 * 1024 || text.find('\0') != text.npos)
        return false;
    while (!text.empty()) {
        auto end = text.find("##");
        if (end == text.npos)
            return trim(text) == ">END" && !out.cards.empty();
        if (!end || end > 2048 || out.cards.size() >= 256)
            return false;
        View block = text.substr(0, end);
        auto next = text.find_first_not_of("\r\n", end + 2);
        text = next == text.npos ? View{} : text.substr(next);
        Card card;
        card.start = out.duration;
        card.hold = hold_;
        while (!block.empty()) {
            auto row = line(block);
            if (row.empty())
                continue;
            if (row.size() > 512)
                return false;
            if (row.substr(0, 6) == ">TIME:") {
                float overrideTime;
                if (!seconds(row.substr(6), overrideTime))
                    return false;
                card.hold = overrideTime > 0 ? overrideTime : hold_;
            } else if (row.substr(0, 5) == ">POS:") {
                auto name = trim(row.substr(5));
                const auto it = std::find(anchors.begin(), anchors.end(), name);
                if (it == anchors.end())
                    return false;
                const auto &xy = corners_[it - anchors.begin()];
                card.x = xy[0];
                card.y = xy[1];
                card.anchor = name;
            } else if (trim(row) == ">BIG") {
                card.big = true;
            } else if (row.front() == '>' || card.lines.size() >= 20) {
                return false;
            } else {
                card.lines.emplace_back(row);
            }
        }
        out.duration += fadeIn_ + card.hold + fadeOut_ + delay_;
        out.cards.push_back(std::move(card));
    }
    return false;
}
bool CreditCards::load(View layout, View credits, View intro) {
    CreditCards candidate;
    if (!candidate.configure(layout))
        return false;
    if (!candidate.parse(credits, candidate.rolls_[0]))
        candidate.rolls_[0] = {};
    if (!candidate.parse(intro, candidate.rolls_[1]))
        candidate.rolls_[1] = {};
    if (!candidate.count(1) && !candidate.count(2))
        return false;
    *this = std::move(candidate);
    return true;
}
size_t CreditCards::count(unsigned mode) const {
    return mode && mode <= 2 ? rolls_[mode - 1].cards.size() : 0;
}
float CreditCards::duration(unsigned mode) const {
    return mode && mode <= 2 ? rolls_[mode - 1].duration : 0;
}
CreditCards::Frame CreditCards::at(unsigned mode, float elapsed) const {
    if (!std::isfinite(elapsed) || elapsed < 0 || elapsed >= duration(mode))
        return {};
    const auto &cards = rolls_[mode - 1].cards;
    auto next = std::upper_bound(cards.begin(), cards.end(), elapsed,
                                 [](float t, const Card &card) { return t < card.start; });
    const auto &card = *(next - 1);
    const float t = elapsed - card.start;
    float alpha = 1;
    if (t < fadeIn_)
        alpha = t / fadeIn_;
    else if (t >= fadeIn_ + card.hold)
        alpha = fadeOut_ ? 1.f - (t - fadeIn_ - card.hold) / fadeOut_ : 0.f;
    return {&card, std::clamp(alpha, 0.f, 1.f), unsigned(next - cards.begin())};
}
} // namespace nolf
