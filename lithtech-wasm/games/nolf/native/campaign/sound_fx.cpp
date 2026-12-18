#include "sound_fx.h"
#include "../lith_rez.h"
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <set>
#include <string_view>
#include <strings.h>
#include <tuple>
#include <utility>

namespace nolf {
namespace {
constexpr size_t loopLimit = 6;
constexpr uint32_t seed = 2166136261u;

std::string upper(std::string text) {
    for (auto &c : text)
        if (c >= 'a' && c <= 'z')
            c -= 'a' - 'A';
    return text;
}

bool finite(const Vec3 &position) {
    return std::all_of(position.begin(), position.end(), [](float value) { return std::isfinite(value); });
}

// SoundFilterMgr resolves the level's preset name against SoundFilters.txt.
// The engine effect name and indexed Var/Value pairs come from that table.
struct Filter {
    std::string name, effect;
    std::array<std::string, 10> vars;
    std::array<float, 10> values{};

    float get(const char *var) const {
        for (size_t i = 0; i < vars.size(); ++i)
            if (vars[i] == var)
                return values[i];
        return 0;
    }
};

std::string_view trim(std::string_view text) {
    auto first = text.find_first_not_of(" \t\r");
    if (first == text.npos)
        return {};
    return text.substr(first, text.find_last_not_of(" \t\r") - first + 1);
}

std::vector<Filter> readFilters(const LithRez &archives) {
    const auto *item = archives.find("ATTRIBUTES/SOUNDFILTERS", "TXT");
    std::string raw;
    if (!item || item->size > 1024 * 1024 || !archives.read(item, &raw))
        return {};
    std::vector<Filter> filters;
    Filter *active = nullptr;
    std::string_view rest(raw);
    while (!rest.empty()) {
        const auto end = rest.find('\n');
        auto line = trim(rest.substr(0, end));
        rest.remove_prefix(end == rest.npos ? rest.size() : end + 1);
        if (line.empty() || line.size() > 1024)
            continue;
        if (line.front() == '[') {
            active = nullptr;
            if (filters.size() < 256 && line == "[SoundFilter" + std::to_string(filters.size()) + "]")
                active = &filters.emplace_back();
            continue;
        }
        auto split = line.find('=');
        if (!active || split == line.npos)
            continue;
        auto key = trim(line.substr(0, split));
        auto value = trim(line.substr(split + 1));
        if (value.size() >= 2 && value.front() == '"' && value.back() == '"')
            value = value.substr(1, value.size() - 2);
        if (value.empty() || value.size() > 32 || value.find('\0') != value.npos)
            continue;
        auto text = upper(std::string(value));
        if (key == "Name")
            active->name = text;
        else if (key == "FilterName")
            active->effect = text;
        else if (!key.empty() && key.back() >= '0' && key.back() <= '9') {
            const auto index = key.back() - '0';
            key.remove_suffix(1);
            if (key == "Var")
                active->vars[index] = text;
            else if (key == "Value") {
                char *tail = nullptr;
                float number = std::strtof(text.c_str(), &tail);
                if (!*tail && std::isfinite(number) && number >= 0)
                    active->values[index] = number;
            }
        }
    }
    return filters;
}

uint32_t fingerprint(std::string_view text, uint32_t hash = seed) {
    for (unsigned char c : text)
        hash = (hash ^ c) * 16777619u;
    return hash;
}

void append32(std::string &out, uint32_t n) {
    for (unsigned shift = 0; shift < 32; shift += 8)
        out.push_back(char((n >> shift) & 255));
}

uint32_t read32(const std::string &in, size_t offset) {
    uint32_t n = 0;
    for (size_t i = 0; i < 4; ++i)
        n |= uint32_t(static_cast<unsigned char>(in[offset + i])) << (i * 8);
    return n;
}
} // namespace

Event SoundFX::Emitter::cue(Event::Kind kind) const {
    Event event{kind, target, path, position, radius};
    event.owner = name.empty() ? target : name;
    event.innerRadius = innerRadius;
    event.volume = volume;
    event.pitchShift = pitchShift;
    event.ambient = ambient;
    event.playAttached = attached;
    event.priority = priority;
    event.soundFilter = filter;
    event.cutoffHz = cutoffHz;
    event.reverbTimeMs = reverbTimeMs;
    event.reverbMix = reverbMix;
    return event;
}

bool SoundFX::load(const std::vector<WorldObject> &objects, const LithRez *archives) {
    SoundFX next;
    next.listener = listener;
    next.identity = seed;
    std::set<std::string> used;
    std::vector<Filter> filters;
    bool checkedFilters = false;
    for (const auto &object : objects) {
        if (strcasecmp(object.type.c_str(), "SoundFX") != 0)
            continue;
        auto path = object.text("Sound");
        if (path.empty())
            continue; // The SDK does not start a voice without a sound reference.
        auto name = object.text("Name");
        if (name.size() > 1024 || path.size() > 1024 || name.find('\0') != name.npos ||
            path.find('\0') != path.npos || next.emitters.size() >= 65535)
            return false;
        for (const auto &property : object.properties)
            next.identity = fingerprint(property.bytes, fingerprint(property.name, next.identity) ^ property.type);

        auto &source = next.emitters.emplace_back();
        source.name = name;
        source.target = name;
        // The mixer folds case. Reserve one key per voice while keeping the
        // unmodified recipient for trigger fan-out and the event's owner.
        for (size_t suffix = next.emitters.size();
             source.target.empty() || !used.insert(upper(source.target)).second; ++suffix)
            source.target = name + "#" + std::to_string(suffix);
        std::replace(path.begin(), path.end(), '\\', '/');
        source.path = upper(std::move(path));
        if (archives) {
            // Mirror Sound::load without opening the stream or copying audio.
            auto key = source.path;
            if (key.size() >= 4 && !key.compare(key.size() - 4, 4, ".WAV"))
                key.resize(key.size() - 4);
            source.available = archives->find(key.c_str(), "WAV") != nullptr;
        }
        source.origin = source.position = object.vector("Pos");
        source.radius = object.number("OuterRadius", 500);
        source.innerRadius = object.number("InnerRadius", 100);
        source.volume = std::trunc(std::clamp(object.number("Volume", 100), 0.f, 100.f));
        source.pitchShift = object.number("PitchShift", 1);
        source.ambient = object.flag("Ambient", true);
        source.attached = object.flag("PlayAttached");
        source.priority = static_cast<uint8_t>(std::clamp(object.number("Priority"), 0.f, 255.f));
        source.filter = object.text("Filter");
        if (source.filter.size() > 1024 || source.filter.find('\0') != source.filter.npos)
            return false;
        if (archives && !source.filter.empty() && strcasecmp(source.filter.c_str(), "UnFiltered")) {
            if (!checkedFilters) {
                filters = readFilters(*archives);
                checkedFilters = true;
            }
            const auto preset = upper(source.filter);
            for (const auto &filter : filters) {
                if (filter.name != preset)
                    continue;
                if (filter.effect == "LOWPASS FILTER")
                    source.cutoffHz = filter.get("LOWPASS CUTOFF");
                else if (filter.effect == "REVERB1 FILTER") {
                    source.reverbTimeMs = filter.get("REVERB TIME");
                    source.reverbMix = std::min(1.f, filter.get("REVERB MIX"));
                }
                break;
            }
        }
        source.loop = object.flag("Loop", true);
        source.enabled = object.flag("StartOn", true);
    }
    next.loaded = true;
    next.reconcile();
    *this = std::move(next);
    return true;
}

void SoundFX::transform(const Event &event) {
    if (event.kind != Event::Transform || event.target.empty() || event.target.size() > 1024 ||
        event.target.find('\0') != event.target.npos || !finite(event.position))
        return;
    std::vector<const Emitter *> playing;
    bool movedLoop = false;
    for (auto &source : emitters) {
        if (!source.attached || source.position == event.position ||
            strcasecmp(source.name.c_str(), event.target.c_str()))
            continue;
        source.position = event.position;
        if (source.playing)
            playing.push_back(&source);
        movedLoop |= source.loop && source.enabled;
    }
    if (movedLoop)
        reconcile();
    // Displaced loops already have a stop. Newly audible loops already have
    // a start at the updated position. Move only voices that stayed active.
    for (const auto *source : playing)
        if (source->playing)
            events.push_back(source->cue(Event::MoveSound));
}

void SoundFX::setListener(const Vec3 &position) {
    if (position == listener || !finite(position))
        return;
    listener = position;
    reconcile();
}

// Keep enabled loops armed even while inaudible. SDK priority zero is lowest.
// Within a priority prefer nearer sounds, breaking distance ties by DAT order.
// Release any displaced voices before starting replacements in the same batch.
void SoundFX::reconcile() {
    using Candidate = std::tuple<int, double, size_t>;
    std::array<Candidate, loopLimit> nearest{};
    size_t count = 0;
    for (size_t i = 0; i < emitters.size(); ++i) {
        const auto &source = emitters[i];
        if (!source.loop || !source.enabled || !source.available || source.radius <= 0 || source.volume <= 0)
            continue;
        double distance = 0;
        for (size_t axis = 0; axis < 3; ++axis) {
            double delta = double(source.position[axis]) - listener[axis];
            distance += delta * delta;
        }
        if (distance >= double(source.radius) * source.radius)
            continue;
        const Candidate candidate{-source.priority, distance, i};
        const auto at = std::lower_bound(nearest.begin(), nearest.begin() + count, candidate);
        if (at == nearest.end())
            continue;
        count = std::min(count + 1, loopLimit);
        std::move_backward(at, nearest.begin() + count - 1, nearest.begin() + count);
        *at = candidate;
    }
    const auto audible = [&](size_t i) {
        return !emitters[i].loop ? emitters[i].enabled && emitters[i].available
                                 : std::any_of(nearest.begin(), nearest.begin() + count,
                                               [i](const auto &slot) { return std::get<2>(slot) == i; });
    };
    for (size_t i = 0; i < emitters.size(); ++i) {
        auto &source = emitters[i];
        if (source.playing && !audible(i)) {
            events.push_back(source.cue(Event::StopSound));
            source.playing = false;
        }
    }
    for (size_t i = 0; i < emitters.size(); ++i) {
        auto &source = emitters[i];
        if (!source.playing && audible(i)) {
            events.push_back(source.cue(source.loop ? Event::StartSound : Event::Sound));
            source.playing = true;
        }
    }
}

bool SoundFX::send(const std::string &target, const std::string &message) {
    if (target.empty() || target.size() > 1024 || target.find('\0') != target.npos || message.size() > 7)
        return false;
    const auto command = upper(message);
    const bool play = command == "ON" || command == "TRIGGER";
    if (!play && command != "TOGGLE" && command != "OFF" && command != "KILL")
        return false;
    bool found = false;
    for (auto &source : emitters) {
        if (strcasecmp(source.name.c_str(), target.c_str()))
            continue;
        found = true;
        // SoundFX::PlaySound restarts an already active sound.
        if (play && source.playing) {
            events.push_back(source.cue(Event::StopSound));
            source.playing = false;
        }
        source.enabled = play || (command == "TOGGLE" && !source.enabled);
    }
    if (found)
        reconcile();
    return found;
}

void SoundFX::finished(const std::string &target) {
    for (auto &source : emitters)
        if (!source.loop && source.target == target) {
            source.enabled = source.playing = false;
            return;
        }
}

std::vector<Event> SoundFX::drain() {
    std::vector<Event> out;
    out.swap(events);
    return out;
}

std::vector<Event> SoundFX::current() const {
    std::vector<Event> out;
    for (const auto &source : emitters)
        if (source.loop && source.playing)
            out.push_back(source.cue(Event::StartSound));
    return out;
}

// Preserve the original SFX1 bytes until an attached emitter actually moves.
// SFX2 adds one xyz position per attached emitter in DAT order. For both
// versions only loop switches persist, so transient cues never replay.
std::string SoundFX::save() const {
    if (!loaded)
        return {};
    const bool moved = std::any_of(emitters.begin(), emitters.end(),
                                   [](const auto &e) { return e.attached && e.position != e.origin; });
    std::string data = moved ? "SFX2" : "SFX1";
    append32(data, identity);
    append32(data, uint32_t(emitters.size()));
    for (const auto &source : emitters)
        data.push_back(char(source.loop && source.enabled));
    if (moved) {
        for (const auto &source : emitters) {
            if (!source.attached)
                continue;
            for (float coordinate : source.position) {
                uint32_t bits;
                static_assert(sizeof(bits) == sizeof(coordinate));
                std::memcpy(&bits, &coordinate, sizeof(bits));
                append32(data, bits);
            }
        }
    }
    append32(data, fingerprint(data));
    return data;
}

bool SoundFX::restore(const std::string &data) {
    const bool moved = data.compare(0, 4, "SFX2") == 0;
    const size_t count = std::count_if(emitters.begin(), emitters.end(), [](const auto &e) { return e.attached; });
    if (!loaded || (moved ? !count : data.compare(0, 4, "SFX1") != 0) ||
        data.size() != emitters.size() + 16 + (moved ? 12 * count : 0) || read32(data, 4) != identity ||
        read32(data, 8) != emitters.size() ||
        read32(data, data.size() - 4) != fingerprint(std::string_view(data).substr(0, data.size() - 4)))
        return false;
    for (size_t i = 0; i < emitters.size(); ++i) {
        const auto flag = static_cast<unsigned char>(data[12 + i]);
        if (flag > 1 || (flag && !emitters[i].loop))
            return false;
    }
    std::vector<Vec3> positions;
    if (moved) {
        size_t offset = 12 + emitters.size();
        positions.resize(count);
        for (auto &position : positions) {
            for (auto &coordinate : position) {
                const auto bits = read32(data, offset);
                std::memcpy(&coordinate, &bits, sizeof(bits));
                offset += sizeof(bits);
            }
            if (!finite(position))
                return false;
        }
    }
    size_t index = 0;
    for (size_t i = 0; i < emitters.size(); ++i) {
        auto &source = emitters[i];
        source.enabled = data[12 + i] != 0;
        source.playing = false;
        if (source.attached)
            source.position = moved ? positions[index++] : source.origin;
    }
    events.clear();
    reconcile();
    events.clear(); // The caller requests the restored voice set explicitly via current().
    return true;
}
} // namespace nolf
