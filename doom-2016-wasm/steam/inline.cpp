// Run the shader fallback in the same browser worker as the WebGPU converter.
#include <spirv-tools/optimizer.hpp>
#include <cstdint>
#include <vector>

namespace {
std::vector<uint32_t> input;
std::vector<uint32_t> output;
}

extern "C" uint32_t* reserve_input(unsigned size) {
    if (size < 20 || size > 1024 * 1024 || size % 4) return nullptr;
    input.resize(size / 4);
    return input.data();
}

extern "C" unsigned optimize() {
    if (input.empty() || input.front() != 0x07230203) return 0;
    using namespace spvtools;
    Optimizer optimizer(SPV_ENV_UNIVERSAL_1_6);
    optimizer.RegisterPass(CreateStripDebugInfoPass());
    optimizer.RegisterPass(CreateDeadBranchElimPass());
    optimizer.RegisterPass(CreateMergeReturnPass());
    optimizer.RegisterPass(CreateInlineExhaustivePass());
    optimizer.RegisterPass(CreateEliminateDeadFunctionsPass());
    optimizer.RegisterPass(CreateSimplificationPass());
    optimizer.RegisterPass(CreateAggressiveDCEPass());
    output.clear();
    if (!optimizer.Run(input.data(), input.size(), &output)) return 0;
    return output.size() * sizeof(uint32_t);
}

extern "C" const uint32_t* result() {
    return output.data();
}
