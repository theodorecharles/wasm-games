# Local CoD2 status on December 13

The public version is unchanged. Live diagnosis stopped at the owner's request. Follow-up tests used offline JavaScript fixtures only.

The server now reports roster freshness and waits for a new report when a returning player finds stale data. The client ignores late match replies after Leave Game and rejects an explicitly stale player count. The input checks, all 11 preview server tests, and both source and bundled adapter tests passed. These tests used synthetic inputs and did not exercise the game server.

The local multiplayer client joined the managed Toujane match and moved around with one real client. This tested one player only. The browser and server share the slide collision limit patch. The renderer accepts larger temporary vertex uploads. The adapter handles focus clicks, movement while holding Ctrl and held keys on menu transitions. Local input, adapter, worker and license tests passed.

The Single Player menu in the desktop MP client launches a separate executable. The browser build only contains multiplayer. A local menu patch explains that limitation. Its last visual revision has not been confirmed. Returning to the main menu after Leave Game was observed.

**Release blocker** — The dedicated server still intermittently fails to release the player's script state when leaving. A successful return to the menu did not establish that the server was healthy. Repeated leave and rejoin, a second human client and a longer movement check remain unproven. Keep test-only server binaries out of packages. Never include a player's activation data in a site, server image or clip.
