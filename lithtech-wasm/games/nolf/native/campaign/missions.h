#pragma once
#include <cstdint>
#include <string>
#include <vector>

namespace nolf {
struct Mission {
    unsigned id = 0;
    std::vector<uint32_t> objectives;
    std::vector<std::string> levels;
    // Resolve through the loaded CRES table. Resource IDs do not follow campaign order.
    uint32_t nameId = 0;
    uint32_t descriptionId = 0;
    uint32_t briefingId = 0;
    bool allowAwards = false;
    // The first world follows the TnnSnn transition/training naming convention.
    bool isTransition = false;
};
// A catalogue of authored world routes. The caller supplies the contents of
// ATTRIBUTES/MISSIONS.TXT from the owner's mounted REZ files.
bool readMissions(const std::string &text, std::vector<Mission> &missions);
} // namespace nolf
