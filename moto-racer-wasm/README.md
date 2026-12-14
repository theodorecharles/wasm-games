# Moto Racer for WebAssembly

**Local test build · 13 December 2026.** Play Solo and two-rider Play Link both reached Speed Bay in Chrome. The owner's GOG game runs as WebAssembly in a worker. The browser draws the game's Direct3D geometry with WebGL 2, plays stereo audio, and saves local settings in IndexedDB. The title logo appears without the port's extra subtitle.

## Play the existing build

Run these commands from `moto-racer-wasm` if the local server has stopped. For Play Link, also start the relay below.

```sh
lab="$HOME/.local/state/wasm-game-recovery/moto-20261213"
python3 scripts/serve-local.py "$lab/web/site" "$lab/game"
```

Open [the local game](http://127.0.0.1:28268/) on the laptop. Choose **Start game**, press **Esc** to skip the intro, and use **Enter** to accept the title and name. Use arrows to highlight **Play Solo → Single Race → Speed Bay → Continue → Start**. With automatic transmission, hold **Up** to accelerate, steer with **Left** and **Right**, and press **Down** to brake. **Space** activates turbo and **Esc** opens the race menu. Exit through the main menu to let the game write its settings.

The server binds to the laptop's loopback interface. Use the same browser profile and port to recover saved settings. Data is loaded from the extracted game folder into a writable in-memory filesystem. The 12 audio tracks use read-only file blobs. The install and generated game code stay outside this repository.

### Dynamic resolution

Open [the game with performance counters](http://127.0.0.1:28268/?stats) to see the actual render dimensions and presentation rate. The menus stay at 640 × 480. The 3D view starts at up to 1080p, follows the available physical pixels up to 2160p and targets 60 FPS. Sustained slow frames or a busy display reduce the render size. Recovery takes longer to avoid rapid switching. A Link race uses a 320 × 180 logical grid. Its geometry uses the same adaptive render targets as solo. The original textures and HUD art retain their source detail.

Use [software mode](http://127.0.0.1:28268/?software) for comparison in solo. The fallback does not provide dynamic resolution. Link in software mode has a known viewport issue.

### Play Link on this laptop

In a second terminal from the same directory, start the local relay. It listens on the port immediately above the game server. Start the HTTP server on 28268 and the relay on 28269 together.

```sh
lab="$HOME/.local/state/wasm-game-recovery/moto-20261213"
NODE_PATH="$lab/node_modules" node scripts/link-server.cjs
```

1. Start the game in each client. Pick distinct rider names. Use separate browser profiles to keep saves independent.
2. Choose **Play Link → Browser Link**. The host selects **New Game**.
3. Open **Browser Link** on the second client after the host is ready. Select the host's room in the list, then choose **Join**. If the list was opened too early, reopen it.
4. The guest selects **Validate**. The host starts the race once both riders appear. The game handles racing and synchronization. The loopback relay only handles room discovery and passing messages.

For automated testing use the single-window paired check below. Remote visitors cannot reach this local setup.

## Rebuild

The tested toolchain was Emscripten 5.0.0 with SDL3 in its cache, Python 3, innoextract and Node 26 with npm. Activate Emscripten first. For a new installation use a fresh private directory. The build uses [MotoRacerRecomp](https://github.com/segovia-no/MotoRacerRecomp/tree/a08ee6efa564137b5342af348c8de687de69d8bd) by Diego Segovia. Its MIT license accompanies the generated site. The game files come from the local GOG installer.

```sh
umask 077
lab=$(mktemp -d "$HOME/.local/state/moto-racer.XXXXXXXX")
cp package.json package-lock.json "$lab/"
npm ci --prefix "$lab" --ignore-scripts
NODE_PATH="$lab/node_modules" node --test scripts/*.test.cjs
git clone https://github.com/segovia-no/MotoRacerRecomp.git "$lab/recomp"
git -C "$lab/recomp" checkout --detach a08ee6efa564137b5342af348c8de687de69d8bd
sh "$lab/recomp/scripts/setup/install_game.sh" "$HOME/Downloads/setup_moto_racer_2.1.0.11.exe" "$lab/game"
python3 -m venv "$lab/env"
"$lab/env/bin/python" -m pip install -r "$lab/recomp/recompiler/requirements.txt"
export RECOMP_PYTHON="$lab/env/bin/python"
bash scripts/build-guest.sh "$lab/recomp" "$lab/game/game.EXE" "$lab"
guest=$(find "$lab" -maxdepth 1 -type d -name 'guest.*' -print -quit)
python3 scripts/build-web.py "$lab/recomp" "$guest" "$lab/web"
python3 scripts/serve-local.py "$lab/web/site" "$lab/game"
```

The translator found 4,106 functions and 284 imports. The guest library contains 66 WebAssembly objects. The host adds 48 objects. To rebuild the existing laptop copy after a host or UI change use `python3 scripts/build-web.py "$lab/recomp" "$lab" "$lab/web"` with the original lab path above. That first build has `gen/` and `rider.a` directly under the lab directory. For a fresh build, use the newly created lab directory in both terminals.

## Repeat the checks

Run `NODE_PATH="$lab/node_modules" npm test` to exercise the resolution controller and the local relay. The relay test starts an isolated instance on an available port. It checks discovery, the two-seat limit, directed and broadcast updates, rejoining and recovery from a disconnected socket.

### Chrome

Start the local server with `--record-to "$lab/new-ride.webm"` and a new file name for each run. Follow the shared browser lock instructions. Use a single foreground window on the large display. Each check uses temporary settings and records only game canvases and audio. Timed controls exercise the normal menu handlers. Review the result before marking it successful.

- [Solo check](http://127.0.0.1:28268/?ride=1&stats) runs for 35 seconds. Verify acceleration, steering, a resolution change on a sufficiently large display, and the pause menu.
- [Link check](http://127.0.0.1:28268/?pair=1) runs for 48.5 seconds with the relay running. Choose **Start both riders**. Verify two independent clients, host discovery, two names in the lobby, matching countdowns, movement and consistent race order. The recording stacks the two views with their original resolution counters and uses host audio.

Restart the server without `--record-to` for ordinary play. Recording routes are disabled by default.

## Evidence and limits

- Local evidence is under `$lab/clips/`. Clip `moto-20261213-004.mp4` shows the WebGL solo run. Chrome also verified the title, keyboard name entry, normal exit, restart and restoration of the name TED.
- An early build exhausted available memory during a 4K pause. After moving WebGL to the display thread and limiting queued frames, a six-minute pause on Speed Bay ended at 3840 × 2160 and 60 FPS. System memory samples in `$lab/web/ram-solo.log` showed at least 25.4 GiB available. There was a 46-second gap in sampling. This check covers a short pause on this laptop only.
- Clip `moto-20261213-007.mp4` shows TED hosting and BOB joining and overtaking. Both clients reported 1920 × 1080 at 60 FPS during the race. This was a short run on one laptop. The delivery video is downscaled to fit both views.
- The local Wasm SHA-256 is `1f3a5b9036b575b83be3361c522809b5a8462bd0cd9d1af9413abd70bca3c910`. The browser files are separate from the Wasm module and must be updated together.
- Full races, championship saves, other tracks, controllers and separate-device networking remain unverified. The [Windows 96 package](../scripts/trashcan/racing/README.md) obtains the translated game build and installed files from private storage.
