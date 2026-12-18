#include "missions.h"
#include <algorithm>
#include <charconv>
#include <cctype>
#include <map>
#include <set>
#include <sstream>
#include <string_view>
#include <utility>

namespace nolf {
namespace {
std::string_view trim(std::string_view s) {
    size_t start = s.find_first_not_of(" \t\r\n");
    if (start == s.npos)
        return {};
    return s.substr(start, s.find_last_not_of(" \t\r\n") - start + 1);
}
bool numeric(std::string_view text, unsigned &out) {
    if (text.empty())
        return false;
    auto r = std::from_chars(text.data(), text.data() + text.size(), out);
    return r.ec == std::errc() && r.ptr == text.data() + text.size();
}
bool transitionWorld(std::string_view path) {
    auto digit = [](char c) { return c >= '0' && c <= '9'; };
    return path.size() == 13 && path.substr(0, 8) == "WORLDS/T" && path[10] == 'S' &&
           digit(path[8]) && digit(path[9]) && digit(path[11]) && digit(path[12]);
}
} // namespace
bool readMissions(const std::string &text, std::vector<Mission> &missions) {
    if (text.empty() || text.size() > 1024 * 1024)
        return false;
    std::istringstream source(text);
    std::map<unsigned, Mission> records;
    std::string line;
    Mission *active = nullptr;
    std::set<std::string> metadata;
    while (std::getline(source, line)) {
        std::string_view view = trim(line);
        if (view.empty() || view.front() == ';')
            continue;
        if (view.front() == '[') {
            active = nullptr;
            metadata.clear();
            if (view.compare(0, 8, "[Mission") == 0 && view.back() == ']') {
                unsigned id;
                if (!numeric(view.substr(8, view.size() - 9), id))
                    continue;
                if (id > 254 || records.count(id))
                    return false;
                active = &records[id];
                active->id = id;
            }
            continue;
        }
        if (!active)
            continue;
        size_t split = view.find('=');
        if (split == view.npos)
            continue;
        auto key = trim(view.substr(0, split));
        auto value = trim(view.substr(split + 1));
        if (value.size() >= 2 && value.front() == '"' && value.back() == '"')
            value = value.substr(1, value.size() - 2);
        if (key == "NameId" || key == "DescriptionId" || key == "BriefingId" || key == "AllowAwards") {
            unsigned number;
            if (!metadata.emplace(key).second || !numeric(value, number))
                return false;
            if (key == "NameId")
                active->nameId = number;
            else if (key == "DescriptionId")
                active->descriptionId = number;
            else if (key == "BriefingId")
                active->briefingId = number;
            else {
                if (number > 1)
                    return false;
                active->allowAwards = number != 0;
            }
        } else if (key == "ObjectiveIds") {
            std::istringstream ids{std::string(value)};
            std::string entry;
            while (std::getline(ids, entry, ',')) {
                unsigned id;
                if (!numeric(trim(entry), id) || active->objectives.size() >= 10)
                    return false;
                active->objectives.push_back(id);
            }
        } else if (key.compare(0, 5, "Level") == 0 && !value.empty()) {
            unsigned level;
            if (!numeric(key.substr(5), level))
                continue;
            if (level >= 10 || level != active->levels.size() || value.size() >= 34)
                return false;
            std::string path(value);
            for (char &c : path)
                c = c == '\\' ? '/' : char(std::toupper(static_cast<unsigned char>(c)));
            if (path.compare(0, 7, "WORLDS/") || path.find("..") != path.npos)
                return false;
            active->levels.push_back(std::move(path));
        }
    }
    std::vector<Mission> result;
    for (auto &[id, mission] : records) {
        if (mission.levels.empty())
            return false;
        mission.isTransition = transitionWorld(mission.levels.front());
        result.emplace_back(std::move(mission));
    }
    if (result.empty())
        return false;
    missions.swap(result);
    return true;
}
} // namespace nolf
