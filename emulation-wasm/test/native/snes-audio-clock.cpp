// Deterministic script-processor fixture. No SDL, emulator or browser startup.
#include "browser_frame_clock.h"
#include <cassert>
#include <cmath>
#include <cstdio>

constexpr unsigned block = 1024, rate = 48000;
constexpr unsigned rc4 = 2048, rc6 = 3648;

struct Sink {
    SnesAudioGate gate;
    unsigned queued = 0;
    unsigned misses = 0;
    double start = -1.0;

    void consume(double deadline, unsigned previousWatermark = 0) {
        if (previousWatermark) {
            // Prior builds re-primed on every partial callback.
            if (queued >= previousWatermark) gate.started = true;
        } else {
            gate.ready(queued, block, rate);
        }
        if (!gate.started) {
            if (start >= 0) misses += block;
            return;
        }
        if (start < 0) start = deadline;
        const auto supplied = std::min(queued, block);
        queued -= supplied;
        misses += block - supplied;
        if (previousWatermark && supplied < block) gate.reset();
    }
};

static Sink sample(double fps, int hz, int phase, bool jitter, unsigned previousWatermark,
                   bool stress = false, unsigned stall = 0, bool serial = false) {
    const unsigned pairs = fps < 55 ? 960 : 800;
    const double interval = 1000.0 / fps;
    double now = 0.0, deadline = phase * 1000.0 / rate;
    unsigned delivered = 0, frames = 0;
    BrowserFrameClock timer;
    Sink sink;
    auto consumeUntil = [&](double end) {
        while (deadline < end) {
            sink.consume(deadline, previousWatermark);
            deadline += block * 1000.0 / rate;
        }
    };
    for (int i = 0; now < (stress ? 5000.0 : 30000.0); ++i) {
        consumeUntil(now);
        timer.advance(now, interval);
        unsigned batch = 0;
        double busy = 0.0;
        while (batch < 3 && timer.take(interval)) {
            ++batch;
            ++frames;
            if (stress) {
                // RC6 averaged 14.26 ms/tick while recording. Include slow
                // ticks that trigger the actual host's batch budget.
                busy += 14.26 + std::sin(frames / 17.0) * 1.8;
                if (frames % 53 == 11) busy += 3.0;
                if (BrowserFrameClock::budgetSpent(busy, batch, interval)) break;
            }
        }
        if (!stress) {
            // Preserve the original 768 traces and their RC4 baseline.
            busy = batch * (11.6 + std::sin(i / 17.0) * 1.35);
            if (jitter && i % 90 == 19) busy += 7.0;
            if (jitter && i % 180 == 29) busy += 14.0;
        }
        // Bound two scheduling possibilities. The audio deadline may arrive
        // during the batch or be serviced only after returning to the event loop.
        if (!serial) consumeUntil(now + busy);
        const unsigned produced = static_cast<unsigned>((frames - 1) * rate / fps / pairs) * pairs;
        sink.queued += produced - delivered;
        delivered = produced;
        const int refresh = stress && (i / 15) % 2 ? 60 : hz;
        now += std::max(1000.0 / refresh, busy + (stress && batch ? 0.65 : 0.0));
        if (stall && now >= 550.0) {
            now += stall;
            stall = 0;
        }
    }
    return sink;
}

static void testPartialAndLoad() {
    // A synthetic callback sequence consistent with the recorded WAV.
    // 800 available pairs, 224 missing, then four whole muted blocks on RC6.
    Sink prior, actual;
    for (Sink *sink : {&prior, &actual}) {
        const unsigned previous = sink == &prior ? rc6 : 0;
        sink->queued = 5600;
        sink->consume(0, previous);
        assert(sink->start == 0);
        sink->queued = 800;
        sink->consume(1, previous);
        for (unsigned arrived : {1600, 800, 800, 0, 1600}) {
            sink->queued += arrived;
            sink->consume(2, previous);
        }
    }
    assert(prior.misses == 4320);
    // Do not suppress a single newly available sample, including a short
    // callback. Genuine shortages are still reported, never synthesized.
    assert(actual.misses == 224 + (4 * block - 3200));
    assert(actual.queued == 1600 - block);
    actual.gate.reset();
    actual.queued = 0;
    actual.start = -1;
    actual.consume(3);
    assert(actual.start < 0);
    actual.queued = 4800;
    actual.consume(4);
    assert(actual.start < 0 && actual.queued == 4800);
    actual.queued += 800;
    actual.consume(5);
    assert(actual.start == 5 && actual.queued == 5600 - block);
}

int main() {
    testPartialAndLoad();
    unsigned runs = 0, oldFailures = 0, stresses = 0, rc6Failures = 0;
    double worstStart = 0;
    for (double fps : {60.098812, 50.006979}) {
        for (int hz : {30, 60, 120}) {
            for (int phase = 0; phase < 1024; phase += 16) {
                for (bool jitter : {false, true}) {
                    const auto old = sample(fps, hz, phase, jitter, rc4);
                    const auto actual = sample(fps, hz, phase, jitter, 0);
                    if (old.misses) ++oldFailures;
                    assert(actual.start >= 0 && actual.start < 225.0);
                    assert(actual.misses == 0);
                    ++runs;
                }
                for (bool serial : {false, true}) {
                    for (unsigned stall : {0, 48}) {
                        const auto old = sample(fps, hz, phase, false, rc6, true, stall, serial);
                        const auto actual = sample(fps, hz, phase, false, 0, true, stall, serial);
                        if (old.misses) ++rc6Failures;
                        assert(actual.start >= 0 && actual.start < 225.0);
                        assert(actual.misses == 0);
                        worstStart = std::max(actual.start, worstStart);
                        ++stresses;
                    }
                }
            }
        }
    }
    assert(oldFailures > 0 && rc6Failures > 0);
    std::printf("Runs %u, old watermark failures %u, revised failures 0.\n", runs, oldFailures);
    std::printf("Stress runs %u, RC6 failures %u, revised failures 0. Latest start %.1f ms.\n",
        stresses, rc6Failures, worstStart);
}
