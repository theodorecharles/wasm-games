# Read-only native runtime repair —2026-09-07

Native startup testing during normal Lab reconciliation reproduced a real
Modernized multiplayer failure: Zandronum exited255 before loading its map,
reporting that it could not create `~/.config` on the read-only filesystem.
The launcher, assets, owner-data API and sleeping health checks all passed;
those checks did not prove the dedicated engine could actually start.

The pinned native source's `m_specialpaths.cpp:GetUserFile` uses
`NicePath("~/.config/")`. `cmdlib.cpp:NicePath` resolves that path using
`getpwuid(getuid())`, not HOME or XDG_CONFIG_HOME. uid1000 in this Ubuntu-based
image has home `/home/ubuntu`.

The fix gives the native process a writable temporary configuration directory at the path returned by the account lookup. The game installation can remain read-only.

Both Classic and Zandronum passed the native startup checks for seven titles. Classic started two lobby bots. Zandronum reached map readiness. Browser input, audio and saved games require separate checks.
