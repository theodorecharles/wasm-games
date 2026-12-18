#pragma once
#include "objects_v66.h"
#include <optional>

namespace nolf {

struct CinematicEvent {
    enum Kind { Message, Dialogue, StopDialogue, RemoveBadAI } kind;
    std::string target;
    std::string payload;
    // Dialogue requests carry a speaker name, the original ID/path and, if
    // present, the SDK's decision list. Only decisions open a dialogue window.
    std::string overrideName{}, decisions{};
    uint8_t mood = 0, slot = 0;
};

// One owner-authored CinematicTrigger. The host routes named messages and
// reports actual speaker / keyframer completion. Time alone never ends a line.
class CinematicTimeline {
  public:
    // Ordinal counts all CinematicTrigger records in DAT order, starting at 1.
    // StartOn emits child ON messages now, with dialogue beginning on tick().
    bool load(const WorldObject &object, uint32_t ordinal = 1);
    bool send(const std::string &message);
    bool tick(float seconds);
    // A choice is 1-based. An omitted decisionID uses the authored numeric ID.
    // A completed line immediately starts the next line if its delay is zero.
    bool dialogueFinished(uint8_t decision = 0, uint32_t decisionID = 0);
    bool cameraFinished();
    bool keyFramerFinished();
    bool active() const { return state.phase != Off; }
    bool canSkipCamera() const { return active() && !camera.empty() && source.flag("CanSkip", true); }
    bool waitingForDialogue() const;
    std::optional<CinematicEvent> currentDialogue() const;
    std::vector<CinematicEvent> drain();

    // Checkpoint the timeline after draining events. Restore on the same
    // trigger and ordinal, then use currentDialogue() to resume a pending line.
    std::string save() const;
    bool restore(const std::string &data);

  private:
    enum Phase : uint8_t { Off, Delay, Line, Decision, Reply, Done };
    struct State {
        Phase phase = Off;
        uint8_t slot = 1;
        uint8_t choice = 0;
        uint32_t decisionID = 0;
        float delay = 0, cameraTime = 0;
        bool cameraLive = false, keyDone = false, consumed = false;
    } state;

    WorldObject source;
    std::string camera, keyFramer;
    uint32_t identity = 0;
    std::vector<CinematicEvent> events;
    void message(const std::string &target, const std::string &payload);
    void trigger(const std::string &prefix, const std::string &suffix = {});
    void cameraCommand(const std::string &command);
    void start();
    void stop();
    void stopSpeech();
    void schedule();
    void updateDialogue(float seconds);
    void complete();
    void replyTrigger();
    std::optional<CinematicEvent> speech(const State &s) const;
};
} // namespace nolf
