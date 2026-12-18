# GOG candidates for the browser library

December 13, 2026. This list is for choosing local projects. A successful build by itself does not qualify a game for the public launcher.

DOOM 3 and Resurrection of Evil are already covered. The existing library also covers Crysis, SimCity 2000, classic Blood and the two RollerCoaster Tycoon data sets. Fresh Supply is a separate edition of Blood. It is not counted as another campaign here.

| Candidate | Recommendation | Evidence and remaining work |
| --- | --- | --- |
| [Arena](https://www.gog.com/en/game/the_elder_scrolls_arena) and [Daggerfall](https://www.gog.com/en/game/the_elder_scrolls_chapter_ii_daggerfall) | First choices for quick trials | Try the original DOS releases with the existing DOSBox family. Check input, audio, saves and first-area performance for each. |
| Soldier of Fortune Platinum | Continue [openMERC](openmerc-wasm/README.md) | The engine starts under WebAssembly. It still needs the owner's data, module integration and map testing. Upstream reports unfinished campaign behavior. |
| Moto Racer | [Playable locally](moto-racer-wasm/README.md) | Chrome reached Speed Bay in solo and two-rider Link. Dynamic WebGL rendering reached 4K in solo and 1080p per client in Link. The player name survived restart. Championship saves and the public launcher remain unverified. |
| DOOM 3 BFG | Optional edition | [Official engine source](https://github.com/id-Software/DOOM-3-BFG) exists. This would be a separate port of an edition of a game already present. |
| Soldier of Fortune II Gold | Investigate later | [ioSOF2](https://github.com/futurepr0n/ioSOF2) is a starting point. Full Gold single-player compatibility is unconfirmed. |
| Star Wars Episode I Racer | Longer project | [OpenSWE1R](https://github.com/OpenSWE1R/openswe1r) and [SW_RACER_RE](https://github.com/tim-tim707/SW_RACER_RE) offer partial routes. A complete browser runtime remains unproven. |
| Interstate '76 | Longer project | [I26](https://github.com/vahokif/I26/blob/master/DEVELOPMENT.md) uses Godot and C#. [Godot's web export guidance](https://docs.godotengine.org/en/stable/tutorials/export/exporting_for_web.html) identifies a web export limitation for Godot 4 C# projects. |
| System Shock 2 (1999) | Check edition first | [Shock2Quest](https://github.com/tommy-xr/shock2quest) targets the remaster. Compatibility with the supplied 1999 edition is unverified. |
| Rainbow Six | Low priority | [RainbowRedux](https://github.com/RainbowRedux/RainbowRedux) is a separate engine project. No complete portable campaign route confirmed. |
| Call of Juarez and F.E.A.R. Platinum | Low priority | No complete buildable browser engine was confirmed for either game. |

[DOOM (2016)](doom-2016-wasm/README.md) has a private translation experiment and synthetic browser tests. A working engine, real GPU workloads and a streamed level remain unproven.

## Other racing games

Both series reached playable courses in foreground Chrome on December 13, 2026. The local projects import full disc data into the sequels' open-source engines. The Windows 96 Steam overlay includes all four entries and Moto Racer.

- [Motocross Madness 1 and 2](motocross-madness-wasm/README.md) use OpenMCM2, Rust, WebAssembly and WebGPU. Chanos ran with three opponents. Claymore Hills and Airborne Delivery passed the preview and off-course terrain recheck after patching.
- [Monster Truck Madness 1 and 2](monster-truck-madness-wasm/README.md) use OpenMTM2, JavaScript and WebGL 2. Wildfoot drove on A Crazy Eight and Bear Foot on Farm Road 29. Drag racing and progression still need checks.
