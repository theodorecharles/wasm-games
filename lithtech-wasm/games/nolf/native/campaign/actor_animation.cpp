// Timing and presentation cues for supplied NOLF ABC files. The host owns timeline
// dispatch. All geometry, transforms and unrelated key strings are skipped.
#include "actor_animation.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <string_view>
#include <utility>

namespace nolf {
namespace {
using View = std::string_view;
std::string lower(View input) {
    std::string value(input);
    for (char &c : value)
        if (c >= 'A' && c <= 'Z')
            c += 'a' - 'A';
    return value;
}
bool component(View s) {
    return !s.empty() && s.size() <= 128 &&
           s.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_ -") ==
               View::npos;
}
bool validName(View s) {
    return !s.empty() && s.size() <= 255 &&
           std::all_of(s.begin(), s.end(), [](unsigned char c) { return c >= 32 && c != 127; });
}
// CCharacter::HandleModelString strips CMD and forwards valid commands.
// Keep this catalog's scope to a single MSG with no compound syntax, then
// require an exact match against the scene's known presentation messages.
std::string timelineMessage(View text) {
    if (text.empty() || text.size() >= 255)
        return {};
    std::string result;
    for (unsigned i = 0; i < 4; ++i) {
        auto start = text.find_first_not_of(" \t");
        if (start == View::npos)
            return {};
        text.remove_prefix(start);
        auto word = text.substr(0, text.find_first_of(" \t"));
        if (i == 0) {
            if (lower(word) != "cmd")
                return {};
        } else {
            if (!result.empty())
                result += ' ';
            result += lower(word);
        }
        text.remove_prefix(word.size());
    }
    return text.find_first_not_of(" \t") == View::npos ? result : std::string{};
}
uint32_t hash(View bytes) {
    uint32_t value = 2166136261u;
    for (unsigned char c : bytes)
        value = (value ^ c) * 16777619u;
    return value;
}
template <class T> void put(std::string &bytes, T value) {
    bytes.append(reinterpret_cast<const char *>(&value), sizeof(value));
}

struct Reader {
    View data;
    bool skip(size_t count) {
        if (count > data.size())
            return false;
        data.remove_prefix(count);
        return true;
    }
    template <class T> bool get(T &v) {
        if (data.size() < sizeof(v))
            return false;
        std::memcpy(&v, data.data(), sizeof(v));
        data.remove_prefix(sizeof(v));
        return true;
    }
    bool text(View &s) {
        uint16_t n;
        if (!get(n) || data.size() < n)
            return false;
        s = data.substr(0, n);
        data.remove_prefix(n);
        return true;
    }
};

// The v11/v12 wrapper stores a length-prefixed section name and an absolute
// offset to the next header. Restrict every reader to its own section.
bool sections(View file, Reader &header, Reader &children, Reader &animation, Reader &bindings) {
    if (file.size() > 32 * 1024 * 1024)
        return false;
    size_t start = 0;
    for (unsigned i = 0; i < 32; ++i) {
        Reader cursor{file.substr(start)};
        View name;
        uint32_t next;
        if (!cursor.text(name) || !cursor.get(next) || name.empty())
            return false;
        size_t first = file.size() - cursor.data.size(), end = next == UINT32_MAX ? file.size() : next;
        if (end < first || end > file.size())
            return false;
        Reader *target = nullptr;
        if (name == "Header" && i == 0)
            target = &header;
        else if (name == "ChildModels")
            target = &children;
        else if (name == "Animation")
            target = &animation;
        else if (name == "AnimBindings")
            target = &bindings;
        if (target) {
            if (!target->data.empty() || end == first)
                return false;
            target->data = file.substr(first, end - first);
        }
        if (next == UINT32_MAX)
            return true;
        start = next;
    }
    return false;
}
} // namespace

bool ActorAnimation::start(const std::string &name, bool loop, uint32_t durationMs) {
    if (!validName(name))
        return false;
    clip = name;
    repeat = loop;
    pending = false;
    duration = durationMs;
    elapsed = 0;
    return true;
}
bool ActorAnimation::tick(float seconds, uint32_t firstMessageMs) {
    if (!active() || !std::isfinite(seconds) || seconds < 0 || !duration)
        return false;
    if (duration == immediate)
        return finish();
    pending = false;
    elapsed += double(seconds) * 1000.;
    // LT's tracker checks whole milliseconds strictly past the final key.
    if (elapsed < double(duration) + 1.)
        return false;
    if (!repeat)
        return finish();
    elapsed = std::fmod(elapsed, double(duration));
    pending = firstMessageMs < std::floor(elapsed);
    return false;
}
bool ActorAnimation::finish() {
    if (!active() || repeat)
        return false;
    stop();
    return true;
}
void ActorAnimation::stop() { *this = ActorAnimation{}; }

std::string ActorAnimation::save() const {
    // Only a wrapped loop with as-yet unscanned cues needs a marker.
    // NAA1 playheads already delivered every preceding key.
    std::string bytes = pending ? "NAA2" : "NAA1";
    put(bytes, uint16_t(clip.size()));
    bytes += clip;
    put(bytes, uint8_t(repeat));
    put(bytes, duration);
    put(bytes, elapsed);
    put(bytes, hash(bytes));
    return bytes;
}
bool ActorAnimation::restore(const std::string &bytes) {
    const bool deferred = !bytes.compare(0, 4, "NAA2");
    if (bytes.size() < 23 || bytes.size() > 278 || (!deferred && bytes.compare(0, 4, "NAA1")))
        return false;
    Reader input{View(bytes).substr(4)};
    View name;
    uint8_t loop;
    uint32_t length, checksum;
    double time;
    if (!input.text(name) || !input.get(loop) || loop > 1 || !input.get(length) || !input.get(time) ||
        !input.get(checksum) || !input.data.empty() ||
        checksum != hash(View(bytes).substr(0, bytes.size() - 4)) || !std::isfinite(time) || time < 0 ||
        time >= double(length) + 1. || ((!length || length == immediate) && time != 0) ||
        (deferred && (!loop || length == immediate || time < 1 || time >= length)) ||
        (name.empty() ? (loop || length || time != 0) : !validName(name)))
        return false;
    clip = name;
    repeat = loop;
    pending = deferred;
    duration = length;
    elapsed = time;
    return true;
}

bool ActorAnimationCatalog::load(const std::vector<WorldObject> &objects, const ReadModel &reader) {
    if (objects.size() > 65535)
        return false;
    ActorAnimationCatalog next;
    next.read = reader;
    auto identifier = [](const std::string &name) {
        return !name.empty() && name.size() <= 128 &&
               name.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789_-") == std::string::npos;
    };
    // The authored one-shot cues have no general command permission. Require
    // a unique, initially silent emitter and the matching passive sound role.
    std::map<std::string, const WorldObject *> named;
    for (const auto &object : objects) {
        auto name = lower(object.text("Name"));
        if (identifier(name)) {
            auto [it, added] = named.emplace(std::move(name), &object);
            if (!added)
                it->second = nullptr;
        }
    }
    auto unique = [&](const std::string &name, View type) -> const WorldObject * {
        auto it = named.find(name);
        if (it == named.end() || !it->second || lower(it->second->type) != type)
            return nullptr;
        return it->second;
    };
    auto oneShot = [&](const std::string &name, View sound) {
        auto *emitter = unique(name, "soundfx");
        if (!emitter || emitter->flag("Loop", true) || emitter->flag("StartOn", true))
            return false;
        auto file = lower(emitter->text("Sound"));
        std::replace(file.begin(), file.end(), '\\', '/');
        return file == sound;
    };
    for (const auto &[name, file] :
         {std::pair{"rufflefolders", "snd/event/folders.wav"}, std::pair{"keys", "snd/event/keys.wav"},
          std::pair{"cardoor", "snd/doors/caropen1.wav"}, std::pair{"bellring", "snd/doors/elevbell.wav"}})
        if (oneShot(name, file))
            next.timelineMessages.insert(std::string("msg ") + name + " on");

    // The title's prop cue fans out to two sounds and a four-key path.
    // Validate the whole relay, including the unused slots, before allowing
    // the model key. Keep dispatch and timing in the original scene scripts.
    auto passiveRelay = [&]() {
        auto *relay = unique("trashtrigger", "trigger");
        if (!relay || relay->flag("WeightedTrigger") || relay->flag("TimedTrigger") ||
            relay->flag("TriggerTouch") || !relay->text("MessageTouch").empty() ||
            !relay->text("ActivationSound").empty() || named.count("sdf") ||
            !oneShot("catscreech", "snd/event/cat.wav") || !oneShot("trashcansound", "snd/event/kickcan.wav"))
            return false;
        const View targets[] = {"sdf", "sdf", "trashcansound"};
        const View messages[] = {"msg catscreech on", "msg trashframer on", "on"};
        for (unsigned i = 0; i < 10; ++i) {
            auto suffix = std::to_string(i + 1);
            if (lower(relay->text("TargetName" + suffix)) != (i < 3 ? targets[i] : View{}) ||
                lower(relay->text("MessageName" + suffix)) != (i < 3 ? messages[i] : View{}))
                return false;
        }
        auto *track = unique("trashframer", "keyframer");
        if (!track || lower(track->text("ObjectName")) != "trashcan" || !unique("trashcan", "door") ||
            lower(track->text("BaseKeyName")) != "trashkey" || track->flag("StartActive") ||
            track->flag("StartPaused") || track->flag("Looping") || !track->text("ActiveSound").empty() ||
            !track->text("TargetName").empty() || named.count("trashkey04"))
            return false;
        for (auto name : {"trashkey0", "trashkey01", "trashkey02", "trashkey03"}) {
            auto *key = unique(name, "key");
            if (!key || !key->text("MessageTarget").empty() || !key->text("MessageName").empty() ||
                !key->text("SoundName").empty() || !key->text("BPrintMessage").empty())
                return false;
        }
        return true;
    };
    if (passiveRelay())
        next.timelineMessages.insert("msg trashtrigger trigger");

    // CinematicTrigger names vary by scene. Collect their exact commands
    // first, since an intermediary trigger may precede its recipient.
    std::set<std::string> cinematic;
    for (const auto &object : objects) {
        if (lower(object.type) != "cinematictrigger")
            continue;
        const auto name = lower(object.text("Name"));
        if (identifier(name)) {
            cinematic.insert("msg " + name + " on");
            cinematic.insert("msg " + name + " off");
        }
    }
    // LT2 Trigger exposes ten target/message pairs. Only a single direct
    // cinematic command qualifies an otherwise unnamed camera relay.
    auto forwardsCinematic = [&](const WorldObject &object) {
        bool found = false;
        for (unsigned i = 1; i <= 10; ++i) {
            const auto suffix = std::to_string(i);
            auto message = lower(object.text("MessageName" + suffix));
            if (message.empty())
                continue;
            if (found || !cinematic.count(message) || object.text("TargetName" + suffix).empty())
                return false;
            found = true;
        }
        return found;
    };
    for (const auto &object : objects) {
        auto type = lower(object.type);
        if (type == "trigger") {
            const auto name = lower(object.text("Name"));
            if (!identifier(name))
                continue;
            const auto last = name.find_last_not_of("0123456789");
            const bool camera = last != std::string::npos && last >= 2 && last + 1 < name.size() &&
                                name.compare(last - 2, 3, "cam") == 0;
            if (camera || forwardsCinematic(object))
                next.timelineMessages.insert("msg " + name + " trigger");
            continue;
        }
        if (type.find("ai_neutral_") != 0 && type.find("ai_good_") != 0 && type.find("ai_bad_") != 0)
            continue;
        // AIUtils supplies the class suffix. ModelButeMgr::GetModelFilename
        // combines it with the authored ModelStyle and cinematic extension.
        auto key = lower(object.text("Name")), model = type.substr(type.find('_', 3) + 1);
        auto style = lower(object.text("ModelStyle")), extension = lower(object.text("CinematicExtension"));
        if (!validName(key) || !component(model) || !component(style) ||
            (!extension.empty() && !component(extension)))
            continue;
        std::string path = "CHARS/MODELS/" + model + "_" + style + extension;
        auto [entry, added] = next.models.emplace(key, path);
        if (!added && entry->second != path)
            entry->second.clear(); // ambiguous recipient
    }
    next.timelineMessages.merge(cinematic);
    *this = std::move(next);
    return true;
}

bool ActorAnimationCatalog::parse(const std::string &bytes, Metadata &metadata) const {
    Reader header, children, animation, bindings;
    if (!sections(bytes, header, children, animation, bindings))
        return false;
    uint32_t version, keyCount, clipCount, nodes, childCount, declared;
    if (!header.get(version) || (version != 11 && version != 12) || !header.get(keyCount) ||
        keyCount > 1000000 || !header.get(clipCount) || clipCount > 8192 || !header.get(nodes) || !nodes ||
        nodes > 1024 || !header.skip(4) || !header.get(childCount) || !childCount || childCount > 64 ||
        !children.get(declared) || declared != childCount)
        return false;
    const size_t stride = nodes * 28; // v11/v12 have seven float slots per node per key.
    for (uint32_t i = 0; i < childCount; ++i) {
        if (i) {
            View file;
            if (!children.text(file) || file.size() <= 4 || lower(file.substr(file.size() - 4)) != ".abc")
                return false;
            file.remove_suffix(4);
            if (!component(file))
                return false;
            metadata.children.emplace_back("CHARS/MODELS/" + lower(file));
        }
        if (!children.skip(4 + stride))
            return false;
    }
    if (!children.data.empty() || !animation.get(declared) || declared != clipCount)
        return false;
    size_t messageCount = 0;
    for (uint32_t i = 0; i < clipCount; ++i) {
        Clip clip;
        View name;
        uint32_t count;
        // Dimensions, name, weight set, then (v12 only) blend interval.
        // The interval is independent of the final key time.
        if (!animation.skip(12) || !animation.text(name) || !validName(name) ||
            !animation.skip(version == 12 ? 8 : 4) || !animation.get(count) || count == 0 || count > keyCount)
            return false;
        keyCount -= count;
        uint32_t last = 0;
        for (uint32_t j = 0; j < count; ++j) {
            uint32_t ms;
            View text;
            if (!animation.get(ms) || ms < last || ms == ActorAnimation::immediate || !animation.text(text))
                return false;
            // LT's tracker resets a static pose without scanning any strings.
            // A single key may complete an action, but cannot fire its MSG.
            if (count > 1 && !text.empty() && !timelineMessages.empty()) {
                auto payload = timelineMessage(text);
                if (!payload.empty() && timelineMessages.count(payload)) {
                    if (++messageCount > 8192)
                        return false;
                    clip.messages.push_back({ms, std::move(payload)});
                }
            }
            last = ms;
        }
        if (count > animation.data.size() / stride || !animation.skip(count * stride))
            return false;
        clip.duration = (count == 1 || !last) ? ActorAnimation::immediate : last;
        if (!metadata.clips.emplace(lower(name), std::move(clip)).second)
            return false;
    }
    if (keyCount || !animation.data.empty())
        return false;
    // Parent animation bindings override child dimensions. Keep only
    // the vertical user half-extent for the force-ground probe.
    for (uint32_t i = 0; i < childCount; ++i) {
        uint32_t n;
        if (!bindings.get(n) || n > 8192 || (!i && n != clipCount))
            return false;
        for (uint32_t j = 0; j < n; ++j) {
            View name;
            float height;
            if (!bindings.text(name) || !validName(name) || !bindings.skip(4) || !bindings.get(height) ||
                !bindings.skip(16))
                return false;
            if (std::isfinite(height) && height > 0 && height < 8192) {
                if (!i && !j)
                    metadata.firstHeight = height;
                metadata.heights.emplace(lower(name), height);
            }
        }
    }
    return bindings.data.empty();
}

const ActorAnimationCatalog::Metadata *ActorAnimationCatalog::metadataFor(const std::string &path) const {
    auto hit = cache.find(path);
    if (hit != cache.end())
        return &hit->second;
    std::string bytes;
    Metadata parsed;
    if (!read || !read(path, bytes) || !parse(bytes, parsed))
        return nullptr;
    return &cache.emplace(path, std::move(parsed)).first->second;
}
float ActorAnimationCatalog::halfHeight(const std::string &actor, const std::string &clip) const {
    const auto model = models.find(lower(actor));
    if (!read || model == models.end() || model->second.empty())
        return 0;
    const auto *parent = metadataFor(model->second);
    if (!parent)
        return 0;
    if (clip.empty())
        return parent->firstHeight;
    const auto name = lower(clip);
    if (auto found = parent->heights.find(name); found != parent->heights.end())
        return found->second;
    for (const auto &path : parent->children) {
        const auto *child = metadataFor(path);
        if (!child || !child->children.empty())
            continue;
        auto found = child->heights.find(name);
        if (found != child->heights.end())
            return found->second;
    }
    return parent->firstHeight;
}

const ActorAnimationCatalog::Clip *ActorAnimationCatalog::resolveClip(const std::string &actor,
                                                                      const std::string &clip) const {
    if (!read || !validName(actor) || !validName(clip))
        return nullptr;
    auto model = models.find(lower(actor));
    if (model == models.end() || model->second.empty())
        return nullptr;
    const auto key = lower(clip);
    auto *parent = metadataFor(model->second);
    if (!parent)
        return nullptr;
    auto direct = parent->clips.find(key);
    if (direct != parent->clips.end())
        return &direct->second;
    // Model::FindAnim searches the parent first, then direct children in
    // file order. The supplied engine does not recurse into submodels.
    for (const auto &path : parent->children) {
        auto *child = metadataFor(path);
        if (!child || !child->children.empty())
            continue;
        auto found = child->clips.find(key);
        if (found != child->clips.end())
            return &found->second;
    }
    return nullptr;
}

uint32_t ActorAnimationCatalog::durationMs(const std::string &actor, const std::string &clip) const {
    const auto *found = resolveClip(actor, clip);
    return found ? found->duration : 0;
}

std::vector<AnimationMessage> ActorAnimationCatalog::messageKeys(const std::string &actor,
                                                                 const std::string &clip) const {
    const auto *found = resolveClip(actor, clip);
    return found ? found->messages : std::vector<AnimationMessage>{};
}
} // namespace nolf
