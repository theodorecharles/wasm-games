// The private preview uses the same campaign ABI as the isolated fixtures.
// Owner content is decoded directly from mounted archives at run time.
#include "runtime.h"
#include "level_entry.h"
#include "localization.h"
#include "credit_cards.h"
#include "credit_raster.h"
#include "sound.h"
#include "dmusic_stream.h"
#include "dmusic_schedule.h"
#include "preview_renderer.h"
#include "actor_models.h"
#include "intelligence_renderer.h"
#include "../lith_rez.h"
#include <algorithm>
#include <array>
#include <charconv>
#include <cmath>
#include <optional>
#include <unordered_map>
#include <cctype>
#include <emscripten.h>

namespace {
LithRez archives;
std::vector<nolf::Mission> missions;
std::unique_ptr<nolf::Campaign> active;
std::vector<nolf::Event> batch;
std::string checkpoint;
std::optional<nolf::LevelEntry> levelEntry;
size_t missionIndex = 0, levelIndex = 0;
std::string attributes, localized;
nolf::Localization strings;
nolf::CreditCards cards;
nolf::CreditRaster credits;
bool creditsReady = false;
nolf::CreditCards::Frame creditFrame() {
    if (!active || !creditsReady)
        return {};
    return cards.at(active->creditMode(), active->creditElapsed());
}
nolf::PreviewRenderer renderer;
nolf::ActorModels models;
nolf::IntelligenceRenderer documentModels;
// Keep role names out of the actor and dialogue routing keys. The same
// script identifier can refer to different models in another world.
std::unordered_map<std::string, std::string> speakerRoles;
std::string speakerKey(std::string value) {
    for (auto &ch : value)
        ch = char(std::tolower(static_cast<unsigned char>(ch)));
    return value;
}
void loadWorldGraphics(const std::string &world) {
    renderer.reset(world);
    models.load(archives, world);
    std::vector<nolf::WorldObject> objects;
    documentModels.reset();
    speakerRoles.clear();
    if (nolf::readObjects(world, objects)) {
        documentModels.load(objects);
        for (const auto &object : objects) {
            if (object.type.compare(0, 3, "AI_"))
                continue;
            auto name = speakerKey(object.text("Name"));
            if (name.empty())
                continue;
            const auto role = object.type.substr(3);
            auto [it, inserted] = speakerRoles.emplace(name, role);
            if (!inserted && it->second != role)
                it->second.clear();
        }
    }
}
LithImage background;
std::vector<uint32_t> menu;
std::array<std::optional<nolf::Sound>, 16> voices;
constexpr unsigned scoreHandle = 17;
std::optional<nolf::DMusicStream> score;
std::string scorePath;
bool scorePlaying = false;
std::array<int16_t, 8192> samples;
void resetStreams() {
    score.reset();
    scorePath.clear();
    scorePlaying = false;
    for (auto &voice : voices)
        voice.reset();
}
nolf::Sound *voice(unsigned handle) {
    if (!handle || handle > voices.size() || !voices[handle - 1])
        return nullptr;
    return &*voices[handle - 1];
}

bool enter(size_t mission, size_t level, nolf::LevelEntry initial) {
    if (mission >= missions.size() || level >= missions[mission].levels.size())
        return false;
    const auto &record = missions[mission];
    std::string world;
    if (!archives.read_path(record.levels[level].c_str(), "DAT", &world))
        return false;
    auto candidate = std::make_unique<nolf::Campaign>();
    if (!initial.valid() || !candidate->load(world, initial.objectives, initial.completed, attributes, &archives))
        return false;
    if (!candidate->bindStaticWorld(world) || !candidate->start())
        return false;
    active = std::move(candidate);
    loadWorldGraphics(world);
    resetStreams();
    levelEntry = std::move(initial);
    missionIndex = mission;
    levelIndex = level;
    batch.clear();
    checkpoint.clear();
    return true;
}
} // namespace
extern "C" {
EMSCRIPTEN_KEEPALIVE int nolf_campaign_init() {
    std::string text;
    active.reset();
    speakerRoles.clear();
    levelEntry.reset();
    renderer.reset();
    models.reset();
    documentModels.reset();
    background = {};
    menu.clear();
    resetStreams();
    strings = {};
    cards = {};
    credits = {};
    creditsReady = false;
    attributes.clear();
    batch.clear();
    checkpoint.clear();
    missions.clear();
    if (!archives.open_dir("/game") || !archives.read_path("ATTRIBUTES/MISSIONS", "TXT", &text) ||
        !archives.read_path("ATTRIBUTES/AIBUTES", "TXT", &attributes) || !strings.load(archives) ||
        !nolf::readMissions(text, missions))
        return 0;
    // Optional TEXT resources are independent of the string table. A font
    // missing from the media should not stop a mission from opening.
    creditsReady = archives.read_path("ATTRIBUTES/LAYOUT", "TXT", &text) &&
                   cards.load(text, strings.creditText("CREDITS"), strings.creditText("INTRO")) &&
                   credits.load(archives, cards.normalFont(), cards.titleFont());
    return int(missions.size());
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_start(unsigned mission) {
    for (size_t i = 0; i < missions.size(); ++i)
        if (missions[i].id == mission)
            return enter(i, 0, {missions[i].objectives, {}});
    return 0;
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_first_mission(int transition) {
    return nolf::firstMission(missions, transition != 0);
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_next_mission() {
    return active ? nolf::nextMission(missions, missionIndex) : -1;
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_can_restart_level() {
    return active && levelEntry.has_value();
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_restart_level() {
    return active && levelEntry && enter(missionIndex, levelIndex, *levelEntry);
}
EMSCRIPTEN_KEEPALIVE const char *nolf_campaign_world() {
    return active ? missions[missionIndex].levels[levelIndex].c_str() : nullptr;
}
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_mission() { return active ? missions[missionIndex].id : 0; }
EMSCRIPTEN_KEEPALIVE uint32_t nolf_campaign_title() { return active ? missions[missionIndex].nameId : 0; }
EMSCRIPTEN_KEEPALIVE uint32_t nolf_campaign_description() {
    return active ? missions[missionIndex].descriptionId : 0;
}
EMSCRIPTEN_KEEPALIVE uint32_t nolf_campaign_briefing() {
    return active ? missions[missionIndex].briefingId : 0;
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_is_transition() {
    return active && missions[missionIndex].isTransition;
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_music_locked() { return active && active->musicLocked(); }
EMSCRIPTEN_KEEPALIVE int nolf_campaign_music_volume() { return active ? active->musicVolume() : 0; }
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_music_generation() {
    return active ? active->musicGeneration() : 0;
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_music_ended(unsigned generation) {
    return active && active->musicEnded(generation);
}
EMSCRIPTEN_KEEPALIVE double nolf_campaign_music_duration(unsigned generation) {
    return active && generation == active->musicGeneration() && !active->musicSegment().empty()
               ? nolf::DMusicSchedule::timing(archives, active->musicSegment())
               : 0;
}
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_music_open(unsigned generation) {
    if (!active || active->musicGeneration() != generation || active->musicSegment().empty() || scorePlaying)
        return 0;
    const auto &path = active->musicSegment();
    // Cache one segment for an immediate repeat. The next distinct segment
    // releases its predecessor's banks before loading new samples.
    if (!score || scorePath != path) {
        score.emplace();
        if (!score->load(archives, path)) {
            score.reset();
            scorePath.clear();
            return 0;
        }
        scorePath = path;
    } else if (!score->rewind())
        return 0;
    scorePlaying = true;
    return scoreHandle;
}
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_music_choices() {
    return scorePlaying ? score->patternChoices() : 0;
}
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_music_skipped() {
    return scorePlaying ? score->skippedNotes() : 0;
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_music_intensity() { return active ? active->musicIntensity() : 0; }
EMSCRIPTEN_KEEPALIVE const char *nolf_campaign_music_segment() {
    return active ? active->musicSegment().c_str() : nullptr;
}
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_level() { return active ? levelIndex : 0; }
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_objective_count() {
    return active ? active->objectives().size() : 0;
}
EMSCRIPTEN_KEEPALIVE uint32_t nolf_campaign_objective(unsigned index) {
    if (!active)
        return 0;
    const auto list = active->objectives();
    return index < list.size() ? list[index] : 0;
}
EMSCRIPTEN_KEEPALIVE const uint32_t *nolf_campaign_menu(int width, int height) {
    if (!((width == 640 && height == 480) || (width == 320 && height == 240)))
        return nullptr;
    if (background.rgba.empty()) {
        std::string bytes;
        if (!archives.read_path("MENU/SPRTEX/BRIEFINGBACKGROUND", "DTX", &bytes) ||
            !lith_decode_dtx32(bytes, &background))
            return nullptr;
    }
    if (menu.size() != size_t(width * height)) {
        menu.resize(width * height);
        lith_scale_blit(menu.data(), width, height, background);
    }
    return menu.data();
}
EMSCRIPTEN_KEEPALIVE const uint32_t *nolf_campaign_render(int width, int height) {
    if (!((width == 320 && height == 240) || (width == 640 && height == 480)))
        return nullptr;
    if (!active)
        return nullptr;
    auto props =
        documentModels.draw(archives, active->documents().items(), active->world(), active->cameraPosition(),
                            active->yaw(), active->pitch(), active->elapsed());
    const auto &actors = models.geometry(*active);
    if (!props.empty())
        props.insert(props.end(), actors.begin(), actors.end());
    if (!renderer.draw(archives, active->world(), active->cameraPosition(), active->yaw(), active->pitch(),
                       width, height, active->roll(), props.empty() ? actors : props))
        return nullptr;
    const auto frame = creditFrame();
    if (frame.card && frame.alpha > 0) {
        const auto &c = *frame.card;
        credits.draw(renderer.overlayPixels(), width, height, c.lines, c.big, c.x, c.y, c.anchor, frame.alpha);
    }
    return renderer.pixels();
}
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_credit_count(unsigned mode) {
    return creditsReady ? cards.count(mode) : 0;
}
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_credit_index() { return creditFrame().index; }
EMSCRIPTEN_KEEPALIVE float nolf_campaign_credit_alpha() { return creditFrame().alpha; }
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_credit_mode() {
    return creditFrame().card ? active->creditMode() : 0;
}
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_texture_count() { return renderer.textureCount(); }
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_actor_count() { return models.actorCount(); }
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_model_count() { return models.modelCount(); }
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_animated_count() { return models.movingCount(); }
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_actor_triangles() { return models.triangleCount(); }
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_sky_count() { return renderer.skyModelCount(); }
EMSCRIPTEN_KEEPALIVE float nolf_campaign_yaw() { return active ? active->yaw() : 0; }
EMSCRIPTEN_KEEPALIVE float nolf_campaign_pitch() { return active ? active->pitch() : 0; }
EMSCRIPTEN_KEEPALIVE float nolf_campaign_roll() { return active ? active->roll() : 0; }
EMSCRIPTEN_KEEPALIVE int nolf_campaign_camera_active() { return active && active->cameraActive(); }
EMSCRIPTEN_KEEPALIVE int nolf_campaign_can_skip() { return active && active->canSkipCamera(); }
EMSCRIPTEN_KEEPALIVE void nolf_campaign_look(float yaw, float pitch) {
    if (active && std::isfinite(yaw) && std::isfinite(pitch))
        active->look(yaw, pitch);
}
EMSCRIPTEN_KEEPALIVE void nolf_campaign_set_look(float yaw, float pitch) {
    if (active && std::isfinite(yaw) && std::isfinite(pitch))
        active->setLook(yaw, pitch);
}
EMSCRIPTEN_KEEPALIVE float nolf_campaign_fade_remaining() { return active ? active->fadeRemaining() : 0; }
EMSCRIPTEN_KEEPALIVE float nolf_campaign_fade_seconds() { return active ? active->fadeSeconds() : 0; }
EMSCRIPTEN_KEEPALIVE int nolf_campaign_exiting() { return active && active->exitRequested(); }
EMSCRIPTEN_KEEPALIVE int nolf_campaign_tick(float seconds) {
    if (!active)
        return 0;
    return active->tick(seconds);
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_walk(float dx, float dz) { return active && active->walk(dx, dz); }
EMSCRIPTEN_KEEPALIVE int nolf_campaign_swim(float dx, float dy, float dz) {
    return active && active->swim(dx, dy, dz);
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_swimming() { return active && active->swimming(); }
EMSCRIPTEN_KEEPALIVE int nolf_campaign_interaction() {
    if (!active)
        return 0;
    const auto flat = std::cos(active->pitch());
    return int(active->interaction(
        {std::sin(active->yaw()) * flat, std::sin(active->pitch()), std::cos(active->yaw()) * flat}));
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_activate(float dx, float dy, float dz) {
    return active && active->activate({dx, dy, dz});
}
EMSCRIPTEN_KEEPALIVE float nolf_campaign_eye(unsigned index) {
    return (active && index < 3) ? active->eye()[index] : 0;
}
EMSCRIPTEN_KEEPALIVE float nolf_campaign_listener(unsigned index) {
    return (active && index < 3) ? active->cameraPosition()[index] : 0;
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_next() {
    if (!active || !active->exitRequested() || active->fadeRemaining() > 0)
        return 0;
    if (levelIndex + 1 >= missions[missionIndex].levels.size())
        return 2; // Await mission summary.
    return enter(missionIndex, levelIndex + 1, {active->objectives(), active->objectives(true)});
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_send(const char *target, const char *message) {
    return active && target && message && active->send(target, message);
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_failed() { return active && active->failed(); }
EMSCRIPTEN_KEEPALIVE const char *nolf_campaign_text(uint32_t id) {
    localized = strings.text(id);
    return localized.c_str();
}
EMSCRIPTEN_KEEPALIVE float nolf_campaign_actor(const char *name, unsigned coordinate) {
    nolf::Vec3 pos{};
    if (!active || !name || coordinate >= 3 || !active->actorPosition(name, pos))
        return NAN;
    return pos[coordinate];
}
EMSCRIPTEN_KEEPALIVE const char *nolf_campaign_actor_animation(const char *name) {
    localized = active && name ? active->actorAnimation(name) : std::string{};
    return localized.c_str();
}
EMSCRIPTEN_KEEPALIVE void nolf_campaign_sound_finished(const char *name) {
    if (active && name)
        active->soundFinished(name);
}
EMSCRIPTEN_KEEPALIVE size_t nolf_campaign_pending_sounds() {
    if (!active)
        return 0;
    batch = active->currentSounds();
    return batch.size();
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_dialogue_finished(const char *name, unsigned choice,
                                                         uint32_t decision) {
    return active && name && choice <= 255 && active->dialogueFinished(name, choice, decision);
}
EMSCRIPTEN_KEEPALIVE size_t nolf_campaign_pending_dialogue() {
    if (!active)
        return 0;
    batch = active->currentDialogue();
    return batch.size();
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_dialogue_audio_ended(const char *name, unsigned slot) {
    return active && name && slot && slot <= 255 && active->dialogueAudioEnded(name, slot);
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_has_objective(uint32_t id, int completed) {
    if (!active)
        return 0;
    auto list = active->objectives(completed);
    return std::find(list.begin(), list.end(), id) != list.end();
}
EMSCRIPTEN_KEEPALIVE size_t nolf_campaign_events() {
    if (!active)
        return 0;
    batch = active->drain();
    return batch.size();
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_event_kind(size_t i) {
    return i < batch.size() ? int(batch[i].kind) : -1;
}
EMSCRIPTEN_KEEPALIVE const char *nolf_campaign_event_target(size_t i) {
    return i < batch.size() ? batch[i].target.c_str() : nullptr;
}
EMSCRIPTEN_KEEPALIVE const char *nolf_campaign_event_payload(size_t i) {
    return i < batch.size() ? batch[i].payload.c_str() : nullptr;
}
EMSCRIPTEN_KEEPALIVE const char *nolf_campaign_event_owner(size_t i) {
    return i < batch.size() ? batch[i].owner.c_str() : nullptr;
}
EMSCRIPTEN_KEEPALIVE const char *nolf_campaign_event_choices(size_t i) {
    return i < batch.size() ? batch[i].choices.c_str() : nullptr;
}
EMSCRIPTEN_KEEPALIVE const char *nolf_campaign_event_role(size_t i) {
    if (i >= batch.size() || batch[i].kind != nolf::Event::Dialogue)
        return nullptr;
    const auto it = speakerRoles.find(speakerKey(batch[i].target));
    return it == speakerRoles.end() ? nullptr : it->second.c_str();
}
EMSCRIPTEN_KEEPALIVE const char *nolf_campaign_event_override(size_t i) {
    return i < batch.size() ? batch[i].overrideName.c_str() : nullptr;
}
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_event_mood(size_t i) {
    return i < batch.size() ? batch[i].mood : 0;
}
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_event_slot(size_t i) {
    return i < batch.size() ? batch[i].slot : 0;
}
EMSCRIPTEN_KEEPALIVE float nolf_campaign_event_rotation(size_t i, unsigned axis) {
    return i < batch.size() && axis < 4 ? batch[i].rotation[axis] : 0;
}
// Each stream is independent of the event batch. The client copies the
// interleaved 16-bit samples before the next read on any stream.
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_audio_open(size_t i) {
    if (!active || i >= batch.size())
        return 0;
    auto available = std::find_if(voices.begin(), voices.end(), [](const auto &v) { return !v; });
    if (available == voices.end())
        return 0;
    const auto &e = batch[i];
    using E = nolf::Event;
    nolf::Sound stream;
    if (e.kind == E::Transmission || e.kind == E::Dialogue) {
        uint32_t id = 0;
        const char *end = e.payload.data() + e.payload.size();
        auto parsed = std::from_chars(e.payload.data(), end, id);
        if (parsed.ec == std::errc() && parsed.ptr == end) {
            if (!stream.loadTransmission(archives, id))
                return 0;
        } else if (e.kind != E::Dialogue || !stream.load(archives, e.payload))
            return 0;
    } else if ((e.kind != E::Sound && e.kind != E::StartSound) || !stream.load(archives, e.payload))
        return 0;
    if (!stream.channels() || stream.channels() > 2)
        return 0;
    available->emplace(std::move(stream));
    return unsigned(available - voices.begin() + 1);
}
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_audio_rate(unsigned handle) {
    if (handle == scoreHandle && scorePlaying)
        return score->sampleRate();
    auto *s = voice(handle);
    return s ? s->sampleRate() : 0;
}
EMSCRIPTEN_KEEPALIVE unsigned nolf_campaign_audio_channels(unsigned handle) {
    if (handle == scoreHandle && scorePlaying)
        return 2;
    auto *s = voice(handle);
    return s ? s->channels() : 0;
}
EMSCRIPTEN_KEEPALIVE int nolf_campaign_audio_read(unsigned handle, unsigned frames) {
    if (handle == scoreHandle && scorePlaying)
        return frames && frames <= samples.size() / 2 ? score->read(samples.data(), frames) : -1;
    auto *s = voice(handle);
    if (!s || !frames || frames > samples.size() / s->channels())
        return -1;
    auto n = s->read(samples.data(), frames);
    return s->failed() ? -1 : int(n);
}
EMSCRIPTEN_KEEPALIVE const int16_t *nolf_campaign_audio_pcm() { return samples.data(); }
EMSCRIPTEN_KEEPALIVE int nolf_campaign_audio_rewind(unsigned handle) {
    if (handle == scoreHandle && scorePlaying)
        return score->rewind();
    auto *s = voice(handle);
    return s && s->rewind();
}
EMSCRIPTEN_KEEPALIVE void nolf_campaign_audio_close(unsigned handle) {
    if (handle == scoreHandle)
        scorePlaying = false;
    if (voice(handle))
        voices[handle - 1].reset();
}
EMSCRIPTEN_KEEPALIVE float nolf_campaign_event_value(size_t i, unsigned field) {
    if (i >= batch.size())
        return 0;
    const auto &event = batch[i];
    switch (field) {
    case 3:
        return event.amount;
    case 4:
        return event.innerRadius;
    case 5:
        return event.volume;
    case 6:
        return event.pitchShift;
    case 7:
        return event.ambient ? 1 : 0;
    case 8:
        return event.playAttached ? 1 : 0;
    case 9:
        return event.priority;
    case 10:
        return event.cutoffHz;
    case 11:
        return event.reverbTimeMs;
    case 12:
        return event.reverbMix;
    case 13:
        return event.voiced ? 1 : 0;
    case 14: {
        // ClientRes.h distinguishes IDS_TEXT_DIALOGUE_9000..9017 from
        // voiced dialogue. Preserve localized prompts, and still play any
        // matching voice supplied by a different installation.
        if (event.kind != nolf::Event::Dialogue)
            return 0;
        uint32_t id = 0;
        const auto end = event.payload.data() + event.payload.size();
        const auto parsed = std::from_chars(event.payload.data(), end, id);
        return parsed.ec == std::errc() && parsed.ptr == end && id >= 9000 && id <= 9017 &&
                       !strings.text(id).empty() &&
                       !archives.find(("VOICE/" + std::to_string(id)).c_str(), "WAV")
                   ? 1
                   : 0;
    }
    default:
        return field < 3 ? event.position[field] : 0;
    }
}
EMSCRIPTEN_KEEPALIVE const char *nolf_campaign_checkpoint() {
    if (!active)
        return nullptr;
    checkpoint = nolf::LevelEntry::pack(levelEntry, missions[missionIndex].id, levelIndex, active->save());
    return checkpoint.data();
}
EMSCRIPTEN_KEEPALIVE size_t nolf_campaign_checkpoint_size() { return checkpoint.size(); }
EMSCRIPTEN_KEEPALIVE int nolf_campaign_restore(unsigned mission, unsigned level, const char *data,
                                               size_t size) {
    if (!data || !size || size > 4 * 1024 * 1024)
        return 0;
    for (size_t i = 0; i < missions.size(); ++i) {
        if (missions[i].id != mission || level >= missions[i].levels.size())
            continue;
        std::string world, payload;
        std::optional<nolf::LevelEntry> restored;
        if (!nolf::LevelEntry::unpack(missions[i], level, std::string_view(data, size), restored, payload))
            return 0;
        auto candidate = std::make_unique<nolf::Campaign>();
        if (!archives.read_path(missions[i].levels[level].c_str(), "DAT", &world) ||
            !candidate->load(world, {}, {}, attributes, &archives) || !candidate->bindStaticWorld(world) ||
            !candidate->restore(payload))
            return 0;
        active = std::move(candidate);
        loadWorldGraphics(world);
        resetStreams();
        levelEntry = std::move(restored);
        missionIndex = i;
        levelIndex = level;
        batch.clear();
        checkpoint.clear();
        return 1;
    }
    return 0;
}
}
