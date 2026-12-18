# Managed Quake 4 multiplayer

This opt-in package targets only the dedicated Quake 4 multiplayer variant. Ordinary builds keep the existing launcher, capture hooks, archive index cache, material cache and optimized GL code. The multiplayer build adds a worker-to-engine datagram bridge, two networking overlays, a binding-aware Ready prompt, a separate managed supervisor and a dedicated server roster patch. The server counts players only after native admission. Health, status, browser sockets and spectators still loading cannot wake the server.

## Prepare the build

Use the prepared trees matching source-lock.json and the existing patched Web Meson build. Keep the SDK packs in the locked local cache. The commands below use a writable private work area, a populated compiler cache and a new output directory. They do not fetch dependencies or create an image.

Run the Web build in the existing Emscripten 6.0.6 build environment with the project at /src/idtech4-wasm, the original openq4/build/web-meson-6.0.6 and a writable sibling scratch directory. Reuse the existing Ninja wrapper, generated headers, Emscripten cache and GameLibs layout. Provide a new empty /out for each invocation. The pinned client uses the original generated filenames and build date. Retain these inputs for byte-for-byte comparisons.

~~~sh
cd /src/idtech4-wasm
export IDTECH4_WORK_ROOT=$PWD/.work
export EM_CACHE=$IDTECH4_WORK_ROOT/emscripten-cache-6.0.6
export SOURCE_DATE_EPOCH=1797049425 EMCC_CORES=1 BINARYEN_CORES=1 JOBS=2
ID4_Q4_MANAGED_MP=1 node scripts/build-native-capture.mjs "$IDTECH4_WORK_ROOT" /out --only q4
~~~

Only the literal value 1 enables the three additional overlays. To reproduce the ordinary client, omit ID4_Q4_MANAGED_MP and use a separate fresh /out. Keep browser modules and Linux modules in distinct directories.

## Build the dedicated programs and package

Use a Linux x86-64 host with the prepared Python 3.11+ environment, Meson 1.8.3, Clang, SDL3, Ninja, GNU binutils and GNU patch. The native script checks the exact prepared source and SDK pack hashes. Its temporary mirror receives the engine and GameLibs patches. Its fixed UTC timestamp and source-relative diagnostic paths avoid embedding the scratch directory. It writes a dedicated executable, MP module and build receipt.

From the idtech4-wasm root, set ENGINES to the local directory containing the four Web build outputs. The existing framework checkout is expected alongside the wasm-games repository. Use Node 22.13+ with synchronous ESM support for the fixtures.

~~~sh
export IDTECH4_WORK_ROOT="$PWD/.work"
export WASM_GAME_FRAMEWORK_DIR="$(cd ../../wasm-game-framework && pwd)"
test -n "$ENGINES" || exit 1
umask 077
RUN="$(mktemp -d)"
python3 -B scripts/build-q4-dedicated.py "$RUN/native" --jobs 2
node scripts/package-q4-managed.mjs "$ENGINES" "$RUN/native" "$RUN/programs"
~~~

The package includes 15 program files and a manifest with SHA-256 digests, lengths and modes. It includes no game data, credentials, host libraries or downloaded dependencies. It is an overlay for a separately provisioned Quake 4 MP installation. It cannot launch a match by itself.

## Offline checks

These fixtures use local metadata, isolated compilers, synthetic transport and a no-main client harness. They never start the native game or listen on a socket. The optional final argument to the map test is the local q4base directory.

~~~sh
node scripts/test-q4-optimized.mjs "$ENGINES"
ID4_Q4_MANAGED_MP=1 node scripts/test-q4-optimized.mjs "$ENGINES"
node scripts/test-q4-ready-prompt.mjs
node scripts/test-q4-managed-state.mjs
node scripts/test-q4-managed-network.mjs
node scripts/test-q4-lifecycle.cjs
node scripts/test-q4-relay.cjs
node scripts/test-q4-roster.cjs
node scripts/test-q4-match-status.cjs
python3 -B scripts/test-q4-match-presets.py
node scripts/test-q4-managed-package.mjs "$ENGINES" "$RUN/native"
node scripts/test-q4-datagram-bridge.mjs "$RUN/programs/game-site"
IDTECH4_TEST_VARIANTS=quake4,quake4-mp node scripts/test-public-paths.mjs "$RUN/programs/game-site"
~~~

## Runtime contract

The four program directories map under /opt on the existing managed MP service. The game-site files override only the matching MP launcher and engine. The existing shell, provisioning policy, SDK packs, mod manifest, PWA generation and read-only owner content stay separate. Refresh the service worker and launcher metadata when the site digest changes.

The entry point is quake4-server/supervisor.cjs with Node and the ws dependency from server/package-lock.json. The framework directory must contain its original lifecycle, authentication and provisioning modules plus the generated loopback q4-static.cjs. Keep the public proxy on its existing host loopback mapping. Its internal static server uses loopback TCP 8089. The dedicated process uses loopback UDP 28004. Neither internal port is published. Use a compatible x86-64 Linux userspace or an independently verified loader and complete library set under quake4-native. The tested build requires glibc 2.43 symbols.

Play requests a local match via the authenticated wake endpoint. Status must report protocol 2.41, a known map, DM and a running state before connection. Rotation uses mp/q4dm1 and mp/q4dm2. The casual DM policy requires one active human, disables warmup and sets the readiness threshold to zero. The supplied default.cfg selects a ten-point match with no time limit. Disable timed overtime for this profile. A fill bot alone cannot start a round. Join Game should lead to countdown and normal play. For maps with a manual ready phase, stock F3 declares ready and the prompt reflects the configured bindings. Confirm real map entry, native human and bot counts, movement, pause, rejoin, idle shutdown and recovery separately in the authorized browser session. A passing offline test alone does not establish those outcomes.


## Match diagnostics

The authenticated status endpoint includes a bounded match object while the server is running. It combines the native game phase, session phase, readiness flags, counts, blocker mask and the most recent transition error. Until the first complete report it can be null. The game samples before the state transition every 16 frames. A one-frame countdown may occur between samples. Use both phase and sessionPhase equal to gameon, a valid rule set and at least one joined human to confirm normal play.

The top-level humans and bots count network admissions. joinedHumans and joinedBots count active nonspectating players at the sample instant. activeHumans follows the native match participation model and can include players between respawns. The rules engine checks one active human even when the server is already populated by bots. Warmup can report blocker bit 1 until countdown freezes the rules. Check ruleFailure when rulesValid is false. No raw console lines, player names or identifiers enter the summary.
