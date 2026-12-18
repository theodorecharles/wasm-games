# openMERC WebAssembly checkpoint

This is a local experiment for Soldier of Fortune Platinum. It has no launcher entry. The [upstream engine](https://github.com/sidreshot/openMERC/tree/ef9d8bb671bef622301913b45dc6fe5bbf9fc5a5) is a GPLv2 clean-room implementation. Keep retail data separate.

## Observed on December 13

The native Linux build completed. The WebAssembly engine started under Node, printed help and reached the missing-game-data check. Movement passed 360 checks, console variables passed 18, the Ghoul tests passed 142 and the player unit suite passed. Tests requiring real model fixtures were skipped. No campaign map has loaded. The data check alone does not establish that the renderer, sound or scripts work in a browser.

The local build products are under `~/.local/state/wasm-game-recovery/openmerc-test/web`. The engine build is in `engine3/release`. Compile from an existing checkout with Emscripten 5.0.0, Ninja, CMake and Node using `bash scripts/build-local.sh /path/to/openMERC`. The script uses a fresh directory and a pinned archive, so it does not change the checkout. SDL3 must be cached or available to Emscripten.

## Remaining work

* Mount the owner's original base archives before starting the module. No Soldier of Fortune archive was found in the local game store or Downloads. Other Quake games also use the name `pak0.pak`.
* Wire the statically built renderer, game and player modules into the engine. Desktop library loading, the native save symbol table and the sound module still need browser implementations.
* Validate WebGL 2 and the browser frame loop with the first map. Check input, sound, saving, loading and returning to the menu before adding a launcher entry. [Upstream](https://github.com/sidreshot/openMERC/blob/ef9d8bb671bef622301913b45dc6fe5bbf9fc5a5/docs/KNOWN_ISSUES.md) still reports incomplete campaign behavior.
