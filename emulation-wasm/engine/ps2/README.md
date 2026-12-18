# Play! PS2 development host

The preview runs the locked Play! core with its HLE firmware, EE and IOP emulation,
PADMAN, SPU audio and OpenGL GS. The framework owns the launcher, media
selection, input discovery, 4:3 layout, full screen and IDBFS. The preview has a
separate persistence root. It leaves the production PS2 variant disabled.
The [Halo Dive](halo-dive/README.md) homebrew exercises steering, timed gates,
chimes and snapshot restoration in a full course.

## Reproduce

Start in the emulation-wasm root with the locked Play! checkout and submodules.
Use the repository Emscripten build environment. The native-core script applies
the Play! patches in sequence and runs the EE and CodeGen probes. Python, LLVM
and xorriso are needed for the original controller test disc. Its files belong
in a private build directory.

```sh
export EMULATION_BUILD_JOBS=2
VARIANT=ps2 ./scripts/build-native-core.sh
source "$EMSDK_DIR/emsdk_env.sh"
build="$PWD/build/ps2-headless"
emcmake cmake -S engine/ps2 -B "$build" -DCMAKE_BUILD_TYPE=Release -DPS2_BUILD_HOST=ON -DPS2_BUILD_GRAPHICS_CHECK=ON
cmake --build "$build" --target ps2_host_check ps2_host ps2_gs_check ps2_pad_check ps2_card_check --parallel 2
python3 engine/ps2/check-renderer.py vendor/play
node "$build/ps2_pad_check.cjs"
node "$build/ps2_card_check.cjs"
python3 engine/ps2/controller-disc.py "$build/controller.iso"
node --test test/ps2-ranges.test.mjs engine/ps2/adapter.test.mjs
node engine/ps2/check-host.mjs "$build/ps2_host_check.cjs" "$build/controller.iso"
node engine/ps2/check-host.mjs "$build/ps2_host_check.cjs" "$build/controller.iso" --wide-iso
```

The HLE reload guest replaces a function between calls without resetting the VM.
A correct execution returns 0x0305. The controller disc submits GIF packets,
opens PADMAN, and writes its last horizontal position to EE RAM on exit. The Node
test uses a null graphics handler, tests quick pause and resume, overwrites a
snapshot, and verifies the saved position after two restarts. The disc is
silent. A stereo sample count only establishes that the audio path runs.
The wide ISO check redirects its ELF beyond 5 GiB using three 256 KiB windows.
It also detects an accidental sequential search for a DVD layer boundary.
With Python 3.14 or later, add `--check-gs` to either host check to verify
the final GS sprite's location, color, primitive and display buffer in each
snapshot. This checks graphics commands without rendering a browser frame.

The offline renderer check compiles the patched draw pass's texture bindings
against a small C++ recorder. It exercises both active and unbound texture
units. The browser-only `ps2_gs_check.js` test requires a WebGL 2 canvas with
ID `canvas` and cross-origin isolation. It checks the initial red and green
upload, draws two untextured sprites, then reads red, green, blue and white
from all four quadrants and checks the GL error state. The pad test directly
exercises PADMAN and SIO2 with no VM or mounted disc. It checks all twelve
pressure channels at 0, 128 and 255 and checks the digital bits and stick
position in the same reports. The card test invokes MCServ directly on a
temporary in-memory filesystem. It checks missing files, create, normal
and fast writes, close, delete, file contents and dirty signals.

## Stage a private preview

Set `FRAMEWORK_ROOT` to the local wasm-game-framework checkout with its built
`dist` directory. The destination must be a new directory. Omit the final
argument to stage an empty library instead of the controller diagnostic.

```sh
preview="$build/private-preview"
node engine/ps2/stage-preview.mjs "$build" "$preview" "$FRAMEWORK_ROOT" "$build/controller.iso"
node "$FRAMEWORK_ROOT/scripts/check-game-package.js" "$preview/site"
```

Use a private loopback-only deployment of the framework server. Its site root
is `$preview/site`, data root is `$preview/data`, shell root is
`$FRAMEWORK_ROOT/dist` and variant is `ps2`. It must provide HTTP 206 byte
ranges and cross-origin isolation. The preview needs WebGL 2, SharedArrayBuffer
and a secure context. It reserves 384 MiB of Wasm memory including an eight-block
disc cache and one transfer buffer. It never mounts a whole ISO in MEMFS.

Play the diagnostic and verify two horizontal tracks and a moving gold signal.
Move the mint marker with Left/Right or A/D. Hold K to turn it pink. P pauses
and resumes. F5 saves, F9 restores, Enter exits the guest and F10 returns to
the library. Check another launch and a tab reload for persistence. A real
gamepad should exercise the same D-pad and south face button. Analog stick
values are passed to both native axes on each stick. Button pressure reaches
PADMAN and SIO2 when the device reports it. Keyboard presses use full pressure.

Graphics settings take effect at launch. The 2× option changes Play!'s
internal framebuffer resolution. It requires texture, renderbuffer and both
viewport limits of at least 4096. Check the effective factor in
`document.documentElement.dataset.emulationScale`. If WebGL is lost, the
adapter suspends the GS pump, releases GPU objects, and recreates them in
the restored context at 1×. The VM retains guest RAM, the open disc and
manual pause state. Check the first redrawn frame after resuming.

MCServ posts a dirty signal after successful card operations. The adapter
marks the persistence mount dirty and requests a sync when hidden. On page
exit it requests a sync immediately, waits for pending snapshots and VM
shutdown, and requests a final sync before detaching the mount. Browsers
can terminate a page before an asynchronous sync completes. Use F10 and
wait for the launcher before closing a tab after a critical save.

## Remaining compatibility checks

A browser recording and a real owner-provided title are required to assess
rendering, audible sound, input latency and sustained play. Compare an FPU-heavy
scene with native Play!, exercise memory cards, test fullscreen transitions,
and record frame timing, audio gaps and memory over at least ten minutes of
representative 3D gameplay. The host checks for modified EE instructions on
block dispatch. Test module replacement on a real title as well. Multi-layer
disc detection probes the ISO volume boundary and the following 16th sector.
Discs with other layer arrangements still need validation. Test GPU recovery
during play and startup, and real memory-card persistence through a reload.
These checks remain separate from the Node tests and the package contract.
