#include "browser_host.h"
#include "memory/stack.h"
#include <emscripten/emscripten.h>
#include <cstdio>

// The Windows symbol resolver has no process image on the web. Keep
// allocation diagnostics actionable by reporting the linear address.
void LookupAddress(char* buffer, usize length, usize address)
{
    if (buffer && length)
        std::snprintf(buffer, length, "wasm:0x%08zx", address);
}

// Keep the native phase stack alive across frames. Asyncify resumes
// exactly once, after the browser can deliver input and draw its canvas.
EM_ASYNC_JS(void, mm1_await_frame, (), {
    await new Promise(resolve => {
        // A module can opt into the framework's 30, 60 or 120 Hz target.
        // No setting preserves the original display-synchronized behavior.
        const select = () => {
            const fps = Module["mm1TargetFps"];
            return fps === undefined ? 0 : (fps === 30 || fps === 120 ? fps : 60);
        };
        if (typeof requestAnimationFrame !== 'function') {
            const rate = select();
            Module["mm1FrameGate"] = undefined;
            setTimeout(resolve, rate ? 1000 / rate : 16);
            return;
        }
        const advance = now => {
            const rate = select();
            if (!rate || !Number.isFinite(now)) {
                Module["mm1FrameGate"] = undefined;
                resolve();
                return;
            }
            const period = 1000 / rate;
            let gate = Module["mm1FrameGate"];
            if (!gate || gate.rate !== rate || now < gate.last || now - gate.last > 250) {
                gate = Module["mm1FrameGate"] = {rate: rate, deadline: now, last: now};
            }
            gate.last = now;
            if (now + 0.1 < gate.deadline) {
                requestAnimationFrame(advance);
                return;
            }
            // Keep the timing remainder on nonintegral refresh ratios and
            // skip missed deadlines instead of replaying a burst after blur.
            const due = Math.floor((now + 0.1 - gate.deadline) / period);
            gate.deadline += (due + 1) * period;
            resolve();
        };
        requestAnimationFrame(advance);
    });
});

void mm1::reportFrame(bool driving)
{
    EM_ASM({
        if (Module['mm1OnFrame']) Module['mm1OnFrame'](!!$0);
    }, int(driving));
}

EM_JS(int, mm1_poll_pointer, (float* destination), {
    const read = Module['mm1ReadPointer'];
    if (!read) return -1;
    const sample = read();
    if (!sample) return 0;
    HEAPF32.set(sample, destination >>> 2);
    return 1;
});

int mm1::pollPointer(float* sample)
{
    return mm1_poll_pointer(sample);
}

void mm1::complete()
{
    EM_ASM({
        if (Module['mm1Done']) Module['mm1Done'](0);
    });
}

void mm1::nextFrame()
{
    mm1_await_frame();
}
