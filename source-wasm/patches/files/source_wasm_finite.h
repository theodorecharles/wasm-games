#ifndef SOURCE_WASM_FINITE_H
#define SOURCE_WASM_FINITE_H

// The side modules use fast math, which can fold floating-point validity
// checks to true. Inspect the binary32 exponent through an integer load.
inline bool SourceWasmFinite(float value)
{
    unsigned raw;
    static_assert(sizeof(raw) == sizeof(value), "Expected a 32-bit float");
    __builtin_memcpy(&raw, &value, sizeof(raw));
    volatile unsigned bits = raw;
    return (bits & 0x7f800000u) != 0x7f800000u;
}

template <class VectorType>
inline bool SourceWasmFiniteXYZ(const VectorType &v)
{
    return SourceWasmFinite(v.x) && SourceWasmFinite(v.y) && SourceWasmFinite(v.z);
}

// Some single-frame model layers carry NaNs in all four time fields.
// Treat those layers like untimed layers, inheriting the parent cycle
// and weight. Keep the original timing curve for every valid range.
template <class Layer>
inline bool SourceWasmTimedLayer(const Layer &layer)
{
    return layer.start != layer.end &&
        SourceWasmFinite(layer.start) && SourceWasmFinite(layer.peak) &&
        SourceWasmFinite(layer.tail) && SourceWasmFinite(layer.end);
}

#endif
