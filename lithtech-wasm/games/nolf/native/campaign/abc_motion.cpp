#include "abc_motion.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <set>
#include <utility>

namespace nolf {
namespace {
using View = std::string_view;
using Vec3 = std::array<float, 3>;
using Quat = std::array<float, 4>;
constexpr std::size_t keyBytes = 7 * sizeof(float);
constexpr std::uint32_t maxClips = 8192;

char upper(char c) {
    return c >= 'a' && c <= 'z' ? char(c - 'a' + 'A') : c;
}
std::string canonical(View text) {
    std::string name(text);
    std::transform(name.begin(), name.end(), name.begin(), upper);
    return name;
}
bool equalName(View a, View b) {
    return a.size() == b.size() &&
           std::equal(a.begin(), a.end(), b.begin(), [](char x, char y) { return upper(x) == upper(y); });
}
float dot(const Quat &a, const Quat &b) {
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3];
}

struct Reader {
    View bytes;
    template <typename T> bool read(T &value) {
        if (bytes.size() < sizeof(value))
            return false;
        std::memcpy(&value, bytes.data(), sizeof(value));
        bytes.remove_prefix(sizeof(value));
        return true;
    }
    bool text(View &out) {
        std::uint16_t n;
        if (!read(n) || n > bytes.size())
            return false;
        out = bytes.substr(0, n);
        bytes.remove_prefix(n);
        return true;
    }
    bool name(View &out) {
        return text(out) && !out.empty() && out.size() <= 255 &&
               std::all_of(out.begin(), out.end(), [](unsigned char c) { return c >= 32 && c != 127; });
    }
    bool vector(Vec3 &out) {
        for (float &component : out)
            if (!read(component) || !std::isfinite(component))
                return false;
        return true;
    }
    bool transform(AbcTransform &out) {
        if (!vector(out.translation))
            return false;
        for (float &component : out.rotation)
            if (!read(component) || !std::isfinite(component))
                return false;
        // Preserve legacy keys (some squared lengths differ from 1 by 0.012).
        // The engine normalizes when forming the rotation matrix, after SLERP.
        return std::abs(dot(out.rotation, out.rotation) - 1.f) <= .025f;
    }
};

struct Sections {
    Reader header, nodes, children, animation, bindings;

    bool parse(View file) {
        if (file.size() > 32 * 1024 * 1024)
            return false;
        std::size_t start = 0;
        for (unsigned i = 0; i < 32; ++i) {
            Reader cursor{file.substr(start)};
            View name;
            std::uint32_t next;
            if (!cursor.name(name) || !cursor.read(next) || (i == 0) != (name == "Header"))
                return false;
            const auto first = file.size() - cursor.bytes.size();
            const std::size_t end = next == UINT32_MAX ? file.size() : next;
            if (end < first || end > file.size())
                return false;
            Reader *section = nullptr;
            if (!i)
                section = &header;
            else if (name == "Nodes")
                section = &nodes;
            else if (name == "ChildModels")
                section = &children;
            else if (name == "Animation")
                section = &animation;
            else if (name == "AnimBindings")
                section = &bindings;
            if (section) {
                if (!section->bytes.empty() || end == first)
                    return false;
                section->bytes = file.substr(first, end - first);
            }
            if (next == UINT32_MAX)
                return true;
            start = next;
        }
        return false;
    }
};

// VerifyChildModel_R checks ordered tree shape, independent of node names.
// AbcRig owns the bind matrices and weight sets. Keep only the child counts.
bool readTopology(Reader &reader, std::size_t count, std::vector<std::uint16_t> &topology) {
    std::size_t pending = 1;
    topology.reserve(count);
    for (std::size_t i = 0; i < count; ++i) {
        View name;
        std::uint16_t index;
        constexpr std::size_t flagsAndBind = 1 + 16 * sizeof(float);
        if (!pending || !reader.name(name) || !reader.read(index) || index != i ||
            reader.bytes.size() < flagsAndBind)
            return false;
        reader.bytes.remove_prefix(flagsAndBind);
        std::uint32_t children;
        if (!reader.read(children) || children > count - i - 1)
            return false;
        pending = pending - 1 + children;
        if (pending > count - i - 1)
            return false;
        topology.push_back(std::uint16_t(children));
    }
    return pending == 0;
}

bool readChildren(Reader &reader, std::uint32_t count, std::size_t nodes,
                  std::vector<AbcMotion::Child> &children) {
    std::uint32_t declared;
    if (!reader.read(declared) || declared != count)
        return false;
    std::set<std::string> paths;
    for (std::uint32_t i = 0; i < count; ++i) {
        AbcMotion::Child child;
        if (i) {
            View file;
            if (!reader.name(file) || file.size() <= 4 || !equalName(file.substr(file.size() - 4), ".abc"))
                return false;
            file.remove_suffix(4);
            const auto stem = canonical(file);
            if (stem.size() > 128 ||
                stem.find_first_not_of("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_ -") != std::string::npos ||
                !paths.insert(stem).second)
                return false;
            child.path = "CHARS/MODELS/" + stem;
        }
        std::uint32_t unused;
        if (!reader.read(unused) || nodes > reader.bytes.size() / keyBytes)
            return false;
        child.relations.resize(nodes);
        for (auto &relation : child.relations)
            if (!reader.transform(relation))
                return false;
        if (i)
            children.emplace_back(std::move(child));
    }
    return reader.bytes.empty();
}

bool readBindings(Reader &reader, std::vector<AbcMotion::Clip> &clips,
                  std::vector<AbcMotion::Child> &children) {
    // The first group belongs to this model. Child groups may omit clips,
    // include stale names, or use a different order from the loaded child.
    for (std::size_t i = 0; i <= children.size(); ++i) {
        std::uint32_t count;
        if (!reader.read(count) || count > maxClips || (!i && count != clips.size()))
            return false;
        std::set<std::string> names;
        for (std::uint32_t j = 0; j < count; ++j) {
            View name;
            AbcMotion::Binding binding;
            if (!reader.name(name) || !reader.vector(binding.dimensions) ||
                !reader.vector(binding.translation))
                return false;
            if (!i) {
                if (!equalName(clips[j].name, name))
                    return false;
                clips[j].dimensions = binding.dimensions;
                clips[j].translation = binding.translation;
            } else {
                if (!names.insert(canonical(name)).second)
                    return false;
                binding.name = name;
                children[i - 1].bindings.emplace_back(std::move(binding));
            }
        }
    }
    return reader.bytes.empty();
}

// LT2 quat_Slerp chooses the short arc and switches to linear weights near
// parallel. In particular, it does not normalize each endpoint beforehand.
Quat interpolate(const Quat &a, const Quat &b, float t) {
    const float cosine = dot(a, b);
    const float d = std::abs(cosine);
    float first = 1.f - t, second = t;
    if (1.0 - d > .00001f) {
        const float angle = std::acos(d);
        const float denominator = std::sin(angle);
        first = float(std::sin((1.0 - t) * angle)) / denominator;
        second = std::sin(t * angle) / denominator;
    }
    if (cosine < 0)
        second = -second;
    Quat result;
    for (std::size_t k = 0; k < result.size(); ++k)
        result[k] = first * a[k] + second * b[k];
    return result;
}
} // namespace

bool AbcMotion::parse(std::string_view bytes) {
    Sections sections;
    auto &header = sections.header;
    auto &animation = sections.animation;
    std::uint32_t version, keys, count, nodeCount, unused, childCount, declared;
    if (!sections.parse(bytes) || !header.read(version) || (version != 11 && version != 12) ||
        !header.read(keys) || keys > 1000000 || !header.read(count) || count > maxClips || count > keys ||
        !header.read(nodeCount) || !nodeCount || nodeCount > 1024 || !header.read(unused) ||
        !header.read(childCount) || !childCount || childCount > 64 || !animation.read(declared) ||
        declared != count || keys > animation.bytes.size() / keyBytes / nodeCount)
        return false;

    AbcMotion next;
    if (!readTopology(sections.nodes, nodeCount, next.topology) ||
        !readChildren(sections.children, childCount, nodeCount, next.references))
        return false;
    next.transforms.reserve(keys * nodeCount);
    std::set<std::string> names;
    for (std::uint32_t i = 0; i < count; ++i) {
        Clip clip;
        View name;
        std::uint32_t frames;
        if (!animation.vector(clip.dimensions) || !animation.name(name) ||
            !names.insert(canonical(name)).second || !animation.read(clip.weightSet) ||
            (version == 12 && !animation.read(clip.blendMs)) || !animation.read(frames) || !frames ||
            frames > keys)
            return false;
        keys -= frames;
        clip.name = name;
        clip.times.reserve(frames);
        for (std::uint32_t j = 0; j < frames; ++j) {
            std::uint32_t ms;
            View ignored;
            if (!animation.read(ms) || ms == UINT32_MAX || (j && ms < clip.times.back()) ||
                !animation.text(ignored))
                return false;
            clip.times.push_back(ms);
        }
        clip.offset = next.transforms.size();
        if (frames > animation.bytes.size() / keyBytes / nodeCount)
            return false;
        for (std::size_t j = 0; j < frames * nodeCount; ++j) {
            AbcTransform key;
            if (!animation.transform(key))
                return false;
            next.transforms.push_back(key);
        }
        next.animations.emplace_back(std::move(clip));
    }
    if (keys || !animation.bytes.empty() ||
        !readBindings(sections.bindings, next.animations, next.references))
        return false;
    *this = std::move(next);
    return true;
}

int AbcMotion::find(std::string_view clip) const {
    for (std::size_t i = 0; i < animations.size(); ++i)
        if (equalName(clip, animations[i].name))
            return int(i);
    return -1;
}

bool AbcMotion::sample(std::size_t clip, std::uint32_t ms, std::vector<AbcTransform> &out) const {
    if (clip >= animations.size())
        return false;
    return sampleBound(animations[clip], animations[clip].translation, ms, out);
}

bool AbcMotion::sampleChild(std::size_t childIndex, const AbcMotion &child, std::size_t clip,
                            std::uint32_t ms, std::vector<AbcTransform> &out) const {
    if (childIndex >= references.size() || child.topology != topology || !child.references.empty() ||
        clip >= child.animations.size())
        return false;
    const auto &animation = child.animations[clip];
    for (const auto &binding : references[childIndex].bindings)
        if (equalName(binding.name, animation.name))
            return child.sampleBound(animation, binding.translation, ms, out);
    return child.sample(clip, ms, out);
}

bool AbcMotion::sampleBound(const Clip &clip, const Vec3 &translation, std::uint32_t ms,
                            std::vector<AbcTransform> &out) const {
    const auto &times = clip.times;
    const auto next = std::upper_bound(times.begin(), times.end(), ms);
    const std::size_t left = next == times.begin() ? 0 : std::size_t(next - times.begin() - 1);
    const bool between = next != times.end() && ms > times[left];
    const float t = between ? float(ms - times[left]) / float(*next - times[left]) : 0.f;
    std::vector<AbcTransform> pose(nodeCount());
    for (std::size_t node = 0; node < nodeCount(); ++node) {
        const auto index = clip.offset + node * times.size() + left;
        const auto &a = transforms[index];
        auto &key = pose[node];
        key = a;
        if (between) {
            const auto &b = transforms[index + 1];
            key.rotation = interpolate(a.rotation, b.rotation, t);
            for (std::size_t k = 0; k < 3; ++k)
                key.translation[k] += (b.translation[k] - a.translation[k]) * t;
        }
        for (std::size_t k = 0; k < 3; ++k) {
            if (node == 0)
                key.translation[k] += translation[k];
            if (!std::isfinite(key.translation[k]))
                return false;
        }
    }
    out.swap(pose);
    return true;
}
} // namespace nolf
