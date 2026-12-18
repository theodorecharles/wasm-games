# DOOM Eternal · WebAssembly experiments

**Interactive menu verified.** The local Wasm64 build plays the id Software intro, streams data on demand and displays the original animated 3D main menu in Chrome on Linux. Arrow keys move the selection. The renderer outputs 1280 × 720 with dynamic resolution for the 3D scene. All nine menu labels, accessibility controls and news artwork are visible. The offline Steam build opens a purchase prompt for Campaign and declines the Slayer Tutorial map request.

This directory contains the platform checks and the [on-demand file reader](stream/files.mjs). The local engine experiment uses separately prepared game inputs. Game files, translated code and compiled game modules stay outside this repository. The commands below exercise the platform and file reader.

## On-demand game data

The runtime worker mounts a catalog of file names and sizes. A dedicated I/O worker requests the byte ranges the game reads. The reader requires an exact partial response, checks the byte count and cancels full-file responses. Asset requests bypass the HTTP cache. The game can seek above 4 GiB without downloading the preceding bytes.

- Reads start with 128 KiB pages. Consecutive requests can grow to 4 MiB. Reads end at the file boundary.
- A 64 MiB least-recently-used cache serves repeated reads. A separate 4 MiB shared buffer carries the in-flight response. These limits apply to the reader. WebAssembly memory, graphics resources and browser overhead are separate.
- The file reader runs in a cross-origin isolated worker. Call `await openFiles(entries, resolve)` with a file catalog and a function mapping a file index to a same-origin URL. Use `read(index, destination, offset, length, position)` for file reads, `stats()` for counters and `close()` to stop the worker.

### Optional persistent cache

The optional third argument of `openFiles` enables an IndexedDB cache for immutable archive ranges. The caller supplies an object with `schema: 1`, `game: "doom-eternal"`, two lowercase SHA-256 strings named `build` and `install`, and a list of archive indices named `archives`. The build digest identifies the imported modules. The installation digest must change whenever an archive changes or file indices shift. The loader accepts only same-origin `/disk/N` URLs in this mode.

The first verification read always reaches the server. The worker stores ranges up to 512 KiB, with ceilings of 256 MiB of payload and 2,048 records per origin. It checks stored bytes before reuse. Another build or installation invalidates the store. A failed cache lookup falls through to a range request. The cache is separate from save data.

### Measurements

In one cold Chrome run on December 14, 2026, the engine reached graphics initialization with a 519-file catalog totaling 95.46 GB. The local test server counted the following response bodies.

| Category | Transferred |
| --- | ---: |
| WebAssembly, scripts and supporting modules | 69.62 MB |
| Four compressed startup images | 25.99 MB |
| Game assets in 75 requests | 93.81 MB |
| Catalog and checksums | 0.05 MB |

The total was about 189.5 MB through graphics initialization. A later cold run reached intro video loading and the start of shader compilation. The server counted **297.34 MB** through the end of that run, including 201.66 MB of game data across 279 partial responses. The largest data response was 4 MiB. These figures include in-flight reads and exclude HTTP headers. Level downloads and gameplay performance remain unmeasured.

On the first cold run that displayed the title prompt, the intro ended at 6.7 seconds, the game loading screen appeared at 33.2 seconds and the prompt appeared around 95 seconds. The server transferred 1.29 GB of game assets over the full 173 seconds. The page cache peaked at 64 MiB. The title screen settled around six frames per second on the test machine. This is a local rendering test. Network latency and gameplay performance remain unmeasured.

A later 247-second test progressed through the offline notice, gamma adjustment, accessibility settings and news screens. The main menu rendered the rotating Earth scene with the animated character. This run transferred 1.27 GB of game data in 3,090 requests, plus 103 MB for runtime files, modules and metadata. The menu ran near six frames per second. The time includes manual input checks and waiting on dialogs. With the menu clipping correction in place, a 19-second sample of the unobstructed animated menu averaged 6.4 fps at about 298 draws per frame.

On a repeat launch, the cache served 1,186 requests totaling 264,586,203 bytes. The server handled 1,900 more reads totaling 1,003,211,844 bytes through menu navigation and quit. The cache reduces transfer volume. These tests used local storage and do not measure wide-area network performance.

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

## Local GOG data

The upstream project also supports a separate GOG release for offline play. To check an existing GOG installation, run these commands with the pinned checkout available locally.

```sh
make status-gog GOG_DIR="/path/to/DOOM Eternal"
make verify-gog GOG_DIR="/path/to/DOOM Eternal"
```

The checker reads the GOG checksums for the four binaries from the pinned build script and inventories the base directory. It requires Git with `--no-lazy-fetch` support. The verification target fails for missing data or a mismatch. This checks installation compatibility only. The GOG edition has yet to be tested in the browser.

## Remaining work

The upstream application targets macOS and Metal. Its Steam edition checks ownership with the desktop client. The separate local experiment verifies the source installation at import time. The browser reads prepared files and runs offline without a client connection. Online services and cloud saves are unavailable.

The WebGPU translation currently covers a subset of the Vulkan commands used by the game. Check shader indexing, pipeline state and presentation before measuring game performance. Remaining milestones include legible menus, a supported route to the campaign, movement in the opening level, working audio, pause and save restoration.
