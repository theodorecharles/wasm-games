# Private CoD2 multiplayer preview

This host-side supervisor serves the existing local worker preview from `127.0.0.1:28265` through `127.0.0.1:28266`. The second port gets its own browser storage and may cache another 3.69 GB. The production diagnostic package remains separate.

## Offline build and checks

From `cod2-wasm`, use the pinned reconstruction already present in the local recovery workspace. The build exports the committed tree to a temporary directory, applies only the Linux dedicated patch, and leaves the browser source alone. It needs a Linux x86 multilib compiler, CMake, Ninja, the existing 32-bit graphics, X11, zlib and curl libraries, SDL2 headers and the checked RTCW 32-bit SDL2 runtime. The supervisor uses Node, Bubblewrap, the shared framework checkout and the existing RTCW installation of `ws`.

```sh
server/build-native.sh
node --test server/preview.test.cjs
check_dir="$(mktemp -d)"
cc -std=c11 -Wall -Wextra -Werror server/roster.test.c -o "$check_dir/roster"
"$check_dir/roster"
rm "$check_dir/roster"
rmdir "$check_dir"
node server/supervisor.cjs --check
```

The default package is in `~/.local/state/wasm-game-recovery/cod2-preview-server/package`. Set `COD2_NATIVE_SOURCE`, `COD2_NATIVE_SDL2`, `COD2_NATIVE_BUILD` or `WASM_GAME_FRAMEWORK_ROOT` to use different local paths. The check reads the package hashes and validates all 28 owner archives under `~/wasm-game-data/cod2/main`. It never starts an HTTP service, opens a game connection or invokes the native binary.

## Coordinated live check

The operator running the single browser test should first verify the managed-capable worker preview on port 28265. Leave that service running. Start the private supervisor with `node server/supervisor.cjs --serve`. Open [the managed preview](http://127.0.0.1:28266/?game=cod2-mp&join=managed) and press Play. The browser requests the configured local deathmatch after its first displayed frame.

Only same-origin `POST /wake` with the selected variant `cod2-mp` and map `mp_toujane` starts the native process. Simultaneous requests share a single startup. The child receives the 28 validated archives as read-only mounts, an isolated temporary profile and the original engine's local dedicated mode. It binds only UDP loopback port 28960. Browser datagrams use the same-origin `/ws` relay and one fixed native destination.

The first completed server frame on the selected map after UDP bind signals readiness. Check [status](http://127.0.0.1:28266/status) for `state`, `humans`, `bots` and `peers`. Only active native human slots, including spectators, cancel idle shutdown. Test clients are reported separately. The default idle timeout is five minutes. To test a short cycle, set `IDLE_TIMEOUT=30s` in the supervisor environment. Stop the supervisor with Ctrl+C after the match. The original static service remains available.

Capture native stderr if startup fails. Verify admission, gameplay, two independent client slots, disconnect, idle shutdown and fresh Play on a live instance before treating it as playable. The reconstruction is incomplete and the offline tests do not cover these runtime checks. Keep the preview local.
