# Episode One demo playback

The [Episode One Done Quick archive](https://archive.org/details/hl2ep1dqrr)
has 41 of the 44 demo files in the original checksum list. Thirteen are
short clips immediately after a map change. The original campaign route
has 14 maps. The current game also has `ep1_c17_01a`.

The archive lacks the opening of `ep1_citadel_00`, part five of
`ep1_citadel_03` and the opening of `ep1_c17_05`. Each missing recording
ends a playlist. A transition after a missing file can still play.

## Prepare local inputs

Use the trusted originals from the archive. Put the available gameplay
files from `demos/original` together in a private directory. Keep the
original `ep1dq_demos_35m31s.sfv` file unchanged, including its line
endings. Get `scr3.dem` from the archive's credit sequence folder in
`demos/custom`. It supplies the newer class descriptions. The importer
never uses its footage to replace a missing segment.

Use Python 3.12 or newer on Linux, Node, CMake and a C++17 compiler.
Save the [pinned demogobbler source archive](https://codeload.github.com/lipsanen/demogobbler/tar.gz/1774b5c1097e31c5baff9dd0d824f725acba75f5)
as `demogobbler.tar.gz`. Run the following from `source-wasm`, using an
existing private folder for `INPUT` and an unused directory for `OUTPUT`.
Keep both outside the repository.

```sh
python3 scripts/episode-demos/import.py "$INPUT" \
  "$INPUT/ep1dq_demos_35m31s.sfv" "$INPUT/scr3.dem" \
  "$INPUT/demogobbler.tar.gz" "$OUTPUT"
node scripts/episode-demos/playlist.mjs "$OUTPUT"
```

The importer verifies the list, reference and parser checksums, then
compares each recording with its original CRC. It builds a temporary
copy of the parser and converts each file in a separate process. It
re-reads the result before publishing the local folder. The generated
`recordings.json` describes the files that passed and any gaps.

The original recordings use Source demo format 3 with protocol 7. The
importer adapts object layouts, attachments, sound fields and HUD IDs
for protocol 24. It sets the newer flashlight battery field to `-1` so
the client uses the recorded suit power and light switches. In Lowlife
check the cone on the concrete blocks 30 seconds into the second
`ep1_c17_00a` recording. The importer skips old haptic events and strips recorded
console commands and settings. This is specific to this collection.
It does not enable legacy connections or add a public playback URL.

## Verify playback

Use a fresh, focused Playwright page with service workers blocked for
each group. Use the [Episode One preview](../../EPISODES-RUNBOOK.md)
on loopback. Install the playlist before navigating. Keep the game in
the foreground and launch it through the normal Play button.

```js
import fs from 'node:fs';
import path from 'node:path';
import { readArchive } from './scripts/episode-demos/playlist.mjs';
import { stageDemos, verifyDemoPlayback } from './scripts/hl2-demo.mjs';

const directory = process.env.OUTPUT;
const { groups } = readArchive(directory);
const inputs = groups[groupIndex].files.map(file => fs.readFileSync(path.join(directory, file)));
const stops = [];
page.on('console', event => {
  if (event.text().startsWith('[hl2-demo] finished')) stops.push(event.text().trim());
});
const expected = await stageDemos(page, localPreviewURL, inputs);
await page.goto(localPreviewURL);
await page.locator('#play:enabled').click();
// Wait for all native stop reports. Some transitions take a single tick.
const deadline = Date.now() + groups[groupIndex].ticks * 16 + 30000 * (expected.length + 1);
while (stops.length < expected.length && Date.now() < deadline)
  await page.waitForTimeout(250);
console.log(verifyDemoPlayback(expected, stops));
```

The three groups contain 14, 23 and 4 files, with 48,198, 51,053 and
13,401 ticks respectively. For shorter sessions, split the lists at
file boundaries. Check the native reports even if the loading screen
hides a short clip. Passing this check proves playback through each
recorded stop. It cannot establish live campaign progression.

## Lost Coast at E3

The installed game includes `e3_lc_2005_smooth.dem` inside
`lostcoast_pak_dir.vpk`. It predates both the released map and the current
engine. Keep the original archive, the local reference and the converted
recording outside the worktree. Use the same parser archive as above.

Set `COAST` to the `lostcoast` directory under the installed Half-Life 2,
`REFERENCE` to a short local demo recorded on `d2_lostcoast` by the
[Lost Coast build](../../LOST-COAST.md) and `OUTPUT` to a new private
directory. The reference supplies the network field descriptions. Its
player identity, commands and gameplay never enter the converted demo.

```sh
python3 scripts/episode-demos/import.py --lostcoast "$COAST" \
  "$REFERENCE" "$INPUT/demogobbler.tar.gz" "$OUTPUT"
node scripts/episode-demos/lostcoast.mjs verify "$OUTPUT/e3_lc_2005_smooth.dem"
```

The converter checks the original recording, released map and reference
schema by SHA-256. It repacks the format 2 descriptions, translates the
protocol 7 stream and remaps the old monastery rooms, brush models,
first-person model and field of view. Two removed scaffolding planks use
the closest planks from the release. These mappings only apply to this
recording. The game continues using its own BSP and physics.

Pass the result to `stageDemos` on the loopback preview as a single file.
Keep the edited camera. Check the view at the pier, the monastery doors,
the altar and the final outside platform. At ticks 26,050 and 28,600 the
monastery walls must be present and the altar must have no trigger text.
Verify 24,950 packets and one completion at tick 38,993. The E3 sidecar
with optional presentation commands, skips and early stop is intentionally
excluded. The complete recorded timeline lasts about 9 minutes 45 seconds.

Demo completion verifies the client replay path. Check the campaign
separately with local input, story triggers, saves and level completion.

## Portal inbounds run

The Portal inbounds run archives 25 protocol-15 recordings covering all 18
campaign maps (`testchmb_a_00` through `testchmb_a_15`, omitting `12`, plus
`escape_00` through `escape_02`, with save/load splits on `02`, `10`, `11`,
`escape_01` and `escape_02`; 81,095 ticks total).

Run from `source-wasm` with the original archive, the pinned demogobbler
tarball, and a new private output directory outside the checkout:

```sh
python3 scripts/episode-demos/import.py --portal \
  "$INPUT/19.59.94.zip" "$INPUT/demogobbler.tar.gz" "$OUTPUT"
node scripts/episode-demos/portal.mjs "$OUTPUT"
```

`portal.cpp` checks the archive SHA-256, keeps protocol 15, clears the unused
`DT_NextBot` decoder flag while rejecting any recording that instantiates it,
drops legacy haptic user messages (IDs 30/33/34) and recorded console commands,
and preserves every `EntityPortalled` message (ID 28). Stage batches of files
with `stageDemos` against the local Portal preview just like Episode One.
