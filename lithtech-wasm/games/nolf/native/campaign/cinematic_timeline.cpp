// Single-player port of the owner's NOLF/ObjectDLL/CinematicTrigger.cpp
// (Monolith Productions, 1999-2000). Object handles become named events.
#include "cinematic_timeline.h"
#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstring>
#include <string_view>
#include <strings.h>
#include <utility>

namespace nolf {
namespace {
constexpr uint8_t maxSlots = 20;
static_assert(sizeof(float) == 4, "LT2 timestamps are 32-bit floats");
using Args = std::vector<std::string>;

// LT2 ConParse: semicolons and control bytes separate statements, '%' escapes
// one byte, and nested parentheses or quotes group arguments. Keep empty
// statements so the numbered decision and reply lists stay aligned.
Args nextCommand(std::string_view &text) {
    Args args;
    std::string token;
    int depth = 0;
    while (!text.empty()) {
        unsigned char c = text.front();
        text.remove_prefix(1);
        if (c == ';' || c < 32 || c == 127)
            break;
        if (c == '%') {
            if (text.empty())
                break;
            c = text.front();
            text.remove_prefix(1);
        } else if (c == '(' || (c == '"' && !depth)) {
            if (++depth == 1)
                continue;
        } else if ((c == ')' && --depth <= 0) || c == '"' || (c == ' ' && !depth)) {
            depth = 0;
            if (!token.empty()) {
                args.push_back(std::move(token));
                token.clear();
                if (args.size() == 30) {
                    text = {};
                    break;
                }
            }
            continue;
        }
        if (token.size() < 255)
            token += static_cast<char>(c);
    }
    if (!token.empty())
        args.push_back(std::move(token));
    return args;
}

Args option(std::string_view text, unsigned index) {
    Args args;
    for (unsigned i = 0; i < index; ++i)
        args = nextCommand(text);
    return args;
}

uint32_t number(const std::string &text) {
    uint32_t value = 0;
    std::from_chars(text.data(), text.data() + text.size(), value);
    return value;
}

// Keep the same one-based statement slots as preview/dialogue.mjs, including
// empty entries. A malformed list with no selectable ID must not block a line.
bool hasDecision(std::string_view text) {
    for (unsigned slot = 1; !text.empty() && slot <= 255; ++slot) {
        const auto args = nextCommand(text);
        if (!args.empty() && number(args.front()))
            return true;
    }
    return false;
}

uint32_t fingerprint(std::string_view bytes, uint32_t hash = 2166136261u) {
    for (unsigned char c : bytes)
        hash = (hash ^ c) * 16777619u;
    return hash;
}
} // namespace

bool CinematicTimeline::load(const WorldObject &object, uint32_t ordinal) {
    if (!ordinal || strcasecmp(object.type.c_str(), "CinematicTrigger"))
        return false;
    *this = CinematicTimeline{};
    source = object;
    const auto id = std::to_string(ordinal);
    const auto prefix = source.text("Name") + "_";
    if (source.flag("CreateCamera"))
        camera = prefix + "CAM" + id;
    if (source.flag("CreateKeyFramer"))
        keyFramer = prefix + "KF" + id;
    identity = fingerprint(id);
    auto hashField = [&](const std::string &bytes) {
        identity = fingerprint(bytes, (identity ^ static_cast<uint32_t>(bytes.size())) * 16777619u);
    };
    for (const auto &p : source.properties) {
        hashField(p.name);
        identity = (identity ^ p.type) * 16777619u;
        identity = (identity ^ p.flags) * 16777619u;
        hashField(p.bytes);
    }
    if (source.flag("StartOn"))
        start();
    return true;
}

void CinematicTimeline::message(const std::string &target, const std::string &payload) {
    if (!target.empty() && !payload.empty())
        events.push_back({CinematicEvent::Message, target, payload});
}

void CinematicTimeline::trigger(const std::string &prefix, const std::string &suffix) {
    message(source.text(prefix + "Target" + suffix), source.text(prefix + "Msg" + suffix));
}

void CinematicTimeline::cameraCommand(const std::string &command) {
    if (camera.empty())
        return;
    message(camera, command);
    if (!strcasecmp(command.c_str(), "ON")) {
        state.cameraLive = true;
        state.cameraTime = std::max(0.f, source.number("ActiveTime"));
    } else if (!strcasecmp(command.c_str(), "OFF")) {
        state.cameraLive = false;
        state.cameraTime = 0;
    }
}

void CinematicTimeline::start() {
    stopSpeech();
    state = {};
    if (source.flag("RemoveBadAI"))
        events.push_back({CinematicEvent::RemoveBadAI, source.text("Name"), {}});
    cameraCommand("ON");
    message(keyFramer, "ON");
    schedule();
}

void CinematicTimeline::stopSpeech() {
    if (auto line = currentDialogue())
        events.push_back({CinematicEvent::StopDialogue, line->target, line->payload});
}

void CinematicTimeline::stop() {
    if (!active())
        return;
    stopSpeech();
    trigger("CleanUpTrigger");
    const bool leave = !camera.empty() && source.flag("LeaveCameraOnWhenDone");
    if (!leave)
        cameraCommand("OFF");
    message(keyFramer, "OFF");
    state = {};
    state.consumed = source.flag("OneTimeOnly", true) && !leave;
}

bool CinematicTimeline::send(const std::string &input) {
    if (source.type.empty())
        return false;
    bool handled = false;
    std::string_view text(input);
    while (!text.empty() && !state.consumed) {
        auto args = nextCommand(text);
        if (args.empty())
            continue;
        auto is = [&](const char *cmd) { return !strcasecmp(args.front().c_str(), cmd); };
        if (is("ON"))
            start();
        else if (is("OFF") || (is("SKIP") && source.flag("CanSkip", true)))
            stop();
        else if (args.size() > 1 &&
                 ((is("CAMERA") && !camera.empty()) || (is("KEYFRAMER") && !keyFramer.empty()))) {
            std::string command = args[1];
            for (size_t i = 2; i < args.size(); ++i)
                command += " " + args[i];
            if (is("CAMERA"))
                cameraCommand(command);
            else {
                if (!strcasecmp(command.c_str(), "ON"))
                    state.keyDone = false;
                message(keyFramer, command);
            }
        } else
            continue;
        handled = true;
    }
    return handled;
}

bool CinematicTimeline::waitingForDialogue() const {
    return state.phase == Line || state.phase == Decision || state.phase == Reply;
}

std::optional<CinematicEvent> CinematicTimeline::currentDialogue() const {
    return speech(state);
}

std::optional<CinematicEvent> CinematicTimeline::speech(const State &s) const {
    const auto suffix = std::to_string(s.slot);
    CinematicEvent line{CinematicEvent::Dialogue, {}, {}};
    line.slot = s.slot;
    if (s.phase == Line) {
        line.payload = source.text("Dialogue" + suffix);
        line.target = source.text("WhoPlaysDialogue" + suffix);
        line.decisions = source.text("Decisions" + suffix);
    } else if (s.phase == Decision) {
        const auto who = option(source.text("WhoPlaysDecisions" + suffix), s.choice);
        line.target = who.empty() ? "Player" : who.front();
        line.payload = std::to_string(s.decisionID);
        return line; // FindWhoPlaysDecision uses the full parsed actor name.
    } else if (s.phase == Reply) {
        const auto reply = option(source.text("Replies" + suffix), s.choice);
        if (reply.size() < 2 || reply[0] == "Cinematic")
            return {};
        line.target = reply[0];
        line.payload = reply[1];
        if (reply.size() == 3)
            line.mood = static_cast<uint8_t>(number(reply[2]));
    } else
        return {};
    if (auto space = line.target.find(' '); space != std::string::npos) {
        line.overrideName = line.target.substr(space + 1);
        line.target.resize(space);
    }
    if (line.payload.empty() || line.target.empty())
        return {};
    return line;
}

void CinematicTimeline::schedule() {
    state.phase = Delay;
    state.choice = 0;
    state.decisionID = 0;
    state.delay = std::max(0.f, source.number("Delay" + std::to_string(state.slot)));
}

void CinematicTimeline::complete() {
    state.phase = Done;
    state.delay = 0;
    state.choice = 0;
    state.decisionID = 0;
    trigger("DialogueDoneTrigger");
    if (keyFramer.empty() ? camera.empty() : state.keyDone)
        stop();
}

void CinematicTimeline::updateDialogue(float seconds) {
    if (state.phase != Delay)
        return;
    const auto suffix = std::to_string(state.slot);
    if (source.text("Dialogue" + suffix).empty()) {
        complete();
        return;
    }
    state.delay = std::max(0.f, state.delay - seconds);
    if (state.delay > 0)
        return;
    trigger("StartDialogueTrigger", suffix);
    if (state.slot == 1)
        trigger("DialogueStartTrigger");
    state.phase = Line;
    if (auto line = currentDialogue())
        events.push_back(std::move(*line));
    else
        complete();
}

bool CinematicTimeline::tick(float seconds) {
    if (source.type.empty() || !std::isfinite(seconds) || seconds < 0)
        return false;
    if (!active())
        return true;
    updateDialogue(seconds);
    // Camera::Update expires strictly after the configured positive duration.
    if (active() && !camera.empty()) {
        if (!state.cameraLive || (source.number("ActiveTime") > 0 && seconds > state.cameraTime))
            return cameraFinished();
        state.cameraTime = std::max(0.f, state.cameraTime - seconds);
    }
    return true;
}

bool CinematicTimeline::cameraFinished() {
    if (!active() || camera.empty())
        return false;
    stop();
    return true;
}

bool CinematicTimeline::keyFramerFinished() {
    if (!active() || keyFramer.empty() || state.keyDone)
        return false;
    state.keyDone = true;
    if (state.phase == Done)
        stop();
    return true;
}

void CinematicTimeline::replyTrigger() {
    const auto suffix = std::to_string(state.slot);
    const auto target = option(source.text("RepliesTriggerTarget" + suffix), state.choice);
    const auto msg = option(source.text("RepliesTriggerMsg" + suffix), state.choice);
    if (!target.empty() && !msg.empty())
        message(target.front(), msg.front());
}

bool CinematicTimeline::dialogueFinished(uint8_t decision, uint32_t decisionID) {
    if (!waitingForDialogue())
        return false;
    const auto suffix = std::to_string(state.slot);
    // Finishing a prompt's voice alone is Scene::dialogueAudioEnded. Taking
    // the ordinary line path here would discard the pending reply trigger.
    if ((!decision && decisionID) ||
        (!decision && state.phase == Line && hasDecision(source.text("Decisions" + suffix))))
        return false;
    if (decision) {
        const auto selected = option(source.text("Decisions" + suffix), decision);
        if (state.phase != Line || selected.empty())
            return false;
        const auto authored = number(selected.front());
        if (authored && decisionID && decisionID != authored)
            return false;
        if (!decisionID)
            decisionID = authored;
        if (!decisionID)
            return false;
        stopSpeech();
        state.choice = decision;
        state.decisionID = decisionID;
        state.phase = Decision;
        events.push_back(*currentDialogue());
    } else if (state.phase == Decision) {
        const auto replies = source.text("Replies" + suffix);
        const auto reply = option(replies, state.choice);
        if (reply.size() >= 2 && reply[0] == "Cinematic") {
            message(reply[1], "ON");
            complete();
        } else if (reply.size() < 2) {
            if (!replies.empty() && (reply.empty() || !strcasecmp(reply[0].c_str(), "NONE")))
                replyTrigger();
            complete();
        } else {
            state.phase = Reply;
            if (auto line = currentDialogue())
                events.push_back(std::move(*line));
            else
                complete();
        }
    } else {
        if (state.phase == Reply)
            replyTrigger();
        if (state.slot == maxSlots)
            complete();
        else {
            ++state.slot;
            schedule();
            updateDialogue(0);
        }
    }
    return true;
}

std::vector<CinematicEvent> CinematicTimeline::drain() {
    return std::exchange(events, {});
}

// Like the campaign runtime, use fixed-width fields on the native/wasm
// little-endian hosts. No object addresses, padding or absolute clock times.
std::string CinematicTimeline::save() const {
    if (source.type.empty())
        return {};
    std::string data = "CT01";
    auto put = [&](auto value) { data.append(reinterpret_cast<const char *>(&value), sizeof(value)); };
    put(identity);
    put(state.phase);
    put(state.slot);
    put(state.choice);
    put(static_cast<uint8_t>(state.consumed | (state.cameraLive << 1) | (state.keyDone << 2)));
    put(state.decisionID);
    put(state.delay);
    put(state.cameraTime);
    put(fingerprint(data));
    return data;
}

bool CinematicTimeline::restore(const std::string &data) {
    if (source.type.empty() || data.size() != 28 || data.compare(0, 4, "CT01"))
        return false;
    size_t cursor = 4;
    auto get = [&](auto &value) {
        std::memcpy(&value, data.data() + cursor, sizeof(value));
        cursor += sizeof(value);
    };
    uint32_t id, checksum;
    uint8_t flags;
    State next;
    get(id);
    get(next.phase);
    get(next.slot);
    get(next.choice);
    get(flags);
    get(next.decisionID);
    get(next.delay);
    get(next.cameraTime);
    get(checksum);
    if (id != identity || checksum != fingerprint(std::string_view(data).substr(0, data.size() - 4)) ||
        flags > 7 || next.phase > Done || !next.slot || next.slot > maxSlots)
        return false;
    next.consumed = flags & 1;
    next.cameraLive = flags & 2;
    next.keyDone = flags & 4;
    const auto slot = std::to_string(next.slot);
    const bool choice = next.phase == Decision || next.phase == Reply;
    if ((next.consumed && next.phase != Off) || (camera.empty() && next.cameraLive) ||
        (keyFramer.empty() && next.keyDone) || !std::isfinite(next.delay) || next.delay < 0 ||
        next.delay > std::max(0.f, source.number("Delay" + slot)) || (next.phase != Delay && next.delay) ||
        !std::isfinite(next.cameraTime) || next.cameraTime < 0 ||
        next.cameraTime > std::max(0.f, source.number("ActiveTime")) || (choice != (next.choice != 0)) ||
        (choice != (next.decisionID != 0)) ||
        (choice && option(source.text("Decisions" + slot), next.choice).empty()) ||
        ((next.phase == Line || choice) && !speech(next)))
        return false;
    state = next;
    events.clear();
    return true;
}

} // namespace nolf
