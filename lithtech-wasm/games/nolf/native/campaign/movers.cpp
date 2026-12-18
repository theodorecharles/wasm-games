#include "movers.h"
#include "volumes.h"
#include <algorithm>
#include <cmath>
#include <cctype>
#include <cstring>
#include <optional>
#include <sstream>
#include <unordered_map>
#include <utility>

namespace nolf {
namespace {
using uint32 = uint32_t;
using LTBOOL = bool;
using LTFLOAT = float;
using LTVector = Vec3;
using HOBJECT = std::optional<Vec3>;
using HSTRING = std::optional<std::string>;
constexpr bool LTTRUE = true, LTFALSE = false;
constexpr float MATH_PI = 3.14159265358979323846f, MATH_HALFPI = MATH_PI / 2;
enum { DOORSTATE_CLOSED = 1, DOORSTATE_CLOSING, DOORSTATE_OPEN, DOORSTATE_OPENING };
enum { DOORWAVE_LINEAR, DOORWAVE_SINE, DOORWAVE_SLOWOFF, DOORWAVE_SLOWON };
enum { DF_TRIGGERCLOSE = 1 };
std::string key(std::string name) {
    for (char &c : name)
        c = char(std::tolower(static_cast<unsigned char>(c)));
    return name;
}
Vec3 plus(Vec3 a, Vec3 b) { return {a[0] + b[0], a[1] + b[1], a[2] + b[2]}; }
Vec3 minus(Vec3 a, Vec3 b) { return {a[0] - b[0], a[1] - b[1], a[2] - b[2]}; }
Vec3 scale(Vec3 v, float s) { return {v[0] * s, v[1] * s, v[2] * s}; }
float dot(Vec3 a, Vec3 b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
Vec3 cross(Vec3 a, Vec3 b) {
    return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
}
float length(Vec3 v) { return std::sqrt(dot(v, v)); }
Vec3 normalized(Vec3 v) {
    float n = length(v);
    return n > 1e-7f ? scale(v, 1 / n) : Vec3{};
}
Vec3 rotate(Vec3 p, Vec3 angles, bool inverse = false) {
    // Apply roll, pitch and yaw around the authored pivot. Use the reverse
    // transform when converting a point on a moving platform to local space.
    for (int axis : inverse ? std::array<int, 3>{1, 0, 2} : std::array<int, 3>{2, 0, 1}) {
        if (angles[axis] == 0)
            continue;
        float angle = inverse ? -angles[axis] : angles[axis];
        int u = (axis + 1) % 3, v = (axis + 2) % 3;
        float a = p[u], b = p[v], c = std::cos(angle), s = std::sin(angle);
        p[u] = c * a - s * b;
        p[v] = s * a + c * b;
    }
    return p;
}
Vec3 vertex(const WorldTri &f, int i) { return {f.x[i], f.y[i], f.z[i]}; }
float rayHit(Vec3 origin, Vec3 direction, const WorldTri &tri, float limit) {
    Vec3 a = vertex(tri, 0), u = minus(vertex(tri, 1), a), v = minus(vertex(tri, 2), a);
    Vec3 q = cross(direction, v), p = minus(origin, a);
    float det = dot(u, q);
    if (std::abs(det) < 1e-6f)
        return limit;
    float x = dot(p, q) / det;
    if (x < 0 || x > 1)
        return limit;
    Vec3 r = cross(p, u);
    float y = dot(direction, r) / det;
    if (y < 0 || x + y > 1)
        return limit;
    float t = dot(v, r) / det;
    return t >= 0 && t < limit ? t : limit;
}

struct Record {
    size_t name, end;
    Vec3 center, min, max;
};
using Table = std::unordered_map<std::string, Record>;
bool modelTable(const std::string &dat, Table &records) {
    auto read = [&](size_t offset, auto &out) {
        if (offset > dat.size() || sizeof(out) > dat.size() - offset)
            return false;
        std::memcpy(&out, dat.data() + offset, sizeof(out));
        return true;
    };
    uint32 version, stop, info, nodes, count;
    if (!read(0, version) || version != 66 || !read(4, stop) || stop > dat.size() || !read(44, info) ||
        info > 65535)
        return false;
    // WorldInfo, grid size, two pairs of extents, then the spatial tree
    // header and one split bit per tree node.
    size_t tree = 48 + info + 52;
    if (!read(tree, nodes) || nodes > stop)
        return false;
    size_t i = tree + 8 + (nodes + 7u) / 8;
    if (!read(i, count) || count < 2 || count > 65535)
        return false;
    i += 4;
    for (uint32 k = 0; k < count; ++k) {
        uint32 next;
        uint16_t n;
        if (i >= stop || stop - i < 46 || !read(i, next) || next > stop || next <= i + 46 ||
            !read(i + 44, n) || n == 0 || n > 255 || next - i < 46u + n + 84u)
            return false;
        size_t b = i + 46 + n + 48;
        Record rec{i + 46, next};
        if (!read(b, rec.min) || !read(b + 12, rec.max) || !read(b + 24, rec.center))
            return false;
        for (unsigned j = 0; j < 3; ++j)
            if (!std::isfinite(rec.min[j]) || !std::isfinite(rec.max[j]) || !std::isfinite(rec.center[j]))
                return false;
        records.emplace(key(dat.substr(rec.name, n)), rec);
        i = next;
    }
    return i == stop;
}

struct Pose {
    Vec3 delta{}, angles{}, translation{};
    std::array<float, 4> rotation{0, 0, 0, 1};
    Vec3 keyRotation(Vec3 p, bool inverse = false) const {
        Vec3 axis{rotation[0], rotation[1], rotation[2]};
        if (inverse)
            axis = scale(axis, -1);
        auto t = scale(cross(axis, p), 2);
        return plus(plus(p, scale(t, rotation[3])), cross(axis, t));
    }
    Vec3 apply(Vec3 p, Vec3 pivot) const {
        return plus(translation, keyRotation(plus(plus(pivot, delta), rotate(minus(p, pivot), angles))));
    }
    Vec3 undo(Vec3 p, Vec3 pivot) const {
        p = keyRotation(minus(p, translation), true);
        return plus(pivot, rotate(minus(p, plus(pivot, delta)), angles, true));
    }
};
struct Mutable {
    Pose pose;
    uint8_t m_dwDoorState = DOORSTATE_CLOSED;
    bool m_bLocked = false, reverse = false, visible = true;
    float m_fDoorStopTime = -10, started = 0;
};
struct Door : Mutable {
    virtual ~Door() = default;
    std::string name, link, openCmd, closedCmd;
    Vec3 center{}, pivot{}, closed{}, opened{}, angles{}, authored{};
    bool rotating = false, solid = false, force = false, remains = false, openAway = false,
         canActivate = false, isSwitch = false;
    float now = 0, dt = 0, m_fOpenWaitTime = 0, m_fCloseWaitTime = 0, delay = 0, speed = 0, closingSpeed = 0,
          m_fMoveDist = 0, soundRadius = 0;
    unsigned m_dwWaveform = DOORWAVE_LINEAR, m_dwStateFlags = 0;
    HSTRING m_hstrLockedCmd, m_hstrLockedSound, openSound, closeSound;
    bool loopSounds = false;
    HSTRING activeLoop;
    std::string loopTarget;
    Vec3 soundPosition{}, lastSoundPosition{};
    HOBJECT m_hActivateObj;
    Door *m_hDoorLink = nullptr;
    std::vector<WorldTri> mesh;
    std::vector<std::string> textures;
    bool scenery = false;
    size_t first = 0;
    std::vector<Event> *events = nullptr;
    std::vector<std::pair<std::string, Vec3>> children;
    Door *g_pLTServer = this, *g_pCmdMgr = this, *m_hObject = this;
    float GetTime() const { return now; }
    float GetFrameTime() const { return dt; }
    void GetObjectPos(const Door *door, Vec3 *p) const { *p = door->pose.delta; }
    char *GetStringData(HSTRING &value) { return value ? value->data() : nullptr; }
    Door *HandleToObject(Door *door) { return door; }
    void SetActivateObj(HOBJECT pos) { m_hActivateObj = pos; }
    bool IsValidCmd(const char *cmd) { return cmd && *cmd; }
    void Process(const std::string &cmd) {
        if (!cmd.empty())
            events->push_back({Event::Message, "", cmd});
    }
    Vec3 soundOrigin() const { return soundPosition == Vec3{} ? pose.apply(center, pivot) : soundPosition; }
    Event loopEvent(Event::Kind kind) const {
        Event cue{kind, loopTarget, *activeLoop, lastSoundPosition, soundRadius};
        cue.owner = name;
        cue.innerRadius = soundRadius * .5f;
        cue.playAttached = soundPosition == Vec3{};
        return cue;
    }
    void stopLoop() {
        if (activeLoop) {
            events->push_back(loopEvent(Event::StopSound));
            activeLoop.reset();
        }
    }
    void moveLoop() {
        if (!activeLoop || soundPosition != Vec3{})
            return;
        const auto position = soundOrigin();
        if (position != lastSoundPosition) {
            lastSoundPosition = position;
            events->push_back(loopEvent(Event::MoveSound));
        }
    }
    void restoreLoop() {
        // Door::Load resumes a moving loop from the saved direction.
        // currentSounds supplies it to the client once after the reset.
        activeLoop.reset();
        if (!loopSounds)
            return;
        if (m_dwDoorState == DOORSTATE_OPENING)
            activeLoop = openSound;
        else if (m_dwDoorState == DOORSTATE_CLOSING)
            activeLoop = closeSound ? closeSound : openSound;
        lastSoundPosition = soundOrigin();
    }
    void StartSound(const HSTRING &file, bool loop) {
        stopLoop();
        if (!file)
            return;
        if (loop && loopSounds) {
            activeLoop = file;
            lastSoundPosition = soundOrigin();
            events->push_back(loopEvent(Event::StartSound));
        } else {
            events->push_back({Event::Sound, name, *file, soundOrigin(), soundRadius});
            events->back().innerRadius = soundRadius * .5f; // Door::StartSound
        }
    }
    void PlayDoorKnobAni(const char *animation) {
        for (const auto &child : children)
            if (key(child.first).find("knob") != std::string::npos)
                events->push_back({Event::Message, child.first, std::string("animate ") + animation});
    }
    void TriggerHandler(LTBOOL triggerLink = true);
    void TriggerClose();
    void TriggerLink(HOBJECT);
    void CalculateNewPos(Vec3 &, Vec3, float, float *);
    virtual void SetOpening() {
        if (openAway && m_hActivateObj && m_dwDoorState == DOORSTATE_CLOSED) {
            auto standard = plus(pivot, rotate(minus(center, pivot), angles));
            auto other = angles;
            other[1] -= MATH_PI;
            auto alternative = plus(pivot, rotate(minus(center, pivot), other));
            reverse = length(minus(*m_hActivateObj, standard)) < length(minus(*m_hActivateObj, alternative));
        }
        m_dwDoorState = DOORSTATE_OPENING;
        started = now;
        StartSound(openSound, loopSounds);
        PlayDoorKnobAni("Open");
    }
    virtual void SetClosing() {
        m_dwDoorState = DOORSTATE_CLOSING;
        started = now;
        StartSound(closeSound ? closeSound : openSound, loopSounds);
    }
    void SetOpen(bool initialize) {
        m_dwDoorState = DOORSTATE_OPEN;
        if (!initialize) {
            m_fDoorStopTime = now;
            Process(openCmd);
        }
    }
    void ChangeMoveDir() {
        if (force)
            return;
        if (m_dwDoorState == DOORSTATE_CLOSING)
            SetOpening();
        else if (m_dwDoorState == DOORSTATE_OPENING)
            SetClosing();
    }
};
struct RotatingDoor : Door {
    bool CalcAngle(float &, float, float, float, float);
};
struct Switch final : RotatingDoor {
    HSTRING m_hstrOnTriggerTarget, m_hstrOnTriggerMessage, m_hstrOffTriggerTarget, m_hstrOffTriggerMessage;
    void SendTriggerMsgToObjects(Switch *, const HSTRING &target, const HSTRING &text) {
        events->push_back({Event::Message, *target, *text});
    }
    void SetOpening() override;
    void SetClosing() override;
    bool step();
    void updateMesh(WorldV66 &world) const;
};
#define LTCLAMP(x, lo, hi) std::clamp((x), (lo), (hi))
#define VEC_SUB(out, a, b) out = minus(a, b);
#define VEC_NORM(a) a = normalized(a);
#define VEC_MAG(a) length(a)
#define VEC_MULSCALAR(out, a, s) out = scale(a, s);
#define VEC_ADD(out, a, b) out = plus(a, b);
#include "lt2_movers.inc"
#undef LTCLAMP
#undef VEC_SUB
#undef VEC_NORM
#undef VEC_MAG
#undef VEC_MULSCALAR
#undef VEC_ADD

bool Switch::step() {
    if (m_dwDoorState == DOORSTATE_OPEN && !remains && !(m_dwStateFlags & DF_TRIGGERCLOSE) &&
        now >= m_fDoorStopTime + m_fOpenWaitTime + .001f)
        SetClosing();
    if ((m_dwDoorState != DOORSTATE_OPENING && m_dwDoorState != DOORSTATE_CLOSING) || now < started + delay)
        return false;
    bool opening = m_dwDoorState == DOORSTATE_OPENING;
    float rate = opening ? speed : closingSpeed;
    bool finished = true;
    if (rotating) {
        Vec3 destination = angles;
        if (reverse)
            destination[1] -= MATH_PI;
        for (int i = 0; i < 3; ++i) {
            float limit = opening ? destination[i] : 0;
            if (!destination[i] || pose.angles[i] == limit)
                continue;
            // CalcAngle expects a fixed direction. If a step overshoots the
            // endpoint, the following call clamps it to the original target.
            const float start = opening ? 0 : destination[i];
            bool reached =
                CalcAngle(pose.angles[i], start, limit, limit > start ? 1.f : -1.f, rate * MATH_PI / 180.f);
            finished = finished && reached;
        }
    } else {
        Vec3 target = opening ? opened : closed;
        if (m_fMoveDist > 0 && pose.delta != target)
            CalculateNewPos(pose.delta, target, rate, nullptr);
        finished = pose.delta == target;
    }
    if (finished) {
        stopLoop();
        if (opening)
            SetOpen(false);
        else {
            m_dwDoorState = DOORSTATE_CLOSED;
            m_fDoorStopTime = now;
            Process(closedCmd);
        }
    }
    return true;
}
void Switch::updateMesh(WorldV66 &world) const {
    if (!world.ok)
        return;
    for (size_t i = 0; i < mesh.size(); ++i) {
        WorldTri &output = (solid ? world.collision : world.tris)[first + i];
        output.flags = mesh[i].flags | (visible ? 0u : 4u);
        for (int j = 0; j < 3; ++j) {
            auto p = pose.apply(vertex(mesh[i], j), pivot);
            output.x[j] = p[0];
            output.y[j] = p[1];
            output.z[j] = p[2];
        }
    }
}
} // namespace

bool worldVolumeBounds(const std::string &dat, WorldBounds &bounds) {
    Table records;
    if (!modelTable(dat, records))
        return false;
    WorldBounds result;
    for (const auto &[name, record] : records)
        result.emplace(name, std::make_pair(record.min, record.max));
    bounds.swap(result);
    return true;
}

namespace {
bool waterBox(const Record &rec, const std::vector<WorldTri> &mesh) {
    return isWaterBox(rec.min, rec.max, mesh);
}
} // namespace

bool worldClearTo(const WorldV66 &world, const Vec3 &eye, const Vec3 &direction, float limit) {
    if (!world.ok || !std::isfinite(limit) || limit < 0)
        return false;
    for (const auto &tri : world.collision)
        if ((tri.flags & 1) && rayHit(eye, direction, tri, std::nextafter(limit, INFINITY)) <= limit)
            return false;
    return true;
}
bool worldFloorBelow(const WorldV66 &world, const Vec3 &origin, float drop, float &floor) {
    if (!world.ok || !(drop > 0) || !std::isfinite(drop))
        return false;
    float nearest = std::nextafter(drop, INFINITY);
    for (const auto &tri : world.collision) {
        if (!(tri.flags & 1) || tri.skyLayer)
            continue;
        if ((tri.x[0] < origin[0] && tri.x[1] < origin[0] && tri.x[2] < origin[0]) ||
            (tri.x[0] > origin[0] && tri.x[1] > origin[0] && tri.x[2] > origin[0]) ||
            (tri.z[0] < origin[2] && tri.z[1] < origin[2] && tri.z[2] < origin[2]) ||
            (tri.z[0] > origin[2] && tri.z[1] > origin[2] && tri.z[2] > origin[2]))
            continue;
        nearest = rayHit(origin, {0, -1, 0}, tri, nearest);
    }
    if (nearest > drop)
        return false;
    floor = origin[1] - nearest;
    return true;
}
bool worldWaterBounds(const std::string &dat, WorldBounds &bounds) {
    Table records;
    std::vector<WorldObject> objects;
    if (!modelTable(dat, records) || !readObjects(dat, objects))
        return false;
    WorldBounds result;
    for (const auto &object : objects) {
        if (object.type != "Water")
            continue;
        auto it = records.find(key(object.text("Name")));
        if (it == records.end())
            continue;
        const auto &rec = it->second;
        std::vector<WorldTri> mesh;
        std::vector<std::string> textures;
        if (!world_v66_model(dat, rec.name, rec.end, &mesh, &textures))
            return false;
        if (waterBox(rec, mesh))
            result.emplace(it->first, std::make_pair(rec.min, rec.max));
    }
    bounds.swap(result);
    return true;
}

struct Movers::State {
    struct Terrain {
        std::vector<WorldTri> mesh;
        std::vector<std::string> textures;
    };
    std::vector<Terrain> terrain;
    std::vector<Record> water;
    std::vector<std::unique_ptr<Switch>> doors;
    std::vector<Event> events;
    std::unordered_map<std::string, Switch *> byName;
    // Walk the mutable suffix first. Empty views can skip the entire static
    // prefix. Equal depth still goes to the earlier face, as in activation.
    const Switch *trace(const Vec3 &eye, const Vec3 &dir, const WorldV66 &world,
                        bool needDistance, float &nearest) const {
        const size_t prefix = std::min(world.staticCollisionFaces, world.collision.size());
        size_t hit = world.collision.size();
        for (size_t i = prefix; i < world.collision.size(); ++i) {
            const auto &tri = world.collision[i];
            if (!(tri.flags & 1))
                continue;
            float distance = rayHit(eye, dir, tri, nearest);
            if (distance < nearest) {
                nearest = distance;
                hit = i;
            }
        }
        const Switch *target = nullptr;
        if (hit < world.collision.size())
            for (const auto &d : doors)
                if (d->solid && hit >= d->first && hit - d->first < d->mesh.size()) {
                    if (!d->scenery && d->canActivate)
                        target = d.get();
                    break;
                }
        if (!needDistance && !target)
            return nullptr;
        for (size_t i = 0; i < prefix; ++i) {
            const auto &tri = world.collision[i];
            if (!(tri.flags & 1))
                continue;
            const float distance = rayHit(eye, dir, tri, std::nextafter(nearest, INFINITY));
            if (distance <= nearest) {
                nearest = distance;
                target = nullptr;
                if (!needDistance)
                    return nullptr;
            }
        }
        return target;
    }
    void time(float elapsed) {
        for (auto &d : doors)
            d->now = elapsed;
    }
};
Movers::Movers() : state(std::make_unique<State>()) {}
Movers::~Movers() = default;
size_t Movers::count() const { return state->doors.size(); }
bool Movers::load(const std::string &dat, const std::vector<WorldObject> &objects) {
    Table records;
    if (!modelTable(dat, records))
        return false;
    auto next = std::make_unique<State>();
    std::unordered_map<std::string, Vec3> positions;
    std::unordered_map<std::string, uint8_t> sky;
    for (const auto &obj : objects) {
        positions.emplace(key(obj.text("Name")), obj.vector("Pos"));
        if (obj.type == "SkyPointer") {
            const auto target = key(obj.text("SkyObjectName"));
            const auto index = obj.number("Index", 0);
            if (!target.empty() && index >= 0 && index <= 30)
                sky.emplace(target, uint8_t(1 + index));
        }
    }
    for (const auto &obj : objects) {
        if (obj.type == "Terrain" || obj.type == "Water") {
            auto it = records.find(key(obj.text("Name")));
            if (it == records.end())
                continue;
            const auto &rec = it->second;
            std::vector<WorldTri> mesh;
            std::vector<std::string> textures;
            if (!world_v66_model(dat, rec.name, rec.end, &mesh, &textures))
                return false;
            if (obj.type == "Terrain") {
                next->terrain.push_back({std::move(mesh), std::move(textures)});
            } else {
                if (waterBox(rec, mesh))
                    next->water.push_back(rec);
            }
            continue;
        }
        const bool sw = obj.type == "Switch";
        const bool rotation = obj.type == "RotatingDoor" || obj.type == "HingedDoor";
        const bool scenery = obj.type == "TranslucentWorldModel" || obj.type == "RotatingWorldModel" ||
                             obj.type == "Breakable";
        if (!sw && !rotation && obj.type != "Door" && !scenery)
            continue;
        auto name = obj.text("Name");
        auto it = records.find(key(name));
        if (it == records.end())
            continue;
        const auto &rec = it->second;
        auto door = std::make_unique<Switch>();
        auto &d = *door;
        d.name = name;
        d.events = &next->events;
        d.authored = obj.vector("Pos");
        d.center = rec.center;
        d.pivot = rotation ? obj.vector("RotationPoint") : d.center;
        d.scenery = scenery;
        d.solid = !scenery && obj.flag("Solid");
        d.visible = obj.flag("Visible", true) && obj.number("Alpha", 1) > 0;
        d.m_bLocked = obj.flag("Locked");
        d.rotating = rotation;
        d.openAway = obj.flag("OpenAway");
        d.m_dwStateFlags = obj.flag("TriggerClose") ? DF_TRIGGERCLOSE : 0;
        d.force = obj.flag("ForceMove");
        d.remains = obj.flag("RemainsOpen");
        d.isSwitch = sw;
        d.canActivate = sw || obj.flag("ActivateTrigger");
        d.angles = scale(obj.vector("RotationAngles"), MATH_PI / 180.f);
        d.m_fMoveDist = std::max(0.f, obj.number("MoveDist"));
        d.opened = scale(normalized(obj.vector("MoveDir")), d.m_fMoveDist);
        if (!rotation && obj.flag("StartOpen")) {
            std::swap(d.opened, d.closed);
            d.pose.delta = d.closed;
        }
        d.speed = obj.number(sw ? "OnMoveSpeed" : "Speed");
        d.closingSpeed = obj.number(sw ? "OffMoveSpeed" : "ClosingSpeed");
        if (d.closingSpeed <= 0)
            d.closingSpeed = d.speed;
        d.delay = obj.number("MoveDelay");
        d.m_fOpenWaitTime = obj.number(sw ? "OnWaitTime" : "OpenWaitTime");
        d.m_fCloseWaitTime = obj.number(sw ? "OffWaitTime" : "CloseWaitTime");
        d.soundRadius = obj.number("SoundRadius", 1000);
        d.soundPosition = obj.vector("SoundPos");
        d.loopSounds = obj.flag("LoopSounds");
        if (d.loopSounds)
            d.loopTarget = "#mover/" + std::to_string(next->doors.size());
        d.m_dwWaveform = obj.flag("SlowOn")    ? DOORWAVE_SLOWON
                         : obj.flag("SlowOff") ? DOORWAVE_SLOWOFF
                         : obj.flag("Sine")    ? DOORWAVE_SINE
                                               : DOORWAVE_LINEAR;
        auto stringProp = [&](const char *prop) -> HSTRING {
            auto s = obj.text(prop);
            if (s.empty())
                return {};
            return s;
        };
        d.m_hstrLockedSound = stringProp("LockedSound");
        d.m_hstrLockedCmd = stringProp("LockedCommand");
        d.openCmd = obj.text("OpenedCommand");
        d.closedCmd = obj.text("ClosedCommand");
        d.openSound = stringProp(sw ? "OnSound" : "OpenSound");
        d.closeSound = stringProp(sw ? "OffSound" : "CloseSound");
        d.link = key(obj.text("DoorLink"));
        if (sw) {
            d.m_hstrOnTriggerTarget = stringProp("OnTriggerTarget");
            d.m_hstrOnTriggerMessage = stringProp("OnTriggerMessage");
            d.m_hstrOffTriggerTarget = stringProp("OffTriggerTarget");
            d.m_hstrOffTriggerMessage = stringProp("OffTriggerMessage");
        }
        std::istringstream names(obj.text("Attachments"));
        std::string child;
        while (std::getline(names, child, ';')) {
            auto first = child.find_first_not_of(" \t");
            if (first == child.npos)
                continue;
            child = child.substr(first, child.find_last_not_of(" \t") - first + 1);
            auto p = positions.find(key(child));
            if (p != positions.end())
                d.children.emplace_back(child, p->second);
        }
        if (!world_v66_model(dat, rec.name, rec.end, &d.mesh, &d.textures))
            return false;
        if (auto layer = sky.find(key(name)); layer != sky.end())
            for (auto &face : d.mesh)
                face.skyLayer = layer->second;
        next->byName.emplace(key(name), door.get());
        next->doors.push_back(std::move(door));
    }
    for (auto &d : next->doors) {
        auto i = next->byName.find(d->link);
        if (!d->link.empty() && i != next->byName.end() && i->second != d.get())
            d->m_hDoorLink = i->second;
    }
    state = std::move(next);
    return true;
}
bool Movers::bind(WorldV66 &world) {
    // Each model in a v66 world has its own texture table. Keep source
    // indices immutable so loading another world cannot invalidate a mesh.
    std::unordered_map<std::string, uint16_t> worldIndex;
    for (size_t i = 0; i < world.textures.size(); ++i)
        worldIndex.emplace(key(world.textures[i]), uint16_t(i));
    auto append = [&](const auto &model, std::vector<WorldTri> &dest) {
        std::vector<uint16_t> slots;
        for (const auto &texture : model.textures) {
            auto [slot, inserted] = worldIndex.emplace(key(texture), uint16_t(world.textures.size()));
            if (inserted) {
                if (world.textures.size() >= 65536)
                    return false;
                world.textures.push_back(texture);
            }
            slots.push_back(slot->second);
        }
        for (const auto &tri : model.mesh) {
            if (tri.texture >= slots.size())
                return false;
            dest.push_back(tri);
            dest.back().texture = slots[tri.texture];
        }
        return true;
    };
    for (const auto &land : state->terrain)
        if (!append(land, world.collision))
            return false;
    world.staticCollisionFaces = world.collision.size();
    for (auto &d : state->doors) {
        auto &target = d->solid ? world.collision : world.tris;
        d->first = target.size();
        if (!append(*d, target))
            return false;
        d->updateMesh(world);
    }
    return true;
}
bool Movers::visibility(const std::string &name, const std::string &message, WorldV66 &world) {
    const auto command = key(message);
    bool visible = command == "visible 1" || command == "hidden 0";
    if (!visible && command != "visible 0" && command != "hidden 1")
        return false;
    auto it = state->byName.find(key(name));
    if (it == state->byName.end())
        return false;
    it->second->visible = visible;
    it->second->updateMesh(world);
    return true;
}
bool Movers::canSwim(const WorldV66 &world, Vec3 eye) const {
    Vec3 center = eye;
    center[1] -= 47;
    bool liquid = false;
    for (auto &brush : state->water) {
        bool inside = true;
        for (int i = 0; i < 3; ++i)
            inside = inside && center[i] >= brush.min[i] && center[i] <= brush.max[i];
        if (inside) {
            liquid = true;
            break;
        }
    }
    if (!liquid)
        return false;
    // The same 28 x 112 x 28 player bounds used for ground contact.
    // Test the three box axes, face normal and nine edge cross products.
    const Vec3 half{14, 56, 14};
    for (const auto &f : world.collision) {
        if (!(f.flags & 1u))
            continue;
        if (center[0] + 14 < std::min({f.x[0], f.x[1], f.x[2]}) ||
            center[0] - 14 > std::max({f.x[0], f.x[1], f.x[2]}) ||
            center[1] + 56 < std::min({f.y[0], f.y[1], f.y[2]}) ||
            center[1] - 56 > std::max({f.y[0], f.y[1], f.y[2]}) ||
            center[2] + 14 < std::min({f.z[0], f.z[1], f.z[2]}) ||
            center[2] - 14 > std::max({f.z[0], f.z[1], f.z[2]}))
            continue;
        Vec3 a = minus(vertex(f, 0), center), b = minus(vertex(f, 1), center),
             c = minus(vertex(f, 2), center);
        auto separate = [&](Vec3 axis) {
            float r = dot({std::abs(axis[0]), std::abs(axis[1]), std::abs(axis[2])}, half);
            float x = dot(a, axis), y = dot(b, axis), z = dot(c, axis);
            return std::min({x, y, z}) > r || std::max({x, y, z}) < -r;
        };
        if (separate(cross(minus(b, a), minus(c, a))))
            continue;
        bool outside = false;
        for (auto edge : {minus(b, a), minus(c, b), minus(a, c)})
            for (auto axis : {Vec3{1, 0, 0}, Vec3{0, 1, 0}, Vec3{0, 0, 1}})
                outside = outside || separate(cross(edge, axis));
        if (!outside)
            return false;
    }
    return true;
}
bool Movers::send(const std::string &name, const std::string &message, float elapsed, const Vec3 &eye) {
    auto it = state->byName.find(key(name));
    if (it == state->byName.end())
        return false;
    auto &d = *it->second;
    if (d.scenery)
        return false;
    state->time(elapsed);
    auto command = key(message);
    if (command == "lock")
        d.m_bLocked = true;
    else if (command == "unlock")
        d.m_bLocked = false;
    else if (command == "triggerclose")
        d.TriggerClose();
    else if (command == "trigger" || (command == "activate" && d.canActivate)) {
        d.SetActivateObj(command == "activate" ? HOBJECT(eye) : std::nullopt);
        d.TriggerHandler();
    } else
        return false;
    return true;
}
bool Movers::activate(const Vec3 &direction, float elapsed, const Vec3 &eye, const WorldV66 &world,
                      const ActorInteraction &interact) {
    if (!world.ok || !std::isfinite(length(direction)) || length(direction) < .001f)
        return false;
    // PlayerStats::TestForActivationObject adds the player's horizontal
    // radius to the authored 100-unit activation range.
    float nearest = 100.f + 14.f;
    auto dir = normalized(direction);
    const auto *target = state->trace(eye, dir, world, bool(interact), nearest);
    if (interact && interact(dir, nearest))
        return true;
    return target && send(target->name, "activate", elapsed, eye);
}

Campaign::Interaction Movers::focus(const Vec3 &direction, const Vec3 &eye, const WorldV66 &world,
                                    Campaign::Interaction candidate, float candidateDistance) const {
    using Kind = Campaign::Interaction;
    if (!world.ok)
        return Kind::None;
    float nearest = 114.f;
    const auto *target = state->trace(eye, direction, world, candidate != Kind::None, nearest);
    if (candidate != Kind::None && candidateDistance < nearest)
        return candidate;
    if (!target || !target->visible)
        return Kind::None;
    if (target->m_bLocked)
        return Kind::Locked;
    return target->isSwitch ? Kind::Switch : Kind::Door;
}
void Movers::tick(float elapsed, float dt, WorldV66 &world, Vec3 &eye, bool grounded) {
    size_t support = world.collision.size();
    bool moving = std::any_of(state->doors.begin(), state->doors.end(),
                              [](const auto &d) { return d->m_dwDoorState != DOORSTATE_CLOSED; });
    if (!moving)
        return;
    if (grounded && !world_v66_support(world, eye[0], eye[1], eye[2], &support))
        support = world.collision.size();
    for (auto &door : state->doors) {
        auto &d = *door;
        d.now = elapsed;
        d.dt = dt;
        auto prior = d.pose;
        if (!d.step())
            continue;
        d.moveLoop();
        if (d.solid && grounded && support >= d.first && support - d.first < d.mesh.size())
            eye = d.pose.apply(prior.undo(eye, d.pivot), d.pivot);
        d.updateMesh(world);
    }
}
bool Movers::transform(const Event &e, WorldV66 &world, Vec3 &eye, bool grounded) {
    auto it = state->byName.find(key(e.target));
    if (it == state->byName.end())
        return false;
    auto &d = *it->second;
    float norm = 0;
    for (auto v : e.rotation)
        norm += v * v;
    if (!std::isfinite(norm) || norm < 1e-8f || !std::isfinite(length(e.position)))
        return false;
    size_t support = 0;
    bool riding = d.solid && grounded && e.push &&
                  world_v66_support(world, eye[0], eye[1], eye[2], &support) && support >= d.first &&
                  support - d.first < d.mesh.size();
    auto old = d.pose;
    for (size_t i = 0; i < 4; ++i)
        d.pose.rotation[i] = e.rotation[i] / std::sqrt(norm);
    d.pose.translation = minus(e.position, d.pose.keyRotation(d.authored));
    d.moveLoop();
    if (riding)
        eye = d.pose.apply(old.undo(eye, d.pivot), d.pivot);
    d.updateMesh(world);
    return true;
}
bool Movers::locked(const std::string &name) const {
    const auto it = state->byName.find(key(name));
    return it != state->byName.end() && it->second->m_bLocked;
}
bool Movers::position(const std::string &name, Vec3 &pos) const {
    auto it = state->byName.find(key(name));
    if (it != state->byName.end()) {
        auto &d = *it->second;
        pos = d.pose.apply(d.center, d.pivot);
        return true;
    }
    for (auto &d : state->doors)
        for (auto &child : d->children)
            if (key(child.first) == key(name)) {
                pos = d->pose.apply(child.second, d->pivot);
                return true;
            }
    return false;
}
std::vector<Event> Movers::drain() { return std::exchange(state->events, {}); }
void Movers::appendCurrentSounds(std::vector<Event> &out) const {
    for (const auto &door : state->doors)
        if (door->activeLoop)
            out.push_back(door->loopEvent(Event::StartSound));
}
std::string Movers::save() const {
    std::string bytes;
    for (const auto &d : state->doors) {
        bytes.push_back(d->m_dwDoorState);
        bytes.push_back(d->m_bLocked);
        bytes.push_back(d->reverse);
        bytes.push_back(d->visible);
        auto put = [&](float f) { bytes.append(reinterpret_cast<const char *>(&f), sizeof(f)); };
        put(d->m_fDoorStopTime);
        put(d->started);
        for (auto v : d->pose.delta)
            put(v);
        for (auto v : d->pose.angles)
            put(v);
        for (auto v : d->pose.translation)
            put(v);
        for (auto v : d->pose.rotation)
            put(v);
    }
    return bytes;
}
bool Movers::restore(const std::string &data, WorldV66 &world) {
    if (data.size() != count() * (4 + 15 * sizeof(float)))
        return false;
    size_t at = 0;
    std::vector<Mutable> pending(count());
    for (auto &entry : pending) {
        entry.m_dwDoorState = data[at++];
        auto locked = uint8_t(data[at++]), reverse = uint8_t(data[at++]);
        if (entry.m_dwDoorState < 1 || entry.m_dwDoorState > 4 || locked > 1 || reverse > 1)
            return false;
        entry.m_bLocked = locked;
        entry.reverse = reverse;
        const auto visible = uint8_t(data[at++]);
        if (visible > 1)
            return false;
        entry.visible = visible;
        auto get = [&](float &f) {
            std::memcpy(&f, data.data() + at, sizeof(float));
            at += sizeof(float);
            return std::isfinite(f) && std::abs(f) < 100000000.f;
        };
        if (!get(entry.m_fDoorStopTime) || !get(entry.started) || entry.started < 0)
            return false;
        for (float &f : entry.pose.delta)
            if (!get(f))
                return false;
        for (float &f : entry.pose.angles)
            if (!get(f))
                return false;
        for (float &f : entry.pose.translation)
            if (!get(f))
                return false;
        float norm = 0;
        for (float &f : entry.pose.rotation) {
            if (!get(f))
                return false;
            norm += f * f;
        }
        if (std::abs(norm - 1.f) > .001f)
            return false;
    }
    for (size_t i = 0; i < count(); ++i) {
        auto &door = *state->doors[i];
        static_cast<Mutable &>(door) = pending[i];
        door.m_hActivateObj.reset();
        door.restoreLoop();
        door.updateMesh(world);
    }
    state->events.clear();
    return true;
}
} // namespace nolf
