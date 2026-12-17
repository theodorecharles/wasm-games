# Half-Life campaigns in Chrome

Select a game in the launcher or open the local site with one of these query strings.

| Game | Query | Standalone maps checked | Other checks |
| --- | --- | ---: | --- |
| [Half-Life](#half-life) | `?game=half-life` | 105 | Entered the 106th map through a level transition and completed Uplink |
| [Blue Shift](#blue-shift) | `?game=blue-shift` | 37 | Completed the campaign through the credits and return to the menu |
| [Opposing Force](#opposing-force) | `?game=opposing-force` | 43 | Reached the crash-site radio and completed a separate walk into the Boot Camp yard |

Click **Play** and use **New Game** in the original menu. Escape skips the optional intro or opens the pause menu during play. Hold Ctrl to crouch. F6 replaces the current quicksave and F7 reloads it. Saves are separate for each campaign and belong to the current browser profile and site.

The December 16–17, 2026 Chrome checks on Linux covered the playable sections below and individual map loads, saves and restores. The latest engine passed all 185 standalone map checks. The transition into the remaining map was tested separately on an earlier build. These results leave much of the continuous story progression and late-game combat untested.

The December 17 launcher check kept all three campaigns installed alongside Half-Life 2, both episodes and Lost Coast in one browser profile. With Half-Life already installed, each expansion verified and copied 271.2 MiB locally. Blue Shift transferred another 180 MiB and Opposing Force transferred 139 MiB. These transfers include the engine and game data. Each game still requires its full installed size.

All three campaigns opened their first map at 1920×1080 with audio. In each one, press F6, close Chrome promptly, reopen the same profile and press F7 during play. Verify the map, position, inventory and preview image. Removing one installation should leave the others playable.

The browser now starts persisting a save and its preview when the game closes the files. Previously a successful save could disappear if the tab closed during the 750 ms delay used for ordinary writes. The regression check reproduced this loss in Uplink. With the fix, all three games restored a quicksave after closing the tab about 235 ms after pressing F6. Storage speed varies, so wait for the save to finish before exiting.

### Large save folders

With more than 135 slots in Blue Shift, Chrome could spend over two seconds syncing while the player was in combat. The campaigns now read the IndexedDB timestamp index in a worker. Emscripten still handles the files and the write transactions. If workers are unavailable the original scan runs on the main thread.

To reproduce, use a disposable profile with a large save folder, load `ba_yard4` and fight at the loading dock. Record six new saves while capturing gameplay. After each save, wait 250 ms and check both the archive and the preview in browser storage. On the test laptop, none of the six pairs had reached storage at this check before the change. All six did after it. The median sync time in those runs fell from 483 to 39 ms. These times vary with the browser and hardware.

Restart Chrome and compare each restored file with the saved bytes. Repeat with three F6 saves and check the current and two previous slots. Also try the fallback with workers unavailable. Run `node scripts/test-save-index.mjs` for the index and fallback checks without a browser.

### Impact marks and level changes

In Blue Shift, shoot a supply crate in `ba_yard5`, save and reload. The marks should stay on the intact crate. Break it, save again and repeat. The marks on the broken crate should disappear, while marks on nearby walls should remain.

An older save tried to attach three marks to a dropped weapon after the engine reused the crate's slot. The engine now checks the surface when saving and restoring. In the regression run all nine valid marks survived. Run `npm run test:save-decals` for the surface checks.

From `ba_yard4a`, travel into `ba_yard5` for the first time, return and save. Reload and check position, health and ammunition. A first visit should not report missing save data for an unvisited map. A missing save selected explicitly should still report an error.

### Ammunition on shelves

Some pickup boxes overlap a wall or the shelf above them. Gravity used to move the ammo downward every frame, even through a solid floor. The engine now checks the bottom center of the pickup when that overlap blocks a straight drop. Its full pickup area stays active.

Check the shotgun shells in `c2a2d`, the shelves in `c3a2c` and `c3a2d`, the handgun magazines in `ba_power1` and the rocket in `of6a3`. Start each map, wait, save and reload. Repeat with a save made before the fix. Check all ten affected pickups, including the .357 box that could land on a lower shelf.

Loading a save only moves an existing, stationary pickup with a unique matching placement and a solid floor between its saved position and the original one. Collect one item and reload again to check that it stays gone. Run `npm run test:campaign-ammo` for the collision, restore and exclusion cases.

The December 17 regression pass compared two saves from each of the 185 standalone maps. One save came before quickload and the other just after. All 563 ammo placements matched, including the class correction in `c2a4f`. The ten sinking pickups also returned to their intended surfaces in saves from the previous build.

### Mouse capture after a pause

Press Pause twice while holding a weapon to resume with the pointer unlocked. Click inside the game view. The mouse should turn the camera and the ammunition count should stay the same. Click again to fire. Check that Escape and **Resume Game** still work.

In Uplink, the first click used to throw a grenade at the player's feet. With ten grenades equipped, the capture click now leaves ten and a deliberate throw leaves nine. A right-click to regain control also leaves the shotgun at eight shells. The next right-click fires both barrels and leaves six. Repeat the capture check after loading a save in each expansion.

## Half-Life

- On Medium, ride the Black Mesa tram from `c0a0` through `c0a0e`. Walk into Anomalous Materials, quicksave near reception, exit Chrome and load the save again. Check the view and movement.
- In Blast Pit, enter `c1a4e` through the tunnel from `c1a4d` and restore a save in the fan chamber. This map has no standalone player start. The separate transition check used invulnerability and equipment grants to reach the tunnel.
- Start Uplink from the menu and wait for the fade. Walk to the control room and check the opening checkpoint. Quickload, change maps and restart the browser. Loading a saved game must preserve the existing checkpoint. Disabling autosave should suppress creation of a new one.

The 106 maps comprise 96 campaign maps, seven training maps and three Uplink maps. The browser adapter corrects a pickup class in `c2a4f`. The engine runs the map configuration on entry and restore, including when the preceding script ends without a newline.

### Uplink

On December 17, 2026, a Chrome playthrough on Medium reached the two ending messages and returned to the menu automatically. It started in **New Game** and used normal damage, mouse and keyboard input, pauses, saved games, retries and browser restarts. Position readings and map geometry guided the route. The run used no map skips, invulnerability, teleports or item grants.

1. Take the control room elevator from `hldemo1` to `hldemo2`. Get through the steam pipes, warehouse and container yard.
2. Reach `hldemo3`, align the dish and transmit the signal. Return through the sewers to `hldemo2`. Check the freight yard fight and the opening of Hangar 16.
3. Return to the security booth, get past the damaged door and take the elevator back to `hldemo1`. Verify that the Lambda door accepts the authorization after both map changes. Check the health and suit chargers.
4. Pass the collapsing consoles, crouch through the red duct and climb the fallen vent. Save before dropping through the grate. Reload in a fresh browser session and watch the Gargantua sequence through the fade. The final evaluation should show **Uplink Completed** and **Require Further Data** before mouse control returns to the menu.

## Blue Shift

Start on Medium, ride the tram through `ba_tram1` to `ba_tram3` and reach the security offices. In `ba_security2`, open the locker, take the helmet and vest, save and reload. Check the suit display for 100 armor. The dedicated Blue Shift modules also restored an earlier Insecurity quicksave after a launcher update. The position and viewing angle matched. Holding Ctrl lowered the view 34 units and releasing it returned the view to standing height.

Some saves made with the base Half-Life module were missing both locker items. On load, the Blue Shift server now restores the two pickups in the original locker if both are absent and neither pickup has activated its relay. It leaves the pistol, inventory and exit logic alone. A partly collected locker should keep its remaining item. An already collected locker must stay empty.

To check the repair, load an affected campaign save and pick up both items, then quit and reopen the browser. Confirm 100 armor and an empty locker. Visit the armory for the pistol, collect three spare magazines at the firing range and return to the guard. The gate should open into `ba_maint`. The test run reached maintenance with 100 health, 100 armor and 17/51 rounds. Run `npm run test:bshift-locker` for the pickup and relay combinations, other maps and failed spawns.

### Duty Calls

1. Restore maintenance power, cross the bridge and ride the elevator. Let the accident finish. Check that `ba_canal1` loads with the pistol and armor intact.
2. Pick up the crowbar, operate the valve, clear the duct and use the moving platform. Continue to `ba_canal1b`. Use both levers, jump between the suspended loads and climb the ladder.
3. Continue to `ba_canal2`. Turn the valve on the upper walkway and the one on the lower walkway. Save, close Chrome and reload. Take the shotgun at the end of the lower corridor, return to the ladder and cross the upper walkway. Both jets should stay off. In the test run, health and armor stayed at 42 and 43 across both crossings. The first aid station then raised health to 82.

4. Continue through the lift and pipe to `ba_canal3`. Swim under the grate, turn the wheel and climb out as the water rises. Cross the broken bridge by pipe, clear the steam and turn on the generator. Restore a save and take the powered lift back to `ba_canal2`.
5. Push the explosive crate into the channel. After the blast, take the lift down, swim through the gap in the center of the mixer and climb the ladder. Walk along the rim to reach `ba_yard1`. Check for the Captive Freight title.

### Captive Freight

1. Climb to the surface and open the road tunnel. Collect the revolver, vest and helmet beside the truck. Open the rear hatch and crouch-jump into the back for health and shells.
2. Shoot the padlock, hold Use on the valve and save above the ladder. Climb down until the ladder breaks. The transition into `ba_yard2` should leave health unchanged.
3. Repeat the drop from the save. The thin layer of water can fall between the movement sample and the final step onto the floor. The Blue Shift server checks for water at the final foot position before applying fall damage. A fall onto the dry lift in `ba_canal2` should still cost health. Run `npm run test:bshift-landing` for the standing and crouched cases.

4. Continue through the tunnels, open the steam valve and cross the electrical hazard. Check the flashlight in the duct in `ba_yard3b`. Toggle it on, off and on from the same position. The nearby wall lights up strongly, but the long duct remains dark.
5. Move the crate into position, enter the vent and drop into the maintenance area. Pick up the supplies and listen to the scientist. In the basement, keep left to clear the push bar on the open door.
6. Save in the stairwell and check the upper floors separately. From first-floor storage, go outside and clear the soldiers around the loading dock. Approach the broken window, climb the crates, barrel and tires and crouch through the opening. Continue through the offices to `ba_yard4a`.
7. Check the first boxcar and listen to the captive. Continue to `ba_yard5`. Shoot the wooden chocks to free the cable spools and enter the next boxcar. Check the second captive's dialogue, then approach the mounted gun. The freight gate should open and soldiers should rush through it.
8. Follow the tracks to the yard and crouch-jump into the truck for the rocket launcher. Aim at the tank turret. Save after destroying it, reopen the game and verify that it is still burning. Collect the health kits near the tank and on the flatbed. The test run recovered from 15 to 100 health.
9. Clear the yard and operate the turntable controls. From the cab, start the engine and save before it stops. Reload in a fresh browser session. The engine should complete its trip and stop at the same spot as an uninterrupted ride.
10. Find Rosenberg and let him finish talking. Save when he offers a boost. Reload, crouch-jump onto him, climb out and clear the route. Return to the boxcar and bring him to the warehouse. He should climb the stairs on his own.
11. Clear the offices and press **Use** on Rosenberg to get him moving again. Check behind you at corners. Open the third-floor stairwell door, enter the stairwell and defeat the soldiers. Some can run down several flights. Once the last one falls, Rosenberg should start down the stairs. Reload while he is running and make sure he reaches the basement.
12. Open the exit at the bottom and step out of his path. Listen to his line, press **Use** again and walk down the hallway. Both characters should arrive in `ba_yard3`.
13. Break the two barriers concealing the elevator, let Rosenberg enter, then crouch through the opening and press the inside button. Save during the ride. Reload and verify that the elevator opens into `ba_teleport1` with both characters present.
14. Bring Rosenberg through the damaged door. If he waits in the hallway, go back and press **Use** on him. Make room for him to use the hand scanner. Go through the security door, use the first aid station and meet Walter. Follow Rosenberg into the teleporter room.
15. Let the scientists run the startup sequence. Save while Rosenberg explains the equipment, reload and check that his voice resumes at the right point. Watch for the two illuminated power controls, the arcs above the platform and the open portal. Enter the portal before it fades. Check for *Focal Point* and verify that health, armor and weapons carry over to `ba_xen1`.

### Focal Point

1. Follow the rocks to the high path and break through the web. Reach the healing pool, save while health is rising and reopen the game. Healing should resume. At the pool, the test run went from 14 health to 100 across a restart.
2. Save on a moving rock and continue the crossing after a reload. Take the east route and clear the three Vortigaunts. At the second flyby, jump into the hidden cave before the rock breaks. Check the ammunition before and after taking the supplies, then use the portal to get back.
3. Cross the fallen spire and shoot through the floor. Swim through the tunnel, take the launch pad and climb beside the waterfalls. Jump during the last launch to reach the high tunnel into `ba_xen5`.
4. Test the console with the lid closed. Neither dial should move. Switch on the generator, stand a little left of center and align the left dial. Save here. Aim directly at the right knob and hold **Use**. Only the right needle should move. Repeat from the opposite side with the left knob. When both lights are green, confirm that the console reports alignment and the ambush starts.

The original controls sit behind and below the visible knobs. From an angle, holding **Use** on one could turn the other. In the single-player web build a direct hit on an exposed knob now selects the corresponding control. The same save and a 782 ms press turned the wrong needle by 31 degrees before the fix and the correct one by 31 degrees afterward. Run `npm run test:bshift-tuner` to check both directions and the fallback to normal object selection.

5. Follow the ridge, open the supply case, crouch-jump over the rocks and find the next healing pool. Clear the path to `ba_xen6`. Save before jumping into the green portal.
6. Enter the portal before the countdown ends. Compare health, armor, weapons and ammunition in `ba_teleport2` against the Xen save. Repeat once without entering the portal to check the failure screen and automatic reload.
7. Give Rosenberg a clear path to the scanner. Save and reload partway through his briefing and check that the dialogue resumes. Use the first aid station and ride the elevator into `ba_power1`. Check inventory again after the map change.

### Power Struggle

1. Open the lower access door, get past the bullsquid and collect both pieces of armor. Ride the small lift, follow the passage and double back. Watch the soldiers cut through the door.
2. Clear the room and shine the flashlight on the left end of the supply cases. There should be two pistol magazines and two larger ammunition boxes. Approach from the left, save after the first magazine and reload. The reserve rose from 183 to 200 to 217 in the test run. Only the two larger boxes remained after picking up both magazines.
3. Crouch-jump onto the crates near the tank for the medkit. Clear the corridor, use the wall charger and cross the lower bridge. Watch for the soldier above. After taking damage, use the soda machine on the far side and collect the can. One can restored one health point.
4. Save halfway up the ladder. Close the browser, resume the save and check the view before climbing the rest of the way. Take the tunnel to `ba_power2`. Health, armor, reserve ammo and loaded weapons should survive the crossing.
5. Try the detonator with the cable broken. It should spark and leave the door shut. Break the crates around the barrel, pull it out of the corner and push it between the two scorched wire ends. Save and reload before using the plunger again. The door should blow open. Crouch through the breach and check the Vortigaunt ambush on the other side.
6. Take the ladder to the coolant pump controls. Save during the lift descent and confirm the platform completes its trip on reload. Check the lower airlock while the basin is full. Turn the pump wheel upstairs and reload a save during drainage. Both gauges should show **EMPTY** once the lower door opens.
7. Move two barrels into the gap beneath the broken bridge. Go back upstairs and refill the basin. After the bridge fight, jump onto the first barrel and save. Load the save, jump to the second barrel, then to the other side. Check that both barrels still float and that a missed jump into the coolant causes damage.
8. Follow the corridors past the storage room and the stairwell. Climb down to the generator controls. Turn on Unit 1 and reload. Only the first lever should be engaged. Start Unit 2 and save while both generators spin up. After restoring, wait for the auxiliary power panel to turn green.
9. Return over the barrels. Check health and inventory after the map changes. Raise the catwalk, save while it is moving, then reload. It should finish rising and let you cross to the upper floor.
10. Clear the hall and listen to the injured guard. Walk into the gate when he finishes. Push the yellow cell through the opening. The metal ends of the tray block a straight approach. Push the cell into the tray from the side and press the button on the wall.
11. Save with the shutter closed and the red light on. Let the cycle finish, then reload that save. Each run should produce one green cell and a green light. Get close, aim at the cell, hold **Use** and walk backward to pull it free.
12. Take it back through the gate and push it sideways into the second tray. Press the button and check for **Payload Accepted**. Use the hand scanner in the hall on the way back. Save in the moving elevator, restart and verify that Rosenberg meets you in `ba_teleport2`. Compare health, armor and ammunition with the earlier save.

### A Leap of Faith and the ending

1. Follow Rosenberg to the teleporter room. Climb the ladder at the far end and cross the upper walkway. Go down the short ladder into the control booth. Look back through the window and watch him reach the console.
2. Wait for the main power cover to open. Use the switch, then return up the short ladder to the pressure gauge. Wait for the warning and hold **Use** on the wheel until the needle enters the green zone. Return to the booth.
3. Watch the charge cycle and release the damping locks when prompted. Save and restart after Walter crosses. Check that only Simmons and Rosenberg remain. Repeat for Simmons and Rosenberg. Each crossing should start the next charge cycle exactly once.
4. Watch for soldiers above the booth. Open the portal a fourth time and get to it before the charge runs out. The successful route used the short ladder, the upper walkway and the far ladder. A missed attempt reloaded the last save. On success, `ba_outro` starts without the player's weapons.
5. Watch for the yard, the fall, the view through the grate and the return to the vehicle. Save during the second visit to the yard. Reload and wait through the fade, closing status message and credits. Listen for the music and verify the game returns to the menu by itself.

The test started on Medium and used normal movement and combat, with manual saves, pauses, retries, browser restarts and launcher updates along the way. Map geometry and read-only position reports guided movement. The player reached the ending with four health. Individual map loads, regression fixtures and alternate routes are separate checks.

## Opposing Force

Start on Medium and wait for the Osprey sequence to finish. Leave the medical ward in `of1a1`, collect the powered combat vest and reload a save. Check that the green HUD stays active. For a separate training check, choose **Hazard Course**. In `ofboot0` the instructor controls the first minute. Once released, walk down the stairs into `ofboot1`, save and restore in the yard.

The story run continued through the crash-site radio. It used normal damage and several attempts. To repeat the main checks, follow these steps.

1. Use the guard near the scanner to get him to follow. Save before he reaches the panel. After a reload, check that he opens the door. Pick up the pipe wrench, duck under the green beam, jump past the purple beam and break the mirror. The laser room should power down.
2. Check that the wrench and health survive the change to `of1a2`. Take the lower ledges under the broken walkway, collect the knife and cross the next gap. Follow the vent to the crash site.
3. Enter the generator through the vents. Time the crossings through the arcs. Save as the cutoff switch moves and try again after a restart. The switch should finish rotating, the electrical damage should stop and the gate should unlock. Both runs left 24 health. The Desert Eagle held seven rounds when picked up.
4. Go back through the tunnel and check the two alien spawns, one on each side. After the fight, return to the wreck and collect both medkits and the battery. Use the radio under the canopy. Wait at least 21 seconds and press Use again. The first message lasts about 18.5 seconds and the second about 4.7 seconds. Both matched the installed audio in the Chrome recording.

The tunnel at the start of `of5a3` is completely dark. Press **F** with the vest equipped to use night vision. Test a quickload with it on. The tunnel should remain visible and battery charge should continue falling. A direct map load skips the vest pickup. The isolated test supplied a vest through the console to check night vision and reload behavior.

The adapter fixes the missing sound extension in `of6a5`. Across the three games, [the compatibility table](src/campaign-files.js) supplies substitutes for nine absent sound references. Each substitution uses a sample already in the mounted data and only applies when the named original is missing. Configuration, sound and entity corrections are temporary. The source archives remain unchanged.

## Rendering

The drawable follows the window and display density. Extra scaling preserves aspect ratio, allows up to 3× density and limits the added pixels to a 3840 × 2160 frame. Existing larger 1× windows retain their size. Pause and resume after resizing to check the HUD, cursor and camera direction.

In a stationary eight-second training-room sample with a 120 FPS cap, Chrome averaged 107.58 FPS at 3840 × 2160. The 95th and 99th percentile frame times were 12.39 and 13.86 ms. Both 1080p and 1440p ran near the cap. Moving through a level or loading new assets can change those numbers.

## Prepare a local build

Run from `goldsource-wasm` with Git, Docker, Node.js, npm and Python 3.9 or newer. Install Pillow in the Python environment used for packaging. The check used Node.js 26, Pillow 13 and the sibling `wasm-game-framework` 0.9.6 checkout at `5284c74a039f7854bc791a63dabfe19678a96c7a`. Set `WASM_FRAMEWORK_DIR` to use another checkout of that revision. The native scripts select the required Emscripten images and game module revisions.

```sh
npm ci
GOLDSOURCE_JOBS=8 npm run build
npm test
```

Use a matching local Half-Life installation and a fresh data directory outside the repository. Set `HL_INSTALL` to the folder containing `valve`, `bshift` and `gearbox`. The expansions automatically include the shared `valve` files. For only the base campaign use `--variant half-life`. Omitting all variant flags packages all four games, including Counter-Strike.

```sh
export WASM_GAME_DATA_ROOT="$(mktemp -d)"
python3 scripts/package-owner-data.py "$HL_INSTALL" "$WASM_GAME_DATA_ROOT/goldsource" \
  --variant blue-shift --variant opposing-force
```

Compare the resulting archive, descriptor and icon sizes and SHA-256 values with [the data manifest](web/wasm-game-data.json). Keep the matching data outside the site directory. A different retail revision may produce different hashes. The launcher checks the selected files before mounting them.

For optional Steam art, set `GOLDSOURCE_LIBRARYCACHE` to the local Steam library cache and `GOLDSOURCE_WEB_DIR` to a new directory outside the checkout. Run `npm run build:web` and use that directory as the site root. Keep all artwork, game data, saves, videos and browser profiles outside version control.

## Repeat the map checks

With the framework built, start its static server in a separate terminal using the same data root. It listens on all interfaces, so use an isolated development environment. The default port is 8088.

```sh
framework="${WASM_FRAMEWORK_DIR:-../../wasm-game-framework}"
WASM_GAME_SITE_ROOT="${GOLDSOURCE_WEB_DIR:-$PWD/web}" \
WASM_GAME_SHELL_ROOT="$framework/dist" \
WASM_GAME_DATA_ROOT="$WASM_GAME_DATA_ROOT" \
node "$framework/server/static-server.js"
```

The list command reads the local PK3 and needs no browser. Each test run opens a visible Chrome window with a disposable profile. Run one game at a time. Set `GOLDSOURCE_CHROME` only if Chrome needs a custom executable path.

```sh
export GOLDSOURCE_TEST_URL=http://127.0.0.1:8088/
npm run test:campaign-maps -- --variant half-life --list
proof="$(mktemp -d)"
npm run test:campaign-maps -- --variant half-life --offset 0 --limit 21 --out "$proof/first"
npm run test:campaign-maps -- --variant half-life --maps hldemo1,hldemo2,hldemo3 --out "$proof/uplink"
```

Omit the range and map list to check every standalone map of a variant. Each run needs a fresh output directory under an existing parent outside the checkout. Review `report.json`, per-map logs and both screenshots for each map. The test opens the level, checks coordinates, saves, sends forward input and reloads. Moving platforms and scripted cameras can change the post-load coordinates. Inspect large deltas before attributing them to a save bug. Check the Blast Pit transition separately as described above.
