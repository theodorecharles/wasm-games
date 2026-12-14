# Motocross Madness 1 and 2

[OpenMCM2](https://github.com/crspytopgn/openmcm2) runs the sequel and imports tracks from the original CD. This local project uses the upstream Rust engine compiled to WebAssembly with WebGPU.

## Start locally

Run from the repository root with Python 3.11+, Git, rustup, a stable Rust toolchain and Node.js. Preparation checks out [the pinned version](source-lock.json), adds the Wasm target as needed and installs the matching wasm-bindgen CLI under `.work/toolchain`. It verifies the compiled module against the generated version manifest. The separate `fetch` command only checks out the source.

```sh
python3 scripts/madness.py mx prepare
python3 scripts/madness.py mx test
python3 scripts/madness.py mx serve
```

Open [the local client](http://127.0.0.1:28270/) in Chrome with WebGPU. The laptop needed `--enable-features=Vulkan,VulkanFromANGLE --use-angle=vulkan` on its dedicated test instance to get a GPU adapter. Imports are specific to the browser profile and origin. This server restricts outgoing connections to local resources for single-player testing.

1. In the file picker, choose `Motocross Madness 2 (USA).zip` from `~/Downloads/Madness/`. Enable the option to remember it and create a rider.
2. Choose **MM1 → ZIP or CD image** and select `Motocross Madness (USA) (En,Fr,De).zip`. The importer reported 53 tracks. Leave the original archives outside the web root.
3. Select **Play**, then the bike and **Nationals Race**. Use the track arrows to choose Chanos or a track marked MM1. Start with the checkered flag. Use the arrow keys to ride and Escape to return to race information.

## Local check on December 13, 2026

The patched build was `916f4da-cf1ca05a582a`. Across the format, course, physics, settings, DirectPlay and viewer suites, 534 tests passed, 6 were ignored and none failed. In Chrome, Chanos started with three AI riders, working throttle, steering and sound.

**Terrain and preview fix.** Claymore Hills and Airborne Delivery use smaller textures outside the course. The [patch](patches/terrain.patch) fills the missing higher-resolution mip levels on every referenced terrain layer and reads the original track's loose TGA preview. Both previews appeared in Chrome. Both rides retained textured ground outside the course and on return. The mixed-size regression checks every mip and preserves the source colors.

Complete races, progression and multiplayer remain unverified. See the [Windows 96 packaging notes](../scripts/trashcan/racing/README.md) for both editions.
