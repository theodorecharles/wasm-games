# Windows 96 racing packages

On December 13, 2026 the Windows 96 Steam catalog grew from 55 to 60 games. The release added five previews. Each uses the original application icon. The two first games run their content inside the corresponding sequel engine.

| Entry | What to try | Required files |
| --- | --- | --- |
| [Monster Truck Madness](../../../monster-truck-madness-wasm/README.md) | Wildfoot on A Crazy Eight | Both games |
| [Monster Truck Madness 2](../../../monster-truck-madness-wasm/README.md) | Bear Foot on Farm Road 29 | Second game |
| [Motocross Madness](../../../motocross-madness-wasm/README.md) | Nationals, then Claymore Hills or Airborne Delivery under MM1 | Both games |
| [Motocross Madness 2](../../../motocross-madness-wasm/README.md) | Chanos with three opponents | Second game |
| [Moto Racer](../../../moto-racer-wasm/README.md) | Play Solo or Play Link on Speed Bay | PC install and matching private build |

## Playing

In Windows 96, open Steam, install the entry and choose Play. Steam installs the browser client. On first launch **Use Trashcan** reads the personal library through Tailscale. Chrome may ask for local-network access. If that prompt outlasts the connection attempt, choose **Use Trashcan** again after allowing access. The desktop and private server use separate origins. The private server requires the configured owner. Media is streamed into browser storage, keyed by its release digest and reused across launches. The first import can take several minutes. The private library index is checked on each launch.

**Use local files** goes to the engine's import screen for the Madness games. Moto Racer expects its installation folder with the matching private `motoracer.js` and `motoracer.wasm` alongside `game.EXE`. Append `?choose` to the game URL to change the saved source. A browser that cannot acquire a WebGPU adapter cannot run the Motocross titles.

## Preparing the overlay

These scripts apply once to the earlier 55-entry desktop. Keep the resulting release independent of the source checkout. Never replace a newer desktop with this snapshot. For subsequent releases, merge the entries into the current inventory and retain the existing routes.

1. Build all three clients from the projects above. Prepare a private staging directory with `icons/{mt1,mt2,mx1,mx2,mr}.ico` from your installations. Keep the full disc archives, extracted files, generated code, icons and any browser captures outside Git. Use Python 3.11 or later.
2. Run `python3 media.py "$assets/media" "$discs" "$moto"` on the same filesystem as the local install. Keep the media directory on private storage. It contains data-track images, Moto Racer files, the generated runtime and a size and SHA-256 inventory. Verify all copies against their digests.
3. Stage the desktop overlay with `python3 package.py "$release" "$assets" "$moto" "$three" "$previous" "$desktop" "$private_url"`. The last argument is the private HTTPS base ending in a slash. Use a fresh directory named `public-<timestamp>`, the extracted Three.js 0.169.0 npm package, the prior desktop's `router/steam` directory and the matching Windows 96 source checkout. The old release's `bundle/framework/dist` must exist.
4. Place `steam/` under `router/` in the release. Include `release.py`, generate a SHA-256 inventory for `router/steam`, `games` and `relay`, and verify it on the destination. Only `games` and the desktop metadata belong in public mounts. Review the file list before deployment. The generated Moto Racer code is supplied privately and verified by the worker before execution.
5. Set `W96_CRYENGINE` to the existing private desktop release name. Put the verified contents of the media directory in `~/wasm-game-data/racing/` on the host. Run `python3 personal.py check`, then `python3 personal.py start` only for the initial service. It reuses the private desktop owner policy, requires an unused Tailscale HTTPS listener and binds the origin to loopback. Confirm the backend returns 403 without owner identity. Check the authenticated index and compare a 206 response with the original bytes.
6. From the staged directory under `~/.local/state/windows96-releases/`, set `W96_PREVIOUS` to the active desktop release name, `W96_ROUTER_IP` to its bind address, `W96_DESKTOP_JS` to the expected desktop bundle name and `W96_ROOMS_CONTAINER` to the existing Node service. Run `python3 release.py preflight` and `sh relay.sh`. Confirm the relay returns a room list. Run `python3 release.py activate` after all checks pass. To restore the prior router use `python3 release.py rollback` from the same directory with the same settings.

## Evidence and limits

Preflight and the live router each verified 60 package scopes and 1,340 digests. The public HTTPS catalog, icons, game metadata, worker routes, status endpoints and secure Play Link room list were checked separately. All five staged entries opened in Chrome with private media.

On the live site, a fresh Chrome profile loaded Monster Truck Madness 2 from Trashcan. Bear Foot climbed the ridge on The Heights, jumped and landed off course. The 16-second capture included game audio. Championship completion, separate-device Moto Racer play and full online playthroughs remain open.
