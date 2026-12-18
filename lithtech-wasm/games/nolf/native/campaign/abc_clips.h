#pragma once

#include <array>
#include <map>
#include <string>
#include <string_view>
#include <vector>

class LithRez;
namespace nolf {
struct AbcMaterial;
class AbcMotion;
struct WorldObject;

// Resolves metadata only. Explicit script animation names take precedence
// at the caller. An empty result leaves the pose decision to the caller.
class AbcClips {
  public:
    enum class Movement { Idle, Walk, Run, Swim };
    enum class Seated { Idle, Asleep, Awake };

    // The mounted archives must outlive this resolver. A new load clears
    // all prior model metadata, including cached misses.
    bool load(const LithRez &archives);
    // Supply the parsed motion for the same archive stem as material.model.
    // Only metadata is retained. Existing entries are left intact.
    void prime(const std::string &path, const AbcMotion &motion) const;
    std::string resolve(const WorldObject &object, Movement movement) const;
    std::string resolve(const AbcMaterial &material, Movement movement) const;

    // Only seated humans in Idle or Drowsy. Callers own Drowsy state
    // changes. Standing Drowsy has no generic authored animation.
    std::string resolveSeated(const AbcMaterial &material, Seated state) const;

    // Use only while the actor is in Talk. The caller tracks seated pose
    // and whether this actor is currently speaking. A listener uses Silent.
    std::string resolveTalk(const AbcMaterial &material, std::string_view mood, bool seated,
                            bool speaking) const;
    // An empty transition selects the destination pose immediately. Play
    // a resolved transition exactly once before looping the destination.
    std::string resolvePostureTransition(const AbcMaterial &material, bool fromSeated, bool toSeated,
                                         bool swimming) const;

  private:
    struct Metadata {
        std::size_t nodes = 0;
        std::string rest;
        std::map<std::string, std::string> names;
        std::vector<std::string> children;
    };
    void collectMetadata(Metadata &result, const AbcMotion &motion) const;
    std::string resolveSlot(const AbcMaterial &material, std::size_t slot) const;
    const Metadata *metadata(const std::string &path) const;

    const LithRez *source = nullptr;
    std::map<std::string, unsigned> types;
    // Movement, 2 x 7 Talk states, 2 posture transitions and 3 seated poses.
    std::array<std::string, 23> human{};
    mutable std::map<std::string, Metadata> cache;
};
} // namespace nolf
