# Lantern Quay

An original 32 KiB SNES LoROM game for the Windows 96 launcher. Guide the sailor along three piers, collect each lamp, then reach the green gate. The counter shows the lamps left on the current pier. Use the D-pad or arrows. Press Start or Enter after lighting the harbor to play again.

Build with Python 3 and the cc65 assembler and linker on the path.

```sh
python3 -B build.py "$HOME/.local/state/Lantern Quay.sfc"
```

The builder checks reachability of the lamps and exits, generates the graphics and map data, and writes the cartridge header and checksum. The release packager independently checks the output digest before installing a single media entry. No commercial cartridge is included.

On December 12 the foreground Chrome test collected the first lamp and moved down the pier. F5 and F9 restored the saved junction locally. Windows 96 Steam installed the release and supplied the media without a network read during Play. The [first-map report](../../../../FIRST-MAP.md) records the public test.
