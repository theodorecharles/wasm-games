# NOLF2 engine recovery

## December 12 widescreen release

The default Steam profile is Full HD at 1920 × 1080. HD at 1280 × 720 and all three classic 4:3 presets are available. Saved game settings uses the dimensions chosen in the native Display menu. The first splash can briefly use 640 × 480 while the profile initializes.

The 3D camera preserves the original vertical field of view and expands the horizontal view. Legacy menus and HUD elements use the centered 4:3 area. Absolute cursor input uses the same offset. At 1920 × 1080 that region runs from x = 240 through x = 1679. Letterbox bars and scene fades cover the whole canvas. Switching display modes updates the shell from the actual SDL backbuffer.

For a quick regression check, move over Options, click Single player, New game and choose a difficulty. Check both sides of the intro during a letterboxed scene, then wait for the first mission. Back away from the railing and walk toward the gate. Confirm a centered reticle, mouse look and a 1920 × 1080 canvas. The [first-map report](../FIRST-MAP.md) records the run. The native checks cover both viewport sizes and the adapter tests cover switching between widescreen and 4:3.

## Browser candidate

Run in `games/nolf2` with Emscripten 4.0.9 active. The web build checks native
input and state exports before copying the engine and ObjectDLL. The current
adapter requires `_nolf2_browser_controller_reset` to cancel pending input on
focus loss or disconnect. Rebuild the engine before packaging the adapter.

```sh
export NOLF2_BUILD_OUTPUT="$HOME/.cache/nolf2-engine-input"
export WASM_GAME_DATA_ROOT="$HOME/wasm-game-data/nolf2/game"
NOLF2_BUILD_JOBS=2 npm run build:web
npm run test:engine
npm test
npm run test:audio
npm run test:storage
```

On a Linux host with Clang, SDL2 and pkg-config, use
`python3 test/sdl-input.py PRIVATE_OUTPUT_DIRECTORY` after a CMake Makefiles
build to exercise the SDL input manager, render modes and frame pacing without
opening a window. Choose a fresh output directory when the patch series
changes. The build checks the applied source against the saved patch receipt.

The storage test requires the pinned development dependency fake-indexeddb.
It runs the actual linked IDBFS and framework managers with an in-memory
IndexedDB implementation. It checks the three mount paths, display alias,
profile persistence, a failed restore, quicksave rename, quota failure, retry
and reload. To check both directions of an upgrade, pass the complete current
and previous package directories and the previous framework directory.

```sh
node test/save-restore.test.js web "$PREVIOUS_SITE" "$PREVIOUS_FRAMEWORK"
```

The audio test uses a C++17 compiler and the owner REZ files. To decode every
score segment, run `NOLF2_ALL_SEGMENTS=1 npm run test:audio`.

The game uses ILTDirectMusicMgr. The SDL implementation reads the score
controls and DirectMusic wave tracks from the original archives, preloads
the next intensity or transition and mixes timed stereo clips. Unsupported
secondary sequences and MIDI motifs report failure. The older SMusicMgr DLL
interface and the Bink logo video path are still unavailable. The software
reverb send uses the native volume, reflection and decay settings.

Package the entire nine-file `web` directory together, including the staged
`lith-browser.mjs` helper. Preserve
the browser origin and the paths `/game/Save`, `/game/Profiles` and
`/game/Preferences` to keep the original IndexedDB data reachable. The helper
uses separate versioned archive storage capped at four 1 MiB ranges per file.

The launcher can retain the native profile or select 640 × 480, 800 × 600
or 1024 × 768. Verify the drawable dimensions, clickable edges, capture on
launch and resume, fullscreen, and actual pacing at 30, 60 and 120 FPS.
Check the dialogue, score transitions, effects, volume, mute and focus changes
on a real audio device. Context loss should lead to a deliberate reload.

Test directional navigation and A/B in menus, both sticks in play, Start to
pause, and release on disconnect. In Configure Controls, remap an action to
a keyboard key and to the middle mouse button. Check that Escape cancels and
that assignments survive reopening the profile. At 30 FPS, check that a short
tap between frames takes effect once and that blur clears pending input. Quit
immediately after F6. Restart should wait for saves to finish, and a failed
write should offer a retry. Repeat the movement, quicksave,
reopen, Continue and F9 sequence below before promotion. The earlier Chrome
results cover the older build.

## Laptop verification on December 11, 2026

The local framework now loads the Jupiter engine, the game module and the
five owner archives at http://127.0.0.1:33231/. The December cursor fix
implements the Win32 display count and updates the SDL cursor when play resumes.
Chrome reopened the saved c01s01 mission through Continue. The player moved,
the pointer locked, and the HUD changed from 1/8 to 0/8. F9 displayed the
native confirmation. Enter returned to the saved view with 1/8 and a working
HUD. This resolves the September quickload hang in the tested scene.

See `~/.local/state/wasm-game-recovery/nolf2-framework-verified.json` for
the eight packaged file hashes and browser screenshots. From `games/nolf2`,
use `WASM_GAME_DATA_ROOT="$HOME/wasm-game-data/nolf2/game" npm test` to run
the two owner tests with the private source checkout in `vendor/nolf2-source`.
The native test writes its save to a temporary directory. Later missions and
deployment outside this laptop remain unverified.

## September state

The **actual `port/engine` target compiles to WebAssembly** with Emscripten 4.0.9.
The original native menu and new-game flow run in Chrome. The first mission's
server world (`Worlds\\RetailSinglePlayer\\c01`) renders animated characters,
original textures and lightmaps. Round 45 plays real sound and completes the
opening cinematic. Round 47 transitions into `c01s01`, exposing a renderer
texture-lifetime crash. Round 48 repairs retained texture references and adds
native INI support; round 49 adds persistent-profile binding enumeration.
Round 49 reaches the first-person c01s01 mission without that crash, and real
W/F6 input reaches the native movement/quicksave commands. HUD textures were
invalid because the SDL texture interface omitted a reference on creation and
freed handles regardless of other references. Round 50 repairs both operations
and builds successfully. Its browser acceptance remains pending.
At this checkpoint, gameplay and persistent save/load acceptance were pending.
The old `native/lith_host` probe only exercises the asset reader and test
scenarios. Use `scripts/build-engine-web.sh PRIVATE_OUTPUT_DIRECTORY` for a
private engine build without staging files under `web`.

Canonical forks now exist and source metadata records their pins:

- `theodorecharles/lithtech`, parent `jsj2008/lithtech`,
  `0eab18289bed72879eddb648d3311075b108cf46`.
- `theodorecharles/nolf2-source`, parent `wilkie/no-one-lives-forever-2`,
  `df17e27016bf536ef271509e8c59aa27659d0fb5`.

The engine includes its matching NOLF2 game source. The separate toolkit fork is
provenance/reference, not an additional game library linked into this build.

Private work root: `/home/ted/.local/share/lithtech-wasm/nolf2-20260913`.
Build container `nolf2-engine-web-build-20260913` uses
`local/source-wasm-sdk:portal-20260912`, mounts the monorepo read-only at
`/wasm-games` and private output at `/private-output`. It runs:

```sh
emcmake cmake -S /wasm-games/lithtech-wasm/games/nolf2/port \
  -B /private-output/build-web -DLT=/private-output/lithtech -DCMAKE_BUILD_TYPE=Release
cmake --build /private-output/build-web --target nolf2_engine -j12
```

`build-web/dist/nolf2_engine.js`, `.wasm` and `libobject.so` contain the real
engine and isolated ObjectDLL. Round 47 passed the first cinematic and native
inter-level save/restore; the first `c01s01` frame then exposed the texture
reference bug fixed in round 48. Round 49 rendered the c01s01 first-person view.
Round 50 is copied to the proof harness; private artifact hashes are in
`round50-artifacts.json`. Do not copy outputs after a failed link.
Logs are private `build-web-*.log`; `inspect-build.py` reports only the latest
container start. The container is stopped after a successful build.

## Port changes

- CMake accepts an external pinned source path, uses Emscripten SDL/Freetype,
  avoids native system libraries, and emits modular JS with explicit FS/main/heap
  exports. Fixed-function rendering uses legacy GL emulation.
- Browser main yields to `emscripten_set_main_loop`; the native blocking loop
  remains native-only. Default browser owner path is `/game`.
- ObjectDLL is a PIC Wasm side module with local symbol binding and its own
  `ltmodule.cpp` registry, merged by the native bind manager. Static linking had
  merged client/server globals and made server AI call the client ILTCommon.
- Host uses MAIN_MODULE=1 and explicitly retains `stdin` for ObjectDLL's parser.
  Function-pointer cast emulation is disabled: it broke SDL indirect calls with
  dynamic linking. A checked post-link script restores signatures lost when
  Emscripten 4.0.9 legacy GL replaces its wrappers.
- `sdl_model_mesh.h` reads rigid and skeletal LTB geometry and uses the engine's
  animated node transforms. It replaces an invalid generic render object that
  was cast to CDIModelDrawable and crashed during model loading. Vertex-animated
  mesh support, dynamic lighting, attachments and complete scene rendering remain open.
- World render vertices use the original 44-byte layout; root blocks and moving
  world models render separately. Lightmap passes and retail v3 render styles
  are supported. Render-section textures now hold references through engine
  texture sweeps, matching the original D3D renderer.
- Fixed DTX reduced-mip reads. Runtime mip bytes now match the original archive
  exactly; the striped faces and surfaces are gone. Private receipt:
  `texture-mip-validation.json`; screenshot `c01-textures-fixed-round40.png`.
- Real SDL stereo mixing replaces the audio stub. PCM, IMA ADPCM and RIFF-wrapped
  MP3 decode with pinned dr_libs (`port/third_party/dr_libs/source-lock.json`).
  Original owner examples and mixer completion/loop/pitch tests pass. Chrome
  produces nonzero output and the complete c01 dialogue sequence advances.
  The inherited Linux return in `UpdateAllSounds` was removed. Music sequencing,
  reverb and advanced positional effects remain incomplete.
- Linux `streamsim_Open` and memory-file reads no longer return null. Native
  keepalive saves now allow the c01-to-c01s01 transition. Win32 save INI calls
  now read/write actual files atomically; standalone INI tests pass.
- Default profile bindings include WASD, interaction, firing and F6/F9.
  Input uses scancodes, retains short presses, respects the 255-command buffer
  and enumerates bindings/device objects for native profile serialization.
  Actual gameplay input is still awaiting acceptance.
- Shim includes resolve through the supplied source root.
- Patch `0002-clang-emscripten-engine.patch` fixes old MSVC-only C++ constructs,
  actual template/constructor mistakes, string-to-varargs calls, GUID narrowing,
  sound-handle integer conversions, portable mutex/header names and unused
  tools-only BSP helper visibility. Existing patch 0001 remains intact.
- Patch hashes are recorded in `patches/SHA256SUMS`. Applying 0001+0002 to a clean
  pinned worktree reproduced the round 49 source diff, SHA256
  `d0beb29d9d6ffaeb43e8797b3e502e1d4b026ad5b3f1aa3a16d38a4e6a09a874`.
  Receipt: `patch-reconstruction-r49.sha256`. Round 50 only changes the repo SDL
  texture interface, so that source reconstruction remains current.
  Private source has no diagnostic dialogue/state prints remaining.
  Temporary SDL input edge/binding prints remain until gameplay is accepted.

## Private browser proof

Owner archives remain under `/home/ted/wasm-game-data/nolf2/game`: GAME.REZ,
GAME2.REZ, GAMEDLL.REZ, SOUND.REZ and Engine.REZ (about 1.73 GB total).
`proof-server.cjs` at the private work root serves only those archive names,
allowlisted engine/web assets and a local DejaVu fallback font on
`http://127.0.0.1:33230`. Its owner reads use the tested Source range server helper.
This is a local diagnostic harness, not a deployment runtime.

`proof-web/boot.js` mounts read-only archives lazily with validated 1 MiB base64
chunks and a bounded 128-chunk cache. It keeps original owner files untouched.
No assets or compiled output were added to the monorepo. Menu text uses the
original fonts extracted from the owner REZ. Arrow/Return input reaches the
native new-game flow. The proof mounts `/game/libobject.so` before callMain;
native dlopen happens when starting a mission. The current private boot mounts
`Save`, `Profiles` and `Preferences` through IDBFS, hydrates them before native
main and uses auto-persistence. Original archives are outside those mounts.
Native profile and save/load reload tests remain pending; NOLF2 public Steam
readiness remains unchanged.

Private local/remote SHA256 inventories for all five owner archives matched.
The remote receipt is `/home/ted/.local/state/nolf2-engine-20260913/owner-sha256.json`.
No NOLF2 public deployment has been made.

## September browser blocker and planned checks

At approximately 07:27 UTC, the round 49 F9 quickload attempt left local Chrome
tab `1938028664` unresponsive. Subsequent input, state, reload, close, and
execution-termination attempts could not complete. No JavaScript dialog was
reported. The Windows 96 tab `1938028559` remains in the inventory; Chrome was
not killed/restarted and its desktop was not navigated away. No extra tabs were
opened. Browser testing remains authorized; this is a hung test tab, not a
renewed testing restriction.

After recovering/closing that local test tab, reuse at most one local game tab
plus Windows 96. The loopback harness already serves round 50. First test native
Load Game/Continue against the existing IDBFS profile and saves. Check that HUD
textures remain valid, mouse/WASD and firing visibly work, F6/F9 completes, and a
full reopen retains the save. Earlier `Suspiciously large object save` messages
are warnings; the saved data has not yet passed a complete native reload.
Do not claim input acceptance from command logs alone. Remove temporary input
diagnostics once those tests pass. Then replace the old probe adapter/runtime
with the actual engine integration and perform scoped public Steam acceptance.
