// Narrow LT2 single-player boundary for the original NOLF ObjectDLL routines.
// This translation unit never loads a game executable or a Windows library.
#include "runtime.h"
#include "movers.h"
#include "volumes.h"
#include "scene.h"
#include "preview_camera.h"
#include "music.h"
#include "sound_fx.h"
#include "../lith_rez.h"
#include "../world_v66.h"
#include <algorithm>
#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <strings.h>
#include <utility>

namespace nolf {
namespace {
using uint8 = uint8_t;
using uint32 = uint32_t;
using LTFLOAT = float;
using LTBOOL = int;
using LTVector = Vec3;
using HSTRING = std::shared_ptr<std::string>;
constexpr int LTTRUE = 1, LTFALSE = 0, LT_OK = 0, SINGLE = 0, COOPERATIVE_ASSAULT = 1;
constexpr int MESSAGE_GUARANTEED = 128, MESSAGE_NAGGLE = 1, SOUNDPRIORITY_MISC_HIGH = 2;
constexpr auto LTNULL = nullptr;
constexpr int PARSE_MAXARGS = 30, PARSE_MAXARGLEN = 256;
constexpr int MAX_NUM_MESSAGES = 10;
constexpr float UPDATE_DELTA = .1f;
constexpr auto g_szLock = "LOCK", g_szUnLock = "UNLOCK", g_szTrigger = "TRIGGER";
#define _stricmp strcasecmp
#define stricmp strcasecmp

class ConParse {
  public:
    char *m_Args[PARSE_MAXARGS]{};
    char *m_pCommandPos = nullptr;
    int m_nArgs = 0;
    char m_ArgBuffer[PARSE_MAXARGS * (PARSE_MAXARGLEN + 1) + 1]{};
    void Init(char *buffer) { m_pCommandPos = buffer; }
    bool Parse();
    bool ParseFind(char *, bool, uint32);
};

uint32 fingerprint(const std::string &bytes) {
    uint32 hash = 2166136261u;
    for (unsigned char byte : bytes)
        hash = (hash ^ byte) * 16777619u;
    return hash;
}
struct Buffer {
    std::string bytes;
    size_t cursor = 0;
    bool ok = true;
    template <class T> void put(T value) {
        bytes.append(reinterpret_cast<const char *>(&value), sizeof(value));
    }
    template <class T> T get() {
        T value{};
        if (!ok || cursor > bytes.size() || sizeof(T) > bytes.size() - cursor) {
            ok = false;
            return value;
        }
        std::memcpy(&value, bytes.data() + cursor, sizeof(value));
        cursor += sizeof(value);
        return value;
    }
    bool flag() {
        auto v = get<uint8>();
        if (v > 1)
            ok = false;
        return v == 1;
    }
    float number() {
        float v = get<float>();
        if (!std::isfinite(v) || std::fabs(v) > 100000000.f) {
            ok = false;
            return 0;
        }
        return v;
    }
};
using HMESSAGEWRITE = Buffer *;
using HMESSAGEREAD = Buffer *;
struct ILTCSBase {
    void WriteToMessageByte(Buffer *b, uint8 v) { b->put(v); }
    void WriteToMessageDWord(Buffer *b, uint32 v) { b->put(v); }
    void WriteToMessageFloat(Buffer *b, float v) { b->put(v); }
    uint8 ReadFromMessageByte(Buffer *b) { return b->get<uint8>(); }
    uint32 ReadFromMessageDWord(Buffer *b) { return b->get<uint32>(); }
    float ReadFromMessageFloat(Buffer *b) { return b->number(); }
    HSTRING CreateString(const std::string &value) {
        return value.empty() ? nullptr : std::make_shared<std::string>(value);
    }
    void FreeString(HSTRING &value) { value.reset(); }
    char *GetStringData(const HSTRING &value) { return value ? value->data() : nullptr; }
    void WriteToMessageHString(Buffer *b, const HSTRING &value) {
        b->put<uint16_t>(value ? value->size() : 0);
        if (value)
            b->bytes.append(*value);
    }
    void WriteToMessageString(Buffer *b, const char *value) { WriteToMessageHString(b, CreateString(value)); }
    HSTRING ReadFromMessageHString(Buffer *b) {
        auto n = b->get<uint16_t>();
        if (!b->ok || n > 500 || n > b->bytes.size() - b->cursor) {
            b->ok = false;
            return nullptr;
        }
        auto value = CreateString(b->bytes.substr(b->cursor, n));
        b->cursor += n;
        return value;
    }
};
#include "lt2_defs.inc"

struct Object {
    std::string name;
    Vec3 pos{};
    bool actor = false;
    virtual ~Object() = default;
};
using HOBJECT = Object *;
using ObjectCreateStruct = const WorldObject;
struct GenericProp {
    float m_Float = 0;
};
enum class HCLASS { Unknown, Character, Player, AI, Body, Trigger };

struct CPlayerStats {
    ObjectivesList m_Objectives, m_CompletedObjectives;
    LTBOOL m_bObjAdded = 0, m_bObjRemoved = 0, m_bObjCompleted = 0;
    void UpdateObjectives(uint8, uint8, uint32);
};
struct CPlayerObj : Object {
    void *m_hClient = this;
    struct Summary {
        void HandleLevelStart();
    } m_PlayerSummary;
    HSTRING m_hstrStartLevelTriggerTarget, m_hstrStartLevelTriggerMessage;
    LTBOOL m_bNewLevel = 1, m_bLevelStarted = 0;
    void StartLevel();
    uint32 GetTeamID() const { return 0; }
    LTBOOL HandleObjectiveMessage(char *);
    LTBOOL HandleMissionTextMessage(char *);
    LTBOOL HandleMissionFailedMessage(char *);
    LTBOOL HandleTransmissionMessage(char *);
    LTBOOL HandleFadeScreenMessage(char *, LTBOOL);
    LTBOOL HandleCreditsMessage(char *);
    LTBOOL HandlePopupMessage(char *);
};
struct Trigger : Object {
    HOBJECT m_hObject = this, m_hTouchObject = nullptr;
    HSTRING m_hstrTargetName[MAX_NUM_MESSAGES], m_hstrMessageName[MAX_NUM_MESSAGES];
    HSTRING m_hstrActivationSound, m_hstrMessageTouch;
    HSTRING m_hstrAttachToObject, m_hstrAIName, m_hstrBodyName;
    Vec3 m_vDims{};
    uint32 m_nPlayerTeamFilter = 0;
    LTBOOL m_bAITriggerable = 0, m_bBodyTriggerable = 0, m_bAttached = 0, m_bPlayerTriggerable = 1;
    LTBOOL ReadProp(ObjectCreateStruct *);
    void ObjectTouch(HOBJECT);
    void Save(HMESSAGEWRITE, uint32);
    void Load(HMESSAGEREAD, uint32);
    LTBOOL m_bLocked = 0, m_bActive = 1, m_bDelayingActivate = 0, m_bTimedTrigger = 0;
    LTBOOL m_bTouchNotifyActivation = 0, m_bTriggerTouch = 0, m_bWeightedTrigger = 0;
    int m_nCurrentActivation = 0, m_nActivationCount = 1, m_nNumTimesActivated = 0, m_nNumActivations = 0;
    float m_fSoundRadius = 200, m_fMessage1Weight = .5f, m_fTriggerDelay = 0, m_fSendDelay = 0,
          m_fStartDelayTime = 0;
    float m_fLastTouchTime = 0, nextUpdate = 0, m_fNextTriggerTime = 0, m_fMinTriggerTime = 0,
          m_fMaxTriggerTime = 0;
    void SetNextUpdate(float);
    LTBOOL Update();
    void AttachToObject();
    void HandleTriggerMsg(HOBJECT, const char *);
    void RequestActivate();
    void UpdateDelayingActivate();
    void DoTrigger(HOBJECT, LTBOOL);
    virtual LTBOOL Activate();
};
struct ExitTrigger final : Trigger {
    float m_fFadeOutTime = 0;
    LTBOOL ReadProp(ObjectCreateStruct *);
    void PostPropRead(ObjectCreateStruct *);
    LTBOOL Activate() override;
};
struct Host : ILTCSBase {
    CCommandMgr commands;
    ObjectCreateStruct *props = nullptr;
    int GetPropString(const char *name, char *dest, size_t capacity) const {
        if (!props || !capacity)
            return 1;
        auto value = props->text(name);
        if (value.size() >= capacity)
            return 1;
        std::memcpy(dest, value.c_str(), value.size() + 1);
        return LT_OK;
    }
    void GetPropBool(const char *name, LTBOOL *out) const { *out = props->flag(name, *out); }
    void GetPropReal(const char *name, float *out) const { *out = props->number(name, *out); }
    void GetPropVector(const char *name, LTVector *out) const { *out = props->vector(name); }
    void GetPropLongInt(const char *name, long *out) const {
        const bool count = !std::strcmp(name, "ActivationCount");
        *out = long(std::clamp(props->number(name, count ? 1.f : 0.f), count ? 1.f : 0.f, 1000000.f));
    }
    int GetPropGeneric(const char *name, GenericProp *out) const {
        if (!props->find(name))
            return 1;
        out->m_Float = props->number(name);
        return LT_OK;
    }
    CPlayerStats stats;
    CPlayerObj player;
    std::vector<std::unique_ptr<Trigger>> triggers;
    std::vector<Object> actors;
    std::vector<std::pair<std::string, Vec3>> destinations;
    void playerTouches(const Vec3 &center, const Vec3 &halfExtent, bool displaced);
    void actorTouches();
    std::vector<Event> events;
    Buffer packet;
    WorldV66 world;
    Movers movers;
    Volumes volumes;
    Vec3 currentVelocity{};
    Scene scene;
    PreviewCamera camera;
    Music music;
    // One notice per loaded world. A failed control may otherwise produce a
    // second warning for every authored cue, including repeated triggers.
    bool musicWarningSent = false;
    void warnMusic(const char *command = nullptr) {
        if (musicWarningSent || music.control().empty())
            return;
        musicWarningSent = true;
        auto control = music.control().substr(0, 160);
        auto text = command
                        ? "Rejected music command '" + std::string(command).substr(0, 80) + "' for " + control
                        : "Music control unavailable at " + control;
        emit({Event::Diagnostic, "Music", std::move(text)});
    }
    SoundFX sounds;
    void flushSounds() {
        for (auto &event : sounds.drain())
            emit(std::move(event));
    }
    bool attachment(const std::string &name, Vec3 &pos) const {
        return movers.position(name, pos) || scene.actorPosition(name, pos);
    }
    void flushScene() {
        for (auto &e : scene.drain()) {
            if (e.kind == Event::Message)
                route(nullptr, e.target.c_str(), e.payload.c_str());
            else {
                if (e.kind == Event::Transform) {
                    movers.transform(e, world, eye, grounded);
                    sounds.transform(e);
                    flushSounds();
                }
                emit(std::move(e));
            }
        }
    }
    void flushMovers() {
        for (auto &e : movers.drain()) {
            if (e.kind == Event::Message)
                route(nullptr, e.target.c_str(), e.payload.c_str());
            else
                emit(std::move(e));
        }
    }
    Vec3 eye{};
    VolumeSample liquid(Vec3 at) const {
        at[1] -= 47;
        return volumes.sample(at);
    }
    bool enterWater(Vec3 at) {
        // Grounded poses touch the supporting polygon exactly. Lift by a
        // small contact tolerance, then check the complete swimmer bounds.
        at[1] += .125f;
        if (!liquid(at).water || !movers.canSwim(world, at))
            return false;
        eye = at;
        swimming = true;
        grounded = false;
        currentVelocity = {};
        return true;
    }
    void useDoorLocks() {
        scene.setDoorLookup([this](const std::string &name) { return movers.locked(name); });
    }
    bool grounded = false, swimming = false;
    std::vector<std::pair<HOBJECT, HOBJECT>> links;
    uint8 creditMode = 0;
    float creditStart = 0;
    float elapsed = 0, delta = 0, fade = 0, remaining = 0;
    bool exiting = false, loaded = false, failed = false;
    uint32 identity = 0, seed = 1, intel = 0;
    int nesting = 0;
    float GetFrameTime() const { return delta; }
    float GetTime() const { return elapsed; }
    int GetGameType() const { return SINGLE; }
    Host *Common() { return this; }
    int Parse(ConParse *parser) { return parser->Parse() ? LT_OK : 1; }
    void bind();
    void emit(Event event) {
        camera.handle(event);
        if (events.size() < 4096)
            events.emplace_back(std::move(event));
    }
    void CPrint(const char *format, ...) {
        char text[512]{};
        std::va_list args;
        va_start(args, format);
        std::vsnprintf(text, sizeof(text), format, args);
        va_end(args);
        emit({Event::Diagnostic, "CommandMgr", text});
    }
    void GetObjectPos(HOBJECT object, LTVector *pos) { *pos = object->pos; }
    HCLASS GetClass(const char *name) const {
        if (!strcmp(name, "CCharacter"))
            return HCLASS::Character;
        if (!strcmp(name, "CAI"))
            return HCLASS::AI;
        if (!strcmp(name, "Body"))
            return HCLASS::Body;
        return HCLASS::Unknown;
    }
    HCLASS GetObjectClass(HOBJECT o) const {
        if (o == &player)
            return HCLASS::Player;
        if (o && o->actor)
            return HCLASS::AI;
        return o ? HCLASS::Trigger : HCLASS::Unknown;
    }
    bool IsKindOf(HCLASS type, HCLASS base) const {
        return type == base || (base == HCLASS::Character && (type == HCLASS::Player || type == HCLASS::AI));
    }
    Object *HandleToObject(HOBJECT o) { return o; }
    char *GetObjectName(HOBJECT o) { return o ? o->name.data() : nullptr; }
    void WriteToLoadSaveMessageObject(Buffer *b, HOBJECT o) {
        uint32 id = o == &player ? 1 : 0;
        if (o && !id)
            for (size_t i = 0; i < triggers.size(); ++i)
                if (triggers[i].get() == o)
                    id = uint32(i) + 2;
        if (o && o->actor)
            for (size_t i = 0; i < actors.size(); ++i)
                if (&actors[i] == o)
                    id = uint32(triggers.size() + i + 2);
        b->put(id);
    }
    void ReadFromLoadSaveMessageObject(Buffer *b, HOBJECT *out) {
        auto id = b->get<uint32>();
        if (id > triggers.size() + actors.size() + 1) {
            b->ok = false;
            *out = nullptr;
            return;
        }
        if (id < 2)
            *out = id ? &player : nullptr;
        else if (id - 2 >= triggers.size())
            *out = &actors[id - 2 - triggers.size()];
        else
            *out = triggers[id - 2].get();
    }
    void CreateInterObjectLink(HOBJECT from, HOBJECT to) {
        if (!from || !to)
            return;
        const auto link = std::make_pair(from, to);
        if (std::find(links.begin(), links.end(), link) == links.end())
            links.push_back(link);
    }
    void PlaySoundFromPos(const LTVector &pos, const char *sound, float radius, int) {
        Event cue{Event::Sound, "", sound, pos, radius};
        cue.innerRadius = radius * .25f; // CGameSoundMgr::PlaySoundFromPos
        emit(std::move(cue));
    }
    Buffer *StartMessage(void *, uint8 id) {
        packet = {};
        packet.put(id);
        return &packet;
    }
    void EndMessage2(Buffer *message, int flags);
    void ExitLevel(LTBOOL immediate) {
        exiting = true;
        if (immediate)
            fade = 0;
        remaining = fade;
        emit({Event::Exit, "", "", {}, fade});
    }
    bool route(HOBJECT sender, const char *target, const char *message);
};

thread_local Host *g_pLTServer = nullptr;
thread_local Host *g_pGameServerShell = nullptr;
thread_local Host *g_pServerSoundMgr = nullptr;
void Host::bind() {
    g_pLTServer = g_pGameServerShell = g_pServerSoundMgr = this;
    g_pCmdMgr = &commands;
}
bool IsPlayer(HOBJECT o) { return o == &g_pLTServer->player; }
int campaignRandom() {
    auto &seed = g_pLTServer->seed;
    seed = 1664525u * seed + 1013904223u;
    return int((seed >> 1) & RAND_MAX);
}
LTBOOL SendTriggerMsgToObjects(HOBJECT source, const char *name, const char *message) {
    return g_pLTServer->route(source, name, message);
}
LTBOOL SendTriggerMsgToObjects(HOBJECT source, const HSTRING &name, const HSTRING &message) {
    return name && message && SendTriggerMsgToObjects(source, name->c_str(), message->c_str());
}
void SendTriggerMsgToObject(HOBJECT source, HOBJECT target, const HSTRING &message) {
    if (target && message)
        SendTriggerMsgToObjects(source, target->name.c_str(), message->c_str());
}
void CPlayerObj::Summary::HandleLevelStart() {
    g_pLTServer->emit({Event::Start, "player", "", g_pLTServer->player.pos, float(g_pLTServer->intel)});
}
void Trigger::SetNextUpdate(float delay) { nextUpdate = delay > 0 ? g_pLTServer->elapsed + delay : 0; }
void Trigger::AttachToObject() {
    if (m_hstrAttachToObject && !g_pLTServer->attachment(*m_hstrAttachToObject, pos))
        g_pLTServer->emit({Event::Diagnostic, name, "Unbound attachment " + *m_hstrAttachToObject});
}

#include "lt2_methods.inc"

// Sweep the moving character's bounds through trigger volumes. Advance the
// previous pose even on frames that cross several waypoints or end a route.
void Host::actorTouches() {
    for (auto &actor : actors) {
        auto prev = actor.pos;
        if (!scene.actorPosition(actor.name, actor.pos) || scene.consumeTeleport(actor.name) ||
            actor.pos == prev)
            continue;
        for (auto &trigger : triggers) {
            auto &t = *trigger;
            if (!t.m_bAITriggerable)
                continue;
            if (t.m_hstrAttachToObject && (!t.m_bAttached || !attachment(*t.m_hstrAttachToObject, t.pos)))
                continue;
            float enter = 0, leave = 1;
            for (int i = 0; i < 3; ++i) {
                float offset = prev[i] - t.pos[i], delta = actor.pos[i] - prev[i],
                      extent = t.m_vDims[i] + (i == 1 ? 56.f : 14.f);
                if (std::abs(delta) < .00001f) {
                    if (std::abs(offset) > extent) {
                        leave = -1;
                        break;
                    }
                } else {
                    float a = (-extent - offset) / delta, b = (extent - offset) / delta;
                    enter = std::max(enter, std::min(a, b));
                    leave = std::min(leave, std::max(a, b));
                }
            }
            if (enter <= leave)
                t.ObjectTouch(&actor);
        }
    }
}

void Host::EndMessage2(Buffer *m, int flags) {
    if (!(flags & MESSAGE_GUARANTEED))
        return;
    uint8 id = m->get<uint8>();
    if (id == MID_PLAYER_TRANSMISSION) {
        uint32 text = m->get<uint32>();
        uint8 team = m->get<uint8>();
        uint32 sound = m->get<uint32>();
        if (m->ok && team == 0)
            emit({Event::Transmission, "player", std::to_string(sound), {}, float(text)});
        return;
    }
    if (id == MID_PLAYER_CREDITS) {
        uint8 mode = m->get<uint8>();
        if (m->ok && mode <= 2) {
            creditMode = mode;
            creditStart = mode ? elapsed : 0.f;
            emit({Event::Credits, "player", "", {}, float(mode)});
        }
        return;
    }
    if (id == MID_PLAYER_POPUPTEXT) {
        uint32 text = m->get<uint32>();
        uint8 count = m->get<uint8>();
        if (!m->ok || count > 5)
            return;
        emit({Event::Popup, "player", "", {}, float(text)});
        for (unsigned i = 0; i < count; ++i)
            if (auto effect = ReadFromMessageHString(m))
                emit({Event::PopupScaleFx, "player", *effect, {}, float(text)});
        return;
    }
    if (id != MID_PLAYER_INFOCHANGE)
        return;
    uint8 type = m->get<uint8>(), request = m->get<uint8>(), team = m->get<uint8>();
    float amount = m->number();
    if (!m->ok)
        return;
    if (type == IC_OBJECTIVE_ID && amount >= 0) {
        stats.UpdateObjectives(request, team, uint32(amount));
        emit({Event::Objective, "player", std::to_string(request), {}, amount});
    } else if (type == IC_MISSION_FAILED_ID) {
        failed = true;
        exiting = false;
        emit({Event::MissionFailed, "player", "", {}, amount});
    } else if (type == IC_MISSION_TEXT_ID) {
        emit({Event::MissionText, "player", "", {}, amount});
    } else if (type == IC_FADE_SCREEN_ID) {
        if (!request && team)
            fade = std::max(0.f, amount);
        emit({Event::Fade, "player", request ? "in" : "out", {}, amount});
    }
}

bool Host::route(HOBJECT sender, const char *target, const char *message) {
    if (failed || !message || !*message || !target || nesting >= 24 || std::strlen(message) > 4096)
        return false;
    struct Depth {
        int &value;
        explicit Depth(int &n) : value(n) { ++value; }
        ~Depth() { --value; }
    } depth(nesting);
    // ServerUtilities dispatches a command before resolving a named object.
    if (commands.IsValidCmd(message))
        return commands.Process(message);
    emit({Event::Message, target, message});
    if (!strcasecmp(target, "player")) {
        if (!strcasecmp(message, "lockmusic") || !strcasecmp(message, "unlockmusic") ||
            !strcasecmp(message, "lockmood") || !strcasecmp(message, "unlockmood") ||
            !strcasecmp(message, "lockevent") || !strcasecmp(message, "unlockevent") ||
            !strcasecmp(message, "lockmotif") || !strcasecmp(message, "unlockmotif"))
            return music.command(message);
        std::string line(message);
        char *args = std::strchr(line.data(), ' ');
        if (!args)
            return false;
        *args++ = 0;
        const char *action = line.c_str();
        // PlayerObj forwards explicit changes only during a locked mood.
        // DirectMusic styles require an interpreter to produce PCM. Keep the
        // authored segment choice separate from ordinary file-backed sounds.
        if (!strcasecmp(action, "music")) {
            if (!music.locked() || music.command(args))
                return true;
            // CommandMgr::ProcessMsg ignores the receiver's return value.
            warnMusic(message);
            return false;
        }
        if (!strcasecmp(action, "teleport") && world.ok) {
            for (const auto &[name, point] : destinations) {
                if (strcasecmp(name.c_str(), args))
                    continue;
                Vec3 candidate = point;
                candidate[1] += 47;
                if (movers.canSwim(world, candidate)) {
                    eye = candidate;
                    currentVelocity = {};
                    grounded = false;
                    swimming = true;
                    return true;
                }
                candidate = point;
                candidate[1] += 41;
                float old = world.start_y;
                world.start_y = point[1];
                bool onFloor = world_v66_place(world, candidate[0], candidate[1], candidate[2]);
                world.start_y = old;
                if (!onFloor)
                    return false;
                eye = candidate;
                currentVelocity = {};
                grounded = true;
                swimming = false;
                return true;
            }
            return false;
        }
        if (!strcasecmp(action, "playsound") && *args) {
            emit({Event::Sound, "player", args, eye});
            return true;
        }
        if (!strcasecmp(action, "objective"))
            return player.HandleObjectiveMessage(args);
        if (!strcasecmp(action, "missiontext"))
            return player.HandleMissionTextMessage(args);
        if (!strcasecmp(action, "missionfailed"))
            return player.HandleMissionFailedMessage(args);
        if (!strcasecmp(action, "transmission"))
            return player.HandleTransmissionMessage(args);
        if (!strcasecmp(action, "credits"))
            return player.HandleCreditsMessage(args);
        if (!strcasecmp(action, "popup"))
            return player.HandlePopupMessage(args);
        if (!strcasecmp(action, "fadein") || !strcasecmp(action, "fadeout"))
            return player.HandleFadeScreenMessage(args, !strcasecmp(action, "fadein"));
        return false;
    }
    const bool wasLocked = movers.locked(target);
    bool found = movers.visibility(target, message, world) || movers.send(target, message, elapsed, eye);
    if (wasLocked != movers.locked(target))
        scene.doorsChanged();
    if (found)
        flushMovers();
    if (sounds.send(target, message)) {
        found = true;
        flushSounds();
    }
    if (scene.send(target, message)) {
        found = true;
        flushScene();
    }
    for (auto &trigger : triggers) {
        if (strcasecmp(trigger->name.c_str(), target))
            continue;
        if (strcasecmp(message, "trigger") && strcasecmp(message, "lock") && strcasecmp(message, "unlock"))
            continue;
        trigger->HandleTriggerMsg(sender, message);
        found = true;
    }
    return found;
}

} // namespace

struct Campaign::State final : Host {};
Campaign::Campaign() : state(std::make_unique<State>()) {}
Campaign::~Campaign() = default;
bool Campaign::load(const std::string &dat, const std::vector<uint32_t> &initial,
                    const std::vector<uint32_t> &completed, const std::string &attributes,
                    const LithRez *archives) {
    std::vector<WorldObject> objects;
    if (!readObjects(dat, objects) || initial.size() > MAX_OBJECTIVES || completed.size() > initial.size())
        return false;
    for (auto id : completed)
        if (std::find(initial.begin(), initial.end(), id) == initial.end())
            return false;
    auto candidate = std::make_unique<State>();
    auto &h = *candidate;
    h.bind();
    if (!h.camera.load(objects) || !h.movers.load(dat, objects) || !h.volumes.load(objects, dat) ||
        !h.scene.load(objects, attributes, dat, archives))
        return false;
    h.useDoorLocks();
    if (archives && !h.music.load(*archives, dat))
        h.warnMusic();
    h.identity = fingerprint(dat);
    h.player.name = "player";
    for (const auto &obj : objects) {
        if (obj.type == "TeleportPoint")
            h.destinations.emplace_back(obj.text("Name"), obj.vector("Pos"));
        if (obj.type.compare(0, 3, "AI_") == 0) {
            Object actor;
            actor.name = obj.text("Name");
            actor.actor = true;
            if (h.scene.actorPosition(actor.name, actor.pos))
                h.actors.emplace_back(std::move(actor));
        }
        if (obj.type == "GameStartPoint" && !h.loaded &&
            !strcasecmp(obj.text("GameType").c_str(), "Single")) {
            h.player.pos = obj.vector("Pos");
            h.player.m_hstrStartLevelTriggerTarget = h.CreateString(obj.text("TriggerTarget"));
            h.player.m_hstrStartLevelTriggerMessage = h.CreateString(obj.text("TriggerMessage"));
            h.loaded = true;
        } else if (obj.type == "Trigger" || obj.type == "ExitTrigger") {
            h.props = &obj;
            if (obj.type == "ExitTrigger")
                h.triggers.emplace_back(std::make_unique<ExitTrigger>());
            else
                h.triggers.emplace_back(std::make_unique<Trigger>());
            auto &trigger = *h.triggers.back();
            trigger.name = obj.text("Name");
            trigger.pos = obj.vector("Pos");
            if (!trigger.ReadProp(&obj))
                return false;
            if (obj.type == "ExitTrigger") {
                auto &exit = static_cast<ExitTrigger &>(trigger);
                if (!exit.ReadProp(&obj))
                    return false;
                exit.PostPropRead(&obj);
            }
            if (trigger.m_bTimedTrigger || trigger.m_hstrAttachToObject)
                trigger.SetNextUpdate(UPDATE_DELTA);
            h.props = nullptr;
        } else if (obj.type == "Intelligence")
            ++h.intel;
    }
    if (!h.loaded)
        return false;
    auto listener = h.player.pos;
    listener[1] += 47;
    h.sounds.setListener(h.camera.position(listener));
    if (!h.sounds.load(objects, archives))
        return false;
    for (auto id : initial)
        h.stats.UpdateObjectives(OBJECTIVE_ADD_ID, 0, id);
    for (auto id : completed)
        h.stats.UpdateObjectives(OBJECTIVE_COMPLETE_ID, 0, id);
    state = std::move(candidate);
    state->bind();
    return true;
}
bool Campaign::start() {
    auto &h = *state;
    if (!h.loaded || h.player.m_bLevelStarted)
        return false;
    h.bind();
    h.sounds.setListener(h.camera.position(h.eye));
    h.flushSounds();
    h.player.StartLevel();
    h.flushScene();
    return h.player.m_bLevelStarted;
}
bool Campaign::bindStaticWorld(const std::string &dat) {
    auto &h = *state;
    if (!h.loaded || h.identity != fingerprint(dat))
        return false;
    WorldV66 world;
    if (!world_v66_load(dat, &world))
        return false;
    if (!h.movers.bind(world))
        return false;
    // Use the single-player object even on maps containing multiple starts.
    auto eye = h.player.pos;
    world.start_y = eye[1];
    eye[1] += 47;
    h.swimming = h.movers.canSwim(world, eye);
    h.currentVelocity = {};
    if (!h.swimming)
        eye[1] -= 6;
    h.grounded = !h.swimming && world_v66_place(world, eye[0], eye[1], eye[2]);
    h.world = std::move(world);
    h.eye = eye;
    h.scene.placeDocuments([&h](const Vec3 &center, const Vec3 &, float &surface) {
        return worldFloorBelow(h.world, center, 10000.f, surface);
    });
    h.scene.setGroundProbe([&h](const Vec3 &center, float half) {
        // CAIHuman::UpdateMovement traces from one half-height above
        // to three below, including the current mover positions.
        auto top = center;
        top[1] += half;
        float floor;
        return worldFloorBelow(h.world, top, 4 * half, floor) ? floor + half : center[1];
    });
    h.scene.setFloorProjection([&h](const Vec3 &goal, float current) {
        float x = goal[0], y = goal[1] + 41, z = goal[2];
        const auto previous = h.world.start_y;
        h.world.start_y = goal[1];
        bool placed = world_v66_place(h.world, x, y, z);
        h.world.start_y = previous;
        // Never use a nearest-neighbour fallback to move an actor through a wall.
        return placed && x == goal[0] && z == goal[2] ? y - 47 : current;
    });
    return true;
}
bool Campaign::walk(float dx, float dz) {
    auto &h = *state;
    if (h.scene.movementBlocked() || !h.camera.allowsMovement())
        return false;
    if (!h.grounded || !h.player.m_bLevelStarted || h.exiting || h.failed || !std::isfinite(dx) ||
        !std::isfinite(dz) || std::abs(dx) > 128 || std::abs(dz) > 128)
        return false;
    auto &p = h.eye;
    const int steps = std::max(1, int(std::ceil(std::max(std::abs(dx), std::abs(dz)) / 6)));
    for (int i = 0; i < steps; ++i) {
        if (!h.grounded || h.exiting || h.failed)
            break;
        const auto previous = p;
        world_v66_walk(h.world, p[0], p[1], p[2], dx / steps, dz / steps);
        if (p != previous)
            h.enterWater(p);
        else if (dx || dz)
            h.enterWater({previous[0] + dx / steps, previous[1], previous[2] + dz / steps});
        // Cylinder dimensions and eye offset are shared with world_v66.cpp.
        touch({p[0], p[1] - 47, p[2]}, {14, 56, 14});
    }
    return true;
}
Vec3 Campaign::eye() const { return state->eye; }
Vec3 Campaign::cameraPosition() const { return state->camera.position(state->eye); }
const WorldV66 &Campaign::world() const { return state->world; }
float Campaign::yaw() const { return state->camera.yaw(); }
float Campaign::pitch() const { return state->camera.pitch(); }
float Campaign::roll() const { return state->camera.roll(); }
bool Campaign::cameraActive() const { return state->camera.active(); }
const std::string &Campaign::musicSegment() const { return state->music.segment(); }
int Campaign::musicIntensity() const { return state->music.intensity(); }
int Campaign::musicVolume() const { return state->music.volume(); }
uint32_t Campaign::musicGeneration() const { return state->music.generation(); }
bool Campaign::musicEnded(uint32_t generation) {
    return state->music.generation() == generation && state->music.advance();
}
bool Campaign::musicLocked() const { return state->music.locked(); }
void Campaign::look(float yaw, float pitch) { state->camera.look(yaw, pitch); }
void Campaign::setLook(float yaw, float pitch) { state->camera.setLook(yaw, pitch); }
bool Campaign::grounded() const { return state->grounded; }
bool Campaign::swimming() const { return state->swimming; }
bool Campaign::swim(float dx, float dy, float dz) {
    auto &h = *state;
    if (!h.swimming || !h.player.m_bLevelStarted || h.scene.movementBlocked() || !h.camera.allowsMovement() ||
        h.exiting || h.failed)
        return false;
    Vec3 delta{dx, dy, dz};
    float distance = 0;
    for (float v : delta) {
        if (!std::isfinite(v) || std::abs(v) > 128)
            return false;
        distance = std::max(distance, std::abs(v));
    }
    int steps = std::max(1, int(std::ceil(distance / 6)));
    for (int step = 0; step < steps && h.swimming && !h.exiting && !h.failed; ++step) {
        for (int i = 0; i < 3; ++i)
            if (delta[i]) {
                auto next = h.eye;
                next[i] += delta[i] / steps;
                if (h.movers.canSwim(h.world, next))
                    h.eye = next;
                else if (i != 1 && !h.liquid(next).water) {
                    auto dry = h.eye;
                    world_v66_walk(h.world, dry[0], dry[1], dry[2], next[0] - dry[0], next[2] - dry[2]);
                    if (dry[i] != h.eye[i] && !h.liquid(dry).water) {
                        h.eye = dry;
                        h.grounded = true;
                        h.swimming = false;
                        h.currentVelocity = {};
                        break;
                    }
                }
            }
        touch({h.eye[0], h.eye[1] - 47, h.eye[2]}, {14, 56, 14});
    }
    return true;
}
bool Campaign::canSkipCamera() const {
    const auto &h = *state;
    return h.player.m_bLevelStarted && !h.exiting && !h.failed && h.camera.active() &&
           h.scene.canSkipCamera();
}
unsigned Campaign::creditMode() const { return state->creditMode; }
float Campaign::creditElapsed() const { return state->creditMode ? state->elapsed - state->creditStart : 0.f; }
float Campaign::elapsed() const { return state->elapsed; }
const Intelligence &Campaign::documents() const { return state->scene.documents(); }
Campaign::Interaction Campaign::interaction(Vec3 direction) const {
    const auto &h = *state;
    if (!h.player.m_bLevelStarted || h.camera.active() || h.exiting || h.failed || !h.grounded ||
        h.scene.movementBlocked() || !h.camera.allowsMovement())
        return Interaction::None;
    const float norm = std::hypot(direction[0], direction[1], direction[2]);
    if (!std::isfinite(norm) || norm < .001f)
        return Interaction::None;
    for (auto &x : direction)
        x /= norm;
    float distance;
    auto kind = h.scene.interaction(h.eye, direction, 114.f, distance);
    return h.movers.focus(direction, h.eye, h.world, kind, distance);
}
bool Campaign::activate(Vec3 direction) {
    auto &h = *state;
    if (h.camera.active()) {
        if (!canSkipCamera() || !h.scene.skipCamera())
            return false;
        h.bind();
        h.flushScene();
        return true;
    }
    if (!h.player.m_bLevelStarted || h.exiting || h.failed || !h.grounded || h.scene.movementBlocked() ||
        !h.camera.allowsMovement())
        return false;
    h.bind();
    if (!h.movers.activate(direction, h.elapsed, h.eye, h.world,
                           [&](const Vec3 &dir, float reach) { return h.scene.activate(h.eye, dir, reach); }))
        return false;
    h.flushScene();
    h.flushMovers();
    return true;
}
bool Campaign::moverPosition(const std::string &name, Vec3 &pos) const {
    return state->movers.position(name, pos);
}
size_t Campaign::moverCount() const { return state->movers.count(); }
bool Campaign::actorPosition(const std::string &name, Vec3 &pos) const {
    return state->scene.actorPosition(name, pos);
}
bool Campaign::actorPose(size_t index, ActorPose &out) const { return state->scene.actorPose(index, out); }
std::string Campaign::actorAnimation(const std::string &name) const {
    ActorPose pose;
    return state->scene.actorPose(name, pose) ? pose.animation : std::string{};
}
std::vector<Event> Campaign::currentSounds() const {
    auto sounds = state->sounds.current();
    state->movers.appendCurrentSounds(sounds);
    return sounds;
}
void Campaign::soundFinished(const std::string &target) { state->sounds.finished(target); }
bool Campaign::dialogueFinished(const std::string &name, uint8_t choice, uint32_t decision) {
    auto &h = *state;
    if (!h.player.m_bLevelStarted || h.failed || !h.scene.dialogueFinished(name, choice, decision))
        return false;
    h.bind();
    h.flushScene();
    return true;
}
std::vector<Event> Campaign::currentDialogue() const { return state->scene.currentDialogue(); }
bool Campaign::dialogueAudioEnded(const std::string &name, uint8_t slot) {
    return state->scene.dialogueAudioEnded(name, slot);
}
bool Campaign::tick(float seconds) {
    auto &h = *state;
    if (!h.player.m_bLevelStarted || h.failed || !std::isfinite(seconds) || seconds < 0 || seconds > 1)
        return false;
    h.bind();
    const auto priorEye = h.eye;
    h.delta = seconds;
    h.elapsed += seconds;
    if (h.exiting)
        h.remaining = std::max(0.f, h.remaining - seconds);
    h.camera.tick(seconds);
    h.commands.Update();
    if (!h.failed) {
        h.scene.setPlayerPosition(h.world.ok ? Vec3{h.eye[0], h.eye[1] - 47, h.eye[2]} : h.player.pos);
        if (!h.scene.tick(seconds))
            return false;
        h.flushScene();
        h.movers.tick(h.elapsed, seconds, h.world, h.eye, h.grounded);
        h.flushMovers();
        // Platform motion, scripted transfers and attached triggers can
        // create new contacts without a movement key. Never re-fire a
        // stationary overlap on every frame or during an exit transition.
        if ((h.grounded || h.swimming) && !h.exiting && !h.failed)
            h.playerTouches({h.eye[0], h.eye[1] - 47, h.eye[2]}, {14, 56, 14}, h.eye != priorEye);
        h.actorTouches();
        if (seconds > 0 && h.swimming && !h.exiting && !h.failed && !h.scene.movementBlocked() &&
            h.camera.allowsMovement()) {
            // Apply the sum of authored accelerations using short bounded
            // integration steps. A blocked axis stops accumulating speed.
            const int count = int(std::ceil(seconds * 30.f));
            const float dt = seconds / count;
            for (int part = 0; part < count && h.swimming && !h.exiting && !h.failed; ++part) {
                const auto current = h.liquid(h.eye).current;
                const auto before = h.eye;
                Vec3 d{};
                for (int i = 0; i < 3; ++i) {
                    auto &v = h.currentVelocity[i];
                    v = current[i] ? std::clamp(v + current[i] * dt, -3840.f, 3840.f) : 0.f;
                    d[i] = std::clamp(v * dt, -128.f, 128.f);
                }
                if (d == Vec3{} || !swim(d[0], d[1], d[2]))
                    break;
                for (int i = 0; i < 3; ++i)
                    if (d[i] && std::abs((h.eye[i] - before[i]) - d[i]) > .05f)
                        h.currentVelocity[i] = 0;
            }
        }
        h.sounds.setListener(h.camera.position(h.eye));
        h.flushSounds();
    }
    for (auto &obj : h.triggers) {
        if (h.failed)
            break;
        if (obj->nextUpdate > 0 && h.elapsed >= obj->nextUpdate)
            obj->Update();
    }
    return true;
}
bool Campaign::send(const std::string &target, const std::string &message) {
    state->bind();
    return state->player.m_bLevelStarted && state->route(nullptr, target.c_str(), message.c_str());
}
void Campaign::touch(const Vec3 &center, const Vec3 &halfExtent) {
    auto &h = *state;
    if (!h.player.m_bLevelStarted || h.failed)
        return;
    for (size_t i = 0; i < 3; ++i)
        if (!std::isfinite(center[i]) || !std::isfinite(halfExtent[i]) || halfExtent[i] < 0)
            return;
    h.bind();
    h.playerTouches(center, halfExtent, true);
}
void Host::playerTouches(const Vec3 &center, const Vec3 &halfExtent, bool displaced) {
    for (auto &obj : triggers) {
        if (!obj->m_bPlayerTriggerable)
            continue;
        if (obj->m_hstrAttachToObject) {
            const auto previous = obj->pos;
            if (!obj->m_bAttached || !attachment(*obj->m_hstrAttachToObject, obj->pos))
                continue;
            if (!displaced && obj->pos == previous)
                continue;
        } else if (!displaced)
            continue;
        bool hit = true;
        for (unsigned i = 0; i < 3; ++i)
            hit = hit && std::abs(center[i] - obj->pos[i]) <= obj->m_vDims[i] + halfExtent[i];
        if (hit)
            obj->ObjectTouch(&player);
    }
}
std::vector<Event> Campaign::drain() { return std::exchange(state->events, {}); }
std::vector<uint32_t> Campaign::objectives(bool completed) const {
    const auto &list = completed ? state->stats.m_CompletedObjectives : state->stats.m_Objectives;
    return {list.dwObjectives, list.dwObjectives + list.nNumObjectives};
}
bool Campaign::exitRequested() const { return state->exiting; }
bool Campaign::failed() const { return state->failed; }
float Campaign::fadeSeconds() const { return state->fade; }
float Campaign::fadeRemaining() const { return state->remaining; }
Vec3 Campaign::spawn() const { return state->player.pos; }
} // namespace nolf

namespace nolf {
// This is a checkpoint for the bound command/trigger subsystem. It cannot
// replace a full engine save or a viewer camera bookmark.
std::string Campaign::save() const {
    auto &h = *state;
    if (!h.player.m_bLevelStarted || h.failed)
        return {};
    h.bind();
    Buffer out;
    // Keep checkpoints with no running credit roll readable by earlier clients.
    out.bytes = h.creditMode ? "LT2CB" : "LT2CA";
    out.put(h.identity);
    out.put(h.seed);
    out.put(h.elapsed);
    if (h.creditMode) {
        out.put(h.creditMode);
        out.put(h.creditStart);
    }
    out.put(h.fade);
    out.put(h.remaining);
    out.put<uint8>(h.grounded);
    out.put<uint8>(h.swimming);
    for (float coordinate : h.eye)
        out.put(coordinate);
    for (float velocity : h.currentVelocity)
        out.put(velocity);
    out.put<uint8>(h.exiting);
    h.stats.m_Objectives.Save(&h, &out);
    h.stats.m_CompletedObjectives.Save(&h, &out);
    h.commands.Save(&out);
    out.put<uint32>(h.triggers.size());
    for (auto &t : h.triggers) {
        t->Save(&out, 0);
        out.put(t->nextUpdate);
    }
    auto camera = h.camera.save();
    out.put<uint32>(camera.size());
    out.bytes.append(camera);
    auto score = h.music.save();
    out.put<uint32>(score.size());
    out.bytes.append(score);
    auto sounds = h.sounds.save();
    out.put<uint32>(sounds.size());
    out.bytes.append(sounds);
    auto scene = h.scene.save();
    out.put<uint32>(scene.size());
    out.bytes.append(scene);
    out.bytes.append(h.movers.save());
    out.put(fingerprint(out.bytes));
    return out.bytes;
}

bool Campaign::restore(const std::string &data) {
    auto &h = *state;
    const bool legacy = data.compare(0, 5, "LT2C8") == 0;
    const bool hasCredits = data.compare(0, 5, "LT2CB") == 0;
    const bool currentFormat = hasCredits || data.compare(0, 5, "LT2CA") == 0;
    if (!h.loaded || data.size() < 24 || data.size() > 4 * 1024 * 1024 ||
        (!legacy && !currentFormat && data.compare(0, 5, "LT2C9")))
        return false;
    Buffer in{data.substr(0, data.size() - 4), 5};
    uint32 checksum;
    std::memcpy(&checksum, data.data() + in.bytes.size(), 4);
    if (checksum != fingerprint(in.bytes) || h.identity != in.get<uint32>())
        return false;
    auto seed = in.get<uint32>();
    auto elapsed = in.number();
    const uint8 creditMode = hasCredits ? in.get<uint8>() : 0;
    const float creditStart = hasCredits ? in.number() : 0.f;
    if (hasCredits && (!in.ok || !creditMode || creditMode > 2 || creditStart < 0 || creditStart > elapsed))
        return false;
    auto fade = in.number();
    auto remaining = in.number();
    auto grounded = in.flag();
    auto swimming = in.flag();
    Vec3 eye{in.number(), in.number(), in.number()};
    Vec3 currentVelocity{};
    if (currentFormat)
        for (float &v : currentVelocity) {
            v = in.number();
            if ((!swimming && v != 0) || std::abs(v) > 3840.f)
                return false;
        }
    auto exiting = in.flag();
    if (elapsed < 0 || fade < 0 || remaining < 0 || remaining > fade || (grounded && !h.world.ok))
        return false;
    if (swimming && (grounded || !h.world.ok || !h.liquid(eye).water))
        return false;
    if (grounded && (eye[0] < h.world.minx || eye[0] > h.world.maxx || eye[1] < h.world.miny ||
                     eye[1] > h.world.maxy || eye[2] < h.world.minz || eye[2] > h.world.maxz))
        return false;
    CPlayerStats stats;
    for (auto *list : {&stats.m_Objectives, &stats.m_CompletedObjectives}) {
        if (!in.ok || in.cursor >= in.bytes.size() || uint8(in.bytes[in.cursor]) > MAX_OBJECTIVES)
            return false;
        list->Load(&h, &in);
    }
    // Decode into a temporary command manager and validate every trigger
    // before changing any live state. Bad data must leave the session usable.
    CCommandMgr commands;
    h.bind();
    commands.Load(&in);
    if (!in.ok || in.get<uint32>() != h.triggers.size())
        return false;
    std::vector<Trigger> pending;
    pending.reserve(h.triggers.size());
    for (const auto &trigger : h.triggers) {
        pending.emplace_back(*trigger);
        auto &tmp = pending.back();
        tmp.Load(&in, 0);
        tmp.nextUpdate = in.number();
        if (!in.ok || tmp.m_nActivationCount < 1 || tmp.m_nCurrentActivation < 0 ||
            tmp.m_nCurrentActivation >= tmp.m_nActivationCount || tmp.m_nNumTimesActivated < 0 ||
            tmp.m_nNumTimesActivated > tmp.m_nNumActivations || tmp.m_bActive == tmp.m_bDelayingActivate)
            return false;
    }
    auto cameraSize = in.get<uint32>();
    if (!in.ok || cameraSize > in.bytes.size() - in.cursor)
        return false;
    auto camera = h.camera;
    if (!camera.restore(in.bytes.substr(in.cursor, cameraSize)))
        return false;
    in.cursor += cameraSize;
    auto music = h.music;
    auto sounds = h.sounds;
    if (!legacy) {
        auto scoreSize = in.get<uint32>();
        if (!in.ok || scoreSize > in.bytes.size() - in.cursor ||
            !music.restore(in.bytes.substr(in.cursor, scoreSize)))
            return false;
        in.cursor += scoreSize;
        auto fxSize = in.get<uint32>();
        if (!in.ok || fxSize > in.bytes.size() - in.cursor ||
            !sounds.restore(in.bytes.substr(in.cursor, fxSize)))
            return false;
        in.cursor += fxSize;
    }
    sounds.setListener(camera.position(eye));
    sounds.drain();
    auto sceneSize = in.get<uint32>();
    if (!in.ok || sceneSize > in.bytes.size() - in.cursor)
        return false;
    auto previous = h.movers.save();
    auto sceneBytes = in.bytes.substr(in.cursor, sceneSize);
    in.cursor += sceneSize;
    if (!h.movers.restore(in.bytes.substr(in.cursor), h.world))
        return false;
    // New paths are derived from the saved lock state. Older saves recorded
    // static geometry legs only. Decode those, then replan from each actor.
    if (!currentFormat)
        h.scene.setDoorLookup({});
    bool restored = (!swimming || h.movers.canSwim(h.world, eye)) && h.scene.restore(sceneBytes);
    h.useDoorLocks();
    if (!restored) {
        h.movers.restore(previous, h.world);
        return false;
    }
    if (!currentFormat)
        h.scene.doorsChanged();
    h.camera = std::move(camera);
    h.music = std::move(music);
    h.sounds = std::move(sounds);
    h.commands = commands;
    h.stats = stats;
    h.seed = seed;
    h.elapsed = elapsed;
    h.creditMode = creditMode;
    h.creditStart = creditStart;
    h.fade = fade;
    h.remaining = remaining;
    h.eye = eye;
    h.grounded = grounded;
    h.swimming = swimming;
    h.currentVelocity = currentVelocity;
    for (auto &actor : h.actors)
        h.scene.actorPosition(actor.name, actor.pos);
    h.exiting = exiting;
    h.failed = false;
    h.events.clear();
    h.links.clear();
    h.player.m_bLevelStarted = 1;
    h.player.m_bNewLevel = 0;
    h.player.m_hstrStartLevelTriggerTarget.reset();
    h.player.m_hstrStartLevelTriggerMessage.reset();
    for (size_t i = 0; i < pending.size(); ++i) {
        auto &t = *h.triggers[i];
        t = std::move(pending[i]);
        t.m_hObject = &t;
        // Rebuild the attachment reference pose without adding a new touch.
        if (t.m_hstrAttachToObject && t.m_bAttached)
            h.attachment(*t.m_hstrAttachToObject, t.pos);
        if (t.m_hTouchObject)
            h.CreateInterObjectLink(&t, t.m_hTouchObject);
    }
    return true;
}
} // namespace nolf
