# Half-Life 2 Episodes

## Chrome verification

The December 17 [exposure repair](HL2-GRAPHICS.md#automatic-hdr-exposure)
was checked on existing installations at 2560×1440 Ultra. Episode One
reused 5.00 GiB locally and Episode Two reused 7.87 GiB. Both loaded
pre-update saves, accepted movement and flashlight input, saved and
restored again, and paused at the smaller menu resolution. All 5,683
and 6,492 observed game-data reads respectively came from local storage.
The larger map checks below used the December 16 builds.

On December 16, 2026, both episodes passed a foreground Chrome check on Linux.
Each map was loaded individually. The game committed an F6 quicksave,
the player walked under keyboard control and F9 restored the saved position
and view. Audio callbacks and rendered frames advanced in every sample.
Audio callbacks alone cannot confirm every line or sound effect.

| Game | First pass at 1080p / 1440p / 4K | Final 4K Ultra pass | Additional live play |
| --- | ---: | ---: | --- |
| Episode One | 6 / 5 / 4 | 15/15 | Cleared the boards, lowered the gate and reached the video call. Restored that save through the native menu after restarting Chrome. Crossed the broken path, rode the van and walked into the next map with Alyx. |
| Episode Two | 4 / 5 / 9 | 18/18 | Left the wrecked train, survived the portal storm, crossed the mine and reconnected the radio for the White Forest call. On a separate forest road map, loaded a previous session's save, drove, got out, then reloaded into the driver's seat. |

After the rollermine fix, a repeat 4K pass covered all 33 campaign maps.
It checked the served adapter, game manifest and hashes of all 27 engine
files. The shortest horizontal walk was 17.87 units. The largest restore
differences were 0.1883 units and 0.055° on the opening train. Pitch and
yaw stayed fixed at pointer capture. Camera roll changed by 0.167° on
the train. The remaining saves matched at the sampled precision.

Both games resized during play from 720p through 4K and back, including
4:3 and ultrawide checks. See the [Video Stress Test runs](HL2-GRAPHICS.md#episode-results)
for frame times and graphics settings.

The map checks do not cover full campaign play or extended sessions.
One early check stalled while caching materials after
`ep1_c17_02b` → `ep1_c17_02a` → `ep1_c17_05`. The sequence subsequently passed
at 720p, 1080p and 4K. Keep this order as a regression check. If it stalls
again, preserve the last engine message and the browser state before retrying.

## Story transitions

These checks use normal movement into the level exit. Starting the next map
directly skips the transition logic and the transfer of game state.

- **Episode One, Undue Alarm.** After the van landed, exited it and saved.
  Restarted Chrome and continued to the corridor past the fire. Walked from
  `ep1_citadel_00` to `ep1_citadel_01` at 1080p Ultra. Health stayed at 38,
  Alyx followed, the pointer stayed captured and the autosave committed.
  Moved down the corridor, quicksaved, walked away and used F9. The position
  returned within 1.65 units and the view within 0.01°. The van descent and
  landing are dark. Check the flashlight on nearby characters as well as walls.

## Prepare the runtime

Use [the pinned SDK and source](SIDE-MODULE-BUILD.md#prepare-the-private-inputs)
and a separate build directory. Keep the source, generated modules, owner
data, traces, recordings and saves outside this checkout. From the
`source-wasm` directory inside the prepared SDK, build the shared native
target once. The full build applies the HL2 presentation, input, demo and
map fixes along with the episodic physics patch.

```sh
SOURCE_ENGINE_ROOT="$ENGINE_SOURCE" SOURCE_WASM_GAME=episodic \
  SOURCE_WASM_WEB_DIR="$EPISODE_MODULES" bash scripts/build-side-modules.sh
```

Keep the resulting JS, WASM and 25 side modules together. Use a fresh data
destination per game. `STEAM_HL2` is the installed Half-Life 2 directory,
and `LEGACY_DATA` is the verified loose App 220 `steam_legacy` tree from
build 12694556. The Episode One recipe uses App 380 build 17324704.
Episode Two uses both that content and App 420 build 17324709.

```sh
node scripts/prepare-episodes-data.mjs episodic "$STEAM_HL2" "$LEGACY_DATA" "$EP1_DATA"
node scripts/prepare-episodes-data.mjs ep2 "$STEAM_HL2" "$LEGACY_DATA" "$EP2_DATA"
```

The data recipe verifies the VPK entries, checks the opening BSP and
adapts the return-to-menu command for this GameUI version. Keep the
generated owner receipt in each tree. Use the following steps once for
each site in a separate [runtime context](RUNTIME-IMAGE.md). Select
`episodic` with `EP1_DATA` or `ep2` with `EP2_DATA`.

```sh
variant=episodic
data="$EP1_DATA"
site="$PRIVATE_STAGE/runtime/site"
mkdir -p "$site"
cp "$EPISODE_MODULES/source-engine.js" "$EPISODE_MODULES/source-engine.wasm" \
  "$EPISODE_MODULES"/*.so web/game-adapter.js "$site/"
node scripts/stage-episode-art.mjs "$variant" "$STEAM_HL2" "$STEAM_LIBRARYCACHE" "$site"
node scripts/generate-runtime-manifest.mjs web/wasm-game.json "$site/wasm-game.json" "$variant"
HL2_OWNER_ROOT="$data" SOURCE_WASM_WEB_DIR="$site" SOURCE_WASM_GAME="$variant" \
  node scripts/generate-game-data.mjs
```

Set `STEAM_LIBRARYCACHE` to the Steam client's `appcache/librarycache`
directory before running the commands. The artwork step uses ImageMagick
with JPEG 2000 support to convert the original 512px frame in
`hl2/resource/game.icns` and the selected app's `library_hero.jpg` to PNG.
Both games share the lambda icon. Their backgrounds are different.

To preload a measured set, capture the browser resource entries for the menu
and opening on the selected game. Each trace is a JSON array of entries with
a resource URL in `name`. Recalculate the plan after changing the data tree,
including any benchmark overlay. The opening trace is optional.

```sh
node scripts/generate-startup-plan.mjs "$MENU_TRACE" "$data" \
  "$site/wasm-game-data.json" "$variant" "$OPENING_TRACE"
```

## Repeat the checks

1. Launch one local build at a time. Use a dedicated profile because F6
   replaces the active quicksave. Select Ultra, a 120 FPS cap and fixed full
   detail. Start from the native menu. Wait for control to return after the
   opening, walk, use an object and save. Restart Chrome with the same profile
   and origin, then load that save. Check the companion, scene and camera.
2. In a new focused Playwright page with service workers blocked, run
   [the map helper](scripts/episode-check.mjs) at an HTTP loopback origin
   root. It enables map diagnostics in the test page only. Keep screenshots
   outside the checkout. Use one variant and one batch per page.

```js
import { episodeMaps, runEpisodeChecks } from './scripts/episode-check.mjs';

const variant = 'episodic';
const results = await runEpisodeChecks(page, localUrl, {
  variant,
  maps: episodeMaps[variant].slice(0, 5),
  onSample: (label, sample) => page.screenshot({
    path: `${privateDir}/${sample.map}-${label}.jpg`
  })
});
console.table(results.map(({map, movement, restoreDelta, restoreAngle}) =>
  ({map, movement, restoreDelta, restoreAngle})));
```

3. Repeat with the remaining maps and with `ep2`. The opening waits are
   about 150 seconds and 14 seconds respectively. Set `resumeFirst: true`
   only when the profile already has a playable quicksave for that exact
   first map. The helper requires a captured pointer, a matching render
   buffer, at least eight units of horizontal movement, a new save commit
   and a real reload. Position and view must return within two world units
   and two degrees. Check that clicking to capture leaves the view steady,
   Escape releases the pointer and the menu accepts input.
4. Repeat [native demo playback](SIDE-MODULE-BUILD.md#local-half-life-2-demo-playback)
   separately for each game. The header must match the game directory.
   Compare every native completion tick with its staged file. A menu
   appearing early or a missing tick fails the test.

## Regression cases

- Compare a live crouch-jump with its [recorded playback](SIDE-MODULE-BUILD.md#crouch-jump-playback).
  In the first `ep1_c17_06` demo, watch the stair jump near tick 1,994 at
  normal speed and frame by frame. The camera used to drop 36 units before
  takeoff. With the playback fix it rises continuously through the first
  part of the jump. Check that the segment finishes at tick 4,170. In
  Episode Two, check the switch to the driver's view in the forest drive
  recording as well.
- The external entity data in `ep1_c17_00` and `ep1_citadel_01` has
  inconsistent length information. The loader uses the actual payload of
  standalone version-zero entity lumps and supplies a terminator. Verify the
  unmodified data still loads in both maps.
- In a fresh profile, move the cursor well away from the center, capture
  during play and immediately release it. The first click must leave the
  camera, held object and mouse buttons unchanged. Retest after F9.
- In the first Episode Two mine, approach the zombie with Alyx. Non-finite
  timing in shared model layers previously broke her aiming pose and stalled
  spatial queries. Check that she can walk and aim, push the mine cart,
  then cross the broken floor. The fixed build also resumed a save made
  with invalid pose values. An autosave restored after a fall and the radio
  conversation played through after reconnecting the plug.
- Watch the rollermines in `ep1_citadel_04` between 21 and 56 seconds into
  the archived escape recording. Their halos must turn blue and orange.
  Without a local server to retain the material, the renderer substituted
  magenta squares. The client now holds `effects/rollerglow` in the effect
  cache for the level. The 2,060-tick comparison went from 1,096 binding
  warnings to zero. A full replay passed with the unmodified retail texture.
- In the second `ep1_c17_00a` demo, check the flashlight on the rubble
  and on the floor by the elevator. The original player switched it on and
  off during this run. Verify the beam against the corresponding frames
  from the [archived Lowlife render](https://archive.org/download/hl2ep1dqrr/renders/ep1_c17_00a_p2_TYPICAL_2m35s.mp4).

## Recorded runs

Replays check client playback. Test physics and story triggers in live play.
Local Episode One recordings finished at ticks 4,950 (Lowlife) and 10,443
(the gate). Episode Two finished at ticks 7,811 (train rescue), 7,010 (the
portal storm) and 6,893 (forest drive). The Episode Two Steam pack also
contains 17 demo files. All 17 require special demo or trailer maps absent
from this install. The campaign uses the `ep2_outland_*` maps.

Chrome played all 41 available [Episode One Done Quick recordings](https://archive.org/details/hl2ep1dqrr)
through their recorded stop ticks. The [offline importer](scripts/episode-demos/README.md)
checked the original files before conversion. The 112,652 ticks cover
14 maps and include 13 short transitions. The separate seven camera views
for the credits completed in order over 12,002 ticks.

The original list has 44 entries. The archive lacks the openings of
`ep1_citadel_00` and `ep1_c17_05`, plus the fifth part of `ep1_citadel_03`.
The older route skips `ep1_c17_01a`. Exercise those sections in live play.
