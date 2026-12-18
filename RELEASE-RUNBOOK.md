# Game readiness checks

The [game matrix](README.md#game-list) records the latest playable milestone for each project. Record the exact build, game variant, browser, resolution and observed limitations for each run.

1. Validate the engine manifest and patch references with `node scripts/validate-layout.mjs`. Run the project's build and data checks.
2. Start in a fresh browser profile. Confirm the first playable map renders, audio starts after interaction and input works.
3. Move to an identifiable landmark. Turn, pause, resume and return to the menu. Start another game in the same tab.
4. Save and reload when supported. Close and reopen the browser and confirm the saved location and options are still present.
5. For multiplayer, join a second client and confirm movement on both screens. Repeat after leaving and reconnecting.
6. Record frame times during active play separately from menus and loading. Repeat the same movement after a reload.
7. Record failures with the shortest reproducible sequence and a reference screenshot when useful. Retest on the exact corrected build.
