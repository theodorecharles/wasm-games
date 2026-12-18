# Play! optical reader maintenance

## Inspect without changing a checkout

Run from the emulation-wasm directory. This read-only command checks the
existing source lock, all Git modules and the files changed by the reviewed
patch series. It cannot verify a remote repository.

```sh
python3 -B engine/ps2/check-play-source.py --inspect /path/to/local/play
```

The default mode checks `vendor/play` and its configured owner origin.
The build runs this check before touching the source, then runs
`--patched` before configuring CMake. Both checks preserve the current
working tree. If the guard detects extra edits, review them separately.
The guard recognizes a pristine checkout or an exact prefix of the reviewed
series. It refuses an unknown intermediate state. It never adjusts an
origin, fetches files or resets the source tree.

The optional `--sdk /path/to/emsdk` compares ten files of the reference Linux
toolchain to their recorded hashes. This is a reproduction check. Other
platforms need their own compiler verification.

`--release` additionally requires the reviewed repository and commit to be
registered in `games/ps2/sources.json`. Local registration and origin checks
cannot prove the remote exists or confer release approval. Keep the
production PS2 variant disabled pending a separately verified source record
and representative gameplay evidence.

## Check the reader without running a game

Use only the original controller, green and Halo Dive diagnostic ISOs.
These native tests inspect sectors in place. They reconstruct the wide,
split-directory and layer layouts in memory. They start no virtual machine.
Each original fixture should produce 17 passing checks.

```sh
python3 -B engine/ps2/check-play-source.py --patched
bash engine/ps2/check-iso-directory.sh vendor/play "$CONTROLLER" "$GREEN" "$HALO_DIVE"
PS2_ISO_TEST_MODE=width32 bash engine/ps2/check-iso-directory.sh vendor/play "$CONTROLLER" "$GREEN" "$HALO_DIVE"
PS2_ISO_TEST_MODE=checked bash engine/ps2/check-iso-directory.sh vendor/play "$CONTROLLER" "$GREEN" "$HALO_DIVE"
node --test test/ps2-ranges.test.mjs engine/ps2/adapter.test.mjs
```

The 32-bit build requires multilib headers and libraries. The checked build
uses AddressSanitizer and UndefinedBehaviorSanitizer. The tests select the
browser path in the optical reader and link only the components they use.
An actual browser Wasm build and separate gameplay checks remain necessary.

## Maintain the series

Patch 0011 follows the earlier bounded layer probe. It preserves the existing
probe locations, handles padded multi-sector directories, rejects ambiguous
file prefixes and validates bounded directory lengths. Directory byte offsets
are widened before multiplication. Layer capacity excludes its start offset,
and failed secondary mounts report one layer.

When updating Play! or its patches, use a fresh private projection and review
the Git commit and tree for each nested module. Apply the series in filename
order. The stored prefix digest is the SHA-256 of all touched paths in sorted
order. Each line consists of a lowercase SHA-256 of file content, one space,
the relative path and a newline. Record the initial state and each prefix.
Reverse the series in descending order and compare every intermediate digest.
Review the patch hashes, source lock and fixture results together before
changing the maintenance record. Keep source registration independent.

The [host notes](README.md) and [homebrew checklist](halo-dive/README.md)
describe the later rendering and input tests. An optical reader pass alone
does not establish retail compatibility.
