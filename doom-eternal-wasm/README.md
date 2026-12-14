# DOOM Eternal · WebAssembly experiments

**Engine startup in progress.** A local Wasm64 build entered id Tech 7 in Chrome on Linux, initialized WebGPU and began loading the original intro video. The video can stall during buffering. Graphics work continues on shader translation and presentation. The build has yet to display a game frame or reach the menu.

This directory contains the platform checks and the [on-demand file reader](stream/files.mjs). The local engine experiment uses separately prepared game inputs. Game files, translated code and compiled game modules stay outside this repository. The commands below exercise the platform and file reader.

## On-demand game data

The runtime worker mounts a catalog of file names and sizes. A dedicated I/O worker requests the byte ranges the game reads. The reader requires an exact partial response, checks the byte count and cancels full-file responses. Asset requests bypass the HTTP cache. The game can seek above 4 GiB without downloading the preceding bytes.

- Reads start with 128 KiB pages. Consecutive requests can grow to 4 MiB. Reads end at the file boundary.
- A 64 MiB least-recently-used cache serves repeated reads. A separate 4 MiB shared buffer carries the in-flight response. These limits apply to the reader. WebAssembly memory, graphics resources and browser overhead are separate.
- The file reader runs in a cross-origin isolated worker. Call `await openFiles(entries, resolve)` with a file catalog and a function mapping a file index to a same-origin URL. Use `read(index, destination, offset, length, position)` for file reads, `stats()` for counters and `close()` to stop the worker.

### Measurements

In one cold Chrome run on December 14, 2026, the engine reached graphics initialization with a 519-file catalog totaling 95.46 GB. The local test server counted the following response bodies.

| Category | Transferred |
| --- | ---: |
| WebAssembly, scripts and supporting modules | 69.62 MB |
| Four compressed startup images | 25.99 MB |
| Game assets in 75 requests | 93.81 MB |
| Catalog and checksums | 0.05 MB |

The total was about 189.5 MB through graphics initialization. A later cold run reached intro video loading and the start of shader compilation. The server counted **297.34 MB** through the end of that run, including 201.66 MB of game data across 279 partial responses. The largest data response was 4 MiB. These figures include in-flight reads and exclude HTTP headers. Menu startup, level downloads and frame rate have yet to be measured.

The file-system worker and its I/O worker exchange requests and replies in shared memory after a startup handshake. The tests exercise repeated cold starts, a server that ignores the first range request, recovery, cache hits, high offsets and shutdown. A separate synthetic check read 144 MiB sequentially with the cache capped at 64 MiB.

## Setup

Use Git, Python 3.11 or later, GNU Make, Node.js with Memory64 support, and LLVM with the WebAssembly target and `wasm-ld`. The browser test uses desktop Chrome on Linux. Run commands from this directory.

```sh
make prepare
make check
make chrome-test VULKAN=1
```

- `make prepare` checks out the [upstream project](https://github.com/NightSightProductions/DOOM-Eternal-Recomp/tree/489ab6c71358d04a16530158a52957c137f58b18), [Recomp-Framework](https://github.com/NightSightProductions/Recomp-Framework/tree/7e2b6e3cb3aa9c092eb9e1da0f3017506d073f37) and SPIRV-Cross at the revisions in [upstream.json](upstream.json). It leaves existing checkouts at their current revisions and reports a mismatch. The default location is `$HOME/Projects/DOOM-Eternal-Recomp`. Set `ETERNAL_RECOMP` to change it.
- `make check` builds the C read slots, runs the Python and JavaScript tests and verifies HTTP ranges with a Node.js worker. It uses synthetic data. Set `WASM_CC` if the compiler is outside the search path.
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

The upstream application targets macOS and Metal. Its Steam edition checks ownership with the desktop client. The separate local experiment verifies the source installation at import time. The browser reads prepared files and runs offline without a client connection. Online services and cloud saves are unavailable.

The WebGPU translation currently covers a subset of the Vulkan commands used by the game. Check shader indexing, pipeline state and presentation before measuring game performance. The first playability milestones are a visible menu, movement in the opening level, working audio, pause and save restoration.
