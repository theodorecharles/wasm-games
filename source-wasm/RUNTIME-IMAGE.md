# Standalone HL2 runtime image

`Dockerfile.runtime` serves already built browser modules with the framework on port 8088. It uses the pinned official Node 22 Alpine image and runs as UID/GID 1000. Engine source, SDKs and owned game data are excluded from the image.

Build from a **private staging directory**, not the repository root. The context contains the Dockerfile and these allowlisted paths:

- `runtime/scripts/{start.js,owner-file.js}` from this repository.
- `runtime/framework/package.json` and `dist/{index.html,wasm-game-bootstrap.js,wasm-game-framework.css,wasm-game-framework.js}` from the current framework.
- `runtime/framework/server/{static-server.js,provisioning.js,media-library.js,password-auth.js,public-path.js,pwa.js,lifecycle.js}` from the current framework.
- `runtime/site/`: frozen `source-engine.js`, `source-engine.wasm`, 25 matching `.so` modules, `game-adapter.js`, `wasm-game.json`, `wasm-game-data.json`, `data-validator.mjs` and `icon.svg`.

Generate the private `wasm-game.json` with `scripts/generate-runtime-manifest.mjs REVIEWED_MANIFEST PRIVATE_OUTPUT`. This selects only HL2, retains the reviewed canvas and persistence settings, marks it as a playable preview and disables unsupported settings. It leaves the generic repository manifest unchanged.

Keep the candidate receipt, file hashes and image inspection alongside the private context. Include no engine source, owner files, build logs or diagnostic receipts in `runtime/site/`. The browser manifest must match the mounted owner recipe and file sizes. Never mix engine/client/server modules from diagnostic candidates into the selected repaired baseline.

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
