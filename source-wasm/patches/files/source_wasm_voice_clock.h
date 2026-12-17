#ifndef SOURCE_WASM_VOICE_CLOCK_H
#define SOURCE_WASM_VOICE_CLOCK_H

#include <stdint.h>

// The mixer publishes an elapsed time in blocks, often several render frames
// apart. Keep a short interpolation buffer on the client. Never advance past
// mixed speech or write a presentation time back into the audio system.
class SourceWasmVoiceClocks {
    struct Track {
        uintptr_t slot, sound;
        unsigned frame;
        float mixed, shown;
    };
    // The client can evaluate the same actor from several views in a frame.
    // Keep state outside the shared engine classes, keyed by voice and sound.
    Track tracks[64] = {};

public:
    float Sample(uintptr_t slot, uintptr_t sound, unsigned frame,
                 float dt, bool paused, float mixed) {
        if (!slot || !sound) return mixed;
        Track *available = nullptr;
        for (Track &track : tracks) {
            const unsigned age = frame - track.frame;
            if (track.slot == slot && track.sound == sound) {
                const float block = 2048.0f / 44100.0f; // Source SDL callback
                const float change = mixed - track.mixed;
                if (age == 0 && change >= 0) return track.shown;
                // A seek, reused slot, or gap in visibility starts a new clock.
                if (age != 1 || change < 0 || change > 4 * block || dt > 4 * block) {
                    available = &track;
                    break;
                }
                track.frame = frame;
                track.mixed = mixed;
                if (paused || dt <= 0) return track.shown;

                // Advance at game speed and correct phase gently over three
                // blocks. Bound the lag for pitch changes and delayed callbacks.
                const float predicted = track.shown + dt;
                const float error = mixed - block - predicted;
                float next = predicted + error * dt / (3 * block + dt);
                if (next < mixed - 2 * block) next = mixed - 2 * block;
                if (next > mixed) next = mixed;
                track.shown = next;
                return next;
            }
            if (!available && (!track.slot || age > 1)) available = &track;
        }
        // At capacity fall back to native timing without evicting active voices.
        if (available) *available = {slot, sound, frame, mixed, mixed};
        return mixed;
    }
};
#endif
