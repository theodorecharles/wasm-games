// Adapter for the supplied NOLF 1.003 ObjectDLL waypoint and speech commands.
// The v66 reader owns the map records. No map names, routes or lines live here.
#include "actor_routes.h"
#include "actor_activation.h"
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <map>
#include <sstream>
#include <string_view>
#include <utility>

namespace nolf {
namespace {
using View = std::string_view;
constexpr size_t maxCommand = 4096, maxNodes = 12, maxNext = 8;
constexpr size_t maxEvents = 1024;
constexpr float maxCoord = 10000000.f;

std::string lower(View text) {
    std::string value(text);
    for (auto &c : value)
        if (c >= 'A' && c <= 'Z')
            c += 'a' - 'A';
    return value;
}
View trim(View s) {
    auto start = s.find_first_not_of(" \t\r\n");
    if (start == View::npos)
        return {};
    return s.substr(start, s.find_last_not_of(" \t\r\n") - start + 1);
}
View unwrap(View s) {
    if (s.size() >= 2 && ((s.front() == '(' && s.back() == ')') || (s.front() == '"' && s.back() == '"')))
        return trim(s.substr(1, s.size() - 2));
    return s;
}

// Keep grouped NEXT=(...) arguments intact until the corresponding state
// completes. Backslashes in REZ sound paths are literal.
bool split(View input, char sep, std::vector<View> &parts) {
    if (input.empty() || input.size() > maxCommand || input.find('\0') != View::npos)
        return false;
    int depth = 0;
    bool quoted = false;
    size_t start = 0;
    for (size_t i = 0; i <= input.size(); ++i) {
        char c = i < input.size() ? input[i] : sep;
        if (c == '"')
            quoted = !quoted;
        if (quoted)
            continue;
        if (c == '(' && ++depth > 16)
            return false;
        if (c == ')' && --depth < 0)
            return false;
        if (depth || (c != sep && !(sep == ' ' && (c == '\t' || c == '\n' || c == '\r'))))
            continue;
        View part = trim(input.substr(start, i - start));
        if (!part.empty())
            parts.push_back(part);
        else if (sep == ',')
            return false;
        if (parts.size() > 64)
            return false;
        start = i + 1;
    }
    return !quoted && !depth && !parts.empty();
}

bool number(View s, float &value) {
    if (s.empty() || s.size() > 48)
        return false;
    std::string text(s);
    char *end;
    value = std::strtof(text.c_str(), &end);
    return end == text.data() + text.size() && std::isfinite(value) && std::abs(value) <= maxCoord;
}
bool flag(View s, bool &out) {
    const auto value = lower(s);
    if (value == "true" || value == "1" || value == "yes")
        out = true;
    else if (value == "false" || value == "0" || value == "no")
        out = false;
    else
        return false;
    return true;
}
bool vector3(View text, Vec3 &v) {
    std::vector<View> parts;
    return split(text, ',', parts) && parts.size() == 3 && number(parts[0], v[0]) && number(parts[1], v[1]) &&
           number(parts[2], v[2]);
}
bool valid(Vec3 v) {
    return std::all_of(v.begin(), v.end(),
                       [](float x) { return std::isfinite(x) && std::abs(x) <= maxCoord; });
}
bool mood(View value) {
    return value == "happy" || value == "angry" || value == "sad" || value == "tense" || value == "agree" ||
           value == "disagree";
}

struct ActorAttributes {
    float walk = 0, run = 0, swim = 0;
    float radius = 1000.f; // Character.cpp DEFAULT_SOUND_RADIUS
};
bool readActorAttributes(const std::string &attributes, std::map<std::string, ActorAttributes> &templates) {
    if (attributes.size() > 4 * 1024 * 1024)
        return false;
    std::istringstream input(attributes);
    std::string line, name;
    ActorAttributes stats;
    bool active = false;
    while (std::getline(input, line)) {
        auto text = trim(View(line).substr(0, line.find("//")));
        if (text.empty())
            continue;
        if (text.front() == '[') {
            if (active && !name.empty())
                templates[name] = stats;
            stats = {};
            name.clear();
            active = lower(text).find("[attributetemplate") == 0;
            continue;
        }
        auto sep = text.find('=');
        if (!active || sep == View::npos)
            continue;
        auto key = lower(trim(text.substr(0, sep)));
        auto value = unwrap(trim(text.substr(sep + 1)));
        if (key == "name")
            name = lower(value);
        else if (key == "soundradius") {
            float radius;
            if (!number(value, radius))
                return false;
            if (radius > 0)
                stats.radius = radius;
        } else if (key == "walkspeed" || key == "runspeed" || key == "swimspeed") {
            float &speed = key == "walkspeed" ? stats.walk : key == "runspeed" ? stats.run : stats.swim;
            if (!number(value, speed) || speed < 0)
                return false;
        }
    }
    if (active && !name.empty())
        templates[name] = stats;
    return attributes.empty() || !templates.empty();
}

struct Node {
    std::string name;
    Vec3 pos{};
    float yaw = 0;
};
struct Action {
    std::string command, first, next, mood, faceTarget;
    std::string task;
    uint32_t taskMs = 0;
    ActorAnimation animation;
    std::vector<AnimationMessage> keys;
    std::vector<Node> nodes;
    Vec3 origin{};
    std::vector<Vec3> path;
    uint32_t leg = 0;
    float speed = 0, wait = 0, faceTime = 15, faceDuration = 15, initialYaw = 0;
    size_t index = 0;
    bool patrol = false, loop = false, reverse = false, circle = false;
    bool swim = false, run = false, face = true, pending = true;
    bool drowsy = false, asleep = false, interruptible = true;
    double elapsedMs = 0;
};
struct Actor {
    Node body;
    ActorAttributes stats;
    ActorActivation activation;
    uint8_t initialActivation = 0;
    Vec3 dims{};
    std::string initial;
    bool initialPending = false;
    bool visible = true, removed = false, senses = true, teleported = false;
    bool seated = false, speaking = false;
    bool forceGround = false, rayEnabled = true;
    bool scuba = false; // AI_Frogman::IsScuba, independent of the current movement state.
    double postureMs = -1;
    Action action;
    bool pose(ActorPose &out) const {
        if (removed)
            return false;
        const auto &a = action;
        out = {body.pos,
               body.yaw,
               !a.nodes.empty() && a.wait == 0 && !a.animation.active(),
               a.nodes.empty() ? std::string{} : a.nodes[a.index].name,
               a.mood,
               a.animation.name(),
               a.animation.durationMs(),
               visible,
               a.run,
               a.swim,
               senses,
               a.animation.active() ? a.animation.elapsedMs() : a.elapsedMs,
               seated,
               speaking,
               postureMs,
               a.drowsy,
               a.asleep,
               a.interruptible,
               visible && rayEnabled && activation.enabled(),
               forceGround,
               rayEnabled};
        return true;
    }
};

// Private, versioned checkpoint for this component. The world signature
// includes every bound actor, node and template. No raw structs or pointers.
uint32_t hashBytes(View text, uint32_t seed = 2166136261u) {
    for (unsigned char value : text)
        seed = (seed ^ value) * 16777619u;
    return seed;
}
struct Buffer {
    std::string data;
    size_t offset = 0;
    template <class T> void put(T v) { data.append(reinterpret_cast<const char *>(&v), sizeof(v)); }
    void text(const std::string &s) {
        put(uint32_t(s.size()));
        data += s;
    }
    template <class T> bool read(T &v) {
        if (data.size() - offset < sizeof(v))
            return false;
        std::memcpy(&v, data.data() + offset, sizeof(v));
        offset += sizeof(v);
        return true;
    }
    bool readText(std::string &s) {
        uint32_t n;
        if (!read(n) || n > maxCommand || n > data.size() - offset)
            return false;
        s.assign(data, offset, n);
        offset += n;
        return true;
    }
};
} // namespace

struct ActorRoutes::State {
    ActorRoutes::FloorProjection project;
    ActorRoutes::GroundProbe probe;
    ActorRoutes::DynamicPath findPath;
    ActorAnimationCatalog animations;
    std::map<std::string, Node> nodes;
    std::map<std::string, Node> destinations;
    Node player;
    std::vector<Actor> actors;
    std::vector<Event> events;
    uint32_t identity = 0, interactionIdentity = 2166136261u, seed = 1;

    const Actor *find(const std::string &name) const {
        auto key = lower(name);
        for (const auto &actor : actors)
            if (!actor.removed && lower(actor.body.name) == key)
                return &actor;
        return nullptr;
    }

    const Node *faceTarget(const std::string &name) const {
        if (name.empty())
            return nullptr;
        if (!player.name.empty() && lower(name) == "player")
            return &player;
        if (const Actor *actor = find(name))
            return &actor->body;
        auto node = nodes.find(lower(name));
        return node == nodes.end() ? nullptr : &node->second;
    }

    static void face(Node &body, Vec3 point, bool direction = false) {
        float x = point[0] - (direction ? 0.f : body.pos[0]);
        float z = point[2] - (direction ? 0.f : body.pos[2]);
        if (x || z)
            body.yaw = std::atan2(x, z);
    }

    bool setAction(Actor &actor, View command, const std::vector<View> &args, bool restoring = false) {
        // CAIHumanStateGoto, CAIHumanStatePatrol, CAIHumanStateTalk and
        // CAIState's FIRST and ordered NEXT list. Resolve before replacing.
        Action action;
        const std::string verb = lower(args.front());
        action.command = command;
        action.patrol = verb == "patrol";
        action.loop = action.patrol;
        // CAIHumanStateGoto::Init sets the initial medium before reading
        // the optional MOVE override. PATROL has its own walking default.
        bool defaultSwim = verb == "goto" && actor.scuba && !restoring;
        action.swim = defaultSwim;
        action.speed = action.swim ? actor.stats.swim : actor.stats.walk;
        bool talk = verb == "talk";
        bool animate = verb == "animate";
        action.drowsy = verb == "drowsy";
        std::string clip;
        bool unknownAnimationOption = false;
        bool route = verb == "goto" || action.patrol;
        bool seated = !route && actor.seated;
        if (talk)
            action.mood = "happy";
        else if (!route && !animate && !action.drowsy && verb != "idle")
            return false;
        size_t nexts = 0;
        for (size_t i = 1; i < args.size(); ++i) {
            auto param = unwrap(args[i]);
            auto eq = param.find('=');
            if (eq == View::npos)
                return false;
            auto key = lower(param.substr(0, eq));
            auto value = unwrap(param.substr(eq + 1));
            // CAI::HandleCommandParameters passes an empty value and skips
            // the detached token. TASK retains WAIT, FACE is false even
            // if a detached digit follows the equals sign.
            if (action.patrol && (key == "task" || key == "face") && value.empty()) {
                if (key == "face")
                    action.face = false;
                if (i + 1 < args.size() && args[i + 1].find('=') == View::npos)
                    ++i;
                continue;
            }
            if (value.empty())
                return false;
            if (key == "interrupt") {
                // CAIHumanState defaults to INTERRUPT=1. Preserve the authored
                // value separately from the character-wide SENSES switch.
                if (!flag(value, action.interruptible))
                    return false;
            } else if (key == "pose" && (talk || action.drowsy || verb == "idle")) {
                const auto request = lower(value);
                if (request == "sit" || request == "chair")
                    seated = true;
                else if (request == "stand" || request == "lean")
                    seated = false;
                else
                    return false;
            } else if (key == "first")
                action.first = value;
            else if (key == "next") {
                if (++nexts > maxNext)
                    return false;
                if (!action.next.empty())
                    action.next += ';';
                action.next += value;
            } else if (key == "anim" && animate) {
                clip = value;
            } else if (key == "loop" && animate) {
                if (!flag(value, action.loop))
                    return false;
            } else if (key == "pts" && route) {
                std::vector<View> names;
                if (!split(value, ',', names) || names.size() > maxNodes)
                    return false;
                action.nodes.clear();
                for (auto node : names) {
                    auto found = nodes.find(lower(node));
                    // The SDK skips unknown names in a list. Still require
                    // enough resolved nodes to form a usable route below.
                    if (found != nodes.end())
                        action.nodes.push_back(found->second);
                }
            } else if (key == "pt" && verb == "goto") {
                Node point;
                if (!vector3(value, point.pos))
                    return false;
                action.nodes.assign(1, point);
            } else if (key == "move" && verb == "goto") {
                auto move = lower(value);
                if (move != "walk" && move != "run" && move != "swim")
                    return false;
                defaultSwim = false;
                action.swim = move == "swim";
                action.run = move == "run";
                action.speed = action.swim     ? actor.stats.swim
                               : move == "run" ? actor.stats.run
                                               : actor.stats.walk;
            } else if (route && (key == "loop" || key == "face" || (action.patrol && key == "circle"))) {
                if (!flag(value, key == "loop" ? action.loop : key == "face" ? action.face : action.circle))
                    return false;
            } else if (action.patrol && key == "task") {
                // Neutral task names from ANIMATIONSHUMAN. Resolve only
                // real clips bound to this actor, including + overrides.
                const auto task = lower(value);
                if (task == "clipboard")
                    action.task = "StCb";
                else if (task == "sweep")
                    action.task = "Sweep";
                else if (task == "wipe")
                    action.task = "Wipe";
                else if (task == "dust")
                    action.task = "f3StndDust";
                else if (task == "wait")
                    action.task.clear();
                else
                    return false;
            } else if (action.patrol && key == "move" && lower(value) == "walk") {
                continue;
            } else if (talk && key == "mood" && mood(lower(value))) {
                action.mood = lower(value);
            } else if (talk && key == "face") {
                action.faceTarget = value;
            } else if (talk && key == "facetime") {
                if (!number(value, action.faceTime) || action.faceTime < 0)
                    return false;
                action.faceDuration = action.faceTime;
            } else if (animate && !key.empty() &&
                       key.find_first_not_of("abcdefghijklmnopqrstuvwxyz") == std::string::npos) {
                // CAI::HandleCommandParameters dispatches each pair
                // independently. Unknown options do not cancel the clip.
                unknownAnimationOption = true;
            } else
                return false;
        }
        if (animate &&
            (clip.empty() || (action.loop && !action.next.empty()) ||
             !action.animation.start(clip, action.loop, animations.durationMs(actor.body.name, clip))))
            return false;
        if (animate)
            action.keys = animations.messageKeys(actor.body.name, clip);
        if (unknownAnimationOption) {
            if (!action.animation.durationMs())
                return false;
            if (!restoring && events.size() < maxEvents)
                events.push_back(
                    {Event::Diagnostic, actor.body.name, "Ignored unknown ANIMATE option", actor.body.pos});
        }
        // CAIHumanStatePatrol::Update explicitly enters IDLE when the
        // authored list resolves to fewer than two actual nodes.
        if (action.patrol && action.nodes.size() < 2) {
            if (restoring)
                return false;
            if (events.size() < maxEvents)
                events.push_back({Event::Diagnostic, actor.body.name, "Patrol idle: insufficient waypoints",
                                  actor.body.pos});
            action = {};
            action.command = "idle";
            route = false;
            seated = actor.seated;
        }
        if (route && (action.nodes.empty() || !(action.speed > 0)))
            return false;
        if (defaultSwim) {
            // Older checkpoints used WALK for all omitted modes. Make the
            // new default explicit when serializing a route, so restoring an
            // older active route keeps its original speed and path medium.
            constexpr View mode = " move=swim";
            if (action.command.size() + mode.size() > maxCommand || args.size() >= 64)
                return false;
            action.command += mode;
        }
        if (!action.task.empty()) {
            action.taskMs = animations.durationMs(actor.body.name, "+" + action.task);
            if (action.taskMs)
                action.task.insert(0, "+");
            else
                action.taskMs = animations.durationMs(actor.body.name, action.task);
            if (!action.taskMs)
                return false;
        }
        if (route && action.nodes.front().name.empty())
            action.loop = false; // GOTO PT uses the SDK's single destination branch.
        if (!actor.action.mood.empty())
            actor.body.yaw = actor.action.initialYaw;
        action.initialYaw = actor.body.yaw;
        if (seated != actor.seated) {
            actor.postureMs = actor.action.swim || action.swim ? -1 : 0;
            actor.seated = seated;
        }
        actor.action = std::move(action);
        return true;
    }

    bool dispatch(Actor &actor, View msg) {
        if (actor.removed)
            return false;
        std::vector<View> args;
        if (!split(msg, ' ', args))
            return false;
        auto verb = lower(args[0]);
        if (verb == "alwaysactivate" || verb == "preserveactivatecmds" || verb == "delcmd")
            return actor.activation.configure(std::string(msg));
        if (verb == "activate" && args.size() == 1)
            return activate(actor);
        if (actor.action.drowsy && args.size() == 1 && (verb == "asleep" || verb == "awake")) {
            if (actor.action.asleep != (verb == "asleep"))
                actor.action.elapsedMs = 0;
            actor.action.asleep = verb == "asleep";
            return true;
        }
        if (verb == "visible" && args.size() == 2)
            return flag(args[1], actor.visible);
        if (verb == "forceground" && args.size() == 2)
            return flag(args[1], actor.forceGround);
        if (verb == "solid" && args.size() == 2) {
            auto option = lower(args[1]);
            // GameBase clears the activation ray flag with SOLID 0.
            if (option != "0" && option != "1" && option != "false" && option != "true")
                return false;
            return flag(args[1], actor.rayEnabled);
        }
        if (verb == "senses" && args.size() == 2)
            return flag(args[1], actor.senses);
        if (verb == "teleport" && args.size() == 2) {
            auto point = unwrap(args[1]);
            Vec3 pos;
            if (vector3(point, pos) && valid(pos))
                actor.body.pos = pos;
            else {
                auto named = destinations.find(lower(point));
                if (named == destinations.end())
                    return false;
                actor.body.pos = named->second.pos;
                actor.body.yaw = named->second.yaw;
            }
            actor.action.path.clear();
            actor.action.leg = 0;
            actor.teleported = true;
            return true;
        }
        if (verb == "remove" && args.size() == 1) {
            actor.removed = true;
            actor.speaking = false;
            actor.visible = false;
            actor.action = {};
            return true;
        }
        if (verb == "faceobject" && args.size() == 2) {
            auto *target = faceTarget(std::string(unwrap(args[1])));
            if (!target)
                return false;
            face(actor.body, target->pos);
            return true;
        }
        if ((verb == "facepos" || verb == "facedir") && args.size() == 2) {
            Vec3 value;
            if (!vector3(unwrap(args[1]), value))
                return false;
            face(actor.body, value, verb == "facedir");
            return true;
        }
        if (verb == "playsound" && args.size() == 2 && !unwrap(args[1]).empty()) {
            if (events.size() >= maxEvents)
                return false;
            events.push_back({Event::Sound, actor.body.name, std::string(unwrap(args[1])), actor.body.pos,
                              actor.stats.radius});
            events.back().innerRadius = actor.stats.radius * .25f;
            return true;
        }
        if (verb == "msg" && args.size() == 3 && !unwrap(args[2]).empty()) {
            if (events.size() >= maxEvents)
                return false;
            events.push_back({Event::Message, std::string(args[1]), std::string(unwrap(args[2]))});
            return true;
        }
        if (!actor.action.mood.empty() && mood(verb) && args.size() == 1) {
            if (actor.speaking && actor.action.mood != verb)
                actor.action.elapsedMs = 0;
            actor.action.mood = verb;
            return true;
        }
        return setAction(actor, msg, args);
    }

    bool commands(Actor &actor, const std::string &line) {
        std::vector<View> values;
        if (!split(line, ';', values))
            return false;
        const auto count = events.size();
        Actor trial = actor;
        for (auto command : values) {
            if (!dispatch(trial, command)) {
                events.resize(count);
                return false;
            }
        }
        actor = std::move(trial);
        return true;
    }
    bool activate(Actor &actor) {
        std::string message;
        if (!actor.visible || actor.removed || !actor.activation.activate(message))
            return false;
        // SendMixedTriggerMsgToObject processes each top-level command,
        // including self-messages, in order. A preserved ON-only action
        // deliberately has an empty alternate turn.
        if (message.empty())
            return true;
        std::vector<View> commands;
        if (!split(message, ';', commands) || commands.size() > maxEvents - events.size())
            return false;
        for (const auto &command : commands)
            events.push_back({Event::Message, actor.body.name, std::string(command)});
        return true;
    }
    void follow(Actor &actor, std::string line) {
        if (line.empty())
            return;
        // CCharacter::ProcessTriggerMsg advances even when a statement is
        // unrecognized. Preserve its independent siblings in the authored
        // Initial/FIRST/NEXT list, and report the unhandled statements.
        std::vector<View> parts;
        std::string remaining;
        if (!split(line, ';', parts)) {
            parts.clear();
            remaining = line;
        }
        for (const auto &part : parts)
            if (!commands(actor, std::string(part))) {
                if (!remaining.empty())
                    remaining += ';';
                remaining += part;
            }
        if (!remaining.empty() && events.size() < maxEvents)
            events.push_back({Event::Diagnostic, actor.body.name, std::move(remaining), actor.body.pos});
    }

    // Portal crossings belong to one authored leg. Patrol waits, FACE
    // direction and NEXT only run on arrival at the original destination.
    bool plan(Action &action, const Vec3 &from, bool &blocked) const {
        const auto &goal = action.nodes[action.index].pos;
        action.origin = from;
        action.leg = 0;
        if (action.swim || !findPath)
            action.path.assign(1, goal);
        else if (!findPath(from, goal, action.path, blocked) || action.path.empty() ||
                 action.path.back() != goal ||
                 !std::all_of(action.path.begin(), action.path.end(), [](Vec3 p) { return valid(p); }))
            return false;
        return true;
    }

    void keyCommands(const Action &action, float dt) {
        if (action.keys.empty() || !action.animation.durationMs())
            return;
        // trk_ScanToKeyFrame scans once, then rewinds the cursor on a
        // loop. The next update handles cues before the wrapped playhead.
        const double elapsed = action.animation.elapsedMs();
        const double from = action.animation.pendingKeys() ? 0 : std::floor(elapsed);
        const double to = std::floor(elapsed + double(dt) * 1000.);
        for (const auto &key : action.keys) {
            if (events.size() >= maxEvents || key.ms >= to)
                break;
            if (key.ms >= from)
                events.push_back({Event::Message, "", key.payload});
        }
    }
    void update(Actor &actor, float dt) {
        if (actor.removed)
            return;
        if (actor.initialPending) {
            actor.initialPending = false;
            follow(actor, actor.initial);
        }
        if (actor.action.pending) {
            actor.action.pending = false;
            if (actor.action.drowsy)
                actor.action.asleep = !actor.action.asleep;
            follow(actor, actor.action.first);
        }
        auto &a = actor.action;
        auto &body = actor.body;
        if (actor.postureMs >= 0)
            actor.postureMs += double(dt) * 1000.;
        if (!a.animation.active())
            a.elapsedMs += double(dt) * 1000.;
        if (a.animation.active()) {
            keyCommands(a, dt);
            const auto firstKey = a.keys.empty() ? ActorAnimation::immediate : a.keys.front().ms;
            if (a.animation.tick(dt, firstKey)) {
                if (!a.task.empty()) {
                    a.elapsedMs = 0;
                    return;
                }
                auto next = std::move(a.next);
                a = {};
                follow(actor, std::move(next));
            }
            return;
        }
        if (!a.mood.empty()) {
            a.faceTime = actor.speaking ? a.faceDuration : std::max(0.f, a.faceTime - dt);
            const auto *target = faceTarget(a.faceTarget);
            if (!target || (!actor.speaking && a.faceTime <= 0))
                body.yaw = a.initialYaw;
            else
                face(body, target->pos);
            return;
        }
        if (a.nodes.empty() || !dt)
            return;
        if (a.wait > 0) {
            a.wait = std::max(0.f, a.wait - dt);
            return;
        }

        // CAIMovementHuman advances at most one leg per update and suppresses
        // vertical input for ground motion. The host owns floor projection.
        const Node &goal = a.nodes[a.index];
        bool blocked = false;
        if (a.path.empty() && !plan(a, body.pos, blocked)) {
            if (blocked) {
                a.path.clear();
                a.wait = .25f;
                return;
            }
            if (events.size() < maxEvents)
                events.push_back(
                    {Event::Diagnostic, body.name, "Unreachable waypoint " + goal.name, body.pos});
            a = {};
            return;
        }
        const Vec3 &point = a.path[a.leg];
        Vec3 delta{point[0] - body.pos[0], a.swim ? point[1] - body.pos[1] : 0.f, point[2] - body.pos[2]};
        float distance = std::sqrt(delta[0] * delta[0] + delta[1] * delta[1] + delta[2] * delta[2]);
        float step = a.speed * dt;
        face(body, delta, true);
        if (distance > step) {
            for (size_t i = 0; i < 3; ++i)
                body.pos[i] += delta[i] * (step / distance);
            return;
        }
        body.pos = {point[0], a.swim ? point[1] : body.pos[1], point[2]};
        if (!a.swim && !actor.scuba && project)
            body.pos[1] = project(point, body.pos[1]);
        if (++a.leg < a.path.size())
            return;
        a.path.clear();
        a.leg = 0;
        bool last = a.index + 1 == a.nodes.size();
        if (a.face && !goal.name.empty() && (a.patrol ? (!last || a.loop) : (last && !a.loop)))
            body.yaw = goal.yaw;
        if (last && !a.loop) {
            auto next = std::move(a.next);
            a = {};
            follow(actor, std::move(next));
            return;
        }
        if (!a.task.empty()) {
            // Lock a single work clip in place, retaining the next waypoint
            // and route. Only default WAIT uses the random 3–6 second clock.
            a.animation.start(a.task, false, a.taskMs);
        } else if (a.patrol) {
            // Same deterministic generator as the isolated campaign host.
            seed = seed * 1664525u + 1013904223u;
            a.wait = 3.f + 3.f * float(seed >> 1) / 2147483647.f;
        }
        if (a.patrol && a.loop && !a.circle) {
            if (last)
                a.reverse = true;
            else if (a.index == 0)
                a.reverse = false;
            a.index = a.reverse ? a.index - 1 : a.index + 1;
        } else
            a.index = last ? 0 : a.index + 1;
    }
};

ActorRoutes::ActorRoutes() = default;
ActorRoutes::~ActorRoutes() = default;
ActorRoutes::ActorRoutes(ActorRoutes &&) noexcept = default;
ActorRoutes &ActorRoutes::operator=(ActorRoutes &&) noexcept = default;

bool ActorRoutes::load(const std::vector<WorldObject> &objects, const std::string &attributes,
                       const ActorAnimationCatalog::ReadModel &readModel) {
    std::map<std::string, ActorAttributes> templates;
    if (objects.size() > 65535 || !readActorAttributes(attributes, templates))
        return false;
    auto candidate = std::make_unique<State>();
    if (!candidate->animations.load(objects, readModel))
        return false;
    candidate->identity = hashBytes(attributes);
    for (auto &obj : objects) {
        const auto type = lower(obj.type);
        auto name = obj.text("Name");
        if (type == "teleportpoint" && !name.empty()) {
            Node point{name, obj.vector("Pos"), obj.vector("Rotation")[1]};
            if (!valid(point.pos) || !std::isfinite(point.yaw))
                return false;
            candidate->destinations.emplace(lower(name), std::move(point));
        }
        if (name.empty() || (type != "ainode" && type.find("ai_neutral_") != 0 &&
                             type.find("ai_good_") != 0 && type.find("ai_bad_") != 0))
            continue;
        Node node{name, obj.vector("Pos"), obj.vector("Rotation")[1]};
        if (!valid(node.pos) || name.size() > 255 || name.find('\0') != std::string::npos)
            return false;
        Buffer binding;
        binding.text(type);
        binding.text(name);
        for (float v : node.pos)
            binding.put(v);
        binding.put(node.yaw);
        if (type == "ainode") {
            candidate->nodes.emplace(lower(name), std::move(node));
        } else {
            Actor actor;
            actor.body = std::move(node);
            if (!actor.activation.load(obj))
                return false;
            actor.initialActivation = actor.activation.flags();
            actor.dims = obj.vector("Dims");
            Buffer interactive;
            interactive.text(obj.text("ActivateOn"));
            interactive.text(obj.text("ActivateOff"));
            for (const auto value : actor.dims)
                interactive.put(value);
            candidate->interactionIdentity = hashBytes(interactive.data, candidate->interactionIdentity);
            actor.initial = obj.text("Initial");
            actor.initialPending = !actor.initial.empty();
            if (actor.initial.size() > maxCommand)
                return false;
            actor.stats = templates[type];
            actor.scuba = type == "ai_good_frogman" || type == "ai_neutral_frogman" ||
                          type == "ai_bad_frogman";
            auto overrideValue = [&](const char *key, float &value) {
                auto text = obj.text(key);
                if (!text.empty())
                    return number(text, value) && value >= 0;
                value = obj.number(key, value);
                return value >= 0 && value <= maxCoord;
            };
            if (!overrideValue("SoundRadius", actor.stats.radius) ||
                !overrideValue("WalkSpeed", actor.stats.walk) ||
                !overrideValue("RunSpeed", actor.stats.run) || !overrideValue("SwimSpeed", actor.stats.swim))
                return false;
            binding.text(actor.initial);
            binding.put(actor.stats.radius);
            binding.put(actor.stats.walk);
            binding.put(actor.stats.run);
            binding.put(actor.stats.swim);
            candidate->actors.push_back(std::move(actor));
        }
        candidate->identity = hashBytes(binding.data, candidate->identity);
    }
    state = std::move(candidate);
    return true;
}

bool ActorRoutes::send(const std::string &target, const std::string &message) {
    if (!state || target.empty() || target.size() > 255)
        return false;
    bool sent = false;
    auto key = lower(target);
    for (auto &actor : state->actors)
        if (!actor.removed && lower(actor.body.name) == key && state->commands(actor, message)) {
            if (!actor.action.command.empty())
                actor.initialPending = false;
            sent = true;
        }
    return sent;
}
bool ActorRoutes::activate(const Vec3 &eye, const Vec3 &direction, float reach) {
    const auto index = nearestReceiver(eye, direction, reach);
    return index != size_t(-1) && state->commands(state->actors[index], "activate");
}
float ActorRoutes::distance(const Vec3 &eye, const Vec3 &direction, float reach) const {
    nearestReceiver(eye, direction, reach);
    return reach;
}
size_t ActorRoutes::nearestReceiver(const Vec3 &eye, const Vec3 &direction, float &reach) const {
    if (!state || !valid(eye) || !valid(direction) || !std::isfinite(reach) || !(reach > 0))
        return size_t(-1);
    float magnitude = 0;
    for (auto d : direction)
        magnitude += d * d;
    if (std::abs(magnitude - 1.f) > .001f)
        return size_t(-1);
    size_t nearest = size_t(-1);
    for (size_t index = 0; index < state->actors.size(); ++index) {
        const auto &actor = state->actors[index];
        if (actor.removed || !actor.visible || !actor.rayEnabled || !actor.activation.enabled())
            continue;
        float enter = 0, leave = reach;
        for (int axis = 0; axis < 3; ++axis) {
            const auto half = actor.dims[axis];
            const auto offset = actor.body.pos[axis] - eye[axis];
            const auto d = direction[axis];
            if (!(half > 0) || half > maxCoord || (std::abs(d) < 1.e-7f && std::abs(offset) > half)) {
                leave = -1;
                break;
            }
            if (std::abs(d) < 1.e-7f)
                continue;
            float a = (offset - half) / d, b = (offset + half) / d;
            if (a > b)
                std::swap(a, b);
            enter = std::max(enter, a);
            leave = std::min(leave, b);
        }
        if (enter <= leave && enter < reach) {
            nearest = index;
            reach = enter;
        }
    }
    return nearest;
}
void ActorRoutes::setGroundProbe(GroundProbe fn) {
    if (state)
        state->probe = std::move(fn);
}
void ActorRoutes::setFloorProjection(FloorProjection fn) {
    if (state)
        state->project = std::move(fn);
}
void ActorRoutes::setPathfinder(Pathfinder fn) {
    if (!fn)
        return setDynamicPath({});
    setDynamicPath([fn = std::move(fn)](const Vec3 &from, const Vec3 &to, std::vector<Vec3> &path, bool &) {
        return fn(from, to, path);
    });
}
void ActorRoutes::invalidatePaths() {
    if (state)
        for (auto &actor : state->actors)
            if (!actor.action.swim) {
                actor.action.path.clear();
                actor.action.leg = 0;
            }
}
void ActorRoutes::setDynamicPath(DynamicPath fn) {
    if (state)
        state->findPath = std::move(fn);
}
bool ActorRoutes::tick(float seconds) {
    if (!state || !std::isfinite(seconds) || seconds < 0 || seconds > 1)
        return false;
    for (auto &actor : state->actors) {
        state->update(actor, seconds);
        if (!actor.removed && actor.forceGround && !actor.scuba && !actor.action.swim && state->probe) {
            float half = state->animations.halfHeight(actor.body.name, actor.action.animation.name());
            if (!(half > 0))
                half = actor.dims[1];
            if (!(half > 0))
                continue;
            const float floor = state->probe(actor.body.pos, half);
            if (std::isfinite(floor) && std::abs(floor) <= maxCoord)
                actor.body.pos[1] = floor;
        }
    }
    return true;
}
bool ActorRoutes::pose(const std::string &name, ActorPose &out) const {
    const auto *actor = state ? state->find(name) : nullptr;
    return actor && actor->pose(out);
}
bool ActorRoutes::pose(size_t index, ActorPose &out) const {
    return state && index < state->actors.size() && state->actors[index].pose(out);
}
bool ActorRoutes::consumeTeleport(const std::string &name) {
    if (state)
        for (auto &actor : state->actors)
            if (actor.teleported && lower(actor.body.name) == lower(name))
                return std::exchange(actor.teleported, false);
    return false;
}
void ActorRoutes::setPlayerPosition(const Vec3 &position) {
    if (state && valid(position))
        state->player = {"player", position, 0};
}
void ActorRoutes::setSpeakers(const std::vector<std::string> &names) {
    if (!state)
        return;
    for (auto &actor : state->actors) {
        const bool speaking =
            !actor.removed && std::any_of(names.begin(), names.end(), [&](const auto &name) {
                return !strcasecmp(actor.body.name.c_str(), name.c_str());
            });
        if (actor.speaking == speaking)
            continue;
        actor.speaking = speaking;
        if (!actor.action.mood.empty()) {
            actor.action.elapsedMs = 0;
            if (speaking)
                actor.action.faceTime = actor.action.faceDuration;
        }
    }
}
bool ActorRoutes::transform(const Event &e) {
    if (!state || e.kind != Event::Transform || !valid(e.position) || e.target.empty())
        return false;
    const auto &q = e.rotation;
    const double x = q[0], y = q[1], z = q[2], w = q[3], norm = x * x + y * y + z * z + w * w;
    if (!std::isfinite(norm) || norm == 0)
        return false;
    const double dx = 2 * (x * z + w * y), dz = w * w + z * z - x * x - y * y;
    bool found = false;
    for (auto &actor : state->actors) {
        if (actor.removed || strcasecmp(actor.body.name.c_str(), e.target.c_str()))
            continue;
        actor.body.pos = e.position;
        if (std::hypot(dx, dz) > norm * 1.e-6)
            actor.body.yaw = std::atan2(dx, dz);
        actor.action.path.clear();
        actor.action.leg = 0;
        actor.teleported |= e.teleport;
        found = true;
    }
    return found;
}
bool ActorRoutes::position(const std::string &name, Vec3 &out) const {
    const auto *actor = state ? state->find(name) : nullptr;
    if (!actor)
        return false;
    out = actor->body.pos;
    return true;
}
std::vector<Event> ActorRoutes::drain() {
    if (!state)
        return {};
    return std::exchange(state->events, {});
}

std::string ActorRoutes::save() const {
    if (!state)
        return {};
    Buffer out;
    out.data = "NAR6";
    out.put(state->identity);
    out.put(state->seed);
    out.put(uint32_t(state->actors.size()));
    out.put(state->interactionIdentity);
    for (const auto &actor : state->actors) {
        const auto &a = actor.action;
        for (float v : actor.body.pos)
            out.put(v);
        out.put(actor.body.yaw);
        out.text(a.command);
        out.put(uint8_t(a.index));
        out.put(uint8_t(actor.initialPending | (a.pending << 1) | (a.reverse << 2)));
        out.put(a.wait);
        out.put(a.faceTime);
        out.put(a.initialYaw);
        out.text(a.mood);
        out.put(uint8_t(!a.path.empty()));
        if (!a.path.empty()) {
            for (float v : a.origin)
                out.put(v);
            out.put(a.leg);
        }
        out.text(a.animation.active() ? a.animation.save() : std::string{});
        out.put(a.elapsedMs);
        out.put(uint8_t(actor.visible | (actor.removed << 1) | (actor.senses << 2) | (actor.teleported << 3) |
                        (actor.seated << 4) | (actor.speaking << 5)));
        out.put(actor.postureMs);
        out.put(actor.activation.flags());
        out.put(uint8_t(a.asleep | (actor.forceGround << 1) | (!actor.rayEnabled << 2)));
        if (out.data.size() > 4 * 1024 * 1024 - 4)
            return {};
    }
    out.put(hashBytes(out.data));
    return out.data;
}
bool ActorRoutes::restore(const std::string &bytes) {
    const bool legacy = bytes.compare(0, 4, "NAR1") == 0;
    const bool grounding = bytes.compare(0, 4, "NAR6") == 0;
    const bool interaction = grounding || bytes.compare(0, 4, "NAR5") == 0;
    const bool talk = interaction || bytes.compare(0, 4, "NAR4") == 0;
    const bool withPose = talk || bytes.compare(0, 4, "NAR3") == 0;
    if (!state || bytes.size() < 20 || bytes.size() > 4 * 1024 * 1024 ||
        (!legacy && !withPose && bytes.compare(0, 4, "NAR2")))
        return false;
    Buffer in{bytes, 4};
    uint32_t identity, seed, count, checksum;
    if (!in.read(identity) || state->identity != identity || !in.read(seed) || !in.read(count) ||
        count != state->actors.size())
        return false;
    auto actors = state->actors;
    if (interaction && (!in.read(identity) || identity != state->interactionIdentity))
        return false;
    for (auto &actor : actors) {
        auto &a = actor.action;
        a = {};
        std::string cmd, emotion;
        actor.visible = actor.senses = true;
        actor.removed = actor.teleported = false;
        actor.seated = actor.speaking = false;
        actor.forceGround = false;
        actor.rayEnabled = true;
        if (!actor.activation.restore(actor.initialActivation))
            return false;
        actor.postureMs = -1;
        uint8_t index, flags;
        Vec3 pos;
        float yaw;
        for (float &v : pos)
            if (!in.read(v))
                return false;
        if (!valid(pos) || !in.read(yaw) || !std::isfinite(yaw) || !in.readText(cmd))
            return false;
        if (!cmd.empty()) {
            std::vector<View> args;
            if (!split(cmd, ' ', args) || args.empty() || !state->setAction(actor, cmd, args, true))
                return false;
        }
        if (!in.read(index) || (index && index >= a.nodes.size()) || !in.read(flags) || flags > 7 ||
            ((flags & 1) && actor.initial.empty()) || ((flags & 4) && !(a.patrol && a.loop && !a.circle)) ||
            !in.read(a.wait) || !std::isfinite(a.wait) || a.wait < 0 || a.wait > 6 ||
            (a.wait && !a.patrol && (legacy || a.nodes.empty() || a.wait > .25f)) || !in.read(a.faceTime) ||
            !std::isfinite(a.faceTime) || a.faceTime < 0 || a.faceTime > maxCoord || !in.read(a.initialYaw) ||
            !std::isfinite(a.initialYaw) || !in.readText(emotion) ||
            (a.mood.empty() ? !emotion.empty() : !mood(emotion)))
            return false;
        actor.body.pos = pos;
        actor.body.yaw = yaw;
        actor.initialPending = flags & 1;
        a.pending = flags & 2;
        a.reverse = flags & 4;
        a.index = index;
        a.mood = std::move(emotion);
        if (!legacy) {
            uint8_t planned;
            if (!in.read(planned) || planned > 1)
                return false;
            if (planned) {
                Vec3 origin;
                for (auto &v : origin)
                    if (!in.read(v))
                        return false;
                if (!valid(origin) || a.nodes.empty() || a.wait > 0)
                    return false;
                bool blocked = false;
                if (!state->plan(a, origin, blocked) || !in.read(a.leg) || a.leg >= a.path.size())
                    return false;
            }
            std::string clip;
            if (!in.readText(clip))
                return false;
            if (!a.task.empty() && !clip.empty() &&
                (!interaction || a.pending || a.wait || planned ||
                 !a.animation.start(a.task, false, a.taskMs)))
                return false;
            if (a.animation.active() != !clip.empty())
                return false;
            if (!clip.empty()) {
                const auto expected = a.animation;
                if (!a.animation.restore(clip) || a.animation.name() != expected.name() ||
                    a.animation.looping() != expected.looping() ||
                    a.animation.durationMs() != expected.durationMs())
                    return false;
                if (a.animation.pendingKeys() &&
                    (a.keys.empty() || a.keys.front().ms >= std::floor(a.animation.elapsedMs())))
                    return false;
            }
            if (withPose) {
                uint8_t mask;
                if (!in.read(a.elapsedMs) || !std::isfinite(a.elapsedMs) || a.elapsedMs < 0 ||
                    a.elapsedMs > 1.e11 || !in.read(mask) || mask > (talk ? 63 : 15) || (mask & 3) == 3)
                    return false;
                actor.visible = mask & 1;
                actor.removed = mask & 2;
                actor.senses = mask & 4;
                actor.teleported = mask & 8;
                actor.seated = mask & 16;
                actor.speaking = mask & 32;
                if (talk && (!in.read(actor.postureMs) || !std::isfinite(actor.postureMs) ||
                             (actor.postureMs < 0 && actor.postureMs != -1) || actor.postureMs > 1.e11))
                    return false;
                if (interaction) {
                    uint8_t mode, asleep;
                    if (!in.read(mode) || !actor.activation.restore(mode) || !in.read(asleep) ||
                        asleep > (grounding ? 7 : 1) || ((asleep & 1) && !a.drowsy))
                        return false;
                    a.asleep = asleep & 1;
                    actor.forceGround = asleep & 2;
                    actor.rayEnabled = !(asleep & 4);
                }
            }
        }
    }
    if (!in.read(checksum) || in.offset != bytes.size() ||
        checksum != hashBytes(View(bytes).substr(0, bytes.size() - 4)))
        return false;
    state->actors = std::move(actors);
    state->seed = seed;
    state->events.clear();
    return true;
}
} // namespace nolf
