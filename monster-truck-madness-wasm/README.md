# Monster Truck Madness 1 and 2

[OpenMTM2](https://github.com/juanputrerasm/OpenMTM2) runs both sets of trucks and courses in the sequel's interface. This is a local JavaScript and WebGL 2 project. The checkout excludes trial data. The browser fetches Three.js on first use.

## Start locally

From the repository root, use Python 3.11+, Git and a recent Node.js. Preparation fetches the revision in [source-lock.json](source-lock.json) and stages the web client under the ignored `.work/site` directory. The separate `fetch` command only checks out the source.

```sh
python3 scripts/madness.py mt prepare
python3 scripts/madness.py mt test
python3 scripts/madness.py mt serve
```

Open [the local client](http://127.0.0.1:28272/) in a WebGL 2 browser. Use the same browser profile and address to reuse imported data.

1. Use **Choose ISO or ZIP file** and select `Monster Truck Madness 2 (USA).iso` under `~/Downloads/Madness/Data Tracks/`. The full install detected 19 PODs. Select the option to copy videos.
2. To add the original trucks and courses, mount the first game's ISO read-only. In **Options → Data → POD mounting → POD manager → Add PODs**, select `GAME.POD`, `STARTUP.POD`, `TRUCK.POD` and `UI.POD` together from the disc's `SYSTEM` directory.
3. Use **Driver Check-in** to pick a truck and **Races** to choose a course. For the original game, pick Wildfoot, filter to MTM1 and choose A Crazy Eight. For the sequel, try Bear Foot on Farm Road 29. Use the arrow keys to drive and Escape to pause.

The ISO files contain the 2,048-byte data payload of each sector of track 1. Keep the original ZIPs for the full mixed-mode CDs, including audio. Run `sha256sum -c SHA256SUMS` in `~/Downloads/Madness/` to recheck all four archives and the two derived ISOs. Keep all disc files outside the checkout and the web root.

## Local check on December 13, 2026

Both combinations reached controllable driving in Chrome. Farm Road 29 covered a railway crossing, steering, a jump and pause. Wildfoot rolled after missing a turn and the game still paused normally. The upstream suite reported 1,429 passed, 121 skipped and zero failures. The first game's original menus, a full race, drag racing, progression and multiplayer remain unverified. See the [Windows 96 packaging notes](../scripts/trashcan/racing/README.md) for both editions.
