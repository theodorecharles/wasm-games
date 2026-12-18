#include "abc_mesh.h"
#include <cmath>
#include <cstring>

namespace nolf {
namespace {
using View = std::string_view;

struct Reader {
    View bytes;
    template <class T> bool get(T &out) {
        if (bytes.size() < sizeof(T))
            return false;
        std::memcpy(&out, bytes.data(), sizeof(T));
        bytes.remove_prefix(sizeof(T));
        return true;
    }
    template <size_t N> bool vector(std::array<float, N> &out) {
        for (auto &v : out)
            if (!get(v) || !std::isfinite(v))
                return false;
        return true;
    }
    bool text(View &value) {
        uint16_t length;
        if (!get(length) || !length || length > bytes.size())
            return false;
        value = bytes.substr(0, length);
        bytes.remove_prefix(length);
        return value.find('\0') == View::npos;
    }
};

// ABC sections link to the next header by absolute offset. Only Header and
// Pieces are geometry inputs. Node hierarchy and motion have separate readers.
bool sections(View file, Reader &header, Reader &pieces) {
    if (file.size() > 32u * 1024 * 1024)
        return false;
    size_t offset = 0;
    for (unsigned i = 0; i < 32; ++i) {
        Reader cursor{file.substr(offset)};
        View name;
        uint32_t next;
        if (!cursor.text(name) || !cursor.get(next) || (i == 0) != (name == "Header"))
            return false;
        const size_t start = file.size() - cursor.bytes.size();
        const size_t end = next == UINT32_MAX ? file.size() : next;
        if (end < start || end > file.size())
            return false;
        if (name == "Header")
            header.bytes = file.substr(start, end - start);
        if (name == "Pieces") {
            if (!pieces.bytes.empty() || end == start)
                return false;
            pieces.bytes = file.substr(start, end - start);
        }
        if (next == UINT32_MAX)
            return !header.bytes.empty() && !pieces.bytes.empty();
        offset = next;
    }
    return false;
}

// ModelAllocations counts all pieces and all LODs, including their weights.
// Check sizes against the section before allocating and consume each budget
// exactly once as records are decoded.
struct Counts {
    uint32_t nodes, pieces, triangles, vertices, weights, levels;

    bool read(Reader &header, Reader &data) {
        uint32_t version, keys, animations, children, weightCount, pieceCount;
        if (!header.get(version) || (version != 11 && version != 12) || !header.get(keys) ||
            !header.get(animations) || !header.get(nodes) || !header.get(pieces) ||
            !header.get(children) || !header.get(triangles) || !header.get(vertices) ||
            !header.get(weights) || !header.get(levels) || !data.get(weightCount) ||
            !data.get(pieceCount) || weights != weightCount || pieces != pieceCount)
            return false;
        if (!nodes || nodes > 1024 || !pieces || pieces > 1024 || !levels || levels > 64 ||
            !vertices || !triangles || weights < vertices)
            return false;
        const uint64_t minimum = pieces * (19ull + levels * 8ull) + triangles * 30ull +
                                 vertices * 28ull + weights * 20ull;
        return minimum <= data.bytes.size();
    }
};

bool readLod(Reader &data, Counts &remaining, AbcMesh::Lod &lod) {
    uint32_t triangles, vertices;
    if (!data.get(triangles) || triangles > remaining.triangles || triangles > data.bytes.size() / 30)
        return false;
    remaining.triangles -= triangles;
    lod.triangles.resize(triangles);
    for (auto &tri : lod.triangles) {
        for (int corner = 0; corner < 3; ++corner)
            if (!data.vector(tri.uv[corner]) || !data.get(tri.indices[corner]))
                return false;
    }
    if (!data.get(vertices) || vertices > 65536 || vertices > remaining.vertices ||
        vertices > data.bytes.size() / 48)
        return false;
    for (const auto &tri : lod.triangles)
        for (auto index : tri.indices)
            if (index >= vertices)
                return false;
    remaining.vertices -= vertices;
    lod.vertices.resize(vertices);
    lod.influences.reserve(vertices);
    for (auto &vertex : lod.vertices) {
        // The legacy LOD-collapse field can contain an unused fill pattern.
        // It is not the skeleton node index.
        uint16_t replacement;
        if (!data.get(vertex.count) || !data.get(replacement) || !vertex.count ||
            vertex.count > remaining.weights || vertex.count > data.bytes.size() / 20)
            return false;
        remaining.weights -= vertex.count;
        vertex.first = uint32_t(lod.influences.size());
        for (uint16_t i = 0; i < vertex.count; ++i) {
            AbcMesh::Influence influence;
            if (!data.get(influence.node) || influence.node >= remaining.nodes ||
                !data.vector(influence.vec) || influence.vec[3] <= 0.f)
                return false;
            lod.influences.push_back(influence);
        }
        if (!data.vector(vertex.position) || !data.vector(vertex.normal))
            return false;
    }
    return true;
}
} // namespace

bool AbcMesh::parse(std::string_view bytes) {
    Reader header{}, data{};
    Counts remaining{};
    if (!sections(bytes, header, data) || !remaining.read(header, data))
        return false;
    std::vector<Piece> next(remaining.pieces);
    for (auto &piece : next) {
        // The CHARS mesh uses slots 0 (body) and 1 (head). The fixed
        // material fields precede the piece name, shared by every LOD.
        std::array<float, 3> material;
        uint16_t flags;
        View name;
        if (!data.get(piece.texture) || piece.texture > 1 || !data.vector(material) ||
            !data.get(flags) || !data.text(name))
            return false;
        piece.name.assign(name);
        piece.lods.resize(remaining.levels);
        for (auto &lod : piece.lods)
            if (!readLod(data, remaining, lod))
                return false;
    }
    if (!data.bytes.empty() || remaining.triangles || remaining.vertices || remaining.weights)
        return false;
    pieces_.swap(next);
    nodes_ = remaining.nodes;
    return true;
}

bool AbcMesh::skin(const std::vector<Matrix> &global, std::vector<Vec3> &output, size_t lod) const {
    if (lod >= lodCount() || global.size() != nodes_)
        return false;
    for (const auto &matrix : global)
        for (float v : matrix)
            if (!std::isfinite(v))
                return false;
    size_t count = 0;
    for (const auto &piece : pieces_)
        count += piece.lods[lod].vertices.size();
    std::vector<Vec3> next;
    next.reserve(count);
    for (const auto &piece : pieces_) {
        const auto &level = piece.lods[lod];
        for (const auto &vertex : level.vertices) {
            // LT Model::GetVertexPositions accumulates all four components.
            // XYZ already contains the weighted bone-local position. Applying
            // inverse bind or multiplying XYZ by W again would distort it.
            std::array<float, 4> sum{};
            for (size_t i = 0; i < vertex.count; ++i) {
                const auto &weight = level.influences[vertex.first + i];
                const auto &m = global[weight.node];
                const auto &v = weight.vec;
                for (size_t row = 0; row < 4; ++row) {
                    const auto *r = m.data() + row * 4;
                    sum[row] += r[0] * v[0] + r[1] * v[1] + r[2] * v[2] + r[3] * v[3];
                }
            }
            if (!(sum[3] > 0.f) || !std::isfinite(sum[3]))
                return false;
            const float scale = 1.f / sum[3];
            Vec3 point{sum[0] * scale, sum[1] * scale, sum[2] * scale};
            if (!std::isfinite(point[0]) || !std::isfinite(point[1]) || !std::isfinite(point[2]))
                return false;
            next.push_back(point);
        }
    }
    output.swap(next);
    return true;
}
} // namespace nolf
