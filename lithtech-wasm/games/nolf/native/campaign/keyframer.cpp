// Private LT2 bindings for the checked 1.003 Key, KeyData and KeyFramer
// sources selected in prepare_keyframer.py. All engine handles stay per world.
#include "keyframer.h"
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <optional>
#include <strings.h>
#include <unordered_map>
#include <utility>

namespace nolf {
namespace {
namespace sdk {
using uint32 = uint32_t;
using LTBOOL = int;
using LTFLOAT = float;
using HSTRING = std::optional<std::string>;
using HOBJECT = void *;
using Rotation = std::array<float, 4>;
constexpr int LTTRUE = 1, TRUE = 1, LTFALSE = 0, LT_OK = 0;
constexpr auto LTNULL = nullptr;
constexpr int PARSE_MAXARGS = 30, PARSE_MAXARGLEN = 256;
constexpr int POSITION_KEY = 1, SOUND_KEY = 2, MESSAGE_KEY = 4, BPRINT_KEY = 8;
constexpr int QX = 0, QY = 1, QZ = 2, QW = 3;
constexpr auto ltsinf = sinf, ltcosf = cosf, ltacosf = acosf, ltsqrtf = sqrtf;
constexpr float MATH_PI = 3.14159265358979323846f, MATH_HALFPI = MATH_PI / 2;
constexpr auto WAVESTR_LINEAR = "LINEAR", WAVESTR_SINE = "SINE";
constexpr auto WAVESTR_SLOWOFF = "SLOWOFF", WAVESTR_SLOWON = "SLOWON";
enum WaveType { Wave_Linear, Wave_Sine, Wave_SlowOff, Wave_SlowOn };
enum KFWaveType { KFWAVE_LINEAR, KFWAVE_SINE, KFWAVE_SLOWOFF, KFWAVE_SLOWON };
using WaveFn = float (*)(float);
constexpr auto stricmp = strcasecmp, _stricmp = strcasecmp;
constexpr uint32 LTMAX(uint32 a, uint32 b) {
    return std::max(a, b);
}

struct LTVector {
    float x = 0, y = 0, z = 0;
    LTVector() = default;
    LTVector(float x, float y, float z) : x(x), y(y), z(z) {}
    LTVector(const Vec3 &a) : x(a[0]), y(a[1]), z(a[2]) {}
    operator Vec3() const { return {x, y, z}; }
    LTVector operator+(LTVector v) const { return {x + v.x, y + v.y, z + v.z}; }
    LTVector operator-(LTVector v) const { return {x - v.x, y - v.y, z - v.z}; }
    LTVector operator*(float s) const { return {x * s, y * s, z * s}; }
    bool Equals(LTVector v) const { return x == v.x && y == v.y && z == v.z; }
    float MagSqr() const { return x * x + y * y + z * z; }
    float Mag() const { return std::sqrt(MagSqr()); }
    float Dist(LTVector v) const { return (*this - v).Mag(); }
};
float VEC_DIST(LTVector a, LTVector b) {
    return a.Dist(b);
}
void VEC_LERP(LTVector &v, LTVector a, LTVector b, float t) {
    v = a + (b - a) * t;
}
Rotation euler(LTVector v);

struct ConParse {
    char *m_Args[PARSE_MAXARGS]{}, *m_pCommandPos = nullptr;
    int m_nArgs = 0;
    char m_ArgBuffer[PARSE_MAXARGS * (PARSE_MAXARGLEN + 1) + 1]{};
    void Init(char *buffer) { m_pCommandPos = buffer; }
    bool Parse();
    bool ParseFind(char *, bool, uint32);
};
struct ILTCommon {
    int Parse(ConParse *p) { return p->Parse() ? LT_OK : -1; }
};
struct GenericProp {
    std::string text;
    char *m_String = nullptr;
    LTVector m_Vec;
    float m_Float = 0;
    bool m_Bool = false;
    uint32 m_Long = 0;
};
struct ObjectCreateStruct;
struct ILTServer {
    const WorldObject *data = nullptr; // only during ReadProps or KeyData::Copy
    std::string name;
    ILTCommon common;
    ILTCommon *Common() { return &common; }
    HOBJECT ObjectToHandle(void *p) { return p; }
    void GetObjectPos(HOBJECT, LTVector *out) { *out = data->vector("Pos"); }
    void GetObjectRotation(HOBJECT, Rotation *out) { *out = euler(data->vector("Rotation")); }
    char *GetObjectName(HOBJECT) { return name.data(); }
    void GetPropRotationEuler(const char *key, LTVector *out) { *out = data->vector(key); }
    void GetPropReal(const char *key, float *out) { *out = data->number(key); }
    int GetPropGeneric(const char *key, GenericProp *out) {
        if (!data->find(key))
            return -1;
        out->text = data->text(key);
        out->m_String = out->text.data();
        out->m_Bool = data->flag(key);
        out->m_Float = data->number(key);
        out->m_Long = static_cast<uint32>(std::clamp(out->m_Float, 0.f, 65535.f));
        out->m_Vec = data->vector(key);
        return LT_OK;
    }
    HSTRING CreateString(const char *s) { return std::string(s); }
    HSTRING CopyString(const HSTRING &s) { return s; }
    char *GetStringData(HSTRING &s) { return s ? s->data() : nullptr; }
    void FreeString(HSTRING &s) { s.reset(); }
};
struct Fields {
    float m_fTimeStamp = 0, m_fSoundRadius = 0;
    LTVector m_vPitchYawRoll;
    HSTRING m_hstrSoundName, m_hstrMessageTarget, m_hstrMessageName, m_hstrBPrintMessage;
    uint32 m_LightFrames = 1;
};
struct Key : Fields {
    ILTServer properties;
    LTVector m_BezierPrevTangent, m_BezierNextTangent;
    LTBOOL ReadProp(ObjectCreateStruct *);
};
struct KeyData : Fields {
    HSTRING m_hstrName;
    LTVector m_vPos, m_BezierPrevCtrl, m_BezierNextCtrl;
    Rotation m_rRot{};
    int m_nKeyType = POSITION_KEY;
    bool m_bPrevValid = false, m_bNextValid = false;
    float m_fDistToLastKey = 0, m_fRealTime = 0;
    LTBOOL Copy(Key *);
};
struct KEYNODE {
    KeyData keyData;
    KEYNODE *pPrev = nullptr, *pNext = nullptr;
};
std::string folded(std::string s) {
    for (char &c : s)
        if (c >= 'A' && c <= 'Z')
            c += 'a' - 'A';
    return s;
}
struct Object {
    std::string name;
    LTVector position;
    Rotation rotation;
};
struct Binding {
    int index;
    LTVector offset;
    Rotation rotationOffset;
};
struct World {
    nolf::KeyFramer::TargetLookup targetLookup;
    std::vector<Object> objects;
    std::unordered_map<std::string, std::vector<int>> byName;
    std::vector<KeyEvent> events;
    LTVector targetPosition(int index) const {
        const auto &object = objects[index];
        Vec3 current{};
        if (targetLookup && targetLookup(object.name, current) &&
            std::all_of(current.begin(), current.end(), [](float v) { return std::isfinite(v); }))
            return current;
        return object.position;
    }
    void add(std::string name, const WorldObject &o) {
        byName[folded(name)].push_back(static_cast<int>(objects.size()));
        objects.push_back({std::move(name), o.vector("Pos"), euler(o.vector("Rotation"))});
    }
};
struct Motion {
    int target = -1;
    enum Direction { KFD_FORWARD, KFD_BACKWARD } m_eDirection = KFD_FORWARD;
    HSTRING m_hstrDestCmd;
    bool m_bActive = false, m_bPaused = false, m_bFinished = false;
    LTVector m_vCurPos, m_vTargetOffset;
    KEYNODE *m_pCurKey = nullptr, *m_pPosition1 = nullptr, *m_pPosition2 = nullptr,
            *m_pDestinationKey = nullptr;
    float m_fCurTime = 0, m_fKeyPercent = 0;
};
struct KeyFramer : ILTServer, Motion {
    World &world;
    KeyFramer *const g_pLTServer = this;
    explicit KeyFramer(World &w) : world(w) {}
    std::vector<Binding> bindings;
    std::vector<KEYNODE> keys;
    LTVector origin;
    float frame = 0;
    bool valid = true;
    HSTRING m_hstrObjectName, m_hstrTargetName, m_hstrBaseKeyName, m_hstrActiveSnd;
    bool m_bStartActive = false, m_bStartPaused = false, m_bLooping = false, m_bUseVelocity = false;
    bool m_bIgnoreOffsets = false, m_bPushObjects = false, m_bAlignToPath = false;
    static constexpr bool m_bFirstUpdate = false;
    WaveType m_RotationWave = Wave_Sine;
    KFWaveType m_eWaveform = KFWAVE_LINEAR;
    int m_nNumKeys = 0;
    KEYNODE *m_pKeys = nullptr, *m_pLastKey = nullptr;
    float m_fSoundRadius = 1000, m_fTotalPathTime = 0, m_fTotalDistance = 0, m_fVelocity = 0;
    float m_fEndTime = 0;

    LTBOOL ReadProps();
    void CalculateVelocityInfo();
    LTBOOL CalcCurPos(LTBOOL &);
    void ProcessCurrentKey();
    void TriggerMsg(HOBJECT, const char *);
    KEYNODE *FindKey(char *, KEYNODE * = nullptr, LTBOOL * = nullptr);
    void GoToKey(char *);
    void MoveToKey(ConParse);
    void On();
    void Off();
    void Pause();
    void Resume();
    void Forward();
    void Backward();
    void ToggleDir();
    void Update();

    float GetFrameTime() const { return frame; }
    void SetObjectName(char *s) { m_hstrObjectName = s; }
    void SetTarget(const char *);
    void DeferCommand(const ConParse &) { valid = false; }
    void CPrint(const char *, ...) { valid = false; }
    float finiteOffset(const char *);
    bool accepts(const std::string &);
    void GoActive(bool reset = true);
    void GoInActive();
    void ReachedDestination();
    void UpdateObjects(bool interpolate = true, bool teleport = false);
    void dispatch(const KeyData &);
};
#include "lt2_keyframer.inc"

Rotation euler(LTVector v) {
    float matrix[4][4];
    gr_SetupMatrixEuler(v, matrix);
    Rotation q;
    quat_ConvertFromMatrix(q.data(), matrix);
    return q;
}

Rotation along(LTVector v) {
    return euler({-std::atan2(v.y, std::hypot(v.x, v.z)), std::atan2(v.x, v.z), 0});
}

// Apply a rotation in local coordinates. AlignToPath uses the key's pitch
// and roll around the original right and forward vectors, but ignores yaw.
Rotation multiply(const Rotation &a, const Rotation &b) {
    return {a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1],
            a[3] * b[1] + a[1] * b[3] + a[2] * b[0] - a[0] * b[2],
            a[3] * b[2] + a[2] * b[3] + a[0] * b[1] - a[1] * b[0],
            a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]};
}

void KeyFramer::SetTarget(const char *s) {
    auto it = world.byName.find(folded(s ? s : ""));
    target = it == world.byName.end() ? -1 : it->second.front();
}
float KeyFramer::finiteOffset(const char *s) {
    char *end = nullptr;
    float v = std::strtof(s, &end);
    if (!std::isfinite(v) || end == s || *end || std::abs(v) > 1e8f) {
        valid = false;
        return 0;
    }
    return v;
}
// Validate compound commands before mutating any key cursor or target.
// In particular a missing MOVETO argument must not reuse the prior token.
bool KeyFramer::accepts(const std::string &message) {
    ConParse parse;
    parse.Init(const_cast<char *>(message.c_str())); // SDK parser reads this string
    bool any = false;
    valid = true;
    while (parse.Parse()) {
        if (!parse.m_nArgs)
            continue;
        const auto verb = folded(parse.m_Args[0]);
        if (std::none_of(std::begin(commands), std::end(commands),
                         [&](const char *op) { return !strcasecmp(op, verb.c_str()); }))
            return false;
        if ((verb == "goto" || verb == "moveto") && (parse.m_nArgs < 2 || !FindKey(parse.m_Args[1])))
            return false;
        if (verb == "target" && parse.m_nArgs < 2)
            return false;
        if (verb == "targetoffset") {
            if (parse.m_nArgs < 4)
                return false;
            for (int i = 1; i <= 3; ++i)
                finiteOffset(parse.m_Args[i]);
            if (!valid)
                return false;
        }
        any = true;
    }
    return any;
}
void KeyFramer::GoActive(bool reset) {
    if (m_bActive || !m_pKeys || bindings.empty())
        return;
    m_bActive = true;
    m_bFinished = false;
    if (reset) {
        const bool forward = m_eDirection == KFD_FORWARD;
        m_fCurTime = forward ? 0.f : m_fEndTime;
        m_pCurKey = forward ? m_pKeys : m_pLastKey;
        m_vCurPos = m_pCurKey->keyData.m_vPos;
    }
    if (m_hstrActiveSnd) {
        auto &obj = world.objects[bindings.front().index];
        KeyEvent event{KeyEvent::StartSound, name, *m_hstrActiveSnd, obj.position};
        event.radius = m_fSoundRadius;
        world.events.push_back(std::move(event));
    }
}
void KeyFramer::GoInActive() {
    if (m_bActive && m_hstrActiveSnd)
        world.events.push_back({KeyEvent::StopSound, name, *m_hstrActiveSnd});
    m_bActive = false;
}
void KeyFramer::dispatch(const KeyData &key) {
    if (key.m_nKeyType & SOUND_KEY) {
        KeyEvent event{KeyEvent::Sound, name, *key.m_hstrSoundName, origin};
        event.radius = key.m_fSoundRadius;
        world.events.push_back(std::move(event));
    }
    if (key.m_nKeyType & MESSAGE_KEY)
        world.events.push_back({KeyEvent::Message, *key.m_hstrMessageTarget, *key.m_hstrMessageName});
    if (key.m_nKeyType & BPRINT_KEY)
        world.events.push_back({KeyEvent::Print, name, *key.m_hstrBPrintMessage});
}
void KeyFramer::ReachedDestination() {
    Pause();
    if (m_hstrDestCmd) {
        world.events.push_back({KeyEvent::Command, name, *m_hstrDestCmd});
        m_hstrDestCmd.reset();
    }
}

void KeyFramer::UpdateObjects(bool, bool teleport) {
    if (!m_pPosition1 || !m_pPosition2)
        return;
    const auto &a = m_pPosition1->keyData;
    const auto &b = m_pPosition2->keyData;
    LTBOOL atKey = false;
    const bool forward = m_eDirection == KFD_FORWARD;
    // GOTO already sampled the exact key. Do not take a second velocity
    // step or divide by the length of a terminal key joined to itself.
    if (teleport) {
        m_fKeyPercent = forward ? 0.f : 1.f;
    } else if (m_bUseVelocity && a.m_vPos.Equals(b.m_vPos)) {
        m_vCurPos = b.m_vPos;
        m_fKeyPercent = forward ? 0.f : 1.f;
        atKey = true;
    } else if (!CalcCurPos(atKey)) {
        return;
    }
    Rotation q;
    if (atKey)
        q = forward ? b.m_rRot : a.m_rRot;
    else
        quat_Slerp(q.data(), a.m_rRot.data(), b.m_rRot.data(), GetWaveFn(m_RotationWave)(m_fKeyPercent));
    const auto lookAt = target >= 0 ? world.targetPosition(target) + m_vTargetOffset : LTVector{};
    for (const auto &binding : bindings) {
        auto &object = world.objects[binding.index];
        LTVector pos = m_bIgnoreOffsets ? m_vCurPos : m_vCurPos + binding.offset;
        Rotation rotation = q;
        if (target >= 0) {
            const auto dir = lookAt - pos;
            if (dir.MagSqr() > 0)
                rotation = along(dir);
        } else {
            if (m_bAlignToPath) {
                const auto dir = forward ? pos - object.position : object.position - pos;
                if (dir.MagSqr() > 0) {
                    LTVector pyr;
                    VEC_LERP(pyr, a.m_vPitchYawRoll, b.m_vPitchYawRoll, m_fKeyPercent);
                    rotation = multiply(along(dir), multiply(euler({0, 0, pyr.z}), euler({pyr.x, 0, 0})));
                }
            }
            // LT2's AddRotationValues uses component-wise quaternion offsets.
            if (!m_bIgnoreOffsets)
                for (size_t i = 0; i < 4; ++i)
                    rotation[i] += binding.rotationOffset[i];
        }
        object.position = pos;
        object.rotation = rotation;
        world.events.push_back({KeyEvent::Transform, object.name, name, pos, rotation, 0,
                                m_bPushObjects && !teleport, teleport});
    }
}
} // namespace sdk

uint32_t fingerprint(const std::string &text, uint32_t hash = 2166136261u) {
    for (unsigned char c : text)
        hash = (hash ^ c) * 16777619u;
    return hash;
}
using Track = sdk::KeyFramer;
using Sources = std::unordered_map<std::string, std::vector<const WorldObject *>>;

// Match SDK CreateKeyList. Key zero is "base0", followed by "base01" etc.
// Stop on the first gap. A Key is removed once the framer has acquired it.
bool bind(Track &t, Sources &available) {
    using namespace sdk;
    if (!t.m_hstrBaseKeyName || !t.m_hstrObjectName)
        return false;
    ConParse names;
    names.Init(t.m_hstrObjectName->data());
    while (names.Parse()) {
        if (!names.m_nArgs)
            continue;
        auto found = t.world.byName.find(folded(names.m_Args[0]));
        if (found != t.world.byName.end())
            for (int index : found->second)
                t.bindings.push_back({index, {}, {}});
    }
    if (t.bindings.empty())
        return false;
    const std::string base = folded(*t.m_hstrBaseKeyName);
    for (int n = 0;; ++n) {
        auto it = available.find(base + (n > 0 && n < 10 ? "0" : "") + std::to_string(n));
        if (it == available.end())
            break;
        for (auto *obj : it->second) {
            Key key;
            key.properties.data = obj;
            key.properties.name = obj->text("Name");
            auto &data = t.keys.emplace_back().keyData;
            if (!key.ReadProp(nullptr) || !data.Copy(&key) || data.m_fTimeStamp < 0)
                return false;
            t.m_fEndTime += data.m_fTimeStamp;
            data.m_fRealTime = t.m_fEndTime;
        }
        available.erase(it);
    }
    if (t.keys.empty() || !std::isfinite(t.m_fEndTime))
        return false;
    t.m_nNumKeys = static_cast<int>(t.keys.size());
    t.m_pKeys = t.keys.data();
    t.m_pLastKey = &t.keys.back();
    for (size_t i = 1; i < t.keys.size(); ++i) {
        t.keys[i - 1].pNext = &t.keys[i];
        t.keys[i].pPrev = &t.keys[i - 1];
    }
    if (t.m_bUseVelocity) {
        t.CalculateVelocityInfo();
        if (!std::isfinite(t.m_fVelocity))
            return false;
    }
    const auto &first = t.m_pKeys->keyData;
    for (auto &b : t.bindings) {
        const auto &obj = t.world.objects[b.index];
        b.offset = obj.position - first.m_vPos;
        for (int i = 0; i < 4; ++i)
            b.rotationOffset[i] = obj.rotation[i] - first.m_rRot[i];
    }
    if (t.m_hstrTargetName)
        t.SetTarget(t.m_hstrTargetName->c_str());
    if (t.m_bStartActive || t.m_bStartPaused)
        t.GoActive();
    if (t.m_bStartPaused)
        t.Pause();
    return true;
}
} // namespace

struct KeyFramer::State : sdk::World {
    std::vector<std::unique_ptr<Track>> tracks;
    std::vector<int> moved;
    uint32_t identity = 2166136261u;
};
KeyFramer::KeyFramer() = default;
KeyFramer::~KeyFramer() = default;

bool KeyFramer::load(const std::vector<WorldObject> &objects) {
    if (objects.size() > 65535)
        return false;
    auto next = std::make_unique<State>();
    Sources keys;
    int ordinal = 0;
    for (const auto &obj : objects) {
        next->identity = fingerprint(obj.type, next->identity);
        for (const auto &prop : obj.properties)
            next->identity = fingerprint(prop.bytes, fingerprint(prop.name, next->identity) ^ prop.type);
        std::string name = obj.text("Name");
        if (name.empty() && obj.type != "CinematicTrigger")
            continue;
        if (obj.type == "Key") {
            keys[sdk::folded(name)].push_back(&obj);
            continue;
        }
        if (!name.empty())
            next->add(name, obj);
        const bool cinematic = obj.type == "CinematicTrigger";
        if (cinematic) {
            ++ordinal;
            if (obj.flag("CreateCamera"))
                next->add(name + "_CAM" + std::to_string(ordinal), obj);
            if (!obj.flag("CreateKeyFramer"))
                continue;
        } else if (obj.type != "KeyFramer")
            continue;
        auto track = std::make_unique<Track>(*next);
        track->data = &obj;
        track->name = cinematic ? name + "_KF" + std::to_string(ordinal) : name;
        track->origin = obj.vector("Pos");
        if (!track->ReadProps())
            return false;
        track->data = nullptr;
        if (cinematic)
            track->m_hstrObjectName = name + "_CAM" + std::to_string(ordinal);
        next->tracks.push_back(std::move(track));
    }
    // Bind only after every named object (including embedded cameras) exists.
    // Like the SDK, a missing track or object leaves that controller inactive.
    auto &tracks = next->tracks;
    tracks.erase(std::remove_if(tracks.begin(), tracks.end(), [&](auto &t) { return !bind(*t, keys); }),
                 tracks.end());
    auto &moved = next->moved;
    for (const auto &t : tracks)
        for (const auto &binding : t->bindings)
            moved.push_back(binding.index);
    std::sort(moved.begin(), moved.end());
    moved.erase(std::unique(moved.begin(), moved.end()), moved.end());
    state = std::move(next);
    return true;
}

void KeyFramer::setTargetLookup(TargetLookup lookup) {
    if (state)
        state->targetLookup = std::move(lookup);
}

bool KeyFramer::send(const std::string &name, const std::string &message) {
    if (!state || name.empty() || message.empty() || message.size() > 8192 ||
        name.find('\0') != std::string::npos || message.find('\0') != std::string::npos)
        return false;
    bool handled = false;
    for (auto &track : state->tracks) {
        if (strcasecmp(track->name.c_str(), name.c_str()))
            continue;
        if (!track->accepts(message))
            continue;
        track->TriggerMsg(nullptr, message.c_str());
        handled |= track->valid;
    }
    return handled;
}
bool KeyFramer::tick(float seconds) {
    if (!state || !std::isfinite(seconds) || seconds < 0 || seconds > 1)
        return false;
    for (auto &track : state->tracks) {
        if (!track->m_bActive)
            continue;
        track->frame = seconds;
        track->Update();
        if (track->m_bFinished)
            state->events.push_back({KeyEvent::Finished, track->name, {}});
    }
    return true;
}
std::vector<KeyEvent> KeyFramer::drain() {
    return state ? std::exchange(state->events, {}) : std::vector<KeyEvent>{};
}

namespace {
struct Checkpoint {
    std::string bytes;
    size_t cursor = 4;
    bool ok = true;
    template <class T> void put(T value) {
        bytes.append(reinterpret_cast<const char *>(&value), sizeof(value));
    }
    template <class T> T get() {
        T value{};
        if (!ok || cursor > bytes.size() || sizeof(value) > bytes.size() - cursor) {
            ok = false;
            return value;
        }
        std::memcpy(&value, bytes.data() + cursor, sizeof(value));
        cursor += sizeof(value);
        return value;
    }
    float number() {
        auto v = get<float>();
        if (!std::isfinite(v) || std::abs(v) > 1e8f)
            ok = false;
        return v;
    }
    void vector(sdk::LTVector v) {
        put(v.x);
        put(v.y);
        put(v.z);
    }
    sdk::LTVector vector() { return {number(), number(), number()}; }
};
} // namespace

// Private host checkpoint. The immutable DAT bindings and raw engine
// pointers are never serialized. A one-based local key index replaces each
// pointer and zero denotes null, including a GOTO past the final key.
std::string KeyFramer::save() const {
    if (!state)
        return {};
    Checkpoint b{"KF01"};
    b.put(state->identity);
    b.put<uint32_t>(state->tracks.size());
    for (const auto &t : state->tracks) {
        b.put<uint8_t>(t->m_bActive | t->m_bPaused << 1 | t->m_bFinished << 2 | t->m_eDirection << 3);
        b.put<int32_t>(t->target);
        b.put(t->m_fCurTime);
        b.put(t->m_fKeyPercent);
        b.vector(t->m_vCurPos);
        b.vector(t->m_vTargetOffset);
        for (const auto *node : {t->m_pCurKey, t->m_pPosition1, t->m_pPosition2, t->m_pDestinationKey})
            b.put<uint32_t>(node ? node - t->m_pKeys + 1 : 0);
        b.put<uint16_t>(t->m_hstrDestCmd ? t->m_hstrDestCmd->size() : 0);
        if (t->m_hstrDestCmd)
            b.bytes.append(*t->m_hstrDestCmd);
    }
    // Old positions determine the next AlignToPath and moving TARGET sample.
    for (auto index : state->moved)
        b.vector(state->objects[index].position);
    b.put(fingerprint(b.bytes));
    return b.bytes;
}
bool KeyFramer::restore(const std::string &data) {
    if (!state || data.size() < 16 || data.size() > 4 * 1024 * 1024 || data.compare(0, 4, "KF01"))
        return false;
    Checkpoint b{data.substr(0, data.size() - 4)};
    uint32_t digest;
    std::memcpy(&digest, data.data() + b.bytes.size(), sizeof(digest));
    if (fingerprint(b.bytes) != digest || b.get<uint32_t>() != state->identity ||
        b.get<uint32_t>() != state->tracks.size())
        return false;
    std::vector<sdk::Motion> pending;
    for (const auto &t : state->tracks) {
        auto &m = pending.emplace_back();
        auto flags = b.get<uint8_t>();
        m.m_bActive = flags & 1;
        m.m_bPaused = flags & 2;
        m.m_bFinished = flags & 4;
        m.m_eDirection = flags & 8 ? Track::KFD_BACKWARD : Track::KFD_FORWARD;
        m.target = b.get<int32_t>();
        m.m_fCurTime = b.number();
        m.m_fKeyPercent = b.number();
        m.m_vCurPos = b.vector();
        m.m_vTargetOffset = b.vector();
        if (!b.ok || flags > 15 || (m.m_bActive && (m.m_bPaused || m.m_bFinished)) || m.target < -1 ||
            m.target >= static_cast<int>(state->objects.size()) || m.m_fKeyPercent < 0 || m.m_fKeyPercent > 1)
            return false;
        for (auto **node : {&m.m_pCurKey, &m.m_pPosition1, &m.m_pPosition2, &m.m_pDestinationKey}) {
            auto index = b.get<uint32_t>();
            if (index > t->keys.size())
                return false;
            *node = index ? t->m_pKeys + index - 1 : nullptr;
        }
        auto length = b.get<uint16_t>();
        if (!b.ok || length > sdk::PARSE_MAXARGLEN || length > b.bytes.size() - b.cursor)
            return false;
        if (length) {
            m.m_hstrDestCmd = b.bytes.substr(b.cursor, length);
            if (m.m_hstrDestCmd->find('\0') != std::string::npos)
                return false;
            b.cursor += length;
        }
    }
    std::vector<sdk::LTVector> positions;
    for (size_t i = 0; i < state->moved.size(); ++i)
        positions.push_back(b.vector());
    if (!b.ok || b.cursor != b.bytes.size())
        return false;
    for (size_t i = 0; i < pending.size(); ++i)
        static_cast<sdk::Motion &>(*state->tracks[i]) = std::move(pending[i]);
    for (size_t i = 0; i < positions.size(); ++i)
        state->objects[state->moved[i]].position = positions[i];
    state->events.clear();
    return true;
}
} // namespace nolf
