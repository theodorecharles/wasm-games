# DOOM Eternal · WebAssembly experiments

**Platform checks only.** The test reads through a Wasm64 worker and checks the result with a WebGPU compute shader. The game, its renderer and campaign have yet to run in a browser.

## Observations

In Chrome on Linux on December 14, 2026, the default profile passed the worker and range checks but returned no WebGPU adapter. Requesting Vulkan enabled hardware compute on an AMD RDNA 3 GPU. Both the synthetic test and the installed test passed all four checks. The latter used an 11.77 GiB stream archive and read 66,115 bytes. This covers offset handling and data integrity. It does not measure rendering performance.

## Setup

Use Git, Python 3.11 or later, GNU Make, Node.js with Memory64 support, and LLVM with the WebAssembly target and `wasm-ld`. The browser test uses desktop Chrome on Linux. Run commands from this directory.

```sh
make prepare
make check
make chrome-test VULKAN=1
```

- `make prepare` checks out the [upstream project](https://github.com/NightSightProductions/DOOM-Eternal-Recomp/tree/489ab6c71358d04a16530158a52957c137f58b18), [Recomp-Framework](https://github.com/NightSightProductions/Recomp-Framework/tree/7e2b6e3cb3aa9c092eb9e1da0f3017506d073f37) and SPIRV-Cross at the revisions in [upstream.json](upstream.json). It leaves existing checkouts at their current revisions and reports a mismatch. The default location is `$HOME/Projects/DOOM-Eternal-Recomp`. Set `ETERNAL_RECOMP` to change it.
- `make check` builds the C read slots, runs the Python tests and verifies HTTP ranges with a Node.js worker. It uses synthetic data. Set `WASM_CC` if the compiler is outside the search path.
- `make chrome-test` starts foreground Chrome with a temporary profile and reads the test page’s own report. Set `CHROME` to the executable path. `VULKAN=1` requests Vulkan and ANGLE for this process and uses X11 when available. The test runs without any persistent browser configuration. To keep a clip, set `CLIP` to a new absolute WebM path outside the source tree. The recording contains the diagnostic canvas only.
- `make serve` prints a loopback URL for the synthetic test. `make platform` runs the [shared platform checks](../doom-2016-wasm/probe) for high addresses, worker wakeup, compute and indirect drawing. The latter also needs Binaryen’s `wasm-as`.

## Local Steam data

```sh
make status
make verify
make chrome-test VULKAN=1 INSTALLED=1
```

The read-only check uses app 782330. It searches the primary library and additional libraries registered under `$STEAM_ROOT/steamapps`. The default Steam root is `$HOME/.local/share/Steam`. During an update, Steam’s saved counters can lag behind disk allocation. Neither is used as proof of a finished install.

After Steam finishes, `make verify` compares the executable and three libraries with the four SHA-256 values in the pinned [upstream build script](https://github.com/NightSightProductions/DOOM-Eternal-Recomp/blob/489ab6c71358d04a16530158a52957c137f58b18/scripts/build.sh). It also counts the files and bytes under `base`. This checks input compatibility. It does not authenticate an account or check every asset against a depot manifest.

The installed test takes a 64-byte header sample, 64 KiB across 4 GiB, 512 bytes across 8 GiB and three bytes at the end of the largest stream archive. The local server serves exactly those ranges from memory and shuts down after the run. The worker writes four slots in 1 MiB of shared memory. It compares all four checksums with the independent host results. WebGPU checks the 64 KiB block again. No installation directories, binary copies, generated game code or recordings belong in Git.

## Remaining work

The upstream application targets macOS and Metal. Its Steam edition requires a signed-in Steam client. A browser build still needs a supported ownership flow, a runtime for the four modules, input, audio and storage, and a WebGPU renderer for id Tech 7. The first gameplay milestone is a single-player menu followed by movement in the opening level.
