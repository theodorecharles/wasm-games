#include "actor_activation.h"
#include "objects_v66.h"
#include <string_view>
#include <utility>

namespace nolf {
namespace {
constexpr size_t maxCommand = 4096;

bool readSlot(const WorldObject &object, const char *name, std::string &text) {
    const Property *property = object.find(name);
    if (!property)
        return true;
    if (property->type != 0 || property->bytes.size() < 2 || property->bytes.size() > maxCommand + 2)
        return false;
    const auto *data = reinterpret_cast<const unsigned char *>(property->bytes.data());
    const size_t length = data[0] | (data[1] << 8);
    if (length + 2 != property->bytes.size())
        return false;
    text.assign(property->bytes, 2, length);
    return text.find('\0') == std::string::npos;
}

std::string_view word(std::string_view &line) {
    constexpr auto space = " \t\r\n";
    auto start = line.find_first_not_of(space);
    if (start == line.npos)
        return {};
    line.remove_prefix(start);
    auto end = line.find_first_of(space);
    auto result = line.substr(0, end);
    line.remove_prefix(result.size());
    return result;
}
} // namespace

bool ActorActivation::load(const WorldObject &object) {
    ActorActivation next;
    if (!readSlot(object, "ActivateOn", next.on) || !readSlot(object, "ActivateOff", next.off))
        return false;
    next.bits = (next.on.empty() ? 0 : On) | (next.off.empty() ? 0 : Off);
    *this = std::move(next);
    return true;
}

bool ActorActivation::configure(const std::string &singleCommand) {
    if (singleCommand.size() > maxCommand || singleCommand.find_first_of(";\0", 0, 2) != std::string::npos)
        return false;
    std::string upper(singleCommand);
    for (char &c : upper)
        if (c >= 'a' && c <= 'z')
            c -= 'a' - 'A';
    std::string_view line(upper);
    const auto verb = word(line);
    const auto arg = word(line);
    if (!word(line).empty())
        return false;

    if (verb == "PRESERVEACTIVATECMDS" && arg.empty())
        bits |= Preserve;
    else if (verb == "ALWAYSACTIVATE" && !arg.empty()) {
        // AIUtils::IsTrueChar examines only the first character.
        if (arg.front() == 'T' || arg.front() == 'Y' || arg.front() == '1')
            bits |= Always;
        else
            bits &= ~Always;
    } else if (verb == "DELCMD" && arg == "ACTIVATEON")
        bits &= ~On;
    else if (verb == "DELCMD" && arg == "ACTIVATEOFF")
        bits &= ~Off;
    else
        return false;
    return true;
}

bool ActorActivation::enabled(bool stateAllows) const {
    return (bits & (On | Off)) && (stateAllows || (bits & Always));
}

bool ActorActivation::activate(std::string &out, bool stateAllows) {
    out.clear();
    if (!enabled(stateAllows))
        return false;
    // CAI::HandleTrigger toggles before testing the chosen command handle.
    bits ^= Activated;
    const auto side = (bits & Activated) ? On : Off;
    if (bits & side) {
        out = side == On ? on : off;
        if (!(bits & Preserve))
            bits &= ~side;
    }
    return true;
}

bool ActorActivation::restore(uint8_t flags) {
    if ((flags & ~(On | Off | Activated | Always | Preserve)) ||
        ((flags & On) && on.empty()) || ((flags & Off) && off.empty()))
        return false;
    bits = flags;
    return true;
}
} // namespace nolf
