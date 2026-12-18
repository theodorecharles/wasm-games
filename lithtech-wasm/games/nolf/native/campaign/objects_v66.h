#pragma once
#include <array>
#include <cstdint>
#include <string>
#include <vector>

namespace nolf {
using Vec3 = std::array<float, 3>;

struct Property {
    std::string name;
    uint8_t type = 0;
    uint32_t flags = 0;
    std::string bytes;
};

struct WorldObject {
    std::string type;
    std::vector<Property> properties;
    const Property *find(const std::string &name) const;
    std::string text(const std::string &name) const;
    Vec3 vector(const std::string &name) const;
    float number(const std::string &name, float fallback = 0) const;
    bool flag(const std::string &name, bool fallback = false) const;
};

// Decode the length-delimited object block between the DAT v66 header's
// object and blind-data offsets. Malformed input never replaces the caller's
// last valid world. Only positions inside the object block can be read.
bool readObjects(const std::string &dat, std::vector<WorldObject> &objects);
} // namespace nolf
