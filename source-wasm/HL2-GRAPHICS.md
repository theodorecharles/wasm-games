# Half-Life 2 graphics and stress test

## Display and quality

Half-Life 2, Episode One, Episode Two and Lost Coast fit the available window in physical pixels.
The adapter applies the device pixel ratio, rounds to even dimensions and
limits the render size to 640×480 through 3840×2160. The aspect ratio ranges
from 4:3 to 32:9. The current backing size is visible in
`document.documentElement.dataset.sourceResolution`. Other Source games
keep their existing size settings.

The shell resizes the CSS surface immediately. After the window settles for
200 ms, the engine thread applies the latest requested size. A dimension-only
change on the same WebGL device can reuse textures, geometry and lightmaps.
Format, device and sample-count changes use the full reset. The menu
releases old font textures before clearing its cache.

The native chapter and save dialogs use fixed pixel sizes. While a menu
is open, the buffer height follows the logical window height clamped to
720–1080 pixels, bounded by the game's physical buffer. A 1280×720 window
at 3× density uses a 1280×720 menu and 3840×2160 gameplay. The brightness
and graphics profile stay unchanged. Returning to play restores the
current physical size, including any changes made while paused.

Select **Ultra** in advanced settings for full-detail textures, 16× anisotropic
filtering, real-time reflections including entities, and render-to-texture
shadows. Motion blur is off. Choose the profile before launch to request HDR
on maps that have HDR data. The engine can fall back to LDR. WebGL multisample
antialiasing is off in this configuration.

Frame-rate targets and window sizing are independent. The optional dynamic
quality control adjusts reflections and decals using native frame timing.
The render resolution still tracks window size. Browser animation callbacks
pace the Source main loop, so a high FPS cap alone cannot raise the display
refresh rate.

## Automatic HDR exposure

The WebGL 2 occlusion query used by Source reports whether **any** pixels pass. It gives every occupied brightness range a value of one. This could make a dim room full of shadows count as brightly lit and pin exposure at the map's minimum.

The browser client now samples a 128×72 grid before bloom, using the engine's center region for the current flashlight state. It queues at most one asynchronous read at a time and checks readiness without waiting on the GPU. Each sample is 36 KiB, independent of window size. The engine consumes linear luminance values and retains its own thresholds, limits, smoothing, colors and flashlight strength. Lost Coast uses its original logarithmic ranges. Half-Life 2 and the episodes use the percentile algorithm. LDR rendering is unchanged.

To check a build, use Ultra and an HDR map. Compare a fixed view with the flashlight off and on, then turn between daylight and shadow. Recheck after loading a save and after pausing or resizing.

- On the Lost Coast beach, exposure settled near 0.90 facing the sun, rose to 1.45 toward the shaded rocks and returned near 1.05 on the sand. Previously all three views stayed at 0.90.
- In Episode Two's starting train, the previous client gave every one of the 17 ranges a count of one. A sample with the fix counted 8,611 of 9,216 points in the darkest range. The train's exposure moved from the minimum of 0.50 toward the map limit of 3.00.
- Episode One restored a City 17 save with a visible beam on the concrete and wall. The base game's station stairwell rendered at 1080p after loading the level and taking a quicksave.

## Reference results

The table shows individual full runs of the Lost Coast Video Stress Test
in foreground Chrome on Linux with a Radeon 890M and a 120 Hz screen.
Each ran for about 145.5 seconds. Source supplies the frame count and elapsed
time. The percentiles describe the intervals between WebGL presentations
in the game thread. The last column counts intervals over 33.3 ms.

| Render size | Ultra cap | Engine FPS | Median ms | p95 ms | p99 ms | Slow intervals |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1920×1080 | 120 | 110.23 | 8.69 | 13.82 | 17.70 | 1 |
| 2560×1440 | 120 | 104.35 | 9.05 | 15.22 | 18.01 | 1 |
| 3840×2160 | 120 | 90.40 | 10.84 | 16.80 | 20.97 | 2 |
| 1920×1080 | 240 | 113.21 | 8.40 | 13.82 | 17.54 | 1 |
| 3840×2160 | 240 | 91.76 | 10.90 | 17.31 | 20.96 | 4 |

In a separate 4K comparison with the same build and test path, disabling
motion blur raised the average from 84.13 to 91.17 FPS. The highest-resolution
test did not sustain 120 FPS. This flythrough has different scenes and loading
behavior from the campaign. Run it without a video encoder for comparable
results. A separate 4K capture averaged 68.86 FPS with recording enabled.

## Standalone Lost Coast

Foreground Chrome on the Radeon 890M ran the native scripted camera path
at 3840×2160 Ultra with a 120 FPS cap. Each run lasted 145.49 seconds.
Recording and adaptive quality were off.

| Client | Frames | FPS | Median ms | p95 ms | p99 ms | Longest ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| December 16 baseline | 13,686 | 94.07 | 10.31 | 16.17 | 19.40 | 64.76 |
| December 17 with HDR metering | 13,630 | 93.68 | 10.39 | 16.21 | 19.59 | 52.41 |
| December 17 with commentary and caption fixes | 13,641 | 93.76 | 10.34 | 16.41 | 19.65 | 47.63 |

Each run had one interval over 33.3 ms. One run per build is insufficient
to separate the cost of metering from normal run-to-run variation.
The scripted path does not establish combat frame rates.

The menu run averaged **93.53 FPS** at the same settings over 13,615
frames. The results dialog was centered at the restored 1280×720 menu
size. The campaign autosave reopened at the lift. All four saves and
two thumbnails retained their SHA-256 hashes across all four runs.

## Episode results

On December 16, 2026, both [episode builds](EPISODES-RUNBOOK.md) ran the
same Lost Coast route on the Radeon 890M in foreground Chrome. Each row is
one complete native test lasting about 146 seconds. Ultra, a 120 FPS cap
and full detail were selected. Recording and adaptive quality were off.
The size is the verified render buffer, which can exceed display resolution.

| Game | Render size | Frames | FPS | Median ms | p95 ms | p99 ms | Over 33.3 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Episode One | 1920×1080 | 16,368 | 112.28 | 8.57 | 13.09 | 17.39 | 4 |
| Episode One | 2560×1440 | 15,171 | 104.07 | 9.09 | 15.36 | 18.43 | 5 |
| Episode One | 3840×2160 | 13,558 | 93.01 | 10.33 | 16.63 | 20.72 | 15 |
| Episode Two | 1920×1080 | 16,035 | 109.88 | 8.74 | 14.02 | 17.93 | 2 |
| Episode Two | 2560×1440 | 15,127 | 103.66 | 9.13 | 15.47 | 18.63 | 2 |
| Episode Two | 3840×2160 | 13,484 | 92.39 | 10.53 | 16.62 | 20.52 | 6 |

After the menu change, a second 4K run averaged **91.96 FPS** for Episode
One (13,406 frames, 16.88 ms p95, seven intervals over 33.3 ms) and
**91.92 FPS** for Episode Two (13,415 frames, 16.74 ms p95, one interval
over 33.3 ms). The benchmark fixes the render size through its own dialogs
and verifies the WebGL viewport and native results. The live menu checks
exercise normal automatic sizing separately.

1440p held both averages above 100 FPS and had fewer long frames than
4K. The 120 FPS target is a cap. These measurements describe this route
and hardware. Campaign scenes, asset loads and video capture can change
frame times.

## Reproducing the test

Start with a complete loose HL2 data tree, including `hl2/` and `platform/`.
For the [standalone Lost Coast build](LOST-COAST.md), use the campaign
preview directly. Its private data already includes
`lostcoast/maps/test_hardware.bsp`. Skip the overlay and run the browser
helper below.

For the other games, use the installed Lost Coast folder containing `lostcoast_pak_dir.vpk`, its
numbered archives, and `maps/test_hardware.bsp`. Choose a new output directory
outside the checkout and both inputs. Its parent must exist.

```sh
node scripts/prepare-hl2-stress.mjs "$HL2_DATA" "$LOSTCOAST" "$BENCH_DATA"
```

This creates a separate copy of the base data, requests copy-on-write where
available, verifies each selected archive entry against its VPK CRC, and
overlays the benchmark resources. On filesystems without reflinks, allow
space for a second copy of the base tree. The reference run used 1,533
entries plus the loose BSP. The benchmark changes menu backgrounds, sound
manifests and shared materials in that copy. Keep the original tree for normal
campaign play. Keep all game files and generated modules outside the repository.

For an episode, set `HL2_DATA` to that episode's complete prepared tree.
Use its shared episodic modules and select `episodic` or `ep2` for the
manifest. Regenerate the browser data policy against `BENCH_DATA` using the
[episode packaging steps](EPISODES-RUNBOOK.md#prepare-the-runtime). Regenerate
any measured startup plan too. The overlay changes the lengths of shared
files and a plan copied from the campaign can fail the owner index check.
Point the local preview at the new tree and check that it can read
`hl2/maps/test_hardware.bsp`. The engine writes its results under the
active game's directory.

Use a fresh, focused, headed Chrome context with service workers blocked.
Run `scripts/hl2-stress.mjs` against a local preview with the stress map.
The helper checks the actual render size and native counters, launches the
map, confirms its dialogs and reads the engine's results. Start a new page
for each run. Keep the browser in the foreground for the entire test.

```js
import { runVideoTest } from './scripts/hl2-stress.mjs';

const result = await runVideoTest(page, localPreviewURL, {
  width: 3840,
  height: 2160,
  fps: 120,
  profile: 'ultra',
});
console.log(result);
```

## Live resize check

Load a campaign save, walk and pause, resize repeatedly across aspect ratios,
then resume, quicksave and reload. On the coast, the previous full reset
stalled the game for about 1.5 seconds per change. The dimension-only path
took 109–161 ms for the six live changes in this check. The WebGL texture
count returned to the same value after each of six additional seven-size
cycles with the game paused.
