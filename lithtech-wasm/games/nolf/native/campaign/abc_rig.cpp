#include "abc_rig.h"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <utility>

namespace nolf {
namespace {
using View = std::string_view;
using Matrix = AbcRig::Matrix;
constexpr std::uint8_t rotationOnly = 1u << 1;
constexpr std::size_t maxNodes = 1024;

struct Reader {
    View bytes;
    template <typename T> bool read(T &value) {
        if (bytes.size() < sizeof(value))
            return false;
        std::memcpy(&value, bytes.data(), sizeof(value));
        bytes.remove_prefix(sizeof(value));
        return true;
    }
    bool name(View &out) {
        std::uint16_t n;
        if (!read(n) || !n || n > 255 || n > bytes.size())
            return false;
        out = bytes.substr(0, n);
        bytes.remove_prefix(n);
        return std::all_of(out.begin(), out.end(), [](unsigned char c) { return c >= 32 && c != 127; });
    }
};

// Legacy ABC files chain sections by absolute offsets. Keep the node
// reader inside its own section, including the trailing weight sets.
bool sections(View bytes, std::uint32_t &count, Reader &nodes) {
    if (bytes.size() > 32 * 1024 * 1024)
        return false;
    std::size_t pos = 0;
    for (unsigned i = 0; i < 32; ++i) {
        Reader cursor{bytes.substr(pos)};
        View name;
        std::uint32_t next;
        if (!cursor.name(name) || !cursor.read(next) || (i == 0) != (name == "Header"))
            return false;
        const auto begin = bytes.size() - cursor.bytes.size();
        const std::size_t end = next == UINT32_MAX ? bytes.size() : next;
        if (end < begin || end > bytes.size())
            return false;
        Reader body{bytes.substr(begin, end - begin)};
        if (!i) {
            std::uint32_t version, keys, clips;
            if (!body.read(version) || (version != 11 && version != 12) || !body.read(keys) ||
                !body.read(clips) || !body.read(count) || !count || count > maxNodes)
                return false;
        } else if (name == "Nodes") {
            if (!nodes.bytes.empty() || body.bytes.empty())
                return false;
            nodes = body;
        }
        if (next == UINT32_MAX)
            return !nodes.bytes.empty();
        pos = next;
    }
    return false;
}

bool validWeights(Reader &reader, std::uint32_t count) {
    std::uint32_t sets;
    if (!reader.read(sets) || sets > 8192)
        return false;
    for (std::uint32_t i = 0; i < sets; ++i) {
        View name;
        std::uint32_t n;
        if (!reader.name(name) || !reader.read(n) || n != count)
            return false;
        for (std::uint32_t j = 0; j < n; ++j) {
            float weight;
            if (!reader.read(weight) || !std::isfinite(weight))
                return false;
        }
    }
    return reader.bytes.empty();
}

bool finiteAffine(const Matrix &m) {
    return m[12] == 0 && m[13] == 0 && m[14] == 0 && m[15] == 1 &&
           std::all_of(m.begin(), m.begin() + 12, [](float v) { return std::isfinite(v); });
}

// LTMatrix::MakeInverseTransform uses R^T and -R^T t, valid for a rigid
// transform. Reject malformed bases before using that identity.
bool inverse(const Matrix &m, Matrix &result) {
    if (!finiteAffine(m))
        return false;
    for (int i = 0; i < 3; ++i) {
        for (int j = 0; j < 3; ++j) {
            double dot = 0;
            for (int k = 0; k < 3; ++k)
                dot += double(m[k * 4 + i]) * m[k * 4 + j];
            if (std::abs(dot - (i == j ? 1.0 : 0.0)) > 1e-4)
                return false;
            result[i * 4 + j] = m[j * 4 + i];
        }
        result[i * 4 + 3] = -(m[i] * m[3] + m[4 + i] * m[7] + m[8 + i] * m[11]);
    }
    result[15] = 1;
    return finiteAffine(result);
}

Matrix multiply(const Matrix &a, const Matrix &b) {
    Matrix product{};
    for (int row = 0; row < 3; ++row) {
        const int i = row * 4;
        for (int j = 0; j < 4; ++j)
            product[i + j] = a[i] * b[j] + a[i + 1] * b[4 + j] + a[i + 2] * b[8 + j];
        product[i + 3] += a[i + 3];
    }
    product[15] = 1;
    return product;
}

template <typename Local>
bool composePose(const std::vector<AbcRig::Node> &nodes, std::size_t count, Local local,
                 std::vector<Matrix> &out) {
    if (!count || count != nodes.size())
        return false;
    std::vector<Matrix> result(count);
    for (std::size_t i = 0; i < count; ++i) {
        Matrix current;
        if (!local(i, current))
            return false;
        const int parent = nodes[i].parent;
        result[i] = parent < 0 ? current : multiply(result[parent], current);
        if (!finiteAffine(result[i]))
            return false;
    }
    out.swap(result);
    return true;
}
} // namespace

bool AbcRig::parse(std::string_view bytes) {
    Reader reader{};
    std::uint32_t count = 0;
    if (!sections(bytes, count, reader))
        return false;

    // ModelNode::Load uses depth-first order. Pending parent slots enforce
    // one root and a complete tree without recursing on untrusted depth.
    std::vector<Node> next;
    next.reserve(count);
    std::vector<int> parents{-1};
    for (std::uint32_t i = 0; i < count; ++i) {
        Node node;
        View name;
        std::uint16_t index;
        if (parents.empty() || !reader.name(name) || !reader.read(index) || index != i ||
            !reader.read(node.flags))
            return false;
        node.name.assign(name);
        node.parent = parents.back();
        parents.pop_back();
        for (float &v : node.bind)
            if (!reader.read(v))
                return false;
        if (!inverse(node.bind, node.inverseBind))
            return false;
        node.localBind = node.parent < 0 ? node.bind : multiply(next[node.parent].inverseBind, node.bind);
        std::uint32_t children;
        if (!finiteAffine(node.localBind) || !reader.read(children) || children > count - i - 1 ||
            parents.size() + children > count - i - 1)
            return false;
        parents.insert(parents.end(), children, int(i));
        next.emplace_back(std::move(node));
    }
    if (!parents.empty() || !validWeights(reader, count))
        return false;
    hierarchy.swap(next);
    return true;
}

bool AbcRig::transform(const std::array<float, 3> &translation, const std::array<float, 4> &xyzw,
                       Matrix &out) {
    // LT quat_ConvertToMatrix normalizes by the squared norm. Authored
    // rotations can deviate measurably from a unit quaternion.
    const auto [x, y, z, w] = xyzw;
    const float norm = x * x + y * y + z * z + w * w;
    if (!(norm > 0) || !std::isfinite(norm))
        return false;
    const float scale = 2.f / norm;
    if (!std::isfinite(scale))
        return false;
    const float sx = x * scale, sy = y * scale, sz = z * scale;
    const Matrix m{1 - (y * sy + z * sz), x * sy - w * sz, x * sz + w * sy, translation[0],
                   x * sy + w * sz, 1 - (x * sx + z * sz), y * sz - w * sx, translation[1],
                   x * sz - w * sy, y * sz + w * sx, 1 - (x * sx + y * sy), translation[2],
                   0, 0, 0, 1};
    if (!finiteAffine(m))
        return false;
    out = m;
    return true;
}

bool AbcRig::compose(const std::vector<Matrix> &local, std::vector<Matrix> &global) const {
    auto read = [&](std::size_t i, Matrix &matrix) {
        matrix = local[i];
        return finiteAffine(matrix);
    };
    return composePose(hierarchy, local.size(), read, global);
}

bool AbcRig::compose(const std::vector<AbcTransform> &local, std::vector<Matrix> &global) const {
    auto read = [&](std::size_t i, Matrix &matrix) {
        if (!transform(local[i].translation, local[i].rotation, matrix))
            return false;
        // TransformMaker replaces the translation on rotation-only tracks
        // with the bind offset. A root has no parent offset.
        const auto &node = hierarchy[i];
        if (node.flags & rotationOnly)
            for (int k : {3, 7, 11})
                matrix[k] = node.parent < 0 ? 0.f : node.localBind[k];
        return true;
    };
    return composePose(hierarchy, local.size(), read, global);
}
} // namespace nolf
