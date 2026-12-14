# GTA III · local browser project

[Upstream GTA3-WASM](https://github.com/Antriksh1984/GTA3-WASM) is pinned in [source-lock.json](source-lock.json). A local Linux Chrome run reached **Give Me Liberty** and drove from Callahan Bridge into Trenton. This is a local preview. The Windows 96 catalog still excludes it.

## Run a local check

Use Python 3.11+, Git, CMake, Ninja and an activated Emscripten toolchain. From the repository root run the following commands. The default private workspace is `~/.local/state/wasm-game-recovery/gta-next-20261213`. Use `--workspace` consistently to select another location outside Git.

```sh
python3 scripts/gta-browser.py three build
python3 scripts/gta-browser.py three check --assets "$GTA3_FOLDER"
python3 scripts/gta-browser.py three serve
```

Open [the isolated local client](http://127.0.0.1:28280/), choose the installed PC game folder and select **Start engine** once validation passes. The file picker keeps the installation on this device. The server binds to loopback and serves the browser client. Keep the installation, private builds, saves and captures outside Git.

## Compatibility

The [browser patch](patches/stream.patch) keeps CD reads synchronous and uses the engine's on-demand texture conversion. It reads collision records into a reusable buffer, expands the city tables and preserves the PC visibility file's on-disk layout. The tested map has 53 timed models and a 63,820-byte collision record. The previous limits were 30 models and 55,000 bytes.

The base maps contain 49 phone booths and the optional scenery adds 12. Registration gives the first 50 booths the fixed save slots, preserving the game's reverse ordering within those slots. The remaining 11 booths are scenery. Save round trips and phone missions still need testing.

Run `python3 -B scripts/test-gta-browser.py` for five synthetic checker tests. They cover mixed-case paths, large records, excess timed models, incomplete records and missing files.

## December 13, 2026

The Emscripten 4.0.9 build produced a 2,519,947-byte module. The local PC folder contained 353 files verified against their archive checksums, including all 37 references in `data/gta3.dat`. The test folder omits the generated texture cache, optional movies and alternate English text. The default American text is present.

Chrome retained the imported files across restarts. The first test reached the opening scene, skipped to the mission, ran to the Kuruma, entered the car and drove off the bridge. After the car rolled, the mission reset correctly. The second drive reached Trenton. A fresh launch after the phone registration change repeated the on-foot and driving checks. All three 720p captures include audio. The car rolled after curb or pole impacts twice. Handling, later missions, saves and longer sessions remain unverified.
