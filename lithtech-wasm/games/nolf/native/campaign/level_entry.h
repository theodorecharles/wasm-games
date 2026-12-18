#pragma once
#include "missions.h"
#include <algorithm>
#include <optional>
#include <string_view>

namespace nolf {
inline int firstMission(const std::vector<Mission> &catalogue, bool transition) {
    for (const auto &mission : catalogue)
        if (mission.isTransition == transition)
            return int(mission.id);
    return -1;
}
inline int nextMission(const std::vector<Mission> &catalogue, size_t index) {
    return index < catalogue.size() && index + 1 < catalogue.size() ? int(catalogue[index + 1].id) : -1;
}

// Objectives inherited from the previous world, before StartLevel can send
// new commands. A mid-level snapshot cannot reconstruct this information.
struct LevelEntry {
    std::vector<uint32_t> objectives, completed;
    static constexpr size_t capacity = 20; // LT2 MAX_OBJECTIVES
    static constexpr size_t limit = 4 * 1024 * 1024;
    bool valid() const {
        for (const auto *list : {&objectives, &completed}) {
            if (list->size() > capacity)
                return false;
            for (auto it = list->begin(); it != list->end(); ++it)
                if (std::find(list->begin(), it, *it) != it)
                    return false;
        }
        for (auto id : completed)
            if (std::find(objectives.begin(), objectives.end(), id) == objectives.end())
                return false;
        return true;
    }
    static uint32_t hash(std::string_view bytes) {
        uint32_t h = 2166136261u;
        for (unsigned char b : bytes)
            h = (h ^ b) * 16777619u;
        return h;
    }
    // Preserve the old payload wherever the catalogue alone gives a complete
    // baseline. The inner campaign snapshot retains its own map identity and checksum.
    static std::string pack(const std::optional<LevelEntry> &entry, unsigned mission, unsigned level,
                            std::string payload) {
        if (payload.empty() || payload.size() > limit)
            return {};
        if (!level || !entry)
            return payload;
        if (!entry->valid())
            return {};
        std::string bytes = "NLE1";
        auto put = [&](uint32_t value) {
            for (unsigned i = 0; i < 32; i += 8)
                bytes.push_back(char(value >> i));
        };
        put(mission);
        put(level);
        for (const auto *list : {&entry->objectives, &entry->completed}) {
            bytes.push_back(char(list->size()));
            for (auto id : *list)
                put(id);
        }
        if (bytes.size() + payload.size() + 4 > limit)
            return {};
        bytes += payload;
        put(hash(bytes));
        return bytes;
    }
    static bool unpack(const Mission &mission, unsigned level, std::string_view bytes,
                       std::optional<LevelEntry> &entry, std::string &payload) {
        if (level >= mission.levels.size() || bytes.size() > limit)
            return false;
        std::optional<LevelEntry> baseline;
        if (bytes.substr(0, 4) == "NLE1") {
            if (!level || bytes.size() < 18)
                return false;
            auto read = [&](size_t index) {
                uint32_t n = 0;
                for (unsigned i = 0; i < 4; ++i)
                    n |= uint32_t(uint8_t(bytes[index + i])) << (i * 8);
                return n;
            };
            if (read(4) != mission.id || read(8) != level ||
                hash(bytes.substr(0, bytes.size() - 4)) != read(bytes.size() - 4))
                return false;
            bytes.remove_suffix(4);
            bytes.remove_prefix(12);
            baseline.emplace();
            for (auto *list : {&baseline->objectives, &baseline->completed}) {
                if (bytes.empty())
                    return false;
                const unsigned count = uint8_t(bytes.front());
                bytes.remove_prefix(1);
                if (count > capacity || count * 4 > bytes.size())
                    return false;
                for (unsigned i = 0; i < count; ++i)
                    list->push_back(read(i * 4));
                bytes.remove_prefix(count * 4);
            }
            if (!baseline->valid())
                return false;
        } else if (!level) {
            baseline = LevelEntry{mission.objectives, {}};
        }
        if (bytes.size() < 24 || bytes.substr(0, 4) != "LT2C")
            return false;
        payload.assign(bytes);
        entry = std::move(baseline);
        return true;
    }
};
} // namespace nolf
