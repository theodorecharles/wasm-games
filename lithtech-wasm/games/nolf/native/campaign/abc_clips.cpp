#include "abc_clips.h"
#include "abc_material.h"
#include "abc_motion.h"
#include "../lith_rez.h"
#include <algorithm>
#include <sstream>
#include <string_view>
#include <utility>

namespace nolf {
namespace {
using View = std::string_view;
constexpr std::size_t maxAttributes = 512 * 1024;
constexpr std::size_t maxModel = 8 * 1024 * 1024, maxModels = 256;
// AnimatorAIAnimal::Init names, in Movement order.
constexpr const char *animal[] = {"IDLE", "WALKING", "RUNNING", "SWIMMING"};

std::string upper(View value) {
    std::string text(value);
    for (char &c : text)
        if (c >= 'a' && c <= 'z') c -= 'a' - 'A';
    return text;
}

bool component(View value) {
    return !value.empty() && value.size() <= 128 &&
           value.find_first_not_of("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_- ") == View::npos;
}

bool modelPath(View path) {
    constexpr View prefix = "CHARS/MODELS/";
    return path.compare(0, prefix.size(), prefix) == 0 && component(path.substr(prefix.size()));
}

View trim(View s) {
    const auto start = s.find_first_not_of(" \r\t");
    if (start == View::npos) return {};
    return s.substr(start, s.find_last_not_of(" \r\t") + 1 - start);
}

View line(View &input) {
    const auto end = input.find('\n');
    const auto row = input.substr(0, end);
    input.remove_prefix(end == View::npos ? input.size() : end + 1);
    return trim(row.substr(0, std::min(row.find(';'), row.find("//"))));
}

bool modelTypes(View input, std::map<std::string, unsigned> &types) {
    bool model = false, haveType = false;
    std::string name;
    unsigned type = 0;
    auto commit = [&] {
        if (!model) return true;
        if (!component(name) || types.size() >= maxModels) return false;
        return types.emplace(name, type).second;
    };
    while (!input.empty()) {
        auto row = line(input);
        if (row.empty()) continue;
        if (row.front() == '[') {
            if (!commit() || row.back() != ']') return false;
            row = row.substr(1, row.size() - 2);
            model = row.size() > 5 && row.substr(0, 5) == "MODEL" &&
                    row.find_first_not_of("0123456789", 5) == View::npos;
            name.clear();
            haveType = false;
            type = 0; // ModelButeMgr reads absent Type as the integer default.
            continue;
        }
        const auto eq = row.find('=');
        if (!model || eq == View::npos) continue;
        const auto key = trim(row.substr(0, eq));
        auto value = trim(row.substr(eq + 1));
        if (value.size() >= 2 && value.front() == '"' && value.back() == '"')
            value = value.substr(1, value.size() - 2);
        if (key == "NAME") {
            if (!name.empty() || !component(value)) return false;
            name = value;
        } else if (key == "TYPE") {
            if (haveType || value.size() != 1 || value.front() < '0' || value.front() > '3') return false;
            type = unsigned(value.front() - '0');
            haveType = true;
        }
    }
    return commit() && !types.empty();
}

constexpr std::array<View, 7> moods = {"SILENT", "HAPPY", "ANGRY", "SAD", "TENSE", "AGREE", "DISAGREE"};
constexpr std::size_t movements = 4, transitions = movements + 2 * moods.size();
constexpr std::size_t seatedBase = transitions + 2, humanSlots = seatedBase + 3;
std::size_t moodIndex(View name) {
    return std::size_t(std::find(moods.begin(), moods.end(), name) - moods.begin());
}

// Only the two generic posture changes. Match all five property sets in
// source order, including the "neither participant swims" exclusion.
std::size_t postureTransition(View row) {
    std::array<View, 5> sets{};
    constexpr View markers = " +~=!";
    for (std::size_t i = 0; i < sets.size(); ++i) {
        if (i) {
            if (row.empty() || row.front() != markers[i]) return humanSlots;
            row = trim(row.substr(1));
        }
        const auto end = row.find('}');
        if (end == View::npos || row.front() != '{') return humanSlots;
        sets[i] = trim(row.substr(1, end - 1));
        row = trim(row.substr(end + 1));
    }
    if (row.empty() && sets[0] == sets[2] && sets[3].empty() && sets[4] == "SWIM") {
        if (sets[0] == "STAND" && sets[1] == "SIT") return transitions;
        if (sets[0] == "SIT" && sets[1] == "STAND") return transitions + 1;
    }
    return humanSlots;
}

// CAnimationParser defines Any<Group> per property group. A missing
// property has value zero and cannot match an arbitrary explicit value.
bool humanNames(View input, std::array<std::string, humanSlots> &names) {
    enum class Section { None, Groups, Clips, Transitions };
    Section section = Section::None;
    bool seen = false, inside = false;
    unsigned group = 0;
    struct PropertyGroup {
        unsigned bit;
        bool wildcard;
    };
    std::map<std::string, PropertyGroup> properties;
    std::array<unsigned, humanSlots> matches{};
    auto record = [&](std::size_t slot, View name) {
        if (slot >= names.size()) return;
        if (++matches[slot] == 1)
            names[slot] = name;
        else
            names[slot].clear();
    };
    while (!input.empty()) {
        auto row = line(input);
        if (row.empty()) continue;
        if (row.front() == '[') {
            if (inside) return false;
            if (row == "[PROPERTIES]")
                section = Section::Groups;
            else if (row == "[ANIMATIONS]") {
                section = Section::Clips;
                seen = true;
            } else if (row == "[TRANSITIONS]")
                section = Section::Transitions;
            else
                section = Section::None;
            continue;
        }
        if (section == Section::Groups) {
            if (row == "{") {
                if (!group || inside) return false;
                inside = true;
                continue;
            }
            if (row == "}") {
                if (!inside) return false;
                inside = false;
                continue;
            }
            if (!component(row) || properties.size() >= 128) return false;
            if (!inside && ++group > 10) return false;
            const auto key = (inside ? "" : "ANY") + std::string(row);
            if (!properties.emplace(key, PropertyGroup{1u << group, !inside}).second) return false;
            continue;
        }
        if (section == Section::None) continue;
        const auto brace = row.find('{');
        if (brace == View::npos || row.back() != '}' || row.size() > 512) continue;
        const auto name = trim(row.substr(0, brace));
        if (!component(name)) continue;
        if (section == Section::Transitions) {
            record(postureTransition(row.substr(brace)), name);
            continue;
        }
        std::istringstream words(std::string(row.substr(brace + 1, row.size() - brace - 2)));
        unsigned slot = 0, used = 0;
        std::size_t mood = moods.size();
        bool stand = false, sit = false, lower = false, down = false, eligible = true;
        bool drowsy = false, asleep = false, awake = false, anyPosition = false;
        for (std::string token; words >> token;) {
            const auto attr = properties.find(token);
            if (attr == properties.end() || (used & attr->second.bit)) {
                eligible = false;
                break;
            }
            used |= attr->second.bit;
            if (attr->second.wildcard) {
                const auto position = properties.find("DOWN");
                if (position != properties.end() && position->second.bit == attr->second.bit)
                    down = anyPosition = true;
                continue;
            }
            if (token == "STAND")
                stand = true;
            else if (token == "SIT")
                sit = true;
            else if (token == "LOWER")
                lower = true;
            else if (token == "DOWN")
                down = true;
            else if (token == "DROWSY")
                drowsy = true;
            else if (token == "ASLEEP")
                asleep = true;
            else if (token == "AWAKE")
                awake = true;
            else if (token == "WALK")
                slot = 1;
            else if (token == "RUN")
                slot = 2;
            else if (token == "SWIM")
                slot = 3;
            else {
                mood = moodIndex(token);
                if (mood == moods.size()) {
                    eligible = false;
                    break;
                }
            }
        }
        if (!eligible || stand == sit) continue;
        // CAIHumanStateDrowsy supplies a pose, Drowsy and its substate.
        // It does not supply the Down property that Idle supplies.
        if (drowsy || asleep || awake) {
            if (sit && drowsy && (asleep != awake) && !slot && !lower && mood == moods.size() &&
                (!down || anyPosition))
                record(seatedBase + (asleep ? 1 : 2), name);
            continue;
        }
        if (sit && down && !lower && !slot && mood == moods.size()) record(seatedBase, name);
        if (stand && down && !lower && mood == moods.size()) record(slot, name);
        if (lower && !down && !slot && mood < moods.size())
            record(movements + (sit ? moods.size() : 0) + mood, name);
    }
    return seen && group && !inside;
}
} // namespace

bool AbcClips::load(const LithRez &archives) {
    *this = {};
    AbcClips next;
    std::string data;
    auto attributes = [&](const char *path) {
        const auto *item = archives.find(path, "TXT");
        return item && item->size && item->size <= maxAttributes && archives.read(item, &data) &&
               data.find('\0') == data.npos;
    };
    if (!attributes("ATTRIBUTES/MODELBUTES") || !modelTypes(upper(data), next.types) ||
        !attributes("ATTRIBUTES/ANIMATIONSHUMAN") || !humanNames(upper(data), next.human))
        return false;
    next.source = &archives;
    *this = std::move(next);
    return true;
}

void AbcClips::prime(const std::string &path, const AbcMotion &motion) const {
    if (!source || !motion.nodeCount() || path.size() > 256 || cache.size() >= maxModels) return;
    const auto key = upper(path);
    if (!modelPath(key) || cache.count(key)) return;
    const auto *item = source->find(key.c_str(), "ABC");
    if (item && item->size && item->size <= maxModel) collectMetadata(cache[key], motion);
}

const AbcClips::Metadata *AbcClips::metadata(const std::string &path) const {
    if (!source || !modelPath(path)) return nullptr;
    const auto found = cache.find(path);
    if (found != cache.end()) return found->second.nodes ? &found->second : nullptr;
    if (cache.size() >= maxModels) return nullptr;
    const auto *item = source->find(path.c_str(), "ABC");
    if (!item || !item->size || item->size > maxModel) return nullptr;
    auto &result = cache[path];
    std::string data;
    AbcMotion motion;
    if (!source->read(item, &data) || !motion.parse(data)) return nullptr;
    collectMetadata(result, motion);
    return &result;
}

void AbcClips::collectMetadata(Metadata &result, const AbcMotion &motion) const {
    result.nodes = motion.nodeCount();
    for (const auto &child : motion.children()) result.children.push_back(child.path);
    const auto &clips = motion.clips();
    // ModelInstance::InitAnimTrackers initializes index zero, frame zero.
    // Only accept a verified single-key BASE there, never an arbitrary
    // initial animation or the model dimensions metadata.
    if (!clips.empty() && clips.front().times.size() == 1 && upper(clips.front().name) == "BASE")
        result.rest = clips.front().name;
    auto collect = [&](const std::string &name) {
        if (name.empty()) return;
        const auto add = [&](const std::string &key) {
            const int index = motion.find(key);
            if (index >= 0) result.names.emplace(key, clips[std::size_t(index)].name);
        };
        add(name);
        add("+" + name);
    };
    for (auto name : animal) collect(name);
    for (const auto &name : human) collect(name);
}

std::string AbcClips::resolve(const WorldObject &object, Movement movement) const {
    AbcMaterial material;
    if (!source || !material.load(object, *source)) return {};
    return resolve(material, movement);
}

std::string AbcClips::resolve(const AbcMaterial &material, Movement movement) const {
    const auto slot = static_cast<std::size_t>(movement);
    return slot < movements ? resolveSlot(material, slot) : std::string{};
}

std::string AbcClips::resolveSeated(const AbcMaterial &material, Seated state) const {
    const auto slot = static_cast<std::size_t>(state);
    return slot < humanSlots - seatedBase ? resolveSlot(material, seatedBase + slot) : std::string{};
}

std::string AbcClips::resolveTalk(const AbcMaterial &material, View mood, bool seated, bool speaking) const {
    if (mood.empty() || mood.size() > 16) return {};
    const auto index = moodIndex(upper(mood));
    if (!index || index == moods.size()) return {};
    return resolveSlot(material, movements + (seated ? moods.size() : 0) + (speaking ? index : 0));
}

std::string AbcClips::resolvePostureTransition(const AbcMaterial &material, bool fromSeated, bool toSeated,
                                               bool swimming) const {
    if (swimming || fromSeated == toSeated) return {};
    return resolveSlot(material, transitions + (fromSeated ? 1 : 0));
}

std::string AbcClips::resolveSlot(const AbcMaterial &material, std::size_t slot) const {
    if (!source || slot >= human.size() || material.modelName.size() > 128 || material.model.size() > 256)
        return {};
    const auto model = upper(material.modelName);
    const auto type = types.find(model);
    if (type == types.end() || type->second > 1 || (slot >= movements && type->second != 0)) return {};
    const auto path = upper(material.model);
    if (path.find("CHARS/MODELS/" + model + "_") != 0) return {};
    const auto *parent = metadata(path);
    if (!parent) return {};
    const std::string name = type->second == 1 ? animal[slot] : human[slot];
    if (!name.empty()) {
        // CAnimationMgr and CAnimator prefer a +name override, searching
        // the parent and then each direct child in the authored order.
        for (const auto &key : {"+" + name, name}) {
            const auto direct = parent->names.find(key);
            if (direct != parent->names.end()) return direct->second;
            for (const auto &child : parent->children) {
                const auto *part = metadata(child);
                if (!part || part->nodes != parent->nodes || !part->children.empty()) continue;
                const auto match = part->names.find(key);
                if (match != part->names.end()) return match->second;
            }
        }
    }
    return slot == 0 ? parent->rest : std::string{};
}
} // namespace nolf
