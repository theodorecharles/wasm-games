#include "event_counters.h"
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <strings.h>
#include <string_view>
#include <utility>

namespace nolf {
namespace {
using View = std::string_view;
constexpr size_t maxMessage = 4096, maxCounters = 256, maxEvents = 4096;

uint32_t hash(View bytes, uint32_t seed = 2166136261u) {
    for (unsigned char c : bytes)
        seed = (seed ^ c) * 16777619u;
    return seed;
}

void put(std::string &out, uint32_t value) {
    for (unsigned i = 0; i < 32; i += 8)
        out.push_back(char(value >> i));
}

uint32_t get(View data, size_t offset) {
    uint32_t n = 0;
    for (unsigned i = 0; i < 4; ++i)
        n |= uint32_t(uint8_t(data[offset + i])) << (8 * i);
    return n;
}

bool integer(const WorldObject &object, const std::string &key, int32_t &out) {
    if (!object.find(key))
        return true;
    // The v66 packer writes PT_LONGINT as a 32-bit float.
    const double value = object.number(key, std::numeric_limits<float>::quiet_NaN());
    if (!std::isfinite(value) || value < INT32_MIN || value > INT32_MAX)
        return false;
    out = static_cast<int32_t>(value);
    return true;
}

// ConParse groups quoted or parenthesized text, and '%' escapes the next
// byte. Keep only the first two arguments. Command validation also needs argc.
struct Args {
    std::string verb, amount;
    unsigned count = 0;
};
Args statement(View &input) {
    Args result;
    int depth = 0;
    bool token = false;
    while (!input.empty()) {
        unsigned char c = input.front();
        input.remove_prefix(1);
        if (c == ';' || c < 32 || c == 127)
            break;
        if (c == '%') {
            if (input.empty())
                break;
            c = input.front();
            input.remove_prefix(1);
        } else if (c == '(' || (c == '"' && !depth)) {
            if (++depth == 1)
                continue;
        } else if ((c == ')' && --depth <= 0) || c == '"' || (c == ' ' && !depth)) {
            depth = 0;
            token = false;
            continue;
        }
        if (!token)
            ++result.count;
        token = true;
        if (result.count <= 2) {
            auto &word = result.count == 1 ? result.verb : result.amount;
            if (word.size() < 255)
                word.push_back(char(c));
        }
    }
    return result;
}

// EventCounter asks CommandMgr::IsValidCmd about the first statement only,
// then passes the original string, including all further statements, to Process.
bool command(View input) {
    const auto args = statement(input);
    static constexpr std::pair<const char *, unsigned> grammar[] = {
        {"LISTCOMMANDS", 1}, {"MSG", 3},     {"RAND", 4},  {"RAND2", 3},  {"RAND3", 4},  {"RAND4", 5},
        {"RAND5", 6},        {"RAND6", 7},   {"RAND7", 8}, {"RAND8", 9},  {"REPEAT", 6}, {"REPEATID", 7},
        {"DELAY", 3},        {"DELAYID", 4}, {"LOOP", 4},  {"LOOPID", 5}, {"ABORT", 2}};
    for (const auto &entry : grammar)
        if (entry.second == args.count && !strcasecmp(entry.first, args.verb.c_str()))
            return true;
    return false;
}

enum class Op { Up, Down, Lock, Unlock };
struct Action {
    Op op;
    int32_t count;
};
std::vector<Action> parse(View input) {
    std::vector<Action> actions;
    while (!input.empty()) {
        const auto args = statement(input);
        auto is = [&](const char *name) { return !strcasecmp(args.verb.c_str(), name); };
        if (is("LOCK") || is("UNLOCK")) {
            actions.push_back({is("LOCK") ? Op::Lock : Op::Unlock, 0});
            continue;
        }
        const bool up = is("INC") || is("INCREMENT");
        if (!up && !is("DEC") && !is("DECREMENT"))
            continue;
        // Win32 atol accepts a signed prefix and EventCounter clamps the
        // result to at least one, including malformed or absent arguments.
        const long count = std::strtol(args.amount.c_str(), nullptr, 10);
        actions.push_back({up ? Op::Up : Op::Down, int32_t(std::clamp<long>(count, 1, INT32_MAX))});
    }
    return actions;
}
} // namespace

bool EventCounters::load(const std::vector<WorldObject> &objects) {
    EventCounters next;
    for (const auto &object : objects) {
        if (strcasecmp(object.type.c_str(), "EventCounter"))
            continue;
        auto name = object.text("Name");
        if (name.empty())
            continue;
        if (name.size() > 255 || name.find('\0') != name.npos || next.counters.size() >= maxCounters)
            return false;
        auto &counter = next.counters.emplace_back();
        counter.name = std::move(name);
        if (!integer(object, "StartingValue", counter.initial))
            return false;
        counter.state.value = counter.initial;
        // Bind checkpoints to the authored definitions without serializing
        // executable commands into mutable save state.
        std::string key = counter.name;
        key.push_back('\0');
        put(key, uint32_t(counter.initial));
        for (size_t i = 0; i < counter.rules.size(); ++i) {
            const auto prefix = "Event" + std::to_string(i + 1);
            auto &rule = counter.rules[i];
            if (!integer(object, prefix + "Value", rule.value))
                return false;
            put(key, uint32_t(rule.value));
            auto read = [&](const char *suffix, std::string &output) {
                auto value = object.text(prefix + suffix);
                if (value.size() > maxMessage || value.find('\0') != value.npos)
                    return false;
                key += value;
                key.push_back('\0');
                if (!value.empty() && command(value))
                    output = std::move(value);
                return true;
            };
            if (!read("IncToValCmd", rule.up) || !read("DecToValCmd", rule.down))
                return false;
        }
        next.identity = hash(key, next.identity);
    }
    *this = std::move(next);
    return true;
}

bool EventCounters::send(const std::string &target, const std::string &message) {
    if (counters.empty() || target.empty() || target.size() > 255 || target.find('\0') != target.npos ||
        message.empty() || message.size() > maxMessage || message.find('\0') != message.npos)
        return false;
    std::vector<std::pair<Counter *, State>> updates;
    for (auto &counter : counters)
        if (!strcasecmp(target.c_str(), counter.name.c_str()))
            updates.emplace_back(&counter, counter.state);
    if (updates.empty())
        return false;
    const auto actions = parse(message);
    if (actions.empty())
        return false;
    // Visit crossed thresholds in unit-step order, preserving slot order for
    // ties. Even a very large INC takes at most five comparisons per rule scan.
    const auto start = events.size();
    for (auto &[counter, state] : updates) {
        for (const auto &action : actions) {
            if (action.op == Op::Lock || action.op == Op::Unlock) {
                state.locked = action.op == Op::Lock;
                continue;
            }
            const bool up = action.op == Op::Up;
            if (state.locked || (!up && state.value <= 0))
                continue;
            const int32_t old = state.value;
            state.value = up ? int32_t(std::min<int64_t>(INT32_MAX, int64_t(old) + action.count))
                             : std::max<int32_t>(0, old - action.count);
            std::array<const Rule *, 5> hits{};
            size_t used = 0;
            for (const auto &rule : counter->rules) {
                if (up ? old < rule.value && rule.value <= state.value && !rule.up.empty()
                       : old > rule.value && rule.value >= state.value && !rule.down.empty())
                    hits[used++] = &rule;
            }
            auto before = [up](const Rule *a, const Rule *b) {
                return up ? a->value < b->value : a->value > b->value;
            };
            std::stable_sort(hits.begin(), hits.begin() + used, before);
            if (events.size() + used > maxEvents) {
                events.resize(start);
                return false;
            }
            for (size_t i = 0; i < used; ++i)
                events.push_back({Event::Message, {}, up ? hits[i]->up : hits[i]->down});
        }
    }
    for (const auto &[counter, state] : updates)
        counter->state = state;
    return true;
}

std::vector<Event> EventCounters::drain() { return std::exchange(events, {}); }

std::string EventCounters::save() const {
    std::string data = "NEC1";
    put(data, identity);
    put(data, uint32_t(counters.size()));
    for (const auto &counter : counters) {
        put(data, uint32_t(counter.state.value));
        data.push_back(counter.state.locked ? 1 : 0);
    }
    put(data, hash(data));
    return data;
}

bool EventCounters::restore(const std::string &bytes) {
    if (bytes.size() != 16 + 5 * counters.size() || bytes.compare(0, 4, "NEC1") ||
        get(bytes, 4) != identity || get(bytes, 8) != counters.size() ||
        get(bytes, bytes.size() - 4) != hash(View(bytes).substr(0, bytes.size() - 4)))
        return false;
    std::vector<State> restored;
    for (size_t i = 0; i < counters.size(); ++i) {
        const uint32_t bits = get(bytes, 12 + 5 * i);
        int32_t value;
        std::memcpy(&value, &bits, sizeof(value));
        const auto locked = uint8_t(bytes[16 + 5 * i]);
        if (locked > 1 || value < std::min<int32_t>(0, counters[i].initial))
            return false;
        restored.push_back({value, locked != 0});
    }
    for (size_t i = 0; i < counters.size(); ++i)
        counters[i].state = restored[i];
    events.clear();
    return true;
}
} // namespace nolf
