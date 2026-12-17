#include "source_wasm_voice_clock.h"
#include <cassert>
#include <cmath>
#include <initializer_list>

static const float block = 2048.f / 44100.f;

static void dialogue(unsigned fps, float pitch) {
    SourceWasmVoiceClocks clock;
    const float dt = 1.f / fps;
    float last = 0;
    unsigned holds = 0;
    for (unsigned frame = 0; frame < 30 * fps; ++frame) {
        const float mixed = std::floor(frame * dt / block) * block * pitch;
        const float shown = clock.Sample(1, 2, frame, dt, false, mixed);
        assert(shown >= last && shown <= mixed);
        assert(mixed - shown <= 2 * block + 0.00001f);
        if (frame > fps && pitch == 1) {
            if (shown == last) ++holds;
            assert(shown - last < dt * 1.35f);
        }
        // A second view in the same frame must see exactly the same pose.
        assert(clock.Sample(1, 2, frame, dt, false, mixed) == shown);
        last = shown;
    }
    assert(holds == 0);
}

int main() {
    for (unsigned fps : {30, 45, 60, 90, 120, 144, 240})
        for (float pitch : {0.75f, 1.f, 1.25f}) dialogue(fps, pitch);

    SourceWasmVoiceClocks voices;
    const float dt = 1.f / 60;
    assert(voices.Sample(1, 3, 9, dt, false, 0) == 0);
    assert(voices.Sample(2, 3, 9, dt, false, 5) == 5);
    const float pose = voices.Sample(1, 3, 10, dt, false, block);
    assert(pose > 0 && pose < block);
    assert(voices.Sample(2, 3, 10, dt, false, 5 + block) > 5);
    assert(voices.Sample(1, 3, 11, dt, true, block) == pose);
    assert(voices.Sample(1, 3, 12, 0, false, block) == pose);
    assert(voices.Sample(1, 3, 13, dt, false, block) > pose);
    for (unsigned i = 14; i < 80; ++i)
        assert(voices.Sample(1, 3, i, dt, false, block) <= block);
    assert(voices.Sample(1, 3, 80, dt, false, block) == block);
    // Restart, replacement, seek and reappearance after a culled frame.
    assert(voices.Sample(1, 3, 81, dt, false, 0) == 0);
    assert(voices.Sample(1, 4, 82, dt, false, 0.12f) == 0.12f);
    assert(voices.Sample(1, 4, 83, dt, false, 4) == 4);
    assert(voices.Sample(1, 4, 86, dt, false, 4.1f) == 4.1f);
    assert(voices.Sample(1, 4, 87, 0.3f, false, 4.2f) == 4.2f);
    // A delayed callback may deliver two blocks together.
    assert(voices.Sample(1, 4, 88, dt, false, 4.2f + 2 * block) < 4.23f);

    SourceWasmVoiceClocks crowd;
    for (unsigned slot = 1; slot <= 65; ++slot)
        assert(crowd.Sample(slot, 1, 0, dt, false, 0) == 0);
    assert(crowd.Sample(65, 1, 1, dt, false, block) == block);
    assert(crowd.Sample(1, 1, 1, dt, false, block) < block);
    assert(crowd.Sample(65, 1, 4, dt, false, 0) == 0);
    assert(crowd.Sample(65, 1, 5, dt, false, block) < block);
}
