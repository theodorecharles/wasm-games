# Portal 2 playtest handoff

Recorded on December 12, 2026. Resume with Ted on December 13. The tests
used foreground Chrome at 1920 × 1080. Preserve the original saves.

## P2-01 · Unusual colored lighting · Open

Ted noticed that colorful light looked wrong. The precise viewpoint, surface
and expected color are unconfirmed. The report came during early campaign
testing around `sp_a1_intro7` and `sp_a1_wakeup`. Tomorrow, identify the
scene with Ted and compare the same view with the installed game. Check the
hue, brightness and falloff, then repeat after reloading.

## P2-02 · Crash as GLaDOS wakes up · Fixed & verified (clean candidate)

Ted identified the next crash as the moment GLaDOS wakes up in
`sp_a1_wakeup`. The last recorded view was at tick 8140, near
`(8998, 1039, 454)`. The log mentions static prop lighting. A connection
to P2-01 remains unconfirmed.

- Resume from `player-save-1797128025276` in the local receipts directory.
  This verified save is just inside the airlock, before the wake-up scene.
- Verified on the clean stock-`dlmalloc` candidate (`campaign-wakeup-1797610439598`):
  completed the full ruins walk, core docking, GLaDOS wake-up lift, incinerator
  fall, live map transition into `sp_a2_intro`, and clean save backup
  (`player-save-1797610666896`) with zero JS/WebGL/WASM errors.
- Also verified end-to-end via full speedrun replay (`solo-010`, `10744/10746`
  ticks, `9694` frames, `0` audio resyncs).
- Local evidence is in `.work/live-1797127989040.log` and
  `.work/receipts/manual-solo-1797127989111/`.

## P2-03 · Return to menu at the airlock · Fixed & verified (clean candidate)

On the route from `sp_a1_intro7` to `sp_a1_wakeup`, Ted crossed the beam
with Wheatley, then the game returned to the menu. The first replay
(`manual-solo-1797127821381`) stopped at the transition. A diagnostic
replay reached the next map and produced the backup above. Verified on the
clean stock-`dlmalloc` candidate from `player-save-1797127671808`
(`manual-solo-1797610667426`): crossed the beam and airlock cleanly into
`sp_a1_wakeup`, saved `player-save-1797610702632`, and continued through P2-02
into `sp_a2_intro` with zero errors.

## P2-04 · Wheatley suspended or visible through walls · Verified (clean candidate)

Ted's original `player-save-1797127276224` captures a suspended sphere.
The replay after the carry fix reduced the distance to the hold target
from 86.21 units to zero. Ted crossed the beam. Verified on the clean
stock-`dlmalloc` candidate (`manual-solo-1797610703046`, saved
`player-save-1797610726804`): idle pause near the beam, turning and walking
keep Wheatley held cleanly with zero errors. Check occlusion through walls
visually during Ted's next live session.

## Full 62-map single-player campaign verification (December 18, 2026)

All **62 / 62 unique single-player campaign maps** (`sp_a1_intro1` through
`sp_a4_finale4`, Chapters 1–9) passed full speedrun demo playback on the clean
stock-`dlmalloc` candidate (`PORTAL2_CANDIDATE=1`) with **zero JS/WebGL/WASM
errors** and **zero stalls** (`219,906` ticks replayed, `225,243` frames
rendered, `60/62` maps with `0` audio resyncs).

Root-caused and fixed in `scripts/wasm-headers.py` (and CDP stall diagnostics in
`scripts/chrome-check.mjs`):
- **WASM NULL-page particle DefList UAF** (`particles/particles.cpp`,
  `game/client/particles_new.cpp`, `public/tier1/utlobjectreference.h`):
  missing particle defs (`"portal_success"`, `"portal_badsurface"`,
  `"portal_close"` without `"error"` fallback) caused `LinkIntoDefList()` to
  write through `NULL + 100` in writable WASM linear memory while
  `UnlinkFromDefList()` skipped `m_pDef == NULL`, leaving freed
  `CNewParticleEffect` pointers dangling and corrupting reused heap blocks
  (shaders, `RecvTable`s, brush decals). Fixed null guards, DefList cast
  guards, `CUtlReference` copy ctor, and `CParticleSystemMgr`/shader context
  initialization.
- **Paint blobulator worker deadlock** (`common/blobulator/implicit/impdefines.h`,
  `vstdlib/jobthread.cpp`): forced single-job synchronous blobulator mode and
  `nThreads = 0` in `CThreadPool::Start()` under `__EMSCRIPTEN__` so paint
  streams (e.g. `sp_a4_finale4`) never deadlock in `CThread::WaitForCreateComplete`.
- **Brush batch limits** (`engine/brushbatchrender.cpp`): widened inline brush
  model buffer (`[5]` → `[16]`) and `tmpMesh`/`tmpBatch` (`[128]` → `[2048]`)
  for large submodels (`sp_a3_00` 956 faces, `sp_a4_speed_tb_catch` 306 faces).
- **Demo pause-burst lookahead stall** (`engine/cl_demo.cpp`): eliminated
  `O(N^3)` blowup in `CDemoPlayer::ParseAheadForInterval` on long pause bursts
  (e.g. `solo-037` `sp_a2_bts3`, 7,926 packets at tick 1688) by clearing
  `m_DestCmdInfo` on start/stop, reusing already-parsed lookahead, and
  deduplicating same-tick entries in place.

Run `npm run check:campaign` for an offline check of the recorded saves.
The route table distinguishes Ted's play, automated replays and the
diagnostic run. Never count the diagnostic leg as release proof.
