# Crispy browser audio

All three Crispy CMake targets schedule SDL playback in Web Audio using a fresh buffer per native callback. The scheduler queues about three 1,024-frame slices at 48 kHz. An output stall longer than the queue can cause a gap. Inspect `Module.SDL2.audio.queueStats` for submitted slices, peak queue lead and estimated gaps. Audio capture and the native PCM mixer retain the SDK implementation.

## Build

The SDL browser driver emits JavaScript via EM_ASM during the Emscripten link. Each target moves the linked loader to `generated/`, validates its device setup, output, PCM-copy and shutdown hooks, and writes the new loader to `dist/`. The output and shutdown changes preserve numeric callback addresses and the adjacent WASM binary. Changing either local JavaScript source triggers a relink. The packaging script checks all three final loaders before replacing its output folder.

The reviewed baseline is Emscripten 6.0.6 in Release mode with assertions enabled. With the patched Crispy checkout, SDK ports and Node available, run from the idtech1-wasm root in a private build directory.

```sh
build=$(mktemp -d)
emcmake cmake -S wasm -B "$build" -DCMAKE_BUILD_TYPE=Release \
  -DIDTECH1_SOURCE_DIR="$PWD/.work/crispy-doom"
cmake --build "$build" --parallel 2
IDTECH1_CRISPY_AUDIO_FIXTURES="$build/generated" node --test scripts/test-crispy-audio.mjs
IDTECH1_CRISPY_AUDIO_FIXTURES="$build/dist" node --test scripts/test-crispy-audio.mjs
```

The tests parse loader source without executing it. With no explicit fixture directory they check any loaders under `web/dist` and exercise the scheduler using a simulated audio clock. An explicit directory must contain all three loaders.

## SDK changes

If a signature fails, inspect the raw file in `generated/`. Compare each SDL callback's arguments, heap view, buffer dimensions, context lifetime and close behavior with the supported SDK version. Adapt the transform and tests before updating the corresponding function digest. A changed link address alone does not change these digests. Rebuild and check both raw and final loaders. Live verification should include startup after user activation, pause and resume, resize, playback latency, and an audio capture with the callback counters.
