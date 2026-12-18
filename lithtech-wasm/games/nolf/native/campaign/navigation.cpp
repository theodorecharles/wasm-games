#include "navigation.h"
#include "movers.h"
#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstring>
#include <functional>
#include <limits>
#include <queue>

namespace nolf {
namespace {
// AIPathMgr allows twice an actor's half-height on either side of the
// thin navigation slabs. The preview's standing center is 56 above ground.
constexpr float tolerance = 112.f;
constexpr std::size_t maxVolumes = 1024, maxConnections = 65536;

bool valid(Vec3 p) {
    return std::all_of(p.begin(), p.end(), [](float v) { return std::isfinite(v) && std::abs(v) <= 1e7f; });
}

bool readVector(const WorldObject &o, const char *key, Vec3 &out) {
    const Property *p = o.find(key);
    if (!p || p->type != 1 || p->bytes.size() != sizeof(out))
        return false;
    std::memcpy(out.data(), p->bytes.data(), sizeof(out));
    return valid(out);
}

enum class Box { Missing, Invalid, Valid };
Box readBox(const WorldObject &o, const WorldBounds *models, Vec3 &low, Vec3 &high) {
    if (models) {
        std::string name = o.text("Name");
        for (char &c : name)
            c = char(std::tolower(static_cast<unsigned char>(c)));
        const auto it = models->find(name);
        if (it == models->end())
            return Box::Missing;
        low = it->second.first;
        high = it->second.second;
    } else {
        Vec3 center, dims;
        if (!o.find("Dims"))
            return Box::Missing;
        if (!readVector(o, "Pos", center) || !readVector(o, "Dims", dims))
            return Box::Invalid;
        for (int k = 0; k < 3; ++k) {
            low[k] = center[k] - dims[k];
            high[k] = center[k] + dims[k];
        }
    }
    if (!valid(low) || !valid(high))
        return Box::Invalid;
    for (int k = 0; k < 3; ++k)
        if (low[k] >= high[k])
            return Box::Invalid;
    return Box::Valid;
}

double distanceSquared(Vec3 a, Vec3 b) {
    double d = 0;
    for (int k = 0; k < 3; ++k) {
        const double diff = double(a[k]) - b[k];
        d += diff * diff;
    }
    return d;
}

// Intersect a proposed shortcut with the portal footprint. Crossings must
// remain ordered along the line. Keep a margin at corners where space allows.
bool crosses(Vec3 a, Vec3 b, Vec3 low, Vec3 high, double &enter) {
    double leave = 1;
    for (int k : {0, 2}) {
        const double margin = std::min(14., (double(high[k]) - low[k]) * .25);
        const double lo = low[k] + margin, hi = high[k] - margin;
        const double d = double(b[k]) - a[k];
        if (d == 0) {
            if (a[k] < lo || a[k] > hi)
                return false;
            continue;
        }
        double t0 = (lo - a[k]) / d, t1 = (hi - a[k]) / d;
        if (t0 > t1)
            std::swap(t0, t1);
        enter = std::max(enter, t0);
        leave = std::min(leave, t1);
        if (enter > leave)
            return false;
    }
    return true;
}
} // namespace

bool Navigation::load(const std::vector<WorldObject> &objects, const std::string &dat) {
    WorldBounds bounds;
    if (!dat.empty() && !worldVolumeBounds(dat, bounds))
        return false;
    const auto *models = dat.empty() ? nullptr : &bounds;

    std::vector<Volume> next;
    std::size_t connections = 0;
    for (const auto &o : objects) {
        if (o.type != "AIVolume" || o.flag("Vertical"))
            continue;
        Volume v{};
        v.stairs = !o.text("StairsDir").empty();
        const Box box = readBox(o, models, v.low, v.high);
        // A few shipped records have no corresponding world model.
        if (box == Box::Missing)
            continue;
        if (next.size() == maxVolumes || box == Box::Invalid)
            return false;

        for (std::size_t i = 0; i < next.size(); ++i) {
            auto &other = next[i];
            Vec3 low, high, mid;
            for (int k = 0; k < 3; ++k) {
                low[k] = std::max(v.low[k], other.low[k]);
                high[k] = std::min(v.high[k], other.high[k]);
                mid[k] = (low[k] + high[k]) * .5f;
            }
            const float x = high[0] - low[0], z = high[2] - low[2];
            // AIVolume rejects accidental corner contact using the squared
            // diagonal of the overlap in the ground plane.
            if (x < 0 || z < 0 || low[1] > high[1] || x * x + z * z < .5f)
                continue;
            if (low[1] == high[1] && x > 0 && z > 0 && !v.stairs && !other.stairs)
                continue; // One floor directly above another.
            if (++connections > maxConnections)
                return false;
            v.links.push_back({i, mid});
            other.links.push_back({next.size(), mid});
        }
        next.emplace_back(std::move(v));
    }

    // Label connected components once, before applying any locks. This
    // distinguishes an unreachable goal from a route a door could unblock.
    std::vector<std::size_t> stack;
    for (std::size_t i = 0; i < next.size(); ++i) {
        if (next[i].component)
            continue;
        next[i].component = i + 1;
        stack.push_back(i);
        while (!stack.empty()) {
            const auto j = stack.back();
            stack.pop_back();
            for (const auto &link : next[j].links) {
                auto &neighbor = next[link.index];
                if (!neighbor.component) {
                    neighbor.component = i + 1;
                    stack.push_back(link.index);
                }
            }
        }
    }

    // AIVolume associates up to two AI-triggerable doors (excluding
    // switches) by model center, allowing one full door height above or
    // below the slab. Keep names for the host's live lock lookup.
    for (const auto &o : objects) {
        if ((o.type != "Door" && o.type != "HingedDoor" && o.type != "RotatingDoor" && o.type != "Breakable") ||
            !o.flag("AITriggerable"))
            continue;
        const auto name = o.text("Name");
        Vec3 low, high, center;
        if (name.empty() || name.size() > 255 || readBox(o, models, low, high) != Box::Valid)
            continue;
        for (int k = 0; k < 3; ++k)
            center[k] = (low[k] + high[k]) * .5f;
        const float height = high[1] - low[1];
        for (auto &v : next) {
            if (center[0] < v.low[0] || center[0] > v.high[0] || center[2] < v.low[2] ||
                center[2] > v.high[2] || center[1] < v.low[1] - height || center[1] > v.high[1] + height)
                continue;
            for (auto &slot : v.doors)
                if (slot.empty()) {
                    slot = name;
                    break;
                }
        }
    }
    volumes.swap(next);
    return true;
}

std::size_t Navigation::containing(const Vec3 &p) const {
    if (!valid(p))
        return volumes.size();
    std::size_t best = volumes.size();
    float distance = std::numeric_limits<float>::infinity();
    for (std::size_t i = 0; i < volumes.size(); ++i) {
        const auto &v = volumes[i];
        if (p[0] < v.low[0] || p[0] > v.high[0] || p[2] < v.low[2] || p[2] > v.high[2])
            continue;
        // Prefer the nearest slab where two floors share an X/Z footprint.
        const float d = std::abs(std::clamp(p[1], v.low[1], v.high[1]) - p[1]);
        if (d <= tolerance && d < distance) {
            best = i;
            distance = d;
        }
    }
    return best;
}

bool Navigation::route(const Vec3 &from, const Vec3 &to, std::vector<Vec3> &points,
                       const DoorLocked &locked, bool *blockedByDoor) const {
    const Vec3 start = from, goal = to;
    points.clear();
    if (blockedByDoor)
        *blockedByDoor = false;
    const auto n = volumes.size(), src = containing(start), dst = containing(goal);
    if (src == n || dst == n || volumes[src].component != volumes[dst].component)
        return false;
    if (src == dst) {
        points.push_back(goal);
        return true;
    }

    // Match AIPathMgr's squared entry-to-portal costs. Resolve equal costs
    // in object order, independent of the hash order of the model table.
    using Entry = std::pair<double, std::size_t>;
    std::priority_queue<Entry, std::vector<Entry>, std::greater<Entry>> queue;
    std::vector<double> cost(n, std::numeric_limits<double>::infinity());
    std::vector<std::size_t> previous(n, n);
    std::vector<Vec3> entry(n);
    cost[src] = 0;
    entry[src] = start;
    queue.emplace(0., src);
    while (!queue.empty()) {
        auto [distance, i] = queue.top();
        queue.pop();
        if (i == dst)
            break;
        if (distance != cost[i])
            continue;
        for (const Link &link : volumes[i].links) {
            const auto j = link.index;
            const double candidate = cost[i] + distanceSquared(entry[i], link.middle);
            if (candidate < cost[j]) {
                // Check entry only. An actor already inside a locked
                // volume can move within it or leave it.
                const auto &doors = volumes[j].doors;
                if (locked && std::any_of(doors.begin(), doors.end(), [&](const std::string &name) {
                        return !name.empty() && locked(name);
                    }))
                    continue;
                cost[j] = candidate;
                previous[j] = i;
                entry[j] = link.middle;
                queue.emplace(candidate, j);
            }
        }
    }
    if (previous[dst] == n) {
        if (blockedByDoor)
            *blockedByDoor = bool(locked);
        return false;
    }

    std::vector<std::size_t> path;
    for (auto i = dst; i != src; i = previous[i])
        path.push_back(i);
    std::reverse(path.begin(), path.end());

    // A straight segment through every successive overlap stays inside the
    // convex boxes. Keep the portal center at turns and either end of stairs.
    Vec3 anchor = start;
    auto direct = [&](std::size_t first, std::size_t end, const Vec3 &target) {
        double t = 0;
        for (auto i = first; i < end; ++i) {
            const auto &v = volumes[path[i]], &u = volumes[previous[path[i]]];
            if (u.stairs || v.stairs)
                return false;
            Vec3 low{}, high{};
            for (int k : {0, 2}) {
                low[k] = std::max(u.low[k], v.low[k]);
                high[k] = std::min(u.high[k], v.high[k]);
            }
            if (!crosses(anchor, target, low, high, t))
                return false;
        }
        return true;
    };
    std::size_t first = 0;
    for (std::size_t i = 0; i < path.size(); ++i) {
        if (i == first && direct(first, path.size(), goal))
            break;
        if (i + 1 < path.size() && direct(first, i + 1, entry[path[i + 1]]))
            continue;
        Vec3 turn = entry[path[i]];
        first = i + 1;
        if ((turn[0] == anchor[0] && turn[2] == anchor[2]) ||
            (first == path.size() && turn[0] == goal[0] && turn[2] == goal[2]))
            continue;
        // Preserve the actor's standing offset on flat sections. The host
        // projects this height hint to the local floor on arrival.
        const auto &origin = volumes[src];
        turn[1] += std::clamp(start[1] - (origin.low[1] + origin.high[1]) * .5f, -tolerance, tolerance);
        points.push_back(turn);
        anchor = turn;
    }
    points.push_back(goal);
    return true;
}
} // namespace nolf
