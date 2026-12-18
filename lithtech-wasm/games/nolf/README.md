# No One Lives Forever

The current browser build opens the GOTY menu assets and explores the static
geometry of the owner maps. It does not run the campaign, characters, scripts,
cinematics, audio or multiplayer. Keep this development build out of the
playable games list.

The original NOLF 1.003 SDK includes the game DLL sources and Win32 import
libraries. It omits the LithTech 2.1 runtime. The newer Jupiter runtime expects
world version 85 while these archives use version 66. Only the original NOLF
CRC32 source and header from the pinned repository in `sources.json` are used
in the current build. CMake verifies both hashes.

Point `vendor/lithtech` at the pinned private source checkout. Run from this
directory with Emscripten 4.0.9 active.

```sh
export WASM_GAME_DATA_ROOT="$HOME/wasm-game-data/nolf/game"
npm run build:web
NOLF_REQUIRE_WASM=1 npm test
npm run test:storage
```

The tests exercise native rendering and traversal plus two launches of the
production WASM module under Node. The latter supplies an in-memory canvas, a
local HTTP range substitute and an in-memory persistence provider. The
storage test uses the pinned fake-indexeddb development dependency to run
the linked IDBFS with a fresh module on reload. Chrome and real browser
storage still require separate checks.

Build and package the full web directory with `lith-browser.mjs`. Advanced
settings allow 30, 60 or 120 FPS and full (640 × 480) or fast (320 × 240)
rendering. The menu stays at full resolution. Movement keys can be rebound
in the launcher. Archive range caching is capped at 20 MiB per title.

Select Single player and Explore level for M01S01 or Choose level to browse
the original DAT maps. Use WASD to move, Shift to run and the
mouse to look. Escape opens the pause menu. On a controller use the left and
right sticks, A to accept, B to go back and Start to pause. F6 stores a camera
bookmark, F9 restores it, and Continue restores it after a restart. Bookmarks
use a dedicated `explore.view` file. If a write fails, use Retry save.
Retail campaign saves are untouched.

The pause menu indicates Walk or Free camera. On maps without standing space
near the start point, use the mouse or right stick to aim up or down and move
forward to fly. If the authored view is largely empty, the viewer turns to
face the surrounding geometry. Lighting uses the stored vertex colors with minimum ambient
illumination for surfaces that would otherwise require the missing lightmaps.
The sky and scripted scenery are absent.

## Private campaign preview

`native/campaign` builds a separate C++ library and WASM module with no
game entry point. The private `preview` client uses the original viewer
renderer, the camera and moving models from the DAT files, CRES text
and streaming speech and effects. The existing viewer stays independent.
Its preparation script verifies the owner's pinned sources and compares
15 NOLF files with the restored 1.003 release when `NOLF_SDK` is set.
It generates private includes in the build directory. Keep generated files
and game archives outside the web and source directories.

From this directory with the same owner archives and Emscripten 4.0.9
available, run the native and WASM tests as follows.

```sh
export WASM_GAME_DATA_ROOT="$HOME/wasm-game-data/nolf/game"
export NOLF_SDK="$HOME/Development/wasm-debian-20260816/nolf-wasm/vendor/nolf-source"
state="$HOME/.local/state/wasm-game-recovery"
out="$state/lith-nolf1-campaign2"
cmake -S native/campaign -B "$out/build" -DNOLF_SDK="$NOLF_SDK" -DCMAKE_BUILD_TYPE=Debug
cmake --build "$out/build" -j2
ctest --test-dir "$out/build" --output-on-failure
emcmake cmake -S native/campaign -B "$out/wasm-host" -DNOLF_SDK="$NOLF_SDK" -DBUILD_TESTING=OFF -DCMAKE_BUILD_TYPE=Release
cmake --build "$out/wasm-host" -j2
node test/campaign.test.mjs "$out/wasm-host"
node test/preview.test.mjs "$out/wasm-host"
node test/campaign-idbfs.test.mjs "$out/wasm-host"
node test/campaign-state.test.mjs "$out/wasm-host"
node test/campaign-audio.test.mjs
```

The IDBFS test requires the declared `fake-indexeddb` development
dependency and the sibling `wasm-game-framework` distribution. Set
`WASM_GAME_FRAMEWORK_ROOT` for a nonstandard framework location.
Passing a previous preview’s `site` directory as a second argument to
`campaign-state.test.mjs` also checks migration of the old camera and
pending speech line into the new checkpoint format.
To assemble a private, development-only package, choose a new label
inside the recovery directory. The helper refuses existing destinations.

```sh
bundle="$state/nolf-preview-bundles/campaign2"
bash preview/build-private.sh "$out/wasm-host" "$bundle"
(cd "$bundle/site" && sha256sum -c ../site.sha256)
```

The native suite reads 102 v66 object tables and verifies checkpoint
round trips for all 61 campaign starts. Sixty starts have ground support,
including the original terrain models and a moving lift. M06S03 starts
underwater. The fixture follows its camera sequence, checks the authored
teleport, and tests swimming, collision with the ceiling and restoring
underwater. M13S03 checks a full lift descent with a mid-ride reload.

The WASM fixture uses two instances, owner media and the production REZ
adapter with a local range substitute. It decodes the M01S01 dialogue to
PCM, waits for each clip's duration, selects the first authored response
and routes camera, actor, trigger and switch events. It follows 792 movement
steps, opens four doors and activates the unlocked exit switch. The switch
completes objective 5006 and moves the session to M01S02 after a fade.
Separate receiver tests send three casualty notifications to exercise
failure recovery and a second-map notification to test transmission 5005.

The client test supplies an in-memory canvas, simulated input and a Web
Audio clock. It checks both render scales, camera motion, localized
briefings, an authored dialogue choice, the first objective, pause, failed saves, recovery
from a damaged slot and a mission failure. The IDBFS test uses the
framework manager and two independent instances to verify the restored
camera and dialogue bytes while preserving a viewer bookmark.

In the private client, use WASD or the left stick to move and the mouse
or right stick to look. Shift or a left stick press runs. Use E, a captured
primary click or X to interact. Space and C or A and B swim vertically.
Use Escape or Start for the pause and objectives panel. Open Mission
briefing and use the arrow keys or D-pad to turn pages. F6 and F9 or
Y and Back save and load. The two versioned campaign slots stay separate
from `explore.view` and retail saves. Pending speech starts over on reload.

The client follows authored navigation volumes between actor waypoints,
projects intermediate steps to the floor and rejects disconnected
in-volume destinations. Legs outside the graph still use direct movement.
Animation timers read the owner’s ABC metadata and run the next command
at clip completion. Skeletal actors remain absent from the rendered scene.
The renderer supports authored camera roll and texture alpha cutouts.

Named sound objects stream owner WAVs, including the triggered credits
cue. Six nearby loops share the mixer with one-shots and dialogue.
The score router reads control files and selects DirectMusic segments.
Those segments require style and instrument playback that the browser
port lacks. Four routes also reference a missing UrbanSpy control file.
Full navigation, combat, inventory and broader mission behavior remain
incomplete. Box-shaped water volumes have limited movement and collision.
Real device audio, browser
storage, gamepads, performance, video and visual quality remain unverified.
Keep the preview out of the playable catalog.
