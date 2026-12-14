# DOOM (2016) · Chrome feasibility plan

**Feasibility stage, December 13, 2026. No playable build.** Keep this effort after the racing release and the GTA III and Vice City work. This is a separate project from classic DOOM and DOOM 3. The target is client-side WebAssembly in Google Chrome on Linux, with WebGPU and on-demand reads from an authenticated private HTTPS server.

## Starting point

Use [DOOM-Recomp at 89546e9](https://github.com/NightSightProductions/DOOM-Recomp/tree/89546e9) with [Recomp-Framework at 480b34a](https://github.com/NightSightProductions/Recomp-Framework/tree/480b34a). Keep the checkout, local handoff, retail binaries, generated C, archives, transformed shaders, Wasm output and derived assets in private storage. Publish only documentation and original tooling here. Keep this project out of the public Steam catalog.

The handoff records verified Steam inputs and successful translation of 144,352 main executable functions, 3,691 scripting functions and 600 video functions. No execution has been verified. At intake, the Linux object compile was incomplete and Steam app 379720 was downloading. The native runtime targets Apple silicon. The following checks can proceed independently of a full installation.

## Measured in Chrome on Linux

Run `python3 probe/serve.py` with Binaryen's `wasm-as` on PATH. Open [the loopback test page](http://127.0.0.1:28282/) in a dedicated profile. The server only serves the probe and a synthetic byte sequence. It prints a local JSON report with the checks, timings and available adapter limits. No game files are required.

| Test | Chrome 159 default | Chrome 159 with Vulkan |
| --- | --- | --- |
| Isolated context, shared Wasm memory and worker wait/notify | Passed | Passed |
| Memory64 at the three guest image bases, including an unaligned cross-page access | Passed | Passed |
| Four byte ranges around 4 GiB and file boundaries, 578 bytes total, plus a 416 response | Passed | Passed |
| Compute → indexed indirect draw → GPU readback | No adapter | Passed |

The second run used `--enable-features=Vulkan,VulkanFromANGLE --use-angle=vulkan` on a separate Chrome instance. A hardware adapter reported four bind groups, 16 storage buffers per shader stage, 48 sampled textures per stage and a maximum buffer size of 4,294,967,292 bytes. It exposed BC texture compression and indirect first instance. The test read back draw arguments `[3,1,0,0,0]` and a green RGBA pixel `[0,255,0,255]`.

The address check touched a handful of pages in a 90,626-page virtual memory. It used a separate memory for the worker synchronization check. The next address test should combine shared Memory64 with actual translated calls. The range test used synthetic loopback data. Authenticated HTTPS, real shaders, fiber switching and game execution remain unproven.

## Decisions to prove in order

1. **Chrome capabilities.** Serve an isolated HTTPS test page with COOP and COEP. In a dedicated Chrome profile on Linux record the browser version and GPU adapter, limits, optional features, WebGPU device creation, worker startup, cross-origin isolation, shared Wasm memory and a Memory64 load/store. Check a simple compute dispatch followed by an indexed indirect draw and pixel readback. Record the default browser result separately from any special launch flags.
2. **Address representation.** Use a separate private `BUILD=build/wasm` target. Compare [Memory64](https://emscripten.org/docs/tools_reference/settings_reference.html#memory64) against a compact Wasm heap with explicit translation of 64-bit guest addresses. The main image starts at `0x140000000` and spans `0x14161000` bytes. The two DLL bases are `0x160000000` and `0x162000000`. Round-trip distinct bytes above 4 GiB, across a page boundary, through a stack frame and through a function table. Keep synthetic handles separate from pointers. Review direct casts and atomic alignment in the runtime. Reject any path that truncates addresses or reserves physical memory proportional to the highest handle.
3. **Translation scale.** Run one deterministic translated function in a worker and compare its return value and memory writes with a native reference. Repeat for a representative subset including cross-module calls. Record emitted bytes, peak resident memory, compile, link and cold instantiation times, and any reachable unsupported instructions. Decide whether to partition modules before a full build. Preserve the existing native build.
4. **Renderer.** Use [WebGPU](https://developer.mozilla.org/en-US/docs/Web/API/WebGPU_API) for the first Vulkan compatibility experiment. Capture a representative private compute and graphics workload. Validate SPIR-V conversion to WGSL, buffer layouts, texture formats, descriptor limits, synchronization and an indexed indirect draw consuming compute output. Compare the computed data and a reference frame. Record device loss and shader validation failures. A triangle alone cannot establish compatibility.
5. **Scheduling.** Test [Emscripten pthreads](https://emscripten.org/docs/porting/pthreads.html), waits, event wakeups, TLS and cancellation with a bounded worker pool. Replace the ARM-specific fiber switch with a browser-compatible prototype. Require repeated yield/resume to preserve registers, stack and thread-local state. Exercise a read completing during a suspended fiber. Never wait synchronously on Chrome’s UI thread.
6. **Private range reads.** After Steam reports the install complete in both the app manifest and content log, index the installed tree read-only. Never expose the Steam staging directory. Reuse the private asset service where possible. Normalize paths case-insensitively, flag collisions, and authenticate every request. Confirm [HTTP byte ranges](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Range_requests) return 206 with matching Content-Range and exact local bytes. Include first and last bytes, a request spanning 4 GiB, an offset above 4 GiB, invalid ranges and denied access. Use a dedicated I/O worker, coalesced requests, adjacent prefetch, a bounded cache and per-install version invalidation. Demonstrate startup without a whole-install download. Keep writable saves separate.
7. **Gameplay gates.** Capture the first genuine menu frame with responsive input and audio, then load the opening level, move, turn, pause and resume. Save, close and reopen Chrome and verify the restored location. Measure transferred bytes at menu and level load, frame times, peak memory and recovery from an interrupted read. Report evidence separately for each gate. Keep all game-derived artifacts private.
