# Midtown Madness

Midtown Madness is an installable Open1560 single-player preview. Midtown Madness 2 is a separate Street Trials preview.

## Playing Chicago

In Windows 96 Steam, install Midtown Madness and select Play. Launch the client, select **Quick Race**, choose a vehicle and click **Go Drive!**. The arrows accelerate, brake and steer. Escape opens the in-game menu. Restart Race resets the cars, clock and checkpoint count.

The December 13 public build uses the original menu at 640 × 480 and the software renderer at up to 1920 × 1080 by default in Chicago. Graphics options include lower modes for slower machines and a 1440p mode on supported displays. The default city view extends to 1,600 game units with a 2,000-unit slider maximum. The object distance limit is 600. The adapter fits each size to the screen. It queues pointer button edges separately and feeds canvas coordinates to the engine after display changes. Four SHA-256-checked archives mount outside the browser's driver-profile directory. DirectPlay and CD music are unavailable.

The [Steam run](../FIRST-MAP.md) installed 164.4 MiB, opened Beginner’s Luck, cleared the first checkpoint, steered right, returned to the Race Menu and drove in Cruise. Chrome served all four archive requests from the installation. The scene contained traffic and six opponents. Remaining checks include a complete race, unlocks, profile restoration, Blitz and Circuit.

### Check repeated starts

Start Beginner’s Luck, drive past checkpoint one, press Escape and click **Quit to Race Menu**. Select Cruise, select a vehicle and drive. Repeat the quit step and start another Checkpoint race without reloading the page. Each menu should return at 640 × 480 and each city should return at the selected resolution. Verify movement and a clean log with no allocator or WebAssembly errors. Run this again with a different vehicle when changing city object ownership.

The browser resets the engine heap at each menu and city transition. The shared race and controller labels use fixed character arrays. The city releases the runway light pointer list and both glow cards before that reset. The airport restart fixture and graphics preset checks live in `scripts/open1560_units/test_portals.py` and `test_settings.py`.

## Check local inputs

The source directory is the parent of two clean downstream checkouts named
`midtown-madness1-wasm` and `midtown-madness2-wasm`. Their exact revisions
are recorded in the corresponding `games/*/sources.json` files. Keep owner
archives and generated reports outside the repository.

From this directory run

```sh
sources="$HOME/Development/wasm-debian-20260816"
build="$(mktemp -d)"
python3 scripts/audit.py --sources "$sources" --symbols "$build/open1560.tsv"
```

The check reads both worktrees and hashes each regular file in the two
manifest data directories under `$WASM_GAME_DATA_ROOT` (default
`~/wasm-game-data`). Exit 1 means a source pin, clean checkout or owner
file set is missing. Exit 0 only establishes that some files are present
for each matching checkout. It cannot establish complete game data or a
working runtime.

The optional TSV pairs each public assembly procedure and data symbol
with its declaration when an exact symbol comment precedes an
`ARTS_IMPORT` annotation. Blank locations need manual review. Do not
assume they are unused.

Both ports use Emscripten, CMake 3.20 or newer, Python 3.9 or newer and
Node 22 or newer. The stage script checks the exact digest of each source
file it modifies and writes only into the build directory. It leaves both
downstream repositories unchanged. Use the pinned revisions even when
running only the synthetic tests.

## Open1560

Use an activated Emscripten SDK and Node 22 or newer. To run Chicago
geometry tests with local owner media, configure the two archive paths.
Omit both paths for the synthetic suite.

```sh
owner="${WASM_GAME_DATA_ROOT:-$HOME/wasm-game-data}/midtown"
emcmake cmake -S games/midtown-madness/port -B "$build/mm1" \
  -DCMAKE_BUILD_TYPE=Release \
  -DOPEN1560_ROOT="$sources/midtown-madness1-wasm" \
  -DMM1_ARCHIVE="$owner/midtown-madness/1560.ar" \
  -DMM1_CORE="$owner/midtown-madness/CORE.AR"
cmake --build "$build/mm1" --parallel 1
ctest --test-dir "$build/mm1" --output-on-failure
for archive in "$owner"/midtown-madness/*.AR; do
  node games/midtown-madness/port/test_probe.mjs \
    "$build/mm1/dist/mm1-asset-probe.mjs" "$archive"
done
```

The wasm diagnostic uses Open1560’s native name expansion, normalization and
lookup code for every directory and file. It rejects bad ranges, cycles,
unreachable entries and paths that the engine cannot resolve. When
`CITY/CHICAGO.PTL` exists, the probe also reads the variable-length Chicago
visibility records using the layout in `mmcity/renderweb.cpp`. Counts cover
portals and referenced cell IDs. The supplied `1560.ar` alone lacks the
complete city, vehicle, texture and audio data for gameplay.

The streaming reader copies just the archive index into WebAssembly.
The Chicago test reads city cells and links their portals using the
companion visibility data when available. The disc graph has some edges
to absent cells, which are counted and skipped like the original loader.
The mesh reader expands position references into vertices with UVs,
color and normal indices where present and converts indexed faces to
triangles. The test visits every MSH3 mesh in the core archive.

The static renderer reads the original 16-bit DDS textures, including
mip levels. It transforms facade and building meshes into city space,
selects terrain detail using the engine's quality thresholds, clips
geometry against the view, and draws the original sky dome. The CPU
renderer supports perspective-correct UVs, alpha testing and depth.
It currently has no dynamic objects or lighting. Missing facade models
are reported. Free camera views can reveal gaps behind the buildings.

In the diagnostic, expand **Inspect Chicago geometry** and choose
`CORE.AR`, optionally together with `1560.ar`. Choose a camera or
focus the canvas and use W/A/S/D, arrow keys, Q/E and Home to explore.
Close the scene to release its assets. This viewer is separate from
the single-file archive integrity check.

The viewer samples the road below the camera using Open1560's linked
`mmPolygon::MaxY`. This measures the rendered terrain. The separate game
collision volumes, vehicle simulation and contact resolution remain open.

To reproduce a six-second static camera test with FFmpeg, stream raw
frames directly into a private video file. The script reports coverage
and hashes on stderr. Keep the output outside the repository.

```sh
(
  umask 077
  node games/midtown-madness/port/record_scene.mjs \
    "$build/mm1/dist/mm1-asset-probe.mjs" \
    "$owner/midtown-madness/CORE.AR" "$owner/midtown-madness/1560.ar" |
    ffmpeg -n -f rawvideo -pix_fmt rgba -s 640x360 -r 24 -i pipe:0 \
      -an -c:v libx264 -threads 1 -preset fast -crf 17 -pix_fmt yuv420p \
      -movflags +faststart "$build/mm1-scene.mp4"
)
```

The output in `$build/mm1/dist` contains the probe and no game archives.
The Node UI test runs the real module with simulated controls and a mock
canvas context. Browser acceptance and a playable engine still require
separate work. The original Win32 build uses `code/midtown/game.asm`
to supply thousands of procedures,
including the cell and edge routines used in constructing the city graph.

### Compile the wider Open1560 source set

For source-only tests the default configuration uses the checkout's SDL3
headers. To link the SDL3 integration tests and check the engine's remaining
dependencies, add `-DMM1_SDL_SYSROOT="$sdl_sysroot"` when configuring the
build. That directory must contain both `include/SDL3/SDL_version.h` and
`lib/wasm32-emscripten/libSDL3.a` from the same Emscripten build.

```sh
cmake --build "$build/mm1" --target mm1_asset_probe mm1_portability mm1_startup --parallel 1
python3 scripts/object_inventory.py "$build/mm1" --nm llvm-nm --startup > "$build/dependencies.json"
```

Use the LLVM tools from the Emscripten SDK. The optional compile target
includes the source files under mmgame, mmcity, mmai, mmcar, mmphysics,
mmdyna, mmcamcs and agiworld, plus three supporting source files. The
linked probe already compiles mmdyna/poly.cpp. These objects exercise the
typed callback implementation, bounded resource names, POSIX directory
enumeration, development-only diagnostics and the SSE2 renderer with WASM
SIMD. Some units only declare engine types. The input adapter uses the
checkout's SDL3 backend. DirectPlay and unsupported controller effects
remain unavailable.

`mm1_startup` also compiles the original application phases, simulation,
event handler, heap, file streams, city state, software graphics pipeline,
display configuration, window creation, localization and vector sources.
The host uses Asyncify to yield from the running loop, pause loop and
inactive window wait. Its single-threaded queues deliver callbacks
synchronously. The original heap allocator retains its rotation and
integrity checks. WebAssembly linear memory has no Windows guard pages.

`scripts/open1560_math.py` reads the pinned `code/midtown/game.asm` as
source and generates C++ in the private build directory. It translates
15 selected methods covering transforms, statistics and collision state,
plus typed data declarations and nine immutable audio option masks.
The translator checks the SHA-256, supported instructions, register
operands, stack balance and object sizes. Floating-point registers use
double precision and explicit single-precision stores. The x87 hardware
can retain additional precision, so rounding can differ. Expanding
coverage requires a matching signature and verified data layout.

The modules under `scripts/open1560_units` stage extra C++ in the same
private build tree. They cover the ordered startup registry, cameras,
vehicle simulation and collisions, race state, traffic, pedestrians,
animation, the HUD, menus and profile files. The rendering modules cover
scene visibility, geometry, material sorting, pixel formats and rasterization.
The Web Audio adapter connects the engine's sound and stream objects to
the browser's default output. It decodes mono and stereo PCM, tracks
independent playback positions for duplicate sounds and applies volume,
balance, spatial placement and distance attenuation. The UI and indexed
loaders read waveform data through the engine's virtual file system.

To exercise just the sound path without any game archives, build the
WebAssembly fixtures and run the corresponding tests.

```sh
cmake --build "$build/mm1" --target mm1_web_wave_test mm1_web_audio_test mm1_web_interop_test --parallel 1
ctest --test-dir "$build/mm1" -R '^mm1_web_' --output-on-failure
```

Node supplies a recording audio context to these fixtures. The WebAssembly
tests call the same JavaScript bridge as the engine. They check decoded
samples, gain, playback clocks, deferred spatial updates, duplicate buffers
and teardown. They cannot verify browser permissions or audible output.

Set `-DMM1_JPEG_SYSROOT="$jpeg_sysroot"` to use an Emscripten build of
IJG JPEG with its matching public headers and memory input API. This
adds a codec round-trip test and uses that adapter in the engine link.
Without this option the original mmdjpeg imports remain unresolved.

Set `-DMM1_FREETYPE_SYSROOT="$ft_sysroot"` to link the original text
renderer with matching FreeType headers under `include/freetype2` and
`libfreetype.a` and `libz.a` under `lib/wasm32-emscripten`. With this
option omitted, source checks use the checkout's FreeType headers and the
strict engine target still requires the library.

The synthetic tests check 389 matrix products against the checkout's C++
matrix path and 1,161 vehicle preview rotations against the contact solver.
They also exercise three singular systems, eleven color models, heap restarts,
statistics, offline session cleanup, defaults and command-line selection
of the keyboard and driving state. The SDL3 tests also cover the original
virtual streams, pager, city and vehicle metadata, position tables, four
surface formats, display configuration and PNG capture. They use generated
fixtures and the checkout's own miniz library. They never start a game or
open a window.

For the additional host checks, use a compiler with C++20 and 32-bit
multilib support. Pass the same optional JPEG and FreeType sysroots to
include their header checks. Compiled fixtures stay outside the checkout.

```sh
OPEN1560_ROOT="$sources/midtown-madness1-wasm" MM1_TEST_TMPDIR="$build/host" \
  MM1_JPEG_SYSROOT="$jpeg_sysroot" MM1_FREETYPE_SYSROOT="$ft_sysroot" \
  python3 -B -m unittest discover -s scripts/open1560_units -v
```

The inventory with `--startup` omits the standalone probe entry and its
ground query adapter. It counts references before linker elimination,
including standard library dependencies. The separate strict link below
requires the SDL3 sysroot and currently fails. It runs no game code.

```sh
cmake --build "$build/mm1" --target mm1_engine_link --parallel 1 > "$build/engine-link.log" 2>&1
```

After that target reaches its link step, use the Makefiles response
file to inspect only the compiled objects selected by CMake, including
the two engine-specific stream and geometry builds. This mode rejects
stale-only or duplicate inputs and reports the startup object's field
codec references, registration references and remaining external names.

```sh
python3 -B scripts/object_inventory.py "$build/mm1" --nm llvm-nm --engine-link \
  --link-log "$build/engine-link.log" > "$build/link-inputs.json"
```

The optional `--link-log` argument is for a failed link with missing symbols.
It checks each diagnostic against the object that requested the symbol.
Use `--compare-missing` with a previous list of demangled names, one per
line, to distinguish definitions that now exist from calls the linker
no longer reports. Keep the objects and log from the same build together.

The strict link now succeeds. To package its output, run
`bash scripts/package-mm1.sh "$build/mm1" "$build/site"`. The adapter uses
the framework shell, an IDBFS profile, browser audio and the engine's
software renderer. The standalone platform layer handles absent CD music
and reports unavailable network sessions. The startup translator accounts
for 222 entries. See `scripts/open1560_units/README.md` for the startup
inventory. The viewer in `dist` remains a separate diagnostic tool.

## OpenMM2

The browser and Node build uses OpenMM2's Matrix34 and Matrix44 with WASM
SIMD. A separate frame module runs one iteration of the supplied
`src/testgame.cpp` loop at a time. It includes the SDL keyboard and mouse
translators, event queue, input polling, scene graph and camera draw lists.
The build checks the source hashes before adapting these functions in the
build directory. It excludes Windows process registration and calls to
fixed addresses. The supplied SDL2 headers provide the event structures.

```sh
emcmake cmake -S games/midtown-madness-2/port -B "$build/mm2" \
  -DCMAKE_BUILD_TYPE=Release \
  -DOPENMM2_ROOT="$sources/midtown-madness2-wasm"
cmake --build "$build/mm2" --parallel 1
ctest --test-dir "$build/mm2" --output-on-failure
```

### Street Trials

This experimental, independently designed time trial uses the supplied
OpenMM2 frame code and locally selected geometry. The original simulation
remains unavailable. The private build in `$build/mm2/dist` expects the
shared WASM Game Framework launcher and shell. The framework owns the
document, canvas, fullscreen, player name, graphics and controller selection.
It selects a 16∶9 display area. The adapter renders at up to 640, 960 or
1280 pixels wide and targets 30, 60 or 120 FPS. Dynamic quality uses
completed scene draws and respects the selected maximum resolution.
The browser pointer stays available for the controls.

1. Choose **Play**, then select `MM2CORE.AR` in the archive picker. The
   private preview reads files directly from the browser. It never uploads
   archives or serves a copy of them.
2. Select London or San Francisco, a course and a vehicle. Circuits support
   one to four laps. **Driving settings** controls ghost visibility and
   stick dead zone. For optional engine and skid sound, select `MM2AUD.AR`
   there and include `MM2AUDEX.AR` in the same selection for fallback samples.
   In **Vehicle paint**, select `MM2TEX.AR` to load the body and wheel
   textures. Choose a numbered paint set from the selected vehicle package.
3. Choose **Start time trial** and wait for the three-second countdown.
   Cross each green gate in order. The active marker on the map is amber.
   The next marker is blue. Return to the start to finish each circuit lap.
4. **Save run** pauses and writes one suspended timed run. Reopen the
   same archive and select the same city to load it. Personal bests are
   separate for each course, vehicle and lap count. **Replay best** appears
   after a recorded finish of at most ten minutes. Longer runs keep their
   timing and splits. The live ghost follows the previous best.

The modules use no virtual filesystem. Settings, the run and best records
use IndexedDB directly, scoped to the browser origin including its port.
The UI indicates session-only storage if IndexedDB is unavailable.
Archives must be selected again after reload. Audio uses matching local
samples and estimates RPM and skid intensity from speed and controls.

**Free practice** starts at a chosen waypoint without scoring. A separate
overhead viewer highlights connected rooms and reports surface heights.
Select an opponent path and use Previous point and Next point or focus
the map and press the arrow keys to inspect recorded XYZ coordinates.
The vehicle list matches model names across tune, wheel, bound and mesh
records. Controls are host defaults.

| Action | Controls |
| --- | --- |
| Steer | A/D, left/right arrows or left stick |
| Throttle and brake | W/S, up/down arrows or right/left triggers |
| Handbrake | Space or standard controller button 0 |
| Pan camera | Q/E or right stick |
| Switch between chase and driver view | V or the camera button on supported models |
| Forward and reverse | R at rest or Shift D / R |
| Pause or resume | P, Escape or the pause button |

The touch controls accept simultaneous steering and pedal presses. A run
pauses when the tab hides, the window loses focus or WebGL loses its context.
The local map shows a north-up 200-unit square with a turquoise vehicle
footprint. Each timed gate uses a ten-unit horizontal radius, with three
units of vertical tolerance and interpolated entry timing. Gate direction
is unrestricted. WebGL2 adds a
perspective view of the supplied body, matching wheels and city triangles.
The local map remains available independently of WebGL.
Seventeen vehicles provide a matching static camera record inside the body.
The driver view uses the recorded offset and treats its field of view as
vertical. It hides the local body and keeps the ghost visible on the map.
The original camera dynamics, dashboard and field of view convention
remain unverified. Street surfaces use diagnostic colors.

`mm2-motion.wasm` is a separate, original 120 Hz kinematic bicycle model.
Its inputs include mass, peak horsepower, front steering limit, tire grip
and wheel anchors. The model treats distances as metres and steering limits
as radians. The local data does not confirm those assumptions or the
original handling curves. Tandem rear axles share one effective center.
The model uses the lesser tire grip, falling back to front grip when the
rear field is absent. A missing dynamic braking coefficient defaults to 1.
Rolling resistance, drag area, steering slew, launch and reverse limits are
explicit test assumptions in `motion.cpp`. A vehicle needs a center
surface and support under a majority of wheels. Initial placement permits
a three-unit drop. Subsequent center height changes are limited to one unit.
If too few wheels meet this limit on a steep grade, the model samples the
surface at most half a unit apart from the center to each missing wheel.
It accepts continuous slopes close to the center plane. Narrow gaps may
fall between samples. A lower deck can also match the initial wheel query
when the vertical drop cancels the uphill rise to the axle.
The projected boundary guard starts off because XZ intersections cannot
distinguish elevated structures. The body gap is measured separately
against the actual indexed surfaces and does not apply impact forces.

The local archive contains 22 directly matched models and 64 recorded
starts. All 1,408 combinations pass the static center and wheel support
check. The package reader matches 92 of 94 anchors to high-detail wheel
parts by name and local bounds. Two extra anchors on `vpsemi` have no
corresponding wheel mesh. The view omits missing parts.
Ten start positions in San Francisco still show body overlap when tested
across all models. Wheel support alone does not guarantee body clearance.

Some empty PSDL rooms depend on separately placed collision models. The
instance reader checks recorded origins or matching city points and
includes upward-facing triangles and planar convex quads. This supplies
ground under the London `blitz6` start. Verified rotated placements include
the ramp to the London `blitz2` rooftop gates. The static reachability check
connects all 64 starts, 568 checkpoint positions and 20 circuit returns
at a one-unit transition width and a 0.00001 seam tolerance. Without that
tolerance, two San Francisco courses are disconnected. Graph connectivity
alone cannot establish whether a particular vehicle can complete a course.

### Engine and archive checks

`createFrame(hooks)` returns an isolated engine instance. Supply physical
keyboard codes through `key(code, down)`, pointer coordinates through
`pointer(x, y)` and advance with `step(timestamp, {draw, quit})`. The host
owns scheduling, game timing, joystick sampling, high-level event handling,
audio, scene content and graphics. `asRoot::Update` traverses the host scene
node. `asCullManager::Update` orders draws for the map background, room
outlines and path overlay. `clearInput()` releases queued and held controls
on focus loss. `begin()` resets the frame after shutdown.

The Windows loader depends on the original process. Keep the executable and
loader outside browser builds. `games/midtown-madness-2/port/archive.mjs`
is an independent Blob reader based on the directory layouts described in
the pinned source. It reads the index first and decompresses a selected
entry on demand. Names are case insensitive and either slash works. ZIP
entries are checked against the central CRC on read. DAVE checks cover
structure and size, with no separate CHK verification.

```sh
owner="${WASM_GAME_DATA_ROOT:-$HOME/wasm-game-data}/midtown"
cd games/midtown-madness-2/port
node --test *.test.mjs
for archive in "$owner"/midtown-madness-2/*.AR; do
  node inspect.mjs "$archive" --verify-all
done
archive="$owner/midtown-madness-2/MM2CORE.AR"
node inspect.mjs "$archive" --verify-cities
node inspect.mjs "$archive" --verify-surfaces
node verify_driving.mjs "$archive" "$build/mm2/dist/frame.mjs"
node verify_starts.mjs "$archive" "$build/mm2/dist/motion.mjs"
node instance.verify.mjs "$archive"
node races.verify.mjs "$archive"
node reach.verify.mjs "$archive"
node texture.verify.mjs "$owner/midtown-madness-2"
node materials.verify.mjs "$owner/midtown-madness-2"
node sound.verify.mjs "$owner/midtown-madness-2/MM2AUD.AR" "$owner/midtown-madness-2/MM2AUDEX.AR"
node vehiclemesh.verify.mjs "$archive"
node bounds_verify.mjs "$archive" "$build/mm2/dist/frame.mjs"
entry=city/london.psdl
node inspect.mjs "$archive" "$entry"
```

The full check expands every file and records the SHA-256 of the concatenated
bytes. The final command reports a single entry. Neither writes game files.
Index memory is limited to 64 MiB of raw metadata and individual reads to
128 MiB stored or expanded. All four retail DAVE archives passed this check.

The city reader supports the PSD0 version 2 geometry and room tables used
by all five maps in the core archive. It checks every perimeter vertex,
retains directed room links, and can query overlapping rooms at a given X/Z.
The surface decoder reads all 13 instruction families observed in the local
maps. The layouts were inferred from the supplied data. The reference
`src/city/psdl.cpp` contains no drawing implementation. Indexed roads, divided
carriageways, crossings, sidewalks, intersections and terrain become a mesh.
`buildSurfaces(city).below(x, z, ceiling, roadsOnly)` returns the highest
intersected face at or below the given height, its interpolated Y and upward
normal. Set a finite ceiling when querying beneath bridges. The optional road
filter uses the decoded primitive type, without testing for physical obstacles.
The surface verification checks every generated triangle at its centroid.

The reader retains wall, tunnel, roof and median parameters. Valid simple
roof polygons use their indexed elevation. The reader exposes
horizontal wall and median footprints separately from ground contact.
The route check rotates through
matched models and verifies that Matrix34 preserves wheel distances. It uses
the final XYZ triple of each wheel record as an inferred local anchor and
estimates yaw from the next distinct path sample, with local −Z forward.
Surface probes start one unit above the sample's recorded Y. These checks
inspect authored geometry without simulating contact, steering or suspension.

The supplied source still lacks standalone vehicle dynamics, the physics
manager, original player control logic, race state, traffic, audio and a
full renderer. The city trailer and texture mapping also remain open.
