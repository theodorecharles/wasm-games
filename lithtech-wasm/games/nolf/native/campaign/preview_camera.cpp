// Camera protocol adapter for owner-supplied NOLF v66 objects and keyframes.
#include "preview_camera.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <string_view>
#include <utility>

namespace nolf {
namespace {
constexpr float pi = 3.14159265358979323846f;
constexpr float halfPi = pi * .5f;
constexpr float playerLimit = halfPi - .1f; // GameClientShell first-person clamp

bool same(std::string_view a, std::string_view b) {
    auto fold = [](char c) { return c >= 'A' && c <= 'Z' ? char(c + 'a' - 'A') : c; };
    return a.size() == b.size() &&
           std::equal(a.begin(), a.end(), b.begin(), [&](char x, char y) { return fold(x) == fold(y); });
}

bool validPosition(const Vec3 &v) {
    return std::all_of(v.begin(), v.end(),
                       [](float x) { return std::isfinite(x) && std::abs(x) <= 10000000.f; });
}

// The shared object reader substitutes zero for invalid vectors. A malformed
// camera record must not silently move an otherwise valid view to the origin.
bool readVector(const WorldObject &object, const char *key, Vec3 &out) {
    auto *p = object.find(key);
    if (!p) {
        out = {};
        return true;
    }
    if ((p->type != 1 && p->type != 7) || p->bytes.size() < 12)
        return false;
    std::memcpy(out.data(), p->bytes.data(), 12);
    return validPosition(out);
}

float wrapAngle(float angle) { return std::abs(angle) > 2 * pi ? std::remainder(angle, 2 * pi) : angle; }

// gr_SetupMatrixEuler uses Y * X * Z, with positive X looking down.
// Folding pitch into the visible hemisphere reverses both transverse axes.
void fromEuler(const Vec3 &v, float &yaw, float &pitch, float &roll) {
    float flat = std::cos(v[0]);
    pitch = std::atan2(-std::sin(v[0]), std::abs(flat));
    const float flip = flat < -1.e-6f ? pi : 0.f;
    yaw = wrapAngle(v[1] + flip);
    roll = wrapAngle(v[2] + flip);
}

bool fromQuaternion(const std::array<float, 4> &q, float &yaw, float &pitch, float &roll) {
    // ltquatbase.cpp uses x,y,z,w. KeyFramer offsets can make the
    // quaternion non-unit. The common norm cancels when extracting angles.
    const double x = q[0], y = q[1], z = q[2], w = q[3];
    const double norm = x * x + y * y + z * z + w * w;
    if (!std::isfinite(norm) || norm == 0)
        return false;
    const double dx = 2 * (x * z + w * y), dy = 2 * (y * z - w * x), dz = w * w + z * z - x * x - y * y;
    const double flat = std::hypot(dx, dz);
    // Keep the previous azimuth while the lens points straight up or down.
    if (flat > norm * 1.e-6)
        yaw = float(std::atan2(dx, dz));
    pitch = float(std::atan2(dy, flat));
    // Project the quaternion's right column onto the unrolled right/up
    // axes. This also recovers the twist when forward is exactly vertical
    // and yaw and roll can no longer be measured independently.
    const double rx = w * w + x * x - y * y - z * z;
    const double ry = 2 * (x * y + w * z), rz = 2 * (x * z - w * y);
    const double c = std::cos(double(yaw)), s = std::sin(double(yaw));
    const double right = rx * c - rz * s;
    const double up = (ry * flat - dy * (rx * s + rz * c)) / norm;
    roll = float(std::atan2(up, right));
    return true;
}

uint32_t fingerprint(std::string_view bytes, uint32_t value = 2166136261u) {
    for (unsigned char c : bytes)
        value = (value ^ c) * 16777619u;
    return value;
}

template <class T> void put(std::string &out, T value) {
    out.append(reinterpret_cast<const char *>(&value), sizeof(value));
}
} // namespace

void PreviewCamera::View::turn(bool on) {
    if (removed)
        return;
    live = on;
    remaining = on ? duration : 0.f;
    if (!on && oneTime)
        removed = true;
}

bool PreviewCamera::load(const std::vector<WorldObject> &objects) {
    if (objects.size() > 65535)
        return false;
    PreviewCamera next;
    next.identity = 2166136261u;
    auto bind = [&](const std::string &field) {
        next.identity = fingerprint(field, (next.identity ^ uint32_t(field.size())) * 16777619u);
    };
    uint32_t ordinal = 0;
    bool spawn = false;
    for (const auto &o : objects) {
        bind(o.type);
        for (const auto &p : o.properties) {
            bind(p.name);
            next.identity = (next.identity ^ p.type) * 16777619u;
            bind(p.bytes);
        }
        if (!spawn && same(o.type, "GameStartPoint") && same(o.text("GameType"), "Single")) {
            Vec3 angles;
            if (!readVector(o, "Rotation", angles))
                return false;
            fromEuler(angles, next.playerYaw, next.playerPitch, next.playerRoll);
            next.setLook(next.playerYaw, next.playerPitch);
            spawn = true;
        }
        bool embedded = same(o.type, "CinematicTrigger");
        if (embedded) {
            ++ordinal;
            if (!o.flag("CreateCamera"))
                continue;
        } else if (!same(o.type, "Camera"))
            continue;
        View view;
        view.name = o.text("Name");
        if (embedded)
            view.name += "_CAM" + std::to_string(ordinal);
        if (view.name.size() > 255 || view.name.find('\0') != std::string::npos)
            return false;
        Vec3 angles;
        if (!readVector(o, "Pos", view.pos) || !readVector(o, "Rotation", angles))
            return false;
        fromEuler(angles, view.yaw, view.pitch, view.roll);
        view.oneTime = o.flag("OneTime", !embedded);
        view.allowMovement = o.flag("AllowPlayerMovement");
        view.duration = std::max(0.f, o.number("ActiveTime", -1.f));
        // CinematicTrigger creates the child before calling Camera::ReadProps.
        // Its StartOn path dispatches ON. StartActive also occurs in the
        // keyframer property group and cannot enable an embedded lens here.
        if (o.flag(embedded ? "StartOn" : "StartActive"))
            view.turn(true);
        next.cameras.emplace_back(std::move(view));
    }
    next.loaded = true;
    *this = std::move(next);
    return true;
}

void PreviewCamera::handle(const Event &e) {
    if (e.target.empty() || (e.kind != Event::Message && e.kind != Event::Transform))
        return;
    // CinematicTimeline already maps owner ON, OFF, SKIP and CAMERA commands
    // to the corresponding child messages, respecting LeaveCameraOnWhenDone.
    for (auto &v : cameras) {
        if (v.removed || !same(v.name, e.target))
            continue;
        if (e.kind == Event::Message) {
            if (same(e.payload, "ON"))
                v.turn(true);
            else if (same(e.payload, "OFF"))
                v.turn(false);
        } else if (validPosition(e.position) && fromQuaternion(e.rotation, v.yaw, v.pitch, v.roll)) {
            // Controllers can reposition a camera before its first ON.
            v.pos = e.position;
        }
    }
}

void PreviewCamera::tick(float seconds) {
    if (!std::isfinite(seconds) || seconds <= 0)
        return;
    for (auto &v : cameras) {
        if (!v.live || !v.duration)
            continue;
        if (seconds > v.remaining)
            v.turn(false);
        else
            v.remaining -= seconds;
    }
}

const PreviewCamera::View *PreviewCamera::current() const {
    // GameClientShell::UpdateAlternativeCamera stops at the first live FX.
    for (const auto &v : cameras)
        if (v.live)
            return &v;
    return nullptr;
}
bool PreviewCamera::active() const { return current() != nullptr; }
bool PreviewCamera::allowsMovement() const {
    auto *v = current();
    return !v || v->allowMovement;
}
Vec3 PreviewCamera::position(Vec3 eye) const {
    auto *v = current();
    return v ? v->pos : eye;
}
float PreviewCamera::yaw() const {
    auto *v = current();
    return v ? v->yaw : playerYaw;
}
float PreviewCamera::pitch() const {
    auto *v = current();
    return v ? v->pitch : playerPitch;
}
float PreviewCamera::roll() const {
    auto *v = current();
    return v ? v->roll : playerRoll;
}
void PreviewCamera::look(float dx, float dy) {
    if (!active())
        setLook(playerYaw + dx, playerPitch + dy);
}
void PreviewCamera::setLook(float yaw, float pitch) {
    if (std::isfinite(yaw) && std::isfinite(pitch)) {
        playerYaw = wrapAngle(yaw);
        playerPitch = std::clamp(pitch, -playerLimit, playerLimit);
    }
}

std::string PreviewCamera::save() const {
    if (!loaded)
        return {};
    std::string bytes = "NCV2";
    put(bytes, identity);
    put(bytes, uint32_t(cameras.size()));
    put(bytes, playerYaw);
    put(bytes, playerPitch);
    for (const auto &v : cameras) {
        for (float c : v.pos)
            put(bytes, c);
        put(bytes, v.yaw);
        put(bytes, v.pitch);
        put(bytes, v.remaining);
        put(bytes, uint8_t(v.live | (v.removed << 1)));
    }
    // Keep NCV1 pose and flag offsets intact. Append the new angles before
    // the checksum, including the independent player and inactive lenses.
    put(bytes, playerRoll);
    for (const auto &v : cameras)
        put(bytes, v.roll);
    put(bytes, fingerprint(bytes));
    return bytes;
}

bool PreviewCamera::restore(const std::string &bytes) {
    static_assert(sizeof(float) == 4);
    const bool legacy = !bytes.compare(0, 4, "NCV1");
    const size_t expected = 24 + 25 * cameras.size() + (legacy ? 0 : 4 * (1 + cameras.size()));
    if (!loaded || bytes.size() != expected || (!legacy && bytes.compare(0, 4, "NCV2")))
        return false;
    size_t offset = 4;
    auto read = [&](auto &value) {
        std::memcpy(&value, bytes.data() + offset, sizeof(value));
        offset += sizeof(value);
    };
    uint32_t id, count, checksum;
    read(id);
    read(count);
    if (id != identity || count != cameras.size())
        return false;
    float yaw, pitch;
    read(yaw);
    read(pitch);
    auto angle = [](float x, float max) { return std::isfinite(x) && std::abs(x) <= max; };
    if (!angle(yaw, 2 * pi) || !angle(pitch, playerLimit))
        return false;
    auto next = cameras;
    for (auto &v : next) {
        for (float &c : v.pos)
            read(c);
        read(v.yaw);
        read(v.pitch);
        read(v.remaining);
        uint8_t flags;
        read(flags);
        v.live = flags & 1;
        v.removed = flags & 2;
        if (!validPosition(v.pos) || !angle(v.yaw, 2 * pi) || !angle(v.pitch, halfPi) || flags > 2 ||
            (v.removed && !v.oneTime) || !std::isfinite(v.remaining) || v.remaining < 0 ||
            v.remaining > v.duration || (!v.live && v.remaining != 0))
            return false;
    }
    // Older checkpoints always displayed a level horizon. Do not inherit
    // any rotation from the camera that happened to be live before restore.
    float roll = 0;
    if (!legacy)
        read(roll);
    if (!angle(roll, 2 * pi))
        return false;
    for (auto &v : next) {
        v.roll = 0;
        if (!legacy)
            read(v.roll);
        if (!angle(v.roll, 2 * pi))
            return false;
    }
    read(checksum);
    if (checksum != fingerprint(std::string_view(bytes).substr(0, bytes.size() - 4)))
        return false;
    cameras.swap(next);
    playerYaw = yaw;
    playerPitch = pitch;
    playerRoll = roll;
    return true;
}
} // namespace nolf
