# Portal

Portal runs on the Source WebAssembly side-module build with dynamic viewport
sizing, automatic HDR exposure metering, the Ultra graphics profile, Steam
artwork, and an isolated `/save/portal` persistence directory.

## Chrome verification status

On December 17–18, 2026, the side-module Portal build (`SOURCE_WASM_GAME=portal`)
completed the following foreground Chrome checks on Linux at 1920×1080 Ultra
with a 120 FPS cap:

- **All 24 shipped maps (`testchmb_a_00`–`15`, `escape_00`–`02`, and all six
  advanced chambers `testchmb_a_08_advanced`–`14_advanced`):** loaded each map,
  verified 1920×1080 full-detail rendering and advancing audio callbacks, moved
  under keyboard control, committed a named save, turned the camera (~39.5°),
  and reloaded the save with zero position deviation and zero view-angle delta
  (24/24 passed, zero HTTP errors).
- **Continuous opening through Chamber 11 (`testchmb_a_00` → `testchmb_a_07`):**
  started from **New Game**, carried weighted cubes, pressed switches, crossed
  portals, traversed elevator level transitions, and persisted quicksaves and
  named saves across browser restarts.
- **Full 25/25 inbounds speedrun demo playback (`scripts/episode-demos/portal.mjs`):**
  all 25 protocol-15 recordings across all 18 campaign maps (**81,095 ticks
  total**) played to their exact stop ticks in Chrome at 1920×1080 Ultra with
  advancing audio and zero errors:
  - Chambers 00–19 (`testchmb_a_00` through `testchmb_a_15`, 18 recordings,
    60,611 ticks, ~112–117 FPS median).
  - Escape (`escape_00`, `escape_01`, `escape_01_1`, 3 recordings, 9,793 ticks).
  - GLaDOS finale (`escape_02` through `escape_02_3`, 4 recordings, 10,691
    ticks, 99.9 FPS median).
- **Fresh-profile cross-restart save restoration (`scripts/portal-save-check.mjs`):**
  on a clean profile in `testchmb_a_00`, walked 79.3 units, saved both a named
  slot and F6 quicksave, verified in-session F9 quickload (0.0000 position and
  yaw delta), closed Chrome completely, reopened the same profile, verified
  identical SHA-256 hashes for both restored IndexedDB save files, restored
  both the named save and F9 quicksave with **0.0000 position delta and 0.0000°
  yaw delta** at 1920×1080 full detail with advancing audio, and verified Escape
  pause/resume with zero errors.

## Prepare the game data

Keep the Steam installation, extracted files, SDK, private engine checkout,
build products, traces, saves and recordings outside this checkout.

1. Extract the verified Portal Steam install (App 400, build **19017868**):

   ```sh
   SOURCE_WASM_GAME=portal \
     PORTAL_STEAM_ROOT="$PORTAL_STEAM" \
     PORTAL_OWNER_ROOT="$PORTAL_LOOSE" \
     node scripts/prepare-steam-legacy-data.mjs
   ```

2. Apply the matching Half-Life 2 `steam_legacy` shader set (App 220, build
   **12694556**) whose shader combo ABI matches the pinned Source engine:

   ```sh
   node scripts/prepare-portal-runtime-data.mjs \
     "$PORTAL_LOOSE" "$HL2_LEGACY" "$PORTAL_RUNTIME_DATA"
   ```

3. Generate the Portal-only data manifest, runtime manifest, and artwork into a
   private site directory:

   ```sh
   mkdir -p "$SITE"
   cp web/game-adapter.js web/data-validator.mjs "$SITE/"
   SOURCE_WASM_GAME=portal HL2_OWNER_ROOT="$PORTAL_RUNTIME_DATA" \
     SOURCE_WASM_WEB_DIR="$SITE" node scripts/generate-game-data.mjs
   node scripts/generate-runtime-manifest.mjs web/wasm-game.json \
     "$SITE/wasm-game.json" portal
   node scripts/stage-episode-art.mjs portal "$PORTAL_STEAM" \
     "$STEAM_LIBRARYCACHE" "$SITE"
   ```

## Build and stage

Follow [the side-module build guide](SIDE-MODULE-BUILD.md) with
`SOURCE_WASM_GAME=portal`:

```sh
SOURCE_ENGINE_ROOT="$ENGINE_SOURCE" \
  SOURCE_WASM_GAME=portal \
  SOURCE_WASM_WEB_DIR="$MODULES" \
  bash scripts/build-side-modules.sh
(cd "$MODULES" && sha256sum -c SHA256SUMS)
cp "$MODULES"/lib*.so "$MODULES"/source-engine.js "$MODULES"/source-engine.wasm "$SITE/"
node "$WASM_GAME_FRAMEWORK_ROOT/scripts/check-game-package.js" "$SITE"
```

Package and run using [the standalone runtime image guide](RUNTIME-IMAGE.md)
with `--build-arg SOURCE_WASM_GAME=portal` and `$PORTAL_RUNTIME_DATA` mounted
read-only at `/data/owner`.

## Repeat the checks

- **Save restoration across browser restart:**

  ```sh
  node scripts/portal-save-check.mjs \
    --url http://127.0.0.1:32854/ \
    --out /tmp/portal-save-proof
  ```

- **Full 25-recording speedrun demo route:** see
  [the demo playback guide](scripts/episode-demos/README.md#portal-inbounds-run).
