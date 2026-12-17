#include "source_wasm_exposure.h"
#include <cassert>

struct Bin {
    float m_max_lum;
    int m_npixels, m_npixels_in_range;
};

int main()
{
    // Inputs span gray, saturated primaries, black, white and mixed alpha.
    // Middle gray is 0.216 in linear space and belongs next to red.
    const unsigned char pixels[] = {
        0,0,0,255, 0,0,0,128, 0,0,0,0, 0,0,255,0,
        255,0,0,255, 128,128,128,0, 0,255,0,255, 255,255,255,255
    };
    Bin bins[32] = {};
    bins[0].m_max_lum = 0.01f;
    bins[1].m_max_lum = 0.10f;
    bins[2].m_max_lum = 0.25f;
    bins[3].m_max_lum = 0.80f;
    bins[4].m_max_lum = 1.00f;
    SourceWasmExposure::Count(bins, 6, pixels, 8);
    const int expected[] = {3, 1, 2, 1, 1, 8};
    for (int i = 0; i < 6; ++i) {
        assert(bins[i].m_npixels == 8);
        assert(bins[i].m_npixels_in_range == expected[i]);
    }
    for (int n = 31; n >= 17; n -= 14) {
        for (int i = 0; i < n-1; ++i) {
            float t = (i+1.f) / (n-1);
            bins[i].m_max_lum = n == 31 ? 0.01f * (powf(101.f, t) - 1.f) : powf(t, 1.5f);
        }
        bins[n].m_npixels_in_range = -1;
        SourceWasmExposure::Count(bins, n, pixels, 8);
        int total = 0;
        for (int i = 0; i < n-1; ++i) total += bins[i].m_npixels_in_range;
        assert(total == 8 && bins[0].m_npixels_in_range == 3);
        assert(bins[n-2].m_npixels_in_range == 1);
        assert(bins[n-1].m_npixels_in_range == total);
        assert(bins[n].m_npixels_in_range == -1);
        // A second sample must fully replace the previous frame.
        SourceWasmExposure::Count(bins, n, pixels, 3);
        assert(bins[0].m_npixels_in_range == 3);
        for (int i = 1; i < n-1; ++i) assert(bins[i].m_npixels_in_range == 0);
        assert(bins[n-1].m_npixels_in_range == 3);
    }
}
