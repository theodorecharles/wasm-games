# Halo Dive

An original 20-gate sunset slalom for the Play! PS2 preview. The Emotion
Engine runs the game, draws the glider and course through GIF packets, reads
PADMAN, and loads tiny IOP modules for SPU2 chimes. The C and assembly files
contain the gameplay and graphics. The build synthesizes the three samples
and encodes each one as SPU ADPCM. No external game data or console SDK is
required.

## Fly

Press Enter or K to launch. The bottom chevron marks the lane where the next
ring will cross the glider. Line up with it before the ring reaches the
foreground. A cyan ring indicates horizontal alignment. A centered pass earns
200 points, a clear earns 100, and each consecutive clear adds 25. A boosted
crossing adds 50. Misses break the combo. Every five gates the pace increases.
After the last ring, press Enter or K to race again.

| Action | Keyboard | Controller |
| --- | --- | --- |
| Move | Arrows or WASD | D-pad |
| Boost | Hold K | Hold Cross |
| Start, pause, resume, retry | Enter | Start |
| Pause the emulator | P | |
| Save or restore a snapshot | F5 or F9 | |
| Return to launcher | F10 | |

When the launcher reports a save failure, keep the tab open. Free up
browser storage if needed and press F10 again. Play! keeps the save folder
attached until the final write succeeds. A failed write blocks a new launch.
Closing the tab can lose unsaved progress.

After switching games or leaving the game window, release any held pad
buttons and center both sticks. Each held control becomes active again
once it returns to neutral. Opposite D-pad inputs cancel each other.

## Build and inspect without booting

Work from the emulation-wasm root. Build the [Play! host](../README.md) first.
The guest needs Python 3, Clang with MIPS support, llvm-mc, llvm-objcopy,
ld.lld and xorriso. The build can use Rust's bundled ld.lld. Set `LD_LLD`
to a specific linker if needed. Choose new output paths for each build.

```sh
game=engine/ps2/halo-dive
work="$HOME/.local/state/wasm-game-recovery/ps2-dec11"
framework="$HOME/Development/wasm-game-framework"
mkdir -p "$work"
python3 "$game/build.py" "$work/flight.iso"
python3 "$game/check-disc.py" "$work/flight.iso"
node engine/ps2/stage-preview.mjs "$work/build/ps2-headless" "$work/halo-dive-src" "$framework" "$work/flight.iso" --halo-dive
python3 "$game/stage-local.py"
```

The last command is a dry run. It checks the private package, local image
identity, reserved storage, and resolved Docker Compose mounts and loopback
port. No owner library is read or changed. The script locates the laptop's
existing framework server image by its digest. It never pulls an image or
replaces another console service.

To isolate audio problems, add `--silent` to the build and check commands.
Use a separate ISO path and `$work/halo-dive-quiet-src` as the staging
destination. The staging script selects that disc with `--silent`.

## Local verification

Use `--apply` on the staging script only for a scheduled browser test. It
creates an independent snapshot under the private working directory, serves
only on `127.0.0.1:28264`, and prints the launch URL. The `--verify` option
checks the exact mounts, headers, served bytes, selected media and ranged
reads. Use `--rollback` to preflight stopping the identified test container
and `--rollback --apply` to stop it. For a subsequent run, select a fresh
`--key ps2rc2` and use the same key for verification and rollback. To keep a
replacement build independent, stage into `$work/rc2-build/halo-dive-src`
and pass `--build rc2-build --key ps2rc2` for the dry run and apply step.
Keep the new media ID. Restoring a snapshot of an older disc also restores
that guest's code and display registers.

For a byte-identical guest update, append the previous private
`entries/<id>` directory after `--halo-dive` on the stage command. The
new validator must accept the disc before the staging utility compares the
ISO, metadata and validator version and retains that ID. The local rc3
candidate uses `stage-rc3.py` with a frozen framework, the rc2 guest, and
the same save namespace. Its default command validates the swap, including
PWA revisions at the root and under a prefix. Use `--apply` to swap, then
`--verify` to check the live files. Use `--rollback --apply` to restore rc2.

For the local rc4 to rc10 update, `stage-rc10.py` accepts only the pinned
adapter and framework script. It verifies the remaining 22 files against
the rc4 receipt, including the ISO, native binary and save configuration.
Run the script without options to check the private package. The same
apply and verify options use the existing loopback port. In this helper,
`--rollback --apply` returns to rc4. The offline adapter tests run with
`node --test engine/ps2/adapter.test.mjs` from the emulation-wasm root.

Record the animated title, first centered pass, movement, boost, a miss,
pause, and a completed course. Pause with Enter during a later run. Press F5
and wait for the saved status before resuming. Fly through several rings,
then press F9. The same lane, score, gate count and paused frame should
return. Verify again after F10 and a full reload. Check sound at the start,
on each result, and after a visibility change. The local disc checks inspect
the binary layout and progressive 640x448 display configuration. They do not
verify rendering, audio or sustained play.
