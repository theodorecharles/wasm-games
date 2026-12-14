# GTA Vice City · local browser project

**Playable locally in Chrome on Linux.** The recommended build compiles [reVC for the web by Erasmo Bellumat / Origami](https://github.com/origami-ltd/wasm-revc) and its [librw renderer](https://github.com/origami-ltd/librw) from the revisions in [engine-lock.json](engine-lock.json). The launcher mounts your installed PC files directly. Keep game files, generated modules, captures and saves out of the repository.

## Build and play

Use Git, Python 3.11+, Ninja, CMake and an activated Emscripten environment. The tested SDK was 4.0.9. From the repository root run

```sh
python3 scripts/vice-source.py check --assets "$VICE_CITY_FOLDER"
python3 scripts/vice-source.py build
python3 scripts/vice-source.py serve --assets "$VICE_CITY_FOLDER"
```

Open [Vice City on this computer](http://127.0.0.1:28282/) and click **Play**. Select **Start Game** and **New Game** with Enter. Space skips the first cinematic. Walk with WASD, enter or leave a vehicle with F, and click to capture the mouse. Escape releases it, then Escape opens the pause menu. F8 toggles a local diagnostic overlay.

The server listens only on IPv4 loopback. The launcher mounts the small files at startup and streams larger archives in 512 KiB blocks through a worker with a 64 MiB cache. The engine can block briefly while waiting for a local read. The engine uses 1 GiB of Wasm memory. The local origin holds the save directory in IndexedDB. Keep the same Chrome profile and port between sessions. Confirming a new game during play flushes this directory and starts a fresh Wasm instance automatically.

The [engine patch](patches/engine.patch) increases the relevant world object pools and separates collision records from the 55 KB scratch area used for saves. This path keeps the supplemental UC map placements enabled. It never edits the PC installation.

## December 13, 2026 · source build

The 1280×720 Chrome run reached the opening cinematic with audio, then gave control outside Ken's office. The test covered entering the Admiral, driving onto the street, pausing, starting another campaign and running into the street again. Reusing the same engine instance for a new campaign stalled at the hotel. The clean restart passed the same sequence. A fresh Chrome launch also reached the street.

At the Ocean View Hotel, save at the cassette icon. To resume, choose **Start Game → Load Game**. The test used an empty slot, closed Chrome, rebuilt without the temporary tracing, then loaded the same slot from the title screen and again from the pause menu. Walking into the pink marker started *An Old Friend*. The phone call finished and control returned with the lawyer's office marked on the radar. The same session continued by car from Ocean Beach into Washington Beach. After entering the lawyer's office and watching the scene in *The Party*, the player could move again with the objective to visit Rafael's clothes shop.

Keep the game folder unchanged while playing. The launcher checks each streamed range and rejects files whose metadata no longer matches the initial inventory. Restart the server and reload the page after an installation change. The hotel save also loaded on a fresh launch with these checks enabled.

Save writes run one at a time. If Chrome cannot store a change, leave the tab open and use **Retry**. A new campaign waits for pending writes before restarting. Closing the tab mid-write or clearing site data can still lose progress.

The test installation has modified content. Of 1,383 PC files the launcher mounted 1,379 supported files plus five engine support files, with 133.2 MiB loaded at startup. The browser audio loop now defers work when the stereo channels disagree. Monitor the F8 counter on longer drives. Earlier runs stalled during audio processing, and the cause has yet to be confirmed. Test sustained driving, later missions and controller input before release. The game is local only.

Run these checks from the repository root. The audio check compiles the patched counter loop after building the game. Pass the same `--workspace` if you chose a custom build location.

```sh
python3 scripts/test-vice-source.py
node --test scripts/test-vice-saves.mjs
python3 scripts/test-vice-audio.py
```

## Earlier prebuilt client · comparison only

This earlier path uses [the pinned Vice City browser client](https://github.com/joncodeofficial/gta-vice-city-wasm). The upstream project supplies its reVC module. The local build compiles the browser interface and checks the module against the [source lock](source-lock.json) before serving it. Use the source build above for play.

### Run the old importer

Use Python 3.11+, Git, a recent Node.js and pnpm. Run the following commands from the repository root. The default private workspace is `~/.local/state/wasm-game-recovery/gta-next-20261213`. Set `--workspace` consistently to use another directory outside Git.

```sh
python3 scripts/gta-browser.py vc build
python3 scripts/gta-browser.py vc check --assets "$VICE_CITY_FOLDER"
python3 scripts/gta-browser.py vc serve
```

Open [the local client](http://127.0.0.1:28281/) in Chrome. Under **Game files (PC)** select the installed PC data folder. Use a dedicated folder in your home directory, such as `~/Games/Vice City PC Data`. Chrome can decline access to folders under system paths. The browser converts game files into origin-private storage. Reuse the same profile and local port for the next launch. Keep installed assets, converted data, engine binaries, saves and captures outside Git.

### Import compatibility

The [import patch](patches/pc-import.patch) supports installations that pack map collisions in `models/gta3.img`. It retains the streaming entries and skips native Windows audio plug-ins. Optional source scripts, a media report and four absent textures do not block conversion. The compiled mission script remains required.

The importer preserves the supplemental UC scenery file when present. At launch, it comments out that one include in the in-memory map list. The modified map has more dynamic prop placements than the base engine accommodates. Disabling the supplemental layer gets past map loading. The original files on disk remain unchanged.

The local check reads the IMG directories, checks entry ranges and builds the package file list before conversion. It compares the same small files as the browser against the upstream reference. Changes to those files produce a warning. A missing mission script, map manifest or required map collision stops the check.

### Import results

The test install contains 1,383 files verified against the source archive. The package plan resolved 1,924 entries, including 30 collisions inside the IMG. The reference comparison reported 80 differences across textures, map definitions and placements, collisions and the compiled mission script. The effect on later missions is unknown.

**Prebuilt client blocked before gameplay.** The import resumed after an interruption, finished 17,548 conversion steps and survived a fresh Chrome launch. The main menu opens. New Game loads vehicles and creates a player, then the engine shuts down its pools and reports a WebAssembly memory error. A free-roam comparison also failed, as did a launch limited to 30 FPS. The error dialog's **Return to setup** action restored the launcher with the installed files intact.
