# Standalone Source runtime images

For the Portal build, data recipe and verification steps, see
[PORTAL.md](PORTAL.md). Build Portal with
`--build-arg SOURCE_WASM_GAME=portal` and pass `portal` as the last argument to
`generate-runtime-manifest.mjs`. Stage its owner-supplied `portal-icon.png`
and `portal-background.png` privately via `stage-episode-art.mjs portal`
alongside the generated Portal-only data policy and native modules.
The resulting image uses `/portal/` and the
`steam-portal-legacy-shaders-v1` owner tree. The HL2 example below remains valid.

For [Lost Coast](LOST-COAST.md), build with `--build-arg SOURCE_WASM_GAME=lostcoast`.
Use the separate Lost Coast modules and data policy, the `lostcoast` manifest,
`lostcoast-icon.png` and `lostcoast-background.png`. Mount the prepared
`steam-lostcoast-legacy-base-v1` data directory read-only at `/data/owner`.

`Dockerfile.runtime` serves already built browser modules with the framework on port 8088. It uses the pinned official Node 22 Alpine image and runs as UID/GID 1000. Engine source, SDKs and owned game data are excluded from the image.

Build from a **private staging directory**, not the repository root. The context contains the Dockerfile and these allowlisted paths:

- `runtime/scripts/{start.js,owner-file.js,hl2-campaigns.js}` from this repository.
- `runtime/framework/package.json` and `dist/{index.html,wasm-game-bootstrap.js,wasm-game-framework.css,wasm-game-framework.js}` from the current framework.
- `runtime/framework/server/{static-server.js,provisioning.js,media-library.js,password-auth.js,public-path.js,pwa.js,lifecycle.js,install-worker.js,owner-pack.js}` from the current framework.
- `runtime/site/` contains the frozen `source-engine.js`, `source-engine.wasm`, 25 matching `.so` modules, `game-adapter.js`, `wasm-game.json`, `wasm-game-data.json`, `data-validator.mjs` and per-game artwork.

For `hl2`, generate the private manifest and install artwork with `node scripts/generate-runtime-manifest.mjs web/wasm-game.json PRIVATE_STAGE/runtime/site/wasm-game.json hl2 PRIVATE_STAGE/runtime/site/icon.svg`. For `portal`, `lostcoast`, `episodic` and `ep2`, use `stage-episode-art.mjs` (see [PORTAL.md](PORTAL.md), [LOST-COAST.md](LOST-COAST.md) and [EPISODES-RUNBOOK.md](EPISODES-RUNBOOK.md#prepare-the-runtime)) to include the game's 512 px icon and background PNG in the private site.

The packaged manifest exposes the native name, profile, FPS limit, optional dynamic quality and controller. The regular side-module build includes the revised pre-JS, SDL frame counter and GameUI control reports. To reuse a reviewed September core, generate a fresh launcher with `node scripts/stage-side-controller.mjs PRIVATE_NATIVE_DIRECTORY PRIVATE_STAGE/runtime/site/source-engine.js`. This checks the original launcher pair, verifies SDL event support and wraps the side-module window swap import. Pair it with the updated `libGameUI.so` built using `scripts/apply-thread-bridge.py`. The old UI lacks the control reports needed to retain pointer capture through a long map load. Use the current owner bridge scripts together with the adapter.

The native menu reports the clipped, enabled control under the cursor for Play in the chapter dialog, Load in the save dialog and Resume in the game menu. Check each trusted click and the resulting capture status. Opening the chapter dialog, selecting a save, moving outside a target or canceling the pointer should leave the cursor released. Check a fast click separately. The controller remains the user's fallback when browser pointer lock is unavailable.

Dynamic quality defaults off. When enabled it adjusts water reflections and model decals using the framework's native frame counter and a ten-second cooldown. The texture and model profile stays unchanged. During gameplay compare `document.documentElement.dataset.sourceNativeFps` and `sourceDynamicDetail` against the native frame display. Check that the effects return when disabling adaptation and that menu time and hidden tabs are excluded.

The left stick and D-pad send WASD in play and arrows in menus. Right stick gives relative look or an absolute menu cursor. A and B jump and duck, or confirm and cancel in menus. X reloads, Y uses, the shoulders scroll, the triggers map to primary and secondary buttons, stick presses sprint and select slot one, View toggles the flashlight and Start sends Escape. These are physical SDL bindings and follow the user's in-game key settings. Verify the controls, FPS, rendering, hot-unplug and real saves with the packaged browser before deployment.

Keep the candidate receipt, file hashes and image inspection alongside the private context. Include no engine source, owner files, build logs or diagnostic receipts in `runtime/site/`. The browser manifest must match the mounted owner recipe and file sizes. Never mix engine/client/server modules from diagnostic candidates into the selected repaired baseline.

Keep the owner tree read-only for a container's lifetime. Restart with a fresh mount after content updates. The index revision includes each file's path, size and metadata timestamps plus hashes of the small game policies. The framework restores only the validated metadata from IndexedDB. Startup preloads use revisioned HTTP URLs. Encoded lazy chunks stay uncached and saves have their own IDBFS mount. Ship the matching framework static server and PWA module together so the service worker revision tracks the actual shell bytes.

If the GPU context is lost, the game releases input, stops its worker pool and offers Reload game. The original side modules cannot rebuild a renderer in place. Confirm the reload starts once and loads the last committed save. For a storage failure retry only a completed native save. A missing native callback needs a fresh in-game save. If a storage write is still outstanding, keep the tab open until it settles.

Build and run with the owned, complete Steam legacy tree mounted separately:

```sh
docker build -t source-hl2:local /absolute/private/runtime-context
docker run -d --name source-hl2 --init --read-only -e WASM_GAME_BASE_PATH=/ \
  --user 1000:1000 --cap-drop ALL --security-opt no-new-privileges \
  --memory 1g --cpus 2 --pids-limit 128 \
  --publish 127.0.0.1:8088:8088 \
  --mount type=bind,source=/absolute/owned/hl2-steam-legacy-complete,target=/data/owner,readonly \
  --tmpfs /tmp:rw,nosuid,nodev,noexec,size=64m \
  source-hl2:local
```

Open the local game at `http://127.0.0.1:8088/`. Check the native hashes, owner index, byte ranges and cross-origin isolation headers before testing gameplay.
