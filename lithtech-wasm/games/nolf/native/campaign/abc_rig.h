#pragma once
#include <array>
#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

namespace nolf {
struct AbcTransform {
    std::array<float, 3> translation{};
    std::array<float, 4> rotation{0, 0, 0, 1}; // XYZW
};

class AbcRig {
  public:
    // Row-major matrices, column vectors. Translation is at indices 3, 7, 11.
    using Matrix = std::array<float, 16>;
    struct Node {
        std::string name;
        int parent = -1; // Root has no parent. Other parents precede their children.
        Matrix bind{}, inverseBind{}, localBind{};
        std::uint8_t flags = 0;
    };

    // Load the hierarchy only. Failure preserves the previous rig.
    bool parse(std::string_view bytes);
    const std::vector<Node> &nodes() const { return hierarchy; }
    static bool transform(const std::array<float, 3> &translation, const std::array<float, 4> &xyzw,
                          Matrix &out);
    // Local node order matches nodes(). Output is in model space. Matrix
    // inputs are literal locals. Animation tracks honor rotation-only flags.
    bool compose(const std::vector<Matrix> &local, std::vector<Matrix> &global) const;
    bool compose(const std::vector<AbcTransform> &local, std::vector<Matrix> &global) const;

  private:
    std::vector<Node> hierarchy;
};
} // namespace nolf
