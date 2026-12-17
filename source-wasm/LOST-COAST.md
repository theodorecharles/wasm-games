# Half-Life 2: Lost Coast

Lost Coast uses the HL2 engine with a separate client and server build,
Steam artwork, game data, browser identity and save directory. Select
**New Game** for the beach at St. Olga. **Video Stress Test** starts the
separate benchmark. Its scripted camera can cross triggers without
completing any of the player's objectives.

## Chrome checks on December 16, 2026

The second playthrough started with **New Game**, commentary off and
normal damage enabled. It ran in foreground Chrome at 1920×1080 Ultra
with a 120 FPS cap. The test used keyboard and mouse input, read the
player's position to guide movement and paused during combat. It resumed
from saves between browser sessions and retried after falls and deaths.
The earlier exploratory run used invulnerability in later encounters.
The second run used no invulnerability, teleports or equipment grants.

The player crossed the gate, fought up the cliffs and entered the
monastery. Both wall chargers worked. A loose panel jammed the launcher.
The poison headcrab attack reduced health to one before the antidote
restored it. The rear gate opened, the rocket crate resupplied the RPG
and the gunship went down with 42 health remaining. The player cleared
the boards, crouched under the braces and rode the lift to the pier.
The fisherman's closing lines, fade and automatic return to the menu
worked twice with damage enabled, including after loading the lift save.

The level releases the lift cables at the bottom of the route. The landing
can shift the player into the shallows beside the boat, even when riding
near the middle. Both landings triggered the closing scene.

A clean install loaded the beach at 2560×1440 Ultra. The game read all
4,345 observed game-data requests from browser storage. Movement, crouch,
save, restore, pause and resume worked with sound. The [native stress
test](HL2-GRAPHICS.md#standalone-lost-coast) preserved the campaign slots.

The [bundled E3 recording](scripts/episode-demos/README.md#lost-coast-at-e3)
played all 38,993 ticks in one run with audio and returned to the menu.
The captured timeline lasted 584.93 seconds. The median of 2,878 nonzero
engine FPS readings was 115.4 at 1280×720 Ultra with a 120 FPS cap.
This measures playback while capturing at 30 FPS. The native stress test
uses a separate camera path and counts frames over the entire run.

## December 17 update

The [HDR exposure fix](HL2-GRAPHICS.md#automatic-hdr-exposure) restored
adaptation between sunlit areas and deep shadow. The same E3 recording
played through tick 38,993 with audio and returned to the menu. The new
capture lasted 584.77 seconds and the median of 2,878 nonzero engine FPS
readings was 114.1 at 720p Ultra. The separate 4K Ultra stress test
averaged 93.68 FPS with HDR metering and 93.76 FPS after the commentary
fixes. Both runs preserved every save and thumbnail.

The browser installer took 136 seconds on a clean profile and 24 seconds
on a profile with Half-Life 2 installed. On the latter it reused 2.66 GiB
of matching content. Updating that installation after the client change
took 13.4 seconds and reused 2.99 GiB. These timings depend on the network,
browser and disk. The older beach quicksave loaded at 2560×1440 Ultra.
After walking to the boat, F9 restored the beach view. All 4,345 observed
requests for installed game data came from browser storage.

## Commentary and captions

All 14 commentary nodes played their own narration. For each node, several
samples of recorded browser audio matched the corresponding voice track.
The tone mapping demonstration changed the view and cleared its histogram
when it finished.

The water demonstration exposed two problems. Opening the menu reset the
commentary timer and could leave the camera stuck. Loading a save restarted
the voice track at the beginning while the timer counted only the remaining
time. That cut off the last 2.6 seconds in the test save. The client now
retains an active node across a video reset. On restore, the mixer seeks
to the saved time. Resizing also rewraps active captions without clearing
the text or restarting the countdown.

To repeat the check, enable commentary and captions, start the water node
by the pier and quicksave a few seconds into the narration. Reload, pause,
resume and resize the window twice. Check that the text still wraps,
the final words play once and control returns automatically. Walk toward
the stairs. Repeat with a second node and cancel it early. Both routes
should release the view. In the episode builds, compare the last spoken
words after F9 with the uninterrupted opening commentary.

## Prepare the game data

Keep the Steam installation, extracted files, SDK, private engine checkout,
build products, traces, saves and recordings outside this checkout. Use an
empty destination that does not already exist.

- `STEAM_ROOT` points to the installed `steamapps/common/Half-Life 2`.
  The shared app 220 build **19307283** supplies the `lostcoast` directory.
  App **340** identifies the title and artwork. Its older installation
  record alone cannot establish that the maps or packs are present.
- `HL2_ROOT` is the verified, extracted `steam_legacy` app 220 build
  **12694556** with its original receipt, shader files and shared content.
- `COAST_ROOT` is the new private destination. `LIBRARY_CACHE` is
  Steam's `appcache/librarycache`. `SITE` is a separate private directory.

Run from `source-wasm`.

```sh
node scripts/prepare-episodes-data.mjs lostcoast "$STEAM_ROOT" "$HL2_ROOT" "$COAST_ROOT"
mkdir -p "$SITE"
cp web/game-adapter.js web/data-validator.mjs "$SITE/"
SOURCE_WASM_GAME=lostcoast HL2_OWNER_ROOT="$COAST_ROOT" SOURCE_WASM_WEB_DIR="$SITE" \
  node scripts/generate-game-data.mjs
node scripts/generate-runtime-manifest.mjs web/wasm-game.json "$SITE/wasm-game.json" lostcoast
node scripts/stage-episode-art.mjs lostcoast "$STEAM_ROOT" "$LIBRARY_CACHE" "$SITE"
```

The preparation step checks the installed build, shader layout, every
packed file's CRC and the opening BSP. It preserves shared HL2 resources
but omits HL2's maps and chapter scripts to keep the chapter picker focused
on Lost Coast. It also skips personal saves, preferences and demo files.
The original installation stays intact. The menu uses the existing
disconnect confirmation to return to the main menu.

## Build and stage

Follow the SDK and private source instructions in
[the side module guide](SIDE-MODULE-BUILD.md). Set `SOURCE_WASM_GAME=lostcoast`
for the build, use a dedicated build directory and start with a full build.

```sh
SOURCE_WASM_GAME=lostcoast SOURCE_WASM_WEB_DIR="$MODULES" \
  bash scripts/build-side-modules.sh
(cd "$MODULES" && sha256sum -c SHA256SUMS)
cp "$MODULES"/lib*.so "$MODULES"/source-engine.js "$MODULES"/source-engine.wasm "$SITE/"
node "$WASM_GAME_FRAMEWORK_ROOT/scripts/check-game-package.js" "$SITE"
```

Both game modules need the Fisherman scene class. Pairing a generic
HL2 client with a Lost Coast server can leave that scene incomplete.
The build checks the class in both modules and checks the physics library
for the constraint fix, including on a relink. A full build is required
when either check fails.

Use the [runtime image instructions](RUNTIME-IMAGE.md) with
`SOURCE_WASM_GAME=lostcoast`, the prepared site and a read-only
`COAST_ROOT` mount. Include `lostcoast-icon.png` and
`lostcoast-background.png` from the private staging step.
The packaged manifest has just one variant. Its save path is
`/save/lostcoast` and its data namespace is `source-lostcoast`.

## Live checks

Use a fresh browser profile for tests. F6 replaces the profile's quicksave.
Run one game at a time.

1. Start the game from the launcher. Check the original menu, audio and
   the single Lost Coast chapter. Select **Start New Game**, choose the
   commentary setting and acknowledge the controls.
2. Let the opening view settle. Check the sun, water and boats. Save with
   F6, move, then use F9 to compare the saved view. Close the browser and
   reload from **Load Game** to exercise storage across sessions.
3. Approach the fisherman on the pier, leave him room and observe the
   gate opening. Walk through the center, return, and cross again.
   Load the gate autosave, return up the stairs and check the first encounter.
4. Clear the running jump and the beams on the cliffs. Double back onto
   the uphill path, climb the stone stairs and enter the courtyard.
   Check the autosave and enter the church. The gravity gun should move
   the panels and loose props. Complete the puzzle and wait for the
   ambush. Return to the courtyard and check the rear gate opens.
5. Complete the scaffolding encounter. Clear any loose boards, drop to
   the lower beams, crouch under the braces and step onto the lift.
   Crouch under the last crossbar to reach the platform. The lift starts
   after a short delay. Look toward the pier during the descent. Check the closing lines,
   fade and automatic return to the menu. Reload a save made before
   boarding to repeat the descent.
6. Check that the game follows window size changes in gameplay and
   that its dialogs stay clickable after pausing and resuming. Run
   **Video Stress Test** from the menu. It should skip the commentary
   prompts, center the results dialog and leave every campaign slot
   unchanged. Reopen **Load Game** and restore the campaign autosave.
   The game data includes `lostcoast/maps/test_hardware.bsp`.

The gate is a useful regression test. With an older physics module,
invalid hinge impulses could leave both halves of the gate with invalid
transforms. Walking forward could throw the player into the water and
restoring a save from that state could drop performance to 1–2 FPS.
The corrected module rejects invalid impulses before changing either
velocity. To test a corrected build use a new game or a save from before
the gate opened. Existing corrupted saves are not rewritten.

## Measured preloading

Capture resource URLs in a local browser run, once at the settled menu
and once after the gate autosave. Keep both JSON arrays private. Each
entry needs a `name` field containing the full resource URL.

```sh
node scripts/generate-startup-plan.mjs "$MENU_TRACE" "$COAST_ROOT" \
  "$SITE/wasm-game-data.json" lostcoast "$OPENING_TRACE"
```

Repackage the updated data policy with the matching files. The first
measured plan selected 4,312 files (324 MiB), including 1,470 additional
files used on the way to the pier. The opening map and other large files
remain available on demand. Regenerate the plan when the inputs change.
