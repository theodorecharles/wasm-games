#pragma once
#include "runtime.h"

namespace nolf {
// SoundFX recipients use authored object names for messages. An individual
// voice has a separate stable target when several recipients share a name.
class SoundFX {
  public:
    // The optional archive supplies WAV index entries and filter metadata
    // only at load time. Missing files retain
    // their switch and suffix in saves, but never consume a mixer voice.
    bool load(const std::vector<WorldObject> &objects, const LithRez *archives = nullptr);
    bool send(const std::string &target, const std::string &message);
    // Keyframers target the SoundFX object itself. A moving voice keeps its
    // playback cursor while following that object's world position.
    void transform(const Event &event);
    void setListener(const Vec3 &position);
    void finished(const std::string &target);
    std::vector<Event> drain();
    std::vector<Event> current() const;
    std::string save() const;
    bool restore(const std::string &data);

  private:
    struct Emitter {
        std::string name, target, path, filter;
        Vec3 origin{}, position{};
        float radius = 0, innerRadius = 0, volume = 100, pitchShift = 1;
        float cutoffHz = 0, reverbTimeMs = 0, reverbMix = 0;
        uint8_t priority = 0;
        bool attached = false;
        bool ambient = true, loop = false, available = true, enabled = false, playing = false;
        Event cue(Event::Kind kind) const;
    };
    void reconcile();
    std::vector<Emitter> emitters;
    std::vector<Event> events;
    Vec3 listener{};
    uint32_t identity = 0;
    bool loaded = false;
};
} // namespace nolf
