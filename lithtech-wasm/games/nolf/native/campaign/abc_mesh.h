#pragma once
#include "objects_v66.h"
#include <cstddef>
#include <string_view>

namespace nolf {
// Geometry and original skeletal weights from LT2 v11/v12 ABC pieces.
class AbcMesh {
  public:
    using Matrix = std::array<float, 16>; // Global row-major node transform, matching AbcRig.
    struct Influence {
        uint32_t node = 0;
        std::array<float, 4> vec{}; // Weighted bone-local XYZ and homogeneous weight W.
    };
    struct Vertex {
        Vec3 position{}, normal{};
        uint32_t first = 0; // Offset in this LOD's influences.
        uint16_t count = 0;
    };
    struct Triangle {
        std::array<uint16_t, 3> indices{}; // Piece-local, in the authored order.
        std::array<std::array<float, 2>, 3> uv{}; // Per corner, including seams.
    };
    struct Lod {
        std::vector<Vertex> vertices;
        std::vector<Triangle> triangles;
        std::vector<Influence> influences;
    };
    struct Piece {
        std::string name;
        uint16_t texture = 0;
        std::vector<Lod> lods;
    };

    // CHARS/MODELS v11/v12. Failure preserves the last successful mesh.
    bool parse(std::string_view bytes);
    const std::vector<Piece> &pieces() const { return pieces_; }
    size_t nodeCount() const { return nodes_; }
    size_t lodCount() const { return pieces_.empty() ? 0 : pieces_.front().lods.size(); }
    // Concatenate all vertices at the selected LOD in piece order. Advance
    // the index base by each piece's vertex count, even for empty triangles.
    // Failure leaves output unchanged.
    bool skin(const std::vector<Matrix> &global, std::vector<Vec3> &output, size_t lod = 0) const;

  private:
    std::vector<Piece> pieces_;
    size_t nodes_ = 0;
};
} // namespace nolf
