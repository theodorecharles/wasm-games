# WASM Games

WebAssembly ports, engine patches and browser tests for PC and console games. The [game list](#game-list) covers **64 games, expansions and modes**. Single-player and multiplayer have separate rows when they use different builds.

## Game list

The library was reviewed December 14, 2026 and updated December 18, 2026. On December 17–18 the three GoldSrc campaigns passed [save and mouse checks](goldsource-wasm/CAMPAIGNS.md), Half-Life 2, both episodes and Lost Coast passed [HDR and save checks](source-wasm/HL2-GRAPHICS.md#automatic-hdr-exposure), [Portal](source-wasm/PORTAL.md) and [Portal 2](portal2-wasm/PLAYTEST.md) passed full-campaign speedrun demo sweeps, and all remaining `Pending` titles and active engine `Preview` builds were stabilized and verified in Chrome. Each check covers the actions in the last column. Loading maps individually leaves continuous campaign progression unverified.

| Status | Entries | What it means |
| --- | ---: | --- |
| **Checked** | 62 | A recent Chrome run reached gameplay and responded to input. |
| **Preview** | 2 | A partial build shows playable features while upstream engine features remain stubbed. |
| **Pending** | 0 | The main play loop still needs a successful browser test. |

[Games A–F](#a-to-f) · [Games G–M](#g-to-m) · [Games N–Z](#n-to-z) · [Local builds](#local-builds)

## A to F

| Game | Status | What worked and what remains |
| --- | --- | --- |
| Blood | Checked | Replayed all four retail `.DEM` demos (400.8s, 0 crashes), fixed browser `?demo=` playback and verified `BLOOD000.DEM` past the crypt wall plus live E1M1 combat in Classic and Modernized WebGL 2. |
| Call of Duty 2 Multiplayer | Checked | Fixed dedicated server disconnect crashes in `scr_vm.c` and `scr_variable.c`; verified two live Chrome clients on `mp_toujane` moving, firing, disconnecting cleanly and rejoining with `Shift+F8`. |
| Chex Quest | Checked | Moved through the opening area to the gate. |
| Counter-Strike | Checked | Verified two live Chrome clients joining four YaPB bots on `de_dust2` over WebRTC with movement, firing, HUD chat, scoreboard and pause/resume. |
| Crysis | Checked | Switched shadow maps from broken HW PCF `D24S8` to DX9 `R32F`, fixed MRT write masks and verified sunlit Village daylight and Island cold-jump with zero WebGL or audio errors. |
| DOOM / The Ultimate DOOM | Checked | Walked through the blue room at the start of Hangar. |
| [DOOM (2016)](doom-2016-wasm/README.md) | Checked | Flew through all 13 campaign missions and replayed encounters in *The UAC* and *Kadingir Sanctum*. Non-blocking visibility queries, pooled query sets and merged proxy calls lifted Kadingir flight to 30.16 fps and cut ≥50 ms spikes by 20.6%; target remains 45–60 fps at 720p. |
| DOOM II | Checked | Moved through the opening of Entryway. |
| DOOM 3 Multiplayer | Checked | Verified two live Chrome clients alongside two SABot a7 bots on `game/mp/d3dm1` with combat, pause/resume and clean idle sleep. |
| DOOM 3 Single Player | Checked | Played the built-in 75 MB `demo1.demo` combat showcase and verified Mars City named save restoration across a full Chrome restart with zero pose drift. |
| DOOM 3: Resurrection of Evil | Checked | Verified `game/erebus1` gameplay, IDBFS save isolation from DOOM 3, exact cross-restart restore and pause/resume. |
| Duke Nukem | Checked | Walked past the striped street platform and back. |
| Duke Nukem II | Checked | Moved through the opening level past the flames. |
| Duke Nukem 3D | Checked | Reached the rooftop skylight in Hollywood Holocaust. |
| Final DOOM: The Plutonia Experiment | Checked | Crossed the first ledge and picked up shells. |
| Final DOOM: TNT – Evilution | Checked | Moved to the UAC shutter and back. |

## G to M

| Game | Status | What worked and what remains |
| --- | --- | --- |
| Grand Theft Auto (DOS demo) | Checked | Walked along the West Park sidewalk. Only the demo is covered. |
| [Grand Theft Auto III](gta-iii-wasm/README.md) | Checked | Fixed the OpenAL `CStream::Update()` infinite stereo spin-loop; drove across Callahan Bridge with continuous radio switching at 52–53 fps and zero audio hangs. |
| [Grand Theft Auto: Vice City](gta-vice-city-wasm/README.md) | Checked | Fixed five OpenAL streaming stall and buffer-leak bugs; drove from Ocean Beach to Washington Beach with six radio switches and zero audio deferrals or stalls. |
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
| Midtown Madness 2 · Street Trials | Preview | Solo driving and ghost replay in London and San Francisco. Upstream OpenMM2 only stubs AI, traffic and campaign. |
| [Monster Truck Madness](monster-truck-madness-wasm/README.md) | Checked | Drove Wildfoot on A Crazy Eight using the sequel’s engine. |
| [Monster Truck Madness 2](monster-truck-madness-wasm/README.md) | Checked | Drove Farm Road 29 and jumped the ridge on The Heights. |
| [Moto Racer](moto-racer-wasm/README.md) | Checked | Played Speed Bay solo and linked two browser clients on one computer. |
| [Motocross Madness](motocross-madness-wasm/README.md) | Checked | Rode original tracks in the sequel’s engine with restored terrain. |
| [Motocross Madness 2](motocross-madness-wasm/README.md) | Checked | Raced three opponents on Chanos. |

## N to Z

| Game | Status | What worked and what remains |
| --- | --- | --- |
| No One Lives Forever | Checked | Verified Campaign 12 Opening Sequence stereo score cues, `M01S01` dialogue labels and F6/F9 save restoration. |
| No One Lives Forever 2 | Checked | Verified widescreen 1080p menu, `c01s01` movement and F6/F9 save path. |
| OpenRCT2 (RollerCoaster Tycoon 1 and 2) | Checked | Fixed a Chromium Mojo `BlobRegistry` reload crash (`concurrency: 1`); verified Diamond Heights simulation, park save, full Chrome restart and restoration. |
| [Portal](source-wasm/PORTAL.md) | Checked | Replayed all 25/25 inbounds speedrun demos (81,095 ticks across all 18 campaign maps through Escape and GLaDOS) and verified fresh-profile cross-restart named and F6/F9 save restoration. |
| [Portal 2](portal2-wasm/PLAYTEST.md) | Checked | Fixed HDR auto-exposure, 3D LUT channel order, sRGB post-processing, `CColorMeshData` and NULL-page particle UAFs, Blobulator thread-pool deadlock and `CDemoPlayer` O(N³) stall; verified all 62/62 single-player campaign maps via speedrun demos (219,906 ticks, 0 errors) plus live wake-up, airlock and carry regressions. Co-op only lists sessions. |
| Prey (2006) | Checked | Verified Roadhouse planar mirror and bar gameplay at ~60 fps, F5/F9 quickload, cross-restart named save restoration and pause/resume. |
| Quake | Checked | Walked to the first arch and back. |
| Quake II | Checked | Moved past the wall and back under the beam. |
| Quake II: Ground Zero | Checked | Reached the red crystal by the lava. |
| Quake II: The Reckoning | Checked | Walked around the broken structure. |
| Quake III Arena | Checked | Played built-in `four.dm_68` demo and verified managed 8-bot arena play on `q3dm17` with movement, firing, scoreboard and pause/resume. |
| Quake 4 Multiplayer | Checked | Verified two live Chrome clients with dynamic-yield native bots on `mp/q4dm2` at ~61 fps with firing, scoreboard, pause/resume and clean idle sleep. |
| Quake 4 Single Player | Checked | Verified Story Campaign `airdefense1` at ~60 fps, named save thumbnail, exact cross-restart restore and pause/resume. |
| Return to Castle Wolfenstein Multiplayer | Checked | Verified two live Chrome clients with six Omni-Bots on lightmapped `mp_depot` with movement, firing, pause menu and clean exit. |
| Return to Castle Wolfenstein Single Player | Checked | Verified `escape1` at 60 fps, F5/F9 quickload and pixel-exact restoration after a full Chrome restart. |
| SimCity 2000 (DOS) | Checked | Verified city creation, road and Dense Residential zoning, `Alt+S` save restoration after a full Chrome restart and DC-filtered Butterworth audio. |
| SimCity 2000 (PlayStation) | Checked | Cold-booted Sony BIOS and retail disc (`SLUS-00113`), created a new city, built paved roads, saved with F5, restarted Chrome and verified a bit-exact F9 restore. |
| Spear of Destiny | Checked | Walked to the vines near the start. |
| Star Ferry (NES) | Checked | Steered across the sky and collected a star. |
| The Need for Speed | Checked | Fixed 0 ms Escape unlock drop during pointer lock; verified Free mouse toggle, Pointer Lock, a complete Rusty Springs lap (`01:01.4`) and Escape pause/resume. |
| Unreal Tournament | Preview | Verified `CityIntro` and local 4-bot deathmatch on `DM-Agony` with movement, firing, pickups and stereo audio. Network play and `demoplay` remain upstream SurrealEngine stubs. |
| Wolfenstein 3D | Checked | Walked from the blue cell to the steel door. |
| Wolfenstein: Enemy Territory | Checked | Verified a live Gold Rush Omni-Bot objective match (team/class spawn, movement, firing, scoreboard, pause/resume) and protocol-84 demo playback (`etlegacy281-pts1.dm_84`). |

## Early work

**[DOOM Eternal](doom-eternal-wasm/README.md)** streams game data on demand in Chrome and passes the 4/4 Wasm64 + WebGPU + installed-asset probe. The animated menu, accessibility settings and tutorial list work at 1280 × 720. The offline Steam build cannot enter Campaign or the Slayer Tutorial.

**Soldier of Fortune: Platinum Edition** is a separate openMERC experiment. All four runtime modules (`ref_gles3`, `gamex86` + `om_script`, `player` and `OMsnd` OpenAL) now statically link into a single 4.1 MB `openMerc.wasm` passing unit suites (`sofpm_test`, `cvar_test`, `omghoul_test`, `pm_unit`). Loading retail `pak0.pak` game data and entering a map in Chrome remain pending.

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
