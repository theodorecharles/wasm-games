# Crysis in Chrome

This is a single-player CryEngine 2 browser preview. The engine starts the original game DLL, runs the Island mission, and issues draw commands through XRenderD3D9. The browser supplies filesystem access, input, threads, and a DX9 compatibility layer backed by WebGL 2. The older standalone scene viewer is retired. The [test record](PROOF.md) tracks what remains unverified.

## Starting the game


If a release changes while the launcher is open, reload it. In Windows 96 Steam, choose **Update** for Crysis if offered, then reopen the game. The packaged launcher checks the build before starting and the game worker checks again before opening the profile. You can keep your existing saves and folder link.

### Menu and HUD preview

Choose **Update** in Steam if Crysis is already installed. The browser launcher now defaults to **Crysis main menu**. Press **Play**, then choose **Single Player**. Under **Mission** you can also go straight to Island, the last checkpoint, the F5 save or a Village walk.

- Linking a folder checks the level and terrain archives for all 11 campaign missions. You can still play the installed missions if the launcher flags a missing archive. Repair the PC installation and reopen Crysis to refresh the file list. Checkpoints and saved games remain in the browser.
- **Start Island · Normal** starts the campaign through the game’s menu controller. **Skip intro**, Space or Esc skips the video. When the loading screen prompts you, press a key or click to continue.
- Esc opens the game’s pause menu in the campaign, including direct Island and saved-game launches. **Saves & settings** opens the browser controls. A Village walk keeps the browser pause menu and uses a temporary profile.
- In the original pause menu, **Restart** requests the opening save for the current mission. If that save is missing, the mission stays paused. **Return** leaves the mission for the Crysis main menu. Save before leaving to keep your progress.
- In **Options**, use the original controls for mouse sensitivity, mouse inversion, difficulty, HUD colors, crosshair, subtitles and the music, dialogue and effects levels. The browser volume slider still controls the complete mix. The renderer stays at 1280 × 720.
- For keyboard or mouse changes, select an action, press the new key or button, then apply the change. Esc cancels capture. K and left Ctrl share one CryInput binding. The browser reserves F5 and F9 for saves. Keyboard changes also affect the controller’s optional keyboard layout.
- Use either controller stick or the D-pad to move the menu cursor, A to select or drag and B to go back. A or Start continues from the level prompt. Select **Controls** in the launcher to change the controller layout. Chrome remembers the choice.
- **Original Crysis** is the default for controllers with a standard browser mapping. Use X to interact, A to jump, LB to sprint and the left stick button to crouch. Hold LT and move the right stick for the suit wheel. Press D-pad down for equipment. Tap Start to open the map or hold it for night vision. In the map or equipment screen, move with the right stick, select with A and close with B. Tap Back to pause, hold Back for objectives or press Start during a skippable cutscene. Back or Start resumes from pause.
- Gamepad Setup in the original Options menu controls sensitivity, invert view and force feedback. Vibration requires a compatible browser and controller. The **Keyboard and mouse** layout keeps the previous controls, including Start for pause. It is the fallback when Chrome reports a nonstandard mapping.
- Use the game’s save list for named saves. Names accept 1 to 48 letters A–Z or a–z, digits, underscores and hyphens. These saves are separate from the F5 slot and automatic checkpoints. Select a save to see the thumbnail recorded by the engine, when available.
- F9 restores the F5 slot. **Load last checkpoint** selects the newest automatic checkpoint. Both actions and named saves can switch missions. After death, recovery stays in the current mission and prefers the last save you made or loaded there. If that slot is unavailable, recovery looks for the newest save in the same mission.
- In Chrome, only one campaign tab at a time can use this profile. A Village walk uses a temporary profile. If a write fails during play or exit, keep the tab open, free space and select **Retry save**. Closing the tab discards pending writes. Clearing site data deletes your existing saves.
- **Original HUD** is on by default. Press M to open the map, hold Tab for objectives, scroll to zoom and drag with the right mouse button to pan. Hold the middle mouse button and move for the suit wheel. Press C for equipment. Clear **Original HUD** before starting to use the basic status display.
- **Subtitles** and **Show player status** are independent. With the original HUD enabled, CryEngine uses the installed subtitle movie. If it cannot load that movie, the engine draws wrapped text. The browser only supplies basic status when you choose that display or an original component fails to load.
- The game supplies the menu, loading screen, map and HUD files through the linked installation. The browser handles folder access, fullscreen, audio preferences, save recovery and exit. **Exit to launcher** closes the session.

This preview has build and deployment evidence only for the new interface. Desktop video modes, online services, mod management and profile management have limited or no support. Physical controller behavior and vibration still need verification. The English menu background and introduction have no video subtitle track. See the [open checks](PROOF.md#release-checks).

## Build locally

Run commands in `crysis-wasm`. Supply the original `Code` directory with `Solutions/UnifiedCrysis.sln` and the installed PC game's `Game` directory. The current test installation is GOG 84418. The source and game files stay outside the repository.

```sh
export CRYENGINE_CODE="$HOME/wasm-game-data/crysis-source/SDK/CryENGINE2/Main/Code"
export CRYSIS_GAME="$HOME/wasm-game-data/crysis/Game"
bash scripts/build.sh
bash scripts/test.sh
python3 scripts/serve.py
```

- Use Python 3, Node, Git, curl, bsdtar, Bison, Flex, Emscripten 4.0.9 and the sibling `wasm-game-framework` checkout with `dist/wasm-game-framework.js` (tested with 0.9.6). An activated SDK on PATH works. The scripts also detect the existing private SDK in `.work/sdk`.
- The UI build uses Cargo and the Rust `wasm32-unknown-unknown` target. `scripts/flash.py` builds a pinned [Ruffle](https://github.com/ruffle-rs/ruffle/tree/ab7d3917478008746ea4371dfa41bd965e1e504c) player with wasm-bindgen, using Java on PATH or a local Linux x86-64 JRE. `scripts/sfd.sh` builds the MPEG-1 and ADX decoders from [FFmpeg](https://ffmpeg.org/download.html) for the worker. The generated modules live in `.work/runtime`. The installed movies, fonts and video remain on the player's machine.
- The dependency scripts check pinned revisions or archive hashes for MojoShader, vkd3d-shader and SPIR-V Headers on first build. Project staging and local compilation use the owner's code. Set `JOBS=6` for a smaller parallel build. The default build optimizes the engine with `-O2`, keeping CryNetwork and CryAISystem at the flags verified during startup. Set `CE_OPT=0` when building and testing a comparison binary.
- Staging applies compatibility edits to the private copy under `.work/Code`. Source originals remain unchanged. The build uses the Win32 release project lists, bundled JPEG decoder, explicit platform adapters, and strict linker symbol checks.
- Open [the local launcher](http://127.0.0.1:28274/) in foreground Chrome. Select **Link Game folder** or drag the installed **Game** folder onto the launch controls. Pick a start mode and click **Play**. **Use folder once** starts the selected mode directly. Initial load includes map, assets, and shader compilation. Allow the mission to finish the aircraft scene and descent. Click the canvas to capture mouse movement. Use W, A, S and D for movement. Hold K to crouch and press Z to go prone. K is an additional binding for the game's Left Ctrl action because Chrome reserves Ctrl+W for closing a tab. Escape releases the pointer and pauses the client and sound. The browser pause menu controls the game's native pause and manual save functions. It also provides volume, engine statistics and fullscreen controls. Volume, subtitles, status display and statistics preferences are stored locally. **Return to launcher** offers a confirmation before closing the client. Unsaved progress is discarded on exit. F5 writes the manual slot. F9 restores it. **Load last checkpoint** uses the game's current profile to select its most recent automatic save. These two slots are independent. After death the game offers a countdown, then tries to restore a save from the current mission as described above. Press Enter during the countdown to load early or Esc to open the pause menu. To continue after restarting Chrome, select **Load manual save** or **Load last checkpoint** before pressing Play or choosing a folder.
- The server binds to loopback and serves an explicit file list. Game archives are mounted read-only from the file picker. A separate IndexedDB mount holds the local profile and checkpoints in the current browser profile and origin. Clearing site data removes those saves.

## Village daylight walk

Select **Village daylight walk** to load the original Village level directly. This is a local scenery test. It uses a temporary in-memory game profile, and NPCs ignore the player. The normal campaign and its saves are separate. The opening scene runs before movement becomes available. This mode selects the installed High shader preset for the level and uses the game's clouds, sky, shadows and time-of-day curves.

Press Esc and open **Village time of day**. **Go to the village gas station** starts the walk inside town. Pick a fixed hour, sunrise, sunset or a 36-second full day, then select **Start**. The time in the corner comes from the running engine. During a timelapse the renderer updates a quarter of the sky each frame. On completion it restores the previous rate. The clock and sky pause when the game pauses.

## Input and display

The internal canvas and renderer default to 1280 × 720. The local test shell uses WASM Game Framework 0.9.6 for 16:9 sizing, pointer capture and controller selection. For standard gamepads the adapter sends raw stick positions, triggers and buttons from the selected controller to CryInput’s original `CXInputDevice`. CryEngine handles the dead zones and look response. The menu cursor uses the framework’s normalized input. The keyboard layout sends keyboard and mouse events through the SDL input queue. A controller can be disabled in the launcher. The launcher keeps a read-only directory handle in a separate IndexedDB database when you link a folder. Chrome may ask for access again after a reload or restart. The launcher reads files on demand without storing a second copy. **Forget link** removes this reference and leaves the local profile, saves and original game files intact. The one-time picker also works without saved folder support. This test shell has no public package.

CryEngine draws in-game subtitles through its own 3DEngine path. The browser reads the objective, tracked waypoint, health, energy and time submerged from the game's HUD and player state. The browser implementation of `IFlashPlayer` loads selected SWF files through CryPak and draws them on a transparent WebGL canvas. The game controls the movies, localization and visibility. When a movie fails, the browser can show basic player status. Native Scaleform libraries are absent from the WebAssembly build.

## Campaign video

The browser reads the original menu background, intro and two aircraft carrier monitor clips from `Game/Localized/Video`. The aircraft carrier console and the research dome screen each have their own decoder state. The renderer uses the texture coordinates selected by CryEngine. The Fleet clip includes stereo audio. The research dome clip is silent. The original effects volume and browser volume both apply to movie sound. A missing or unreadable intro lets the engine continue to Island.

The player uses timestamps from the video when present and the average picture rate for missing timestamps. It can convert decoded frames to canvas pixels when the browser cannot create a `VideoFrame`. The clips remain local, including during Steam installation. Visual playback and audio timing in this release still need verification.

## Audio

The build indexes the stored FSB banks in `Sounds.pak` and dialogue in `Localized/English.pak`. Rerun `bash scripts/audio.sh` with the SDK active if the installation changes. The score uses the engine's music system, built against libogg 1.3.5 and libvorbis 1.3.7. The first build checks both archives by SHA-256. The MPEG decoder is built from the existing dr_mp3 header in the adjacent LithTech project. The index contains file offsets and event metadata. The audio worker reads sample bytes from the selected game files on demand. It does not install a second copy of the sound banks. The mixer caches up to 96 MiB of recent decoded samples in addition to active sources.

The browser applies the game's voice presets from the local event data, with Web Audio approximations for EQ, filtering, dynamics, distortion and flanging. CrySoundSystem reads the installed room presets and blends them as the listener moves. For spatial events the browser uses the authored reverb send, separate obstruction values for direct sound and reflections, and a shared Web Audio effect for early reflections and decay. Music, screen-space voices and video stay outside that effect. The browser response approximates the original desktop effects and still needs a listening pass.

Run `node test/audio.mjs --all` after the build for the complete sample decode check. The regular test suite checks the decoder and event routing on a smaller set. In foreground QA only, recordings also include the game mix through a Web Audio recording destination. No microphone or desktop audio is requested.

## Verify

`bash scripts/test.sh --cache` also audits the retail DX9 shader cache. This takes longer and uses about 310 MiB for a temporary input stream. The quick test includes an intentional malformed shader to check failure handling. To investigate a captured compiler problem, run `node test/replay-shader.mjs` with individual private shader case JSON paths.

The local recording checks use FFmpeg and FFprobe. For a 720p walk or timelapse, run `node test/village.mjs <recording.json>` on a local capture. To compare sky rendering, use `node test/village-sky.mjs <baseline.jpg> <current.jpg>` with the same 11 AM view beside the excavator. The camera is at approximately (1214.65, 1532.37, 105.67) looking along (−0.469, −0.833, 0.294). The test checks contrast and color across the sky above the excavator. Inspect the whole frame for visual problems as well.

The foreground harness uses the shared browser lock and a dedicated Chrome profile. Follow the computer's browser coordination instructions for every interaction. Local QA runs contain copyrighted material and stay under the ignored `.work` directory. Never copy private game packages, staged vendor source, shader captures, browser profiles, or private runtime binaries into the tracked tree or public launcher.
