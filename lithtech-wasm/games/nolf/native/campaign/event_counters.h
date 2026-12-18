#pragma once
#include "runtime.h"

namespace nolf {
// Noncombat EventCounter messages. Drain and route the returned commands
// immediately after send(), before dispatching the next object message.
class EventCounters {
  public:
    bool load(const std::vector<WorldObject> &objects);
    bool send(const std::string &target, const std::string &message);
    std::vector<Event> drain();
    std::string save() const;
    bool restore(const std::string &bytes);

  private:
    struct Rule {
        int32_t value = -1;
        std::string up, down;
    };
    struct State {
        int32_t value = 0;
        bool locked = false;
    };
    struct Counter {
        std::string name;
        int32_t initial = 0;
        std::array<Rule, 5> rules{};
        State state{};
    };
    std::vector<Counter> counters;
    std::vector<Event> events;
    uint32_t identity = 2166136261u;
};
} // namespace nolf
