# DOOM (2016) · Chrome port

**Campaign benchmark, December 14, 2026.** Chrome on Linux loaded all 13 campaign missions at 1280×720. The benchmark offers 14 map selections because Lazarus Labs spans two maps. It measures frame pacing against a target of 45–60 fps. The longer runs still miss that target on the test laptop.

## Starting point

Use [DOOM-Recomp at 89546e9](https://github.com/NightSightProductions/DOOM-Recomp/tree/89546e9) with [Recomp-Framework at 480b34a](https://github.com/NightSightProductions/Recomp-Framework/tree/480b34a). Keep the checkout, local handoff, retail binaries, generated C, archives, transformed shaders, Wasm output and derived assets in private storage. Publish only documentation and original tooling here.

Steam completed the installation. The private build linked 148,643 translated functions across the main program, script engine and video library. The browser mapped 23 sections and entered the game on its own thread. The worker checks include a read across 4 GiB of the installed archive, repeat reads from cache, event reset, timer cancellation and 32 fiber round trips.

## Campaign progress

The studio video plays while the game starts. A loading indicator appears before the game's own menu. The test used 1280×720 and an offline profile. The video, menu and campaign produced stereo sound. The campaign uses a shared 48 kHz audio endpoint alongside XAudio2.

| Test | Result in Chrome on Linux |
| --- | --- |
| Start Campaign | A new slot on Hurt Me Plenty loaded The UAC. Space started the opening sequence. |
| First room | The game showed the checkpoint indicator. Keyboard movement, Escape and Resume worked. |
| Reload the page and select Continue | The same slot returned directly to the first room after Space. The opening sequence did not replay. |
| Resume from the restored checkpoint | Right, left, forward and backward movement worked. Escape paused again. |

The local run used up to 33 simultaneous fibers and 1,546 MiB of device graphics reservations. The worker releases retired thread stacks, and separate budgets cover device resources and host memory.

Combining adjacent reads cut the requests needed to reach the menu from roughly 10,700 to 2,800. The game still read about 11.1 GB of assets over loopback by the menu and 12.3 GB by the restored room. Those figures exclude the Wasm module and video.

## Campaign performance

### What the routes exercise

| Selection | What runs |
| --- | --- |
| Fly-through | A scripted camera visits several areas of the selected map. Moving the camera alone can leave doors closed and encounters inactive. |
| Kadingir Sanctum flight | **Activate the gate and arena** is on by default. The 71.6-second flight follows the player through the gate and over the active arena. Turn it off for the original 54.5-second scenic route. |
| Titan’s Realm | The player enters the skull during the flight. This clears the fog so the camera can show the cavern. The test checks the landing after the arrival animation. |
| The UAC gameplay | A temporary checkpoint starts a 16.5-second replay of movement and attacks in the opening room. |
| Kadingir Sanctum gameplay | The player uses the skull switch, crosses the gate and reaches the overlook. The camera then descends toward the enemies. A missing objective or missed ledge invalidates the score. |

Every map received a visual check in the engine. Eleven of the initial camera checks ran at accelerated speed. The tests cover selected areas and two scripted encounters. Campaign completion, enemy kill counts and death physics remain unverified.

### Repeating a benchmark

1. Keep the game in the foreground. Pick a mission and select **Fly-through** or choose **Gameplay** for one of the two encounters. Each run uses a temporary profile and the engine’s single-player god mode.
2. Compare runs of the same mission, mode and route. A discarded run has no score. Kadingir’s active runs record the gate crossing and overlook arrival in milliseconds and check that the game issued the return objective.
3. If audio preloading is available, compare on-demand and preloaded runs from the same starting point. Keep video capture off for comparisons. Run a second pass to check for warm-cache effects.
4. Save the JSON results. Record the operating system, GPU and Chrome version alongside them. Compare the 22.22 ms budget at 45 fps and 16.67 ms at 60 fps. Count only complete frame intervals inside the timed route. The meter measures engine submissions. Monitor refresh rates may differ.

The benchmark counts frames of at least 50 ms and how many overlap synchronous reads. It also groups completed GPU visibility waits by the duration of the frame in which the results arrived. These waits can overlap other GPU work, command replay and each other. Adding them together can overstate their cost. Loading counters include repeated file reads and distinguish installed data from streamed responses when the source is known.

Run `node --test benchmark/benchmark.test.mjs` for the camera interpolation and timing tests. The test suite uses synthetic inputs.

### Local observations

| Test at 720p | Mean fps | p95 | Frames ≥ 50 ms | With blocking reads |
| --- | ---: | ---: | ---: | ---: |
| The UAC, 72.0 s flight with capture | 34.5 | 45.85 ms | 62 | 9 |
| Titan’s Realm, 51.8 s flight with capture | 28.0 | 46.73 ms | 45 | 10 |
| Kadingir Sanctum, 54.5 s flight with capture | 26.0 | 50.74 ms | 85 | 3 |
| Kadingir Sanctum, 54.5 s repeat without capture | 30.3 | 42.54 ms | 7 | 1 |
| The UAC, 16.5 s encounter with capture | 24.7 | 49.60 ms | 20 | 4 |
| Kadingir Sanctum, 51 s gameplay with flight audio preloaded | 22.7 | 52.76 ms | 97 | 13 |
| Kadingir Sanctum, 51 s gameplay with encounter audio preloaded | 22.8 | 51.98 ms | 101 | 10 |
| Kadingir Sanctum, 71.6 s active flight with capture | 22.9 | 51.68 ms | 135 | 9 |
| Kadingir Sanctum, 71.6 s active flight without capture | 28.3 | 42.66 ms | 34 | 5 |

In the two recorded Kadingir gameplay runs, changing the audio preload from the flight list to the encounter list reduced synchronous reads from 84 to 48. Total time in those reads fell from 393 to 219 ms. Average frame rate barely changed. GPU visibility waits averaged 14.35 ms per frame on the second run.

The active flight without capture reached the gate crossing at 14.84 s and the overlook at 25.57 s. GPU visibility waits averaged 28.35 ms across the 34 slow frames and 2.09 ms across the other 1,991 frames. The worst frame lasted 304.76 ms. Investigate the timing of visibility results alongside command submission before attributing these stalls to streaming.

These local runs used different capture and cache conditions. One earlier gameplay frame took 89.18 ms, including 72.94 ms in five sound-bank reads. Most slow frames in the recorded encounters had no synchronous reads. A remote connection can change that balance.

**Open issues.** Enemies can appear suspended after death. Verify the transition from stagger to kill and the final resting pose. Check dark patches during camera movement against a stationary view from the same location. A player who misses a ledge with god mode active can fall below a level. Reject invalid runs when comparing performance.

### Earlier walking tests

These short tests used the Low preset at 100% resolution scale, with anti-aliasing and motion blur off. Each walk started at the first checkpoint on Hurt Me Plenty and measured four two-second windows of movement. The original target was 30 fps.

| Walk | Mean fps | Four windows, fps | Worst window p95 |
| --- | ---: | --- | ---: |
| Continue after page reload | 46.2 | 38.0, 44.5, 47.7, 54.5 | 29.1 ms |
| Load Checkpoint | 46.0 | 37.4, 46.3, 48.5, 51.6 | 31.1 ms |
| Load Checkpoint with video capture | 44.0 | 36.8, 42.2, 42.6, 54.4 | 30.6 ms |

All 12 windows cleared the earlier 30 fps target and 33.3 ms budget. These are short local walks. Individual frames can still run long. The menu appeared in 51.0 seconds. The engine timed its first map load at 20.4 seconds and two reloads at 7.4 seconds each. Map times exclude the wait at the Space prompt.

The first playable build ran at a median of 4 fps and took 462.3 seconds on the engine map timer. Batching commands, transferring changed buffer contents and reading GPU visibility results earlier helped. Repeated copies of a 4096×4096 shadow atlas still caused stalls. The renderer now makes a full snapshot and updates the regions touched by intervening draws. It takes a new snapshot after a clear, an upload or a large change.

The next checks are mouse look, checkpoint persistence across a full Chrome restart and recovery from an interrupted asset read. These measurements cover local file access and the opening room only.

## Browser shader optimization

The [optimizer helper](steam/inline.cpp) runs the SPIR-V fallback inside the rendering worker. It applies the same seven passes as the native tool, including function inlining and dead code elimination. With Emscripten, CMake, Ninja and Git on the path, run the following from this directory.

~~~sh
bash steam/build-optimizer.sh "$HOME/.cache/wasm-shader-tools"
~~~

The build pins SPIRV-Tools and SPIRV-Headers and writes its JavaScript, WebAssembly and licenses to that build directory. This helper can be built independently of the game.

To compare three consecutive runs with the native tool, install `glslc` and the matching `spirv-opt` (v2026.4.rc2). Run `node steam/test-optimizer.mjs "$HOME/.cache/wasm-shader-tools"`.

## Standalone test in Chrome on Linux

Run `python3 probe/serve.py` with Binaryen's `wasm-as` on PATH. Open [the loopback test page](http://127.0.0.1:28283/) in a dedicated profile. The server only serves the probe and a synthetic byte sequence. It prints a local JSON report with the checks, timings and available adapter limits. No game files are required.

| Test | Chrome 159 default | Chrome 159 with Vulkan |
| --- | --- | --- |
| Isolated context, shared Wasm memory and worker wait/notify | Passed | Passed |
| Memory64 at the three guest image bases, including an unaligned cross-page access | Passed | Passed |
| Four byte ranges around 4 GiB and file boundaries, 578 bytes total, plus a 416 response | Passed | Passed |
| Compute → indexed indirect draw → GPU readback | No adapter | Passed |

The second run used `--enable-features=Vulkan,VulkanFromANGLE --use-angle=vulkan` on a separate Chrome instance. A hardware adapter reported four bind groups, 16 storage buffers per shader stage, 48 sampled textures per stage and a maximum buffer size of 4,294,967,292 bytes. It exposed BC texture compression and indirect first instance. The test read back draw arguments `[3,1,0,0,0]` and a green RGBA pixel `[0,255,0,255]`.

The standalone test uses synthetic bytes and separate memories for address and worker checks. Run the private game build to test shared Memory64 with the translated code.

## Development checks

1. **Chrome capabilities.** Serve an isolated HTTPS test page with COOP and COEP. In a dedicated Chrome profile on Linux record the browser version and GPU adapter, limits, optional features, WebGPU device creation, worker startup, cross-origin isolation, shared Wasm memory and a Memory64 load/store. Check a simple compute dispatch followed by an indexed indirect draw and pixel readback. Record the default browser result separately from any special launch flags.
2. **Address representation.** The private `build/wasm` target uses shared [Memory64](https://emscripten.org/docs/tools_reference/settings_reference.html#memory64) to preserve guest addresses. The main image starts at `0x140000000` and spans `0x14161000` bytes. The two DLL bases are `0x160000000` and `0x162000000`. Round-trip distinct bytes above 4 GiB, across a page boundary, through a stack frame and through a function table. Keep synthetic handles separate from pointers. Review direct casts and atomic alignment in the runtime. Reject any path that truncates addresses or reserves physical memory proportional to the highest handle.
3. **Translation scale.** Run one deterministic translated function in a worker and compare its return value and memory writes with a native reference. Repeat for a representative subset including cross-module calls. Record emitted bytes, peak resident memory, compile, link and cold instantiation times, and any reachable unsupported instructions. Measure the cold start of the fully linked module before trying to partition it. Preserve the existing native build.
4. **Renderer.** Continue testing the Vulkan translation layer on [WebGPU](https://developer.mozilla.org/en-US/docs/Web/API/WebGPU_API). Capture a representative private compute and graphics workload. Validate SPIR-V conversion to WGSL, buffer layouts, texture formats, descriptor limits, synchronization and an indexed indirect draw consuming compute output. Compare the computed data and a reference frame. Record device loss and shader validation failures. A triangle alone cannot establish compatibility.
5. **Scheduling.** Exercise [Emscripten pthreads](https://emscripten.org/docs/porting/pthreads.html), waits, event wakeups, TLS and cancellation with a bounded worker pool. Stress the browser fiber switch beyond the initial round trips. Require repeated yield/resume to preserve registers, stack and thread-local state. Exercise a read completing during a suspended fiber. Never wait synchronously on Chrome’s UI thread.
6. **Range reads.** Verify the first and last bytes of a file and an interval that crosses 4 GiB. Check the status, range and exact contents of each response. Retry an interrupted download and confirm that saves survive the next launch.
7. **Gameplay gates.** Capture the first genuine menu frame with responsive input and audio, then load the opening level, move, turn, pause and resume. Save, close and reopen Chrome and verify the restored location. Measure transferred bytes at menu and level load, frame times, peak memory and recovery from an interrupted read. Report evidence separately for each gate. Keep all game-derived artifacts private.
