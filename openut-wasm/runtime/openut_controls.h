#pragma once
#include <algorithm>
#include <cmath>
#include <cctype>
#include <map>
#include <stdexcept>
#include <string>

inline std::string OpenutPlayerName(std::string value) {
    for (char& c : value) {
        if (static_cast<unsigned char>(c) < 32 || c == 127 || c == '"' || c == ';' ||
            c == '?' || c == '#' || c == '|') c = ' ';
    }
    const auto first = value.find_first_not_of(' ');
    if (first == std::string::npos) return "Player";
    value.erase(0, first);
    // UT's name limit is in bytes. Do not split a multibyte character.
    if (value.size() > 28) {
        size_t end = 28;
        while (end && (static_cast<unsigned char>(value[end]) & 0xc0) == 0x80) --end;
        value.resize(end);
    }
    value.erase(value.find_last_not_of(' ') + 1);
    return value.empty() ? "Player" : value;
}

template<class Maps>
std::string OpenutLaunchMap(std::string value, const Maps& installed) {
    auto fold = [](std::string s) {
        for (char& c : s) c = char(std::tolower(static_cast<unsigned char>(c)));
        return s;
    };
    const auto portal = value.find('#');
    const auto suffix = portal == std::string::npos ? std::string{} : value.substr(portal);
    value = value.substr(0, portal);
    const auto slash = value.find_last_of("/\\");
    if (slash != std::string::npos) value.erase(0, slash + 1);
    auto key = fold(value);
    if (!key.ends_with(".unr")) key += ".unr";
    for (const auto& file : installed)
        if (fold(file) == key) return file + suffix;
    throw std::runtime_error("Missing startup map under Maps/: " + key);
}

// Apply the browser defaults only to the untouched UT99 movement layout.
// Keep arrow keys and the legacy vertical movement control available.
using OpenutBindings = std::map<std::string, std::string>;
inline OpenutBindings OpenutMovementDefaults(const OpenutBindings& keys) {
    for (auto name : {"W", "A", "S", "D", "X"}) {
        if (keys.find(name) == keys.end()) return {};
    }
    if (!keys.at("W").empty() || !keys.at("A").empty() || !keys.at("D").empty()) return {};
    OpenutBindings defaults{{"W", "MoveForward"}, {"A", "StrafeLeft"}, {"S", "MoveBackward"}, {"D", "StrafeRight"}};
    if (!keys.at("S").empty()) {
        if (keys.at("S") != "Axis aUp Speed=+300.0" || !keys.at("X").empty()) return {};
        defaults["X"] = keys.at("S");
    }
    return defaults;
}

// Track the ideal deadline instead of sleeping or waiting a fixed number of
// display frames. This preserves the requested cadence on 60/90/144 Hz screens.
struct OpenutFrameClock {
    int target = 60;
    double next = 0;
    void SetTarget(int fps) {
        target = (fps == 30 || fps == 120) ? fps : 60;
        next = 0;
    }
    bool Due(double now) {
        const double period = 1000.0 / target;
        constexpr double tolerance = 0.5;
        if (next && now + tolerance < next) return false;
        // One late callback must not re-anchor the schedule to its own
        // delay. At 59.94 Hz that can reject every other 60 FPS callback.
        // Keep up to one overdue frame, but rebase after long pauses.
        if (!next || now >= next + 2 * period) next = now;
        next = std::max(next + period, now + 2 * tolerance);
        return true;
    }
};

// Unreal's default +300 movement alias receives a digital key delta of 20.
// Keep the equivalent analog range. The browser has already applied deadzones.
inline int OpenutAxis(float value) {
    return std::isfinite(value) ? int(std::lround(std::clamp(value,-1.0f,1.0f)*6000)) : 0;
}
