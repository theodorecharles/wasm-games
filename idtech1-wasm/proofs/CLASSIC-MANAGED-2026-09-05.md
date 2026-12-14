# Managed Classic bots — 2026-09-05

Original and Smooth now have a managed two-bot deathmatch implementation using
real native Crispy clients. This supersedes the prototype-only status in
[the earlier checkpoint](CLASSIC-BOTS-2026-09-05.md), whose results and hashes
remain historical. Browser engines and the synchronized command protocol are
unchanged. This is first-map deathmatch acceptance, not campaign completion.

## Implementation

- The supervisor starts a Chocolate relay and two native clients in slots 0/1,
  then reports readiness only after both clients see the two-player lobby.
- Bots alone do not launch. The native controller starts an eight-second grace
  period after the first human joins; a second human can enter slot 3 before
  launch. The first human is slot 2. Classic cannot admit ordinary new players
  after synchronized play starts, so late POSTs and WebSocket upgrades reject
  explicitly instead of leaving a browser waiting indefinitely.
- Browser WebSocket peers alone count as humans. Idle sleep, bot/relay failure,
  and failed startup stop all owned children and remove only the generated
  session directory. A fresh wake produces a fresh lobby and match token.
- Network audio is enabled. The waiting lobby is reported as a menu, not
  gameplay. A gameplay-start capture request was added, but actual Chrome
  automatic capture still fails; physical click capture works.
- The AI still emits ordinary movement, aim, attack, Use and respawn commands.
  It does not modify actors, physics, damage, pickups, synchronized RNG, or
  consistency bytes. Native weapon pickup/out-of-ammo selection remains in
  charge; custom weapon preferences are **not implemented**.
- Read-only telemetry now includes attack tics, opponent frags, deaths, weapon
  and every active player's health. Chex native clients discover the packaged
  `chex.deh` through `DOOMWADPATH`, without writing owner data or applying it twice.
- Packaging includes three native executables and source/binary manifests.
  The tested candidate overlays the previous live image. The canonical full
  eight-image build script was updated but was not executed in this checkpoint.

## Verification

[Native results](classic-managed-native-2026-09-05.json) contain report summaries
and hashes of complete raw reports under `/tmp/idtech1-classic-managed.NY8E7w`.

- All seven titles × Original/Smooth pass real managed WebSocket joins with
  native movement, firing and nonzero PCM callbacks. These diagnostic clients
  use fake presentation/audio destinations; they are not browser acceptance.
- Two simultaneous real Wasm clients (Original + Smooth) enter slots 2/3 and
  play a four-player Doom II match. Bot and relay termination both clean up all
  children and permit fresh two-bot wake. Repeated missing-binary startup
  failures leave no relay or session-directory leak.
- Explicit stale/late Classic WebSocket rejection passes in the Doom II
  follow-up; rejected sockets do not inflate human count or wake a stale match.
- The final two-bot, 60-second combat matrix passes six of seven titles. Doom
  fails to acquire/attack within that minute. **That failure is retained.** The
  same final Doom binary passes a separate 180-second `--require-frag` test:
  bot 0 has 3 opponent frags / 4 deaths, bot 1 has 4 frags / 3 deaths. This is
  bounded endurance evidence, not a guarantee of fast encounters or all maps.
- The 32-case single-player native regression, adapter/static checks, and
  Modernized Doom II audio/match-selection regression pass.

[Actual Chrome evidence](classic-managed-chrome-2026-09-05.json) records all
fourteen Original/Smooth first-map joins, three native players in each, the
eight-second lobby, rendered gameplay, click capture, Escape release, and
48 kHz WebAudio suspended-to-running transitions. Screenshots were inspected
through Chrome control; running WebAudio is not audible listening acceptance.
Audio events were saved for thirteen candidate combinations; Doom II Original's
events are from the separately recorded port-8010 join on the identical image.

Physical firing is visible in the tested families. Important exceptions to
overclaiming the short sweep: the first Doom II attempt occurred while dead
(a later physical respawn/fire check consumed ammo and showed a muzzle flash);
the first Chex screenshots and TNT Smooth caught weapon raising with ammo 50.
Longer Chex Smooth firing consumed ammo to 45/44. Chex Smooth physical W taps
moved y from -1602 to -1606 while health stayed 100. Sustained held-key movement
remains unaccepted. Two-human admission is native/WebSocket evidence, not two
Chrome tabs. Automatic countdown-to-game capture remains open across all cases.
