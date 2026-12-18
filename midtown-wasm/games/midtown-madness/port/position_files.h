#pragma once

#include <charconv>
#include <climits>
#include <dirent.h>
#include <string_view>
#include <strings.h>

namespace mm1 {
inline int positionIndex(std::string_view name)
{
    if (name.size() <= 8 || strncasecmp(name.data(), "posi", 4) ||
        strncasecmp(name.data() + name.size() - 4, ".csv", 4)) return 0;
    const char* end = name.data() + name.size() - 4;
    int value = 0;
    const auto parsed = std::from_chars(name.data() + 4, end, value);
    if (parsed.ec != std::errc() || parsed.ptr != end || value < 1 || value == INT_MAX) return 0;
    return value;
}

inline int lastPositionIndex()
{
    int result = 0;
    if (DIR* directory = opendir(".")) {
        while (const auto* entry = readdir(directory)) {
            const int index = positionIndex(entry->d_name);
            if (index > result) result = index;
        }
        closedir(directory);
    }
    return result;
}
} // namespace mm1
