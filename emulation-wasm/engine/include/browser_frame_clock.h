#pragma once
#include <algorithm>
#include <cstddef>
#include <cmath>

// The display refresh rate may be lower or higher than the cartridge's.
// Accumulate *core* time independently and present only the last completed
// frame. Never replay a hidden tab's entire backlog or run unbounded batches.
struct BrowserFrameClock {
    double previous_ms = -1.0;
    double due_ms = 0.0;

    void reset() { previous_ms = -1.0; due_ms = 0.0; }

    void advance(double now, double interval, bool preserveFraction = false) {
        const double delta = now - previous_ms;
        if (previous_ms < 0 || delta < 0 || delta > 250.0) due_ms = interval;
        else {
            due_ms += delta;
            // A direct SDL client may have five ticks plus a fraction
            // queued after one missed display refresh. Keep that fraction
            // without ever authorizing a sixth tick in this batch.
            if (!preserveFraction || delta >= 5.0 * interval || due_ms + 1e-7 >= 6.0 * interval)
                due_ms = std::min(due_ms, 5.0 * interval);
        }
        previous_ms = now;
    }

    static bool budgetSpent(double spent, unsigned executed, double interval) {
        return spent >= 2 * interval || spent >= executed * interval;
    }

    bool take(double interval) {
        if (due_ms + 1e-7 < interval) return false;
        due_ms = std::max(0.0, due_ms - interval);
        return true;
    }
};

// SDL consumes the first block immediately. Reserve a second block and
// cover one 30 Hz display interval on direct SDL output. Retain the
// existing two-interval reserve on the scheduled SNES path.
// Only startup and a successful state load start a new audio timeline.
template<unsigned ReserveHz>
struct BrowserAudioGate {
    bool started = false;

    void reset() { started = false; }

    bool ready(std::size_t queued, std::size_t block, unsigned sampleRate) {
        // Re-priming after a short block would silence newly arrived
        // data for several more callbacks. Keep playing every available pair.
        if (!started && queued >= 2 * block + (sampleRate + ReserveHz - 1) / ReserveHz) started = true;
        return started;
    }
};

using SnesAudioGate = BrowserAudioGate<15>;
// Align the first direct-output sample within an SDL block. During
// startup observe presentation spacing and per-tick execution time.
// Once open, never adjust rate, consume early or re-prime on short reads.
struct DirectAudioGate : BrowserAudioGate<30> {
    double first_ms = -1.0, previous_ms = -1.0;
    double spacing_ms = 0.0, tick_ms = 0.0;
    std::size_t leading = 0;

    void reset() { *this = {}; }

    void observe(double now, unsigned ticks, double busy) {
        if (started) return;
        if (previous_ms < 0 || now < previous_ms || now - previous_ms > 250.0) {
            first_ms = now;
            spacing_ms = tick_ms = 0.0;
        } else spacing_ms = std::max(spacing_ms, now - previous_ms);
        previous_ms = now;
        if (ticks) tick_ms = std::max(tick_ms, busy / ticks);
    }

    std::size_t prefix(std::size_t queued, std::size_t block, unsigned sampleRate,
                       unsigned maxBatch, double now) {
        if (!started) {
            if (!ready(queued, block, sampleRate)) return block;
            if (first_ms >= 0.0 && now >= first_ms && sampleRate) {
                // Cover the read being requested, a late 30 Hz refresh,
                // one measured display interval and a catch-up batch.
                const double extra_ms = 1000.0 / 30.0 + spacing_ms +
                    tick_ms * maxBatch - (now - first_ms);
                // Include one quarter block (two 128-frame render quanta
                // at the standard 1,024-frame callback) for timer jitter.
                const double frames = 1.25 * block + extra_ms * sampleRate / 1000.0;
                // Limit the added startup cost to one and a half blocks,
                // even if compilation or a suspended tab skewed the estimate.
                leading = static_cast<std::size_t>(std::ceil(
                    std::clamp(frames, 0.0, block * 1.5)));
            }
        }
        const auto count = std::min(leading, block);
        leading -= count;
        return count;
    }
};
