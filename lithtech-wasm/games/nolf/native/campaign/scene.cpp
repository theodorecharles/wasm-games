#include "scene.h"
#include "../lith_rez.h"
#include <cstring>
#include <strings.h>
#include <utility>

namespace nolf {
namespace {
bool same(const std::string &a, const std::string &b) { return !strcasecmp(a.c_str(), b.c_str()); }
Event speech(const CinematicEvent &source, const std::string &clip) {
    Event e{source.kind == CinematicEvent::Dialogue ? Event::Dialogue : Event::StopDialogue, source.target,
            source.payload};
    e.owner = clip;
    e.choices = source.decisions;
    e.overrideName = source.overrideName;
    e.slot = source.slot;
    e.mood = source.mood;
    return e;
}
} // namespace
bool Scene::load(const std::vector<WorldObject> &objects, const std::string &attributes,
                 const std::string &dat, const LithRez *archives) {
    ActorAnimationCatalog::ReadModel reader;
    if (archives)
        reader = [archives](const std::string &name, std::string &bytes) {
            return archives->read_path(name.c_str(), "ABC", &bytes);
        };
    if (!actors.load(objects, attributes, reader) || !tracks.load(objects) || !navigation.load(objects, dat))
        return false;
    if (!counters.load(objects) || !intel.load(objects, archives))
        return false;
    initialIntel = intel;
    initialCounters = counters;
    actors.setDynamicPath(
        [this](const Vec3 &from, const Vec3 &to, std::vector<Vec3> &waypoints, bool &blocked) {
            // Retain explicit script movement outside the authored graph. Two
            // known but disconnected rooms must never produce a shortcut.
            if (!navigation.contains(from) || !navigation.contains(to)) {
                waypoints.assign(1, to);
                return true;
            }
            return navigation.route(from, to, waypoints, locked, &blocked);
        });
    tracks.setTargetLookup([this](const std::string &name, Vec3 &pos) { return actors.position(name, pos); });
    clips.clear();
    for (const auto &o : objects)
        if (o.type == "CinematicTrigger") {
            auto name = o.text("Name");
            auto ordinal = clips.size() + 1;
            Clip clip{name, name + "_KF" + std::to_string(ordinal), {}};
            clip.blocksPlayer = o.flag("CreateCamera") && !o.flag("AllowPlayerMovement");
            if (!clip.timeline.load(o, ordinal))
                return false;
            clips.emplace_back(std::move(clip));
        }
    return true;
}
void Scene::placeDocuments(const Intelligence::FloorHit &hit) {
    intel.placeOnFloor(hit);
    initialIntel = intel;
}
Campaign::Interaction Scene::interaction(const Vec3 &eye, const Vec3 &direction, float reach,
                                         float &distance) const {
    distance = actors.distance(eye, direction, reach);
    const float page = intel.distance(eye, direction, distance);
    if (page < distance) {
        distance = page;
        return Campaign::Interaction::Document;
    }
    return distance < reach ? Campaign::Interaction::Actor : Campaign::Interaction::None;
}
bool Scene::activate(const Vec3 &eye, const Vec3 &direction, float reach) {
    float distance;
    switch (interaction(eye, direction, reach, distance)) {
    case Campaign::Interaction::Document:
        return intel.activate(eye, direction, reach);
    case Campaign::Interaction::Actor:
        return actors.activate(eye, direction, reach);
    default:
        return false;
    }
}
bool Scene::send(const std::string &target, const std::string &message) {
    bool found = tracks.send(target, message);
    if (intel.send(target, message))
        found = true;
    if (counters.send(target, message))
        found = true;
    if (actors.send(target, message))
        found = true;
    for (auto &c : clips)
        if (same(target, c.name) && c.timeline.send(message))
            found = true;
    return found;
}
bool Scene::tick(float seconds) {
    if (!tracks.tick(seconds) || !actors.tick(seconds))
        return false;
    for (auto &c : clips)
        if (!c.timeline.tick(seconds))
            return false;
    return true;
}
bool Scene::movementBlocked() const {
    for (const auto &c : clips)
        if (c.blocksPlayer && c.timeline.active())
            return true;
    return false;
}
bool Scene::canSkipCamera() const {
    for (const auto &c : clips)
        if (c.timeline.canSkipCamera())
            return true;
    return false;
}
bool Scene::skipCamera() {
    // CPlayerObj::PlayingCinematic sends SKIP only to camera-bearing
    // CinematicTriggers. Their authored cleanup owns subsequent messages.
    // Defer dispatch until all current clips have received the request.
    bool skipped = false;
    for (auto &c : clips)
        if (c.timeline.canSkipCamera() && c.timeline.send("SKIP"))
            skipped = true;
    return skipped;
}
bool Scene::dialogueFinished(const std::string &name, uint8_t choice, uint32_t decision) {
    for (auto &c : clips)
        if (same(c.name, name) && c.timeline.dialogueFinished(choice, decision)) {
            c.voiced = false;
            syncSpeakers();
            return true;
        }
    return false;
}
void Scene::syncSpeakers() {
    std::vector<std::string> names;
    for (const auto &c : clips) {
        if (c.voiced)
            continue;
        if (auto line = c.timeline.currentDialogue())
            names.push_back(line->target);
    }
    actors.setSpeakers(names);
}
bool Scene::dialogueAudioEnded(const std::string &name, uint8_t slot) {
    for (auto &c : clips) {
        if (c.voiced || !same(c.name, name))
            continue;
        const auto line = c.timeline.currentDialogue();
        if (!line || line->slot != slot || line->decisions.empty())
            continue;
        c.voiced = true;
        syncSpeakers();
        return true;
    }
    return false;
}
std::vector<Event> Scene::currentDialogue() const {
    std::vector<Event> lines;
    for (const auto &c : clips)
        if (auto e = c.timeline.currentDialogue()) {
            lines.emplace_back(speech(*e, c.name));
            lines.back().voiced = c.voiced;
        }
    return lines;
}
std::vector<Event> Scene::drain() {
    auto out = actors.drain();
    for (auto &event : intel.drain())
        out.emplace_back(std::move(event));
    for (auto &command : counters.drain())
        out.emplace_back(std::move(command));
    for (const auto &e : tracks.drain()) {
        switch (e.kind) {
        case KeyEvent::Message:
            out.push_back({Event::Message, e.target, e.payload});
            break;
        case KeyEvent::Command:
            out.push_back({Event::Message, "", e.payload});
            break;
        case KeyEvent::Transform: {
            Event transform{Event::Transform, e.target, e.payload, e.position};
            transform.rotation = e.rotation;
            transform.push = e.push;
            transform.teleport = e.teleport;
            actors.transform(transform);
            out.emplace_back(std::move(transform));
            break;
        }
        case KeyEvent::Finished:
            for (auto &c : clips)
                if (same(c.controller, e.target))
                    c.timeline.keyFramerFinished();
            break;
        case KeyEvent::Sound:
        case KeyEvent::StartSound:
        case KeyEvent::StopSound:
            out.push_back({e.kind == KeyEvent::Sound        ? Event::Sound
                           : e.kind == KeyEvent::StartSound ? Event::StartSound
                                                            : Event::StopSound,
                           e.target, e.payload, e.position, e.radius});
            if (e.kind != KeyEvent::StopSound)
                out.back().innerRadius = e.radius * .25f;
            break;
        case KeyEvent::Print:
            out.push_back({Event::Diagnostic, e.target, e.payload});
            break;
        }
    }
    bool changed = false;
    for (auto &c : clips)
        for (auto &e : c.timeline.drain()) {
            if (e.kind == CinematicEvent::Message)
                out.push_back({Event::Message, e.target, e.payload});
            else if (e.kind == CinematicEvent::RemoveBadAI)
                out.push_back({Event::Diagnostic, e.target, "RemoveBadAI"});
            else {
                c.voiced = false;
                changed = true;
                out.emplace_back(speech(e, c.name));
            }
        }
    if (changed)
        syncSpeakers();
    return out;
}

std::string Scene::save() const {
    std::string bytes;
    auto field = [&](const std::string &v) {
        uint32_t n = v.size();
        bytes.append(reinterpret_cast<const char *>(&n), sizeof(n));
        bytes.append(v);
    };
    for (const auto &c : clips)
        field(c.timeline.save());
    field(tracks.save());
    field(actors.save());
    std::string voice = "VCE3";
    for (const auto &c : clips)
        voice.push_back(char(c.voiced));
    field(voice);
    field(counters.save());
    field(intel.save());
    return bytes;
}
bool Scene::restore(const std::string &data) {
    size_t i = 0;
    auto field = [&](std::string &value) {
        uint32_t n;
        if (i > data.size() || data.size() - i < sizeof(n))
            return false;
        std::memcpy(&n, data.data() + i, sizeof(n));
        i += sizeof(n);
        if (n > data.size() - i)
            return false;
        value.assign(data, i, n);
        i += n;
        return true;
    };
    auto staged = clips;
    // Old checkpoints predate the event counters. Load their authored
    // initial values rather than inheriting the current playthrough.
    auto stagedCounters = initialCounters;
    auto stagedIntel = initialIntel;
    std::string bytes, actorData;
    for (auto &c : staged) {
        c.voiced = false;
        if (!field(bytes) || !c.timeline.restore(bytes))
            return false;
    }
    if (!field(bytes) || !field(actorData))
        return false;
    if (actorData.compare(0, 4, "NAR4") == 0 || actorData.compare(0, 4, "NAR5") == 0 ||
        actorData.compare(0, 4, "NAR6") == 0) {
        std::string voice;
        if (!field(voice) || voice.size() != 4 + staged.size())
            return false;
        const bool documents = !voice.compare(0, 4, "VCE3");
        if (documents != !actorData.compare(0, 4, "NAR6"))
            return false;
        if (documents || !voice.compare(0, 4, "VCE2")) {
            std::string values;
            if (!field(values) || !stagedCounters.restore(values))
                return false;
            if (documents && (!field(values) || !stagedIntel.restore(values)))
                return false;
        } else if (voice.compare(0, 4, "VCE1"))
            return false;
        for (size_t index = 0; index < staged.size(); ++index) {
            uint8_t flag = voice[4 + index];
            if (!flag)
                continue;
            auto &clip = staged[index];
            auto current = clip.timeline.currentDialogue();
            if (flag > 1 || !current || current->decisions.empty())
                return false;
            clip.voiced = true;
        }
    }
    if (i != data.size())
        return false;
    auto old = tracks.save();
    if (!tracks.restore(bytes))
        return false;
    if (!actors.restore(actorData)) {
        tracks.restore(old);
        return false;
    }
    clips.swap(staged);
    counters = std::move(stagedCounters);
    intel = std::move(stagedIntel);
    syncSpeakers();
    return true;
}
} // namespace nolf
