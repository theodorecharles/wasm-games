# WASM Games

WebAssembly ports, engine patches and browser tests for PC and console games. The [game list](#game-list) covers **64 games, expansions and modes**. Single-player and multiplayer have separate rows when they use different builds.

## Game list

The library was reviewed December 14, 2026. On December 17 the three GoldSrc campaigns passed [save and mouse checks](goldsource-wasm/CAMPAIGNS.md), and Half-Life 2, both episodes and Lost Coast passed a further [HDR and save check](source-wasm/HL2-GRAPHICS.md#automatic-hdr-exposure). Each check covers the actions in the last column. Loading maps individually leaves continuous campaign progression unverified.

| Status | Entries | What it means |
| --- | ---: | --- |
| **Checked** | 42 | A recent Chrome run reached gameplay and responded to input. |
| **Preview** | 19 | A partial build or an earlier test shows playable features. The current build needs another pass. |
| **Pending** | 3 | The main play loop still needs a successful browser test. |

[Games A–F](#a-to-f) · [Games G–M](#g-to-m) · [Games N–Z](#n-to-z) · [Local builds](#local-builds)

## A to F

| Game | Status | What worked and what remains |
| --- | --- | --- |
| Blood | Checked | Approached the crypt wall in *The Way of All Flesh*. A later crash remains open. |
| Call of Duty 2 Multiplayer | Pending | Movement needs work. A full multiplayer join still needs verification. |
| Chex Quest | Checked | Moved through the opening area to the gate. |
| Counter-Strike | Preview | Earlier bot matches worked. A new multiplayer session needs verification. |
| Crysis | Preview | Reached Island and Village in CryEngine 2. Lighting and stability issues remain. |
| DOOM / The Ultimate DOOM | Checked | Walked through the blue room at the start of Hangar. |
| [DOOM (2016)](doom-2016-wasm/README.md) | Checked | Flew through all 13 campaign missions and replayed encounters in *The UAC* and *Kadingir Sanctum*. Frame-time spikes persist at 720p. The target is 45–60 fps. |
| DOOM II | Checked | Moved through the opening of Entryway. |
| DOOM 3 Multiplayer | Preview | An earlier test joined eight clients. A new match needs verification. |
| DOOM 3 Single Player | Preview | Reached Mars City and restored a named save after reloading. |
| DOOM 3: Resurrection of Evil | Preview | Reached the opening map and restored a named save. |
| Duke Nukem | Checked | Walked past the striped street platform and back. |
| Duke Nukem II | Checked | Moved through the opening level past the flames. |
| Duke Nukem 3D | Checked | Reached the rooftop skylight in Hollywood Holocaust. |
| Final DOOM: The Plutonia Experiment | Checked | Crossed the first ledge and picked up shells. |
| Final DOOM: TNT – Evilution | Checked | Moved to the UAC shutter and back. |

## G to M

| Game | Status | What worked and what remains |
| --- | --- | --- |
| Grand Theft Auto (DOS demo) | Checked | Walked along the West Park sidewalk. Only the demo is covered. |
| [Grand Theft Auto III](gta-iii-wasm/README.md) | Checked | Entered a car in *Give Me Liberty* and drove from Callahan Bridge to Trenton with sound. |
| [Grand Theft Auto: Vice City](gta-vice-city-wasm/README.md) | Checked | Restored the hotel save and reached the clothes shop objective in *The Party*. Audio can stall. |
| [Half-Life](goldsource-wasm/CAMPAIGNS.md#half-life) | Checked | Rode the tram into Anomalous Materials and finished [Uplink](goldsource-wasm/CAMPAIGNS.md#uplink) on Medium. Checked saves on 96 campaign, seven training and three Uplink maps. |
| [Half-Life 2](source-wasm/SIDE-MODULE-BUILD.md#half-life-2-opening-check) | Checked | Walked from the train through the security checkpoint, reloaded a save while carrying a suitcase and replayed all 22 *Point Insertion* demo files in Chrome. |
| [Half-Life 2: Episode One](source-wasm/EPISODES-RUNBOOK.md) | Checked | Crossed into the second map with Alyx after the van ride. Walked, saved and reloaded on all 15 maps individually. Played all 41 available *Episode One Done Quick* demos across 14 maps. Three recordings are missing. |
| [Half-Life 2: Episode Two](source-wasm/EPISODES-RUNBOOK.md) | Checked | Escaped the train wreck, crossed the mine and restored the White Forest radio link. Replayed a drive in *Under the Radar*. Walked, saved and reloaded on all 18 campaign maps individually. |
| [Half-Life 2: Lost Coast](source-wasm/LOST-COAST.md) | Checked | Finished with normal damage, replayed the E3 demo and checked all 14 commentary nodes. The 4K Ultra stress test averaged 93.76 FPS and preserved campaign saves. |
| [Half-Life: Blue Shift](goldsource-wasm/CAMPAIGNS.md#blue-shift) | Checked | Finished the campaign on Medium through the credits and automatic return to the menu. Checked saves on all 37 maps. |
| [Half-Life: Opposing Force](goldsource-wasm/CAMPAIGNS.md#opposing-force) | Checked | Played from the Osprey through the hospital, canyon and power station. Recovered the Desert Eagle, cleared the tunnel ambush and verified both radio calls. Checked saves on all 43 maps. |
| Halo Dive (PlayStation 2) | Checked | Steered through the first gates. |
| Heretic | Checked | Crossed the first threshold and returned. |
| Hexen | Checked | Walked through the opening hall. |
| Jazz Jackrabbit | Checked | Ran and jumped in Diamondus. |
| Jill of the Jungle | Checked | Reached the blue gem lock. |
| Jill Goes Underground | Checked | Moved to the mushroom in the first area. |
| Jill Saves the Prince | Checked | Moved through the opening woodland. |
| Lantern Quay (Super Nintendo) | Checked | Collected the first lantern on Pier 1. |
| Midtown Madness | Checked | Passed a checkpoint at 1080p, returned to Race Menu and drove in Cruise. DirectPlay is unavailable. |
| Midtown Madness 2 · Street Trials | Preview | Solo driving in London and San Francisco. The full campaign and opponents are missing. |
| [Monster Truck Madness](monster-truck-madness-wasm/README.md) | Checked | Drove Wildfoot on A Crazy Eight using the sequel’s engine. |
| [Monster Truck Madness 2](monster-truck-madness-wasm/README.md) | Checked | Drove Farm Road 29 and jumped the ridge on The Heights. |
| [Moto Racer](moto-racer-wasm/README.md) | Checked | Played Speed Bay solo and linked two browser clients on one computer. |
| [Motocross Madness](motocross-madness-wasm/README.md) | Checked | Rode original tracks in the sequel’s engine with restored terrain. |
| [Motocross Madness 2](motocross-madness-wasm/README.md) | Checked | Raced three opponents on Chanos. |

## N to Z

| Game | Status | What worked and what remains |
| --- | --- | --- |
| No One Lives Forever | Preview | Campaign 12 opens. Progression, sound and saving need more checks. |
| No One Lives Forever 2 | Checked | Walked from the railing to the gate at 1080p. |
| OpenRCT2 (RollerCoaster Tycoon 1 and 2) | Preview | Earlier runs checked parks, rides, guests and save restoration. |
| Portal | Preview | The opening is playable. Save restoration needs another check. |
| Portal 2 | Preview | Early single-player chambers work. The wake-up sequence can crash. Co-op only lists sessions. |
| Prey (2006) | Preview | Reached the roadhouse and tested named saves and quicksaves. |
| Quake | Checked | Walked to the first arch and back. |
| Quake II | Checked | Moved past the wall and back under the beam. |
| Quake II: Ground Zero | Checked | Reached the red crystal by the lava. |
| Quake II: The Reckoning | Checked | Walked around the broken structure. |
| Quake III Arena | Preview | Earlier checks covered joining a bot match. |
| Quake 4 Multiplayer | Preview | Two clients joined an earlier test. A new match needs verification. |
| Quake 4 Single Player | Preview | Earlier checks covered pausing and saving. |
| Return to Castle Wolfenstein Multiplayer | Preview | Earlier checks covered joining a bot match. |
| Return to Castle Wolfenstein Single Player | Preview | An earlier campaign run restored a save. |
| SimCity 2000 (DOS) | Preview | An earlier city save survived a reload. |
| SimCity 2000 (PlayStation) | Pending | The disc and firmware load path needs a city-building test. |
| Spear of Destiny | Checked | Walked to the vines near the start. |
| Star Ferry (NES) | Checked | Steered across the sky and collected a star. |
| The Need for Speed | Pending | Pointer control and a complete lap need verification. |
| Unreal Tournament | Preview | Played against local bots. Network play needs more checks. |
| Wolfenstein 3D | Checked | Walked from the blue cell to the steel door. |
| Wolfenstein: Enemy Territory | Preview | Earlier checks covered bots on Gold Rush. Objective play needs another check. |

## Early work

**[DOOM Eternal](doom-eternal-wasm/README.md)** runs id Tech 7 startup in Chrome and streams data on demand. The engine starts loading the original intro video. A visible frame, menu and campaign remain unverified.

**Soldier of Fortune: Platinum Edition** is a separate openMERC experiment. Its WebAssembly module has run under Node.js. Loading game data and entering a map in Chrome are still pending.

## Local builds

Start with the project notes for the game. The toolchain and the files required from an installed copy vary by engine. Keep game data, build output and browser profiles outside the checkout.

- [DOOM (2016)](doom-2016-wasm/README.md) includes a standalone browser test for Memory64, workers and WebGPU. It runs without game data.
- [GTA III](gta-iii-wasm/README.md) and [Vice City](gta-vice-city-wasm/README.md) document their source revisions, Emscripten builds and data checks.
- [Monster Truck Madness](monster-truck-madness-wasm/README.md), [Motocross Madness](motocross-madness-wasm/README.md) and [Moto Racer](moto-racer-wasm/README.md) cover the racing clients and controls.

The [source catalog](games.catalog.json) indexes projects that follow the shared engine layout. Standalone projects have their own build instructions. Run `node scripts/validate-layout.mjs` from the repository root to check the catalog, manifests and patch references.

## Checking a build

Use a fresh Chrome profile for the first run. Start a map, move to a recognizable landmark, pause and resume. For games with saves, reload the page and check the restored location. For multiplayer, confirm that both clients can join and see each other move. Record the build revision, browser, resolution and any limitations with the result.

Earlier test notes cover [Build](build-wasm/proofs/README.md), [GoldSrc](goldsource-wasm/proofs/README.md), [id Tech 1](idtech1-wasm/proofs/README.md), [id Tech 2](idtech2-wasm/proofs/README.md), [id Tech 3](idtech3-wasm/proofs/README.md) and [id Tech 4](idtech4-wasm/proofs/README.md).

Historical reports include selected observations from each run. Their indexes give checksums for the published files. When a check compares the source code as well, use the revision that produced the capture.

## Game data and licenses

Each upstream engine retains its own license. Use a compatible copy of the game for projects that require commercial data. The repository does not include retail game installations.
