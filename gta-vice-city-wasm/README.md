# GTA Vice City · local browser project

This project uses [the pinned Vice City browser client](https://github.com/joncodeofficial/gta-vice-city-wasm). The upstream project supplies its reVC module. The local build compiles the browser interface and checks the module against the [source lock](source-lock.json) before serving it. A source build of the engine is still a separate milestone.

## Run a local check

Use Python 3.11+, Git, a recent Node.js and pnpm. Run the following commands from the repository root. The default private workspace is `~/.local/state/wasm-game-recovery/gta-next-20261213`. Set `--workspace` consistently to use another directory outside Git.

```sh
python3 scripts/gta-browser.py vc build
python3 scripts/gta-browser.py vc check --assets "$VICE_CITY_FOLDER"
python3 scripts/gta-browser.py vc serve
```

Open [the local client](http://127.0.0.1:28281/) in Chrome. Under **Game files (PC)** select the installed PC data folder. Use a dedicated folder in your home directory, such as `~/Games/Vice City PC Data`. Chrome can decline access to folders under system paths. The browser converts game files into origin-private storage. Reuse the same profile and local port for the next launch. Keep installed assets, converted data, engine binaries, saves and captures outside Git.

## Compatibility

The [import patch](patches/pc-import.patch) supports installations that pack map collisions in `models/gta3.img`. It retains the streaming entries and skips native Windows audio plug-ins. Optional source scripts, a media report and four absent textures do not block conversion. The compiled mission script remains required.

The importer preserves the supplemental UC scenery file when present. At launch, it comments out that one include in the in-memory map list. The modified map has more dynamic prop placements than the base engine accommodates. Disabling the supplemental layer gets past map loading. The original files on disk remain unchanged.

The local check reads the IMG directories, checks entry ranges and builds the package file list before conversion. It compares the same small files as the browser against the upstream reference. Changes to those files produce a warning. A missing mission script, map manifest or required map collision stops the check.

## December 13, 2026

The test install contains 1,383 files verified against the source archive. The package plan resolved 1,924 entries, including 30 collisions inside the IMG. The reference comparison reported 80 differences across textures, map definitions and placements, collisions and the compiled mission script. The effect on later missions is unknown.

**Blocked before gameplay.** The import resumed after an interruption, finished 17,548 conversion steps and survived a fresh Chrome launch. The main menu opens. New Game loads vehicles and creates a player, then the engine shuts down its pools and reports a WebAssembly memory error. A free-roam comparison also failed, as did a launch limited to 30 FPS. The error dialog's **Return to setup** action restored the launcher with the installed files intact. The client stays off the public catalog until a playable session is verified.
