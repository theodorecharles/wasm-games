#pragma once
#include "objects_v66.h"
#include <functional>
#include <map>
#include <set>

namespace nolf {

// Timing only. The caller handles the script's FIRST/NEXT chain and chooses
// the next state when tick() reports completion. Zero duration means that an
// explicit finish() is needed. A one-key record completes on its first tick.
class ActorAnimation {
  public:
    static constexpr uint32_t immediate = UINT32_MAX;
    bool start(const std::string &name, bool loop, uint32_t durationMs = 0);
    // A wrapped loop starts its next key scan on the following update.
    // Supply the first validated message time when the clip has any.
    bool tick(float seconds, uint32_t firstMessageMs = immediate);
    bool pendingKeys() const { return pending; }
    bool finish();
    void stop();
    bool active() const { return !clip.empty(); }
    bool looping() const { return repeat; }
    const std::string &name() const { return clip; }
    uint32_t durationMs() const { return duration; }
    double elapsedMs() const { return elapsed; }
    std::string save() const;
    bool restore(const std::string &bytes);

  private:
    std::string clip;
    uint32_t duration = 0;
    double elapsed = 0;
    bool repeat = false, pending = false;
};

struct AnimationMessage {
    uint32_t ms = 0;
    std::string payload; // A validated timeline MSG with the model's CMD prefix removed.
};

// Paths are relative to the supplied REZ without the ABC extension. The
// callback must remain valid until the next load or catalog destruction.
class ActorAnimationCatalog {
  public:
    using ReadModel = std::function<bool(const std::string &, std::string &)>;
    bool load(const std::vector<WorldObject> &objects, const ReadModel &reader);
    // Returns milliseconds, ActorAnimation::immediate for a single key or
    // zero for an unresolved actor, unsupported file or missing clip.
    uint32_t durationMs(const std::string &actor, const std::string &clip) const;
    float halfHeight(const std::string &actor, const std::string &clip) const;

    // Returns a copy in authored order. Only exact camera and dialogue
    // messages with a matching recipient in the loaded scene are retained.
    std::vector<AnimationMessage> messageKeys(const std::string &actor, const std::string &clip) const;

  private:
    struct Clip {
        uint32_t duration = 0;
        std::vector<AnimationMessage> messages;
    };
    struct Metadata {
        std::map<std::string, Clip> clips;
        std::map<std::string, float> heights;
        float firstHeight = 0;
        std::vector<std::string> children;
    };
    bool parse(const std::string &bytes, Metadata &metadata) const;
    const Metadata *metadataFor(const std::string &path) const;
    const Clip *resolveClip(const std::string &actor, const std::string &clip) const;
    std::set<std::string> timelineMessages;
    ReadModel read;
    std::map<std::string, std::string> models;
    mutable std::map<std::string, Metadata> cache;
};

} // namespace nolf
