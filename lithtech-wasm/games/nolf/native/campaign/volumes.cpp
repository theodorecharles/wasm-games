#include "volumes.h"
#include "movers.h"
#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstring>
#include <limits>

namespace nolf {
bool Volumes::load(const std::vector<WorldObject> &objects, const std::string &dat) {
    // Water Pos is an editor pivot. Use the same verified box geometry and
    // name matching as Movers::canSwim, never an arbitrary model's bounds.
    WorldBounds bounds;
    if (!worldWaterBounds(dat, bounds))
        return false;
    std::vector<Box> next;
    std::array<double, 3> magnitude{};
    for (const auto &object : objects) {
        if (object.type != "Water" || object.flag("Hidden"))
            continue;
        auto name = object.text("Name");
        for (auto &ch : name)
            ch = char(std::tolower(static_cast<unsigned char>(ch)));
        auto it = bounds.find(name);
        if (it == bounds.end())
            continue;

        Box box{it->second.first, it->second.second, {}};
        // VolumeBrush defaults a missing Current to zero. Reject malformed
        // stored vectors instead of silently turning a current into still water.
        if (const auto *p = object.find("Current")) {
            if (p->type != 1 || p->bytes.size() != 3 * sizeof(float))
                return false;
            std::memcpy(box.current.data(), p->bytes.data(), 3 * sizeof(float));
        }
        for (int i = 0; i < 3; ++i) {
            if (!(box.low[i] < box.high[i]) || !std::isfinite(box.current[i]))
                return false;
            magnitude[i] += std::abs(double(box.current[i]));
            if (magnitude[i] > std::numeric_limits<float>::max())
                return false;
        }
        next.push_back(box);
        bounds.erase(it); // A duplicate name must not count the same brush twice.
    }
    water_.swap(next);
    return true;
}

VolumeSample Volumes::sample(Vec3 point) const {
    VolumeSample out;
    for (const auto &box : water_) {
        bool inside = true;
        for (int i = 0; i < 3; ++i)
            inside = inside && point[i] >= box.low[i] && point[i] <= box.high[i];
        if (!inside)
            continue;
        out.bottom = out.water ? std::min(out.bottom, box.low[1]) : box.low[1];
        out.surface = out.water ? std::max(out.surface, box.high[1]) : box.high[1];
        out.water = true;
        // CMoveMgr::UpdateContainerMotion adds the current of each active
        // container. The movement integrator applies the time step once.
        for (int i = 0; i < 3; ++i)
            out.current[i] += box.current[i];
    }
    return out;
}
} // namespace nolf
