#pragma once
#include "objects_v66.h"
#include <memory>
#include <string>
#include <vector>

struct WorldV66;
class LithRez;
namespace nolf {
struct ActorPose;
class Intelligence;
// Commands for object classes with no bound receiver remain explicit events.
// A consumer can bind rendering, audio and actor logic without treating an
// unhandled message as a successful simulation step.
struct Event {
    enum Kind {
        Message,
        Sound,
        Objective,
        Exit,
        Start,
        Diagnostic,
        Transmission,
        MissionText,
        MissionFailed,
        Fade,
        Credits,
        Popup,
        PopupScaleFx,
        Dialogue,
        StopDialogue,
        Transform,
        StartSound,
        StopSound,
        MoveSound
    } kind;
    std::string target;
    std::string payload;
    Vec3 position{};
    float amount = 0;
    std::string owner{}, choices{}, overrideName{};
    std::array<float, 4> rotation{0, 0, 0, 1};
    uint8_t slot = 0, mood = 0;
    bool push = false, teleport = false;
    float innerRadius = 0, volume = 100, pitchShift = 1;
    bool ambient = false;
    bool playAttached = false;
    bool voiced = false;
    uint8_t priority = 0;
    std::string soundFilter{};
    float cutoffHz = 0, reverbTimeMs = 0, reverbMix = 0;
};

class Campaign {
  public:
    Campaign();
    ~Campaign();
    Campaign(const Campaign &) = delete;
    Campaign &operator=(const Campaign &) = delete;
    bool load(const std::string &dat, const std::vector<uint32_t> &initialObjectives,
              const std::vector<uint32_t> &completedObjectives = {}, const std::string &attributes = {},
              const LithRez *archives = nullptr);
    bool start();
    bool bindStaticWorld(const std::string &dat);
    bool walk(float dx, float dz);
    bool grounded() const;
    bool swimming() const;
    bool swim(float dx, float dy, float dz);
    bool activate(Vec3 direction);
    enum class Interaction { None, Actor, Document, Door, Switch, Locked };
    Interaction interaction(Vec3 direction) const;
    const Intelligence &documents() const;
    unsigned creditMode() const;
    float creditElapsed() const;
    float elapsed() const;
    bool canSkipCamera() const;
    bool moverPosition(const std::string &name, Vec3 &position) const;
    size_t moverCount() const;
    bool actorPosition(const std::string &name, Vec3 &position) const;
    bool actorPose(size_t index, ActorPose &out) const;
    std::string actorAnimation(const std::string &name) const;
    std::vector<Event> currentSounds() const;
    void soundFinished(const std::string &target);
    bool dialogueFinished(const std::string &name, uint8_t choice = 0, uint32_t decision = 0);
    bool dialogueAudioEnded(const std::string &name, uint8_t slot);
    std::vector<Event> currentDialogue() const;
    Vec3 eye() const;
    Vec3 cameraPosition() const;
    const WorldV66 &world() const;
    float yaw() const;
    float pitch() const;
    float roll() const;
    bool cameraActive() const;
    const std::string &musicSegment() const;
    int musicIntensity() const;
    int musicVolume() const;
    uint32_t musicGeneration() const;
    bool musicEnded(uint32_t generation);
    bool musicLocked() const;
    void look(float yaw, float pitch);
    void setLook(float yaw, float pitch);
    bool tick(float seconds);
    bool send(const std::string &target, const std::string &message);
    void touch(const Vec3 &center, const Vec3 &halfExtent);
    std::vector<Event> drain();
    std::vector<uint32_t> objectives(bool completed = false) const;
    bool exitRequested() const;
    bool failed() const;
    float fadeSeconds() const;
    float fadeRemaining() const;
    Vec3 spawn() const;
    std::string save() const;
    bool restore(const std::string &data);

  private:
    struct State;
    std::unique_ptr<State> state;
};
} // namespace nolf
