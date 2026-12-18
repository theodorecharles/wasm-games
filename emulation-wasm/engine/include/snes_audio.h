#pragma once

#include <algorithm>
#include <cmath>

// bsnes converts the emulated signed-16 DSP stream to floating point before
// resampling. Sinc interpolation and stream mixing can exceed unity even
// when every input sample is representable. Keep ordinary levels unchanged,
// and approach full scale smoothly instead of flattening overshooting peaks.
inline float snesLimitPeak(float sample) {
    if (!std::isfinite(sample)) return 0.0f;
    constexpr float knee = 0.9f;
    constexpr float headroom = 0.099f;
    const float magnitude = std::abs(sample);
    if (magnitude <= knee) return sample;
    const float excess = magnitude - knee;
    const float limited = knee + headroom * (excess / (excess + headroom));
    return std::copysign(limited, sample);
}
