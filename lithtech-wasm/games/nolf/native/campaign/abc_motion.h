#pragma once
#include "abc_rig.h"
#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

namespace nolf {
class AbcMotion {
  public:
    struct Binding {
        std::string name;
        std::array<float, 3> dimensions{}, translation{};
    };
    struct Clip : Binding {
        std::vector<std::uint32_t> times;
        std::uint32_t weightSet = 0;
        std::uint32_t blendMs = 200; // ModelAnim default before the v12 field.

      private:
        friend class AbcMotion;
        std::size_t offset = 0;
    };
    struct Child {
        std::string path; // Uppercase CHARS/MODELS/<stem> for LithRez's ABC lookup.
        std::vector<Binding> bindings;
        std::vector<AbcTransform> relations;
    };

    // LT2 v11/v12 ABC motion only. Failure preserves the last successful load.
    bool parse(std::string_view bytes);
    std::size_t nodeCount() const { return topology.size(); }
    const std::vector<Clip> &clips() const { return animations; }
    const std::vector<Child> &children() const { return references; } // Excludes self.
    int find(std::string_view clip) const;                            // Case-insensitive direct clip, or -1.

    // Local keys, in rig order. Time clamps to the endpoints. The caller owns
    // looping and AbcRig::compose applies rotation-only flags at composition.
    bool sample(std::size_t clip, std::uint32_t ms, std::vector<AbcTransform> &out) const;
    // Load the child at children()[childIndex].path, then use its clip index.
    // Parent bindings select root translation by name, independent of clip order.
    bool sampleChild(std::size_t childIndex, const AbcMotion &child, std::size_t clip, std::uint32_t ms,
                     std::vector<AbcTransform> &out) const;

  private:
    bool sampleBound(const Clip &clip, const std::array<float, 3> &translation, std::uint32_t ms,
                     std::vector<AbcTransform> &out) const;
    std::vector<std::uint16_t> topology; // child counts in depth-first node order
    std::vector<Clip> animations;
    std::vector<Child> references;
    std::vector<AbcTransform> transforms; // clip, then node, then key
};
} // namespace nolf
