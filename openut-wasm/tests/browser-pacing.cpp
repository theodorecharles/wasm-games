#include "../runtime/openut_controls.h"
#include <cassert>
#include <cstdio>

int main() {
    int total = 0, failures = 0, duplicates = 0;
    for (int target : {30, 60, 120}) {
        for (double rate : {24., 29.97, 30., 50., 59., 59.94, 60., 61., 72., 75., 90., 100.,
                            119.88, 120., 144., 165., 240.}) {
            // Every other callback is delayed by up to 3 ms over a 30-second run.
            for (int delay : {0, 1, 2, 3}) {
                ++total;
                OpenutFrameClock clock;
                clock.SetTarget(target);
                const int ticks = int(rate * 30);
                int accepted = 0;
                for (int i = 0; i < ticks; ++i) {
                    const double now = i * 1000.0 / rate + (i % 2 ? 0 : delay);
                    accepted += clock.Due(now);
                    auto copy = clock;
                    duplicates += copy.Due(now);
                }
                // A display with a lower refresh rate bounds the achievable frame count.
                const int ideal = std::min(target * 30, ticks);
                const double minimum = delay ? ideal * 0.99 : ideal - 1;
                if (accepted > ideal + 1 || accepted < minimum) {
                    ++failures;
                    std::printf("target %d at %.2f Hz with %d ms jitter delivered %d of %d\n",
                                target, rate, delay, accepted, ideal);
                }
                assert(clock.Due(90000.) && !clock.Due(90001.));
                clock.SetTarget(30);
                assert(clock.Due(90001.) && !clock.Due(90002.));
                clock.SetTarget(120);
                assert(clock.Due(90002.) && !clock.Due(90003.));
            }
        }
    }
    std::printf("%d failed of %d cadence cases, %d duplicate timestamps accepted\n", failures, total, duplicates);
    return failures != 0 || duplicates != 0;
}
