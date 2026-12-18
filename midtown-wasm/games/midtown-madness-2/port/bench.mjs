import { createFrame } from './frame.mjs';
import { createMotion } from './motion.mjs';
import { decodeTune, decodeWheel } from './driving.mjs';
import { boundsEntries, decodeBound, createBoundsQuery } from './bounds.mjs';
import { vehicleMeshEntries, decodeVehicleAssembly } from './vehiclemesh.mjs';
import { raceEntries, loadRace, racePose } from './races.mjs';
import { buildWalls } from './walls.mjs';
import { createRadar } from './radar.mjs';
import { createChase } from './chase.mjs';
import { createTrial, planTrial, trialKey, roadPose } from './trial.mjs';
import { buildReachability } from './reach.mjs';
import { openProfile } from './profile.mjs';
import { createHud, formatSeconds } from './hud.mjs';
import { installAudio } from './audio-ui.mjs';
import { raceCue } from './sound.mjs';
import { installPaint } from './paint-ui.mjs';
import { loadPov } from './pov.mjs';
import { findPractice } from './placement.mjs';
import { recoverLegacy } from './legacy.mjs';
import { availableRules } from './event-rules.mjs';
import { vehicleCatalog, cityCatalog } from './catalog.mjs';

// Practice and timed runs share the input queue, scene graph and motion
// model. Replays advance from recorded poses and never run the physics.
export async function createVehicleSession({city, surfaces, tune, wheels, bound, walls,
  start, target, guard, chase, radar, telemetry, readGamepad, challenge = null, input = {}, sound = null,
  focused = () => true, pov = null, probe = createBoundsQuery(city, surfaces)}) {
  const motion = await createMotion({tune, wheels, surfaces, pose: racePose(start),
    bound, edges: walls, walls: guard ? walls : null});
  const trial = challenge ? createTrial(motion, challenge) : null;
  let state = motion.snapshot(), previous, body, marker = target, run = trial?.current();
  let lastAudioRun = null;
  function cue(name) {
    if (!name) return;
    try { sound?.cue?.(name); }
    catch { /* An optional cue failure should not silence the engine. */ }
  }
  const held = new Map();
  let inside = false;
  const frame = await createFrame({
    pollGamepad: readGamepad,
    update(time) {
      const seconds = previous === undefined ? 0 : Math.max(0, time - previous) / 1000;
      previous = time;
      if (trial) {
        run = trial.advance(seconds, frame.controls());
        state = run.state;
        marker = run.course.target;
      } else state = motion.advance(seconds, frame.controls());
      if (sound && focused()) {
        cue(raceCue(lastAudioRun, run));
        // SDL's original translation maps KeyH to OpenMM2 event code 35.
        if (!run?.countdown) {
          try {
            sound.update({speed: state.speed, ...frame.controls(),
              reverse: !run?.replay && state.reverse, horn: !run?.replay && frame.isHeld(35)});
          } catch { sound.dispose(); sound = null; }
        }
      }
      lastAudioRun = run;
      frame.setPose(state.pose);
      body = probe(frame, bound, state.pose[10] + 1);
    },
    draw() {
      const visible = chase.draw(state.pose, state.wheelAngle, state.signedDistance, {
        pan: frame.controls().camPan, target: trial ? marker : null, radius: run?.radius, ghost: run?.ghost,
        pov: inside ? pov : null,
      });
      // A long body can ride above the road at a concave transition.
      // Anchor navigation to the wheel support deck, leaving the chassis
      // pose intact for the camera, footprint, saves and recorded replays.
      const mapPose = run?.replay ? state.pose : roadPose(state);
      radar.draw(mapPose, body.footprint, marker, run);
      const distance = marker ? Math.hypot(marker.x - state.pose[9], marker.z - state.pose[11]) : null;
      telemetry({state, distance, body, visible, status: chase.status, controls: frame.controls(), run});
    },
  }, input);
  function key(code, down, source = 'keyboard') {
    const sources = held.get(code) ?? new Set();
    if (sources.has(source) === down) return;
    if (down) sources.add(source);
    else sources.delete(source);
    if (held.has(code) !== !!sources.size && !frame.key(code, down)) return;
    if (sources.size) held.set(code, sources);
    else held.delete(code);
  }
  function suspend(result = false) {
    held.clear();
    frame.clearInput();
    previous = undefined;
    sound?.pause();
    // Stop the motor first so the result cue can finish during debrief.
    if (result && !run?.replay) {
      if (run?.course.finished) cue('lastwaypoint');
      else if (run?.expired) cue('youlose');
    }
  }
  return {
    key, step: frame.step, suspend, trial,
    hasPov: !!pov,
    switchView() {
      if (pov) inside = !inside;
      return inside;
    },
    shift() {
      const changed = motion.shift();
      if (changed && !run?.replay && focused()) cue('shift');
      return changed;
    },
    mark(point) { marker = point; },
    reset() {
      suspend();
      lastAudioRun = null;
      if (trial) run = trial.reset();
      else state = motion.reset();
    },
    dispose() { suspend(); chase.dispose(); sound?.dispose(); },
  };
}

const keys = new Set(['KeyW', 'KeyA', 'KeyS', 'KeyD', 'KeyQ', 'KeyE', 'KeyH', 'Space',
  'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight']);

export function installBench(document, host) {
  const byId = name => document.querySelector('#' + name);
  const panel = byId('bench');
  const win = document.defaultView;
  const race = byId('event'), model = byId('vehicle'), point = byId('startPoint'), mark = byId('marker');
  const start = byId('startTest'), reset = byId('resetTest'), pause = byId('pauseTest');
  const gear = byId('gear'), stop = byId('stopTest'), guard = byId('guard');
  const message = byId('feedback'), output = byId('telemetry'), view = byId('views');
  const perspective = byId('perspective'), status = byId('viewStatus'), map = byId('local');
  const timed = byId('timed'), watch = byId('watch'), save = byId('saveRun'), resume = byId('resumeRun');
  const preset = byId('preset'), presetNote = byId('presetNote'), resumePreset = byId('resumePreset');
  const laps = byId('laps'), ghost = byId('showGhost'), zone = byId('deadZone'), quality = byId('resolution');
  const storage = byId('storage'), bestLabel = byId('record'), courseLabel = byId('gates');
  const hud = createHud(byId('challengeHud'));
  const camera = byId('cameraView');
  const recovery = byId('recovery');
  let proposal = null;
  function clearRecovery() {
    proposal = null;
    recovery.hidden = true;
    byId('recoveryMessage').textContent = '';
  }
  const audio = installAudio(document);
  const paint = installPaint(document);
  const choosePaint = () => {
    const name = model.value;
    const info = data.vehicles.get(name);
    const card = byId('carInfo');
    card.hidden = !info;
    card.textContent = info ? info.description + ' · ' + info.horsepower + ' hp · Listed colours ' +
      info.colors.join(', ') : '';
    return paint.configure(name, () => data.core.read(data.meshes.get(name)));
  };
  let data, session, active = false, pending = 0, selection = 0, prepared;
  let profile, slot, presetSlot, planned, lastRun, completed = false, ranking = 0;
  let choices = [];
  const touches = new Map();
  let launchKeys = null;
  function dropLaunchKeys() { launchKeys = null; }
  const modified = event => event.altKey || event.ctrlKey || event.metaKey || event.isComposing;
  // Preparation can outlast the first keydown. Own only the deliberate
  // focus on this setup section, never its form fields or other windows.
  panel.tabIndex = -1;
  panel.addEventListener('keydown', event => {
    if (!launchKeys || event.target !== panel || !keys.has(event.code) || modified(event)) return;
    event.preventDefault();
    if (!event.repeat) launchKeys.add(event.code);
  });
  panel.addEventListener('keyup', event => {
    if (event.target === panel) launchKeys?.delete(event.code);
  });
  panel.addEventListener('blur', dropLaunchKeys);
  function option(menu, value, text) {
    const item = document.createElement('option');
    item.value = String(value);
    item.textContent = text;
    menu.append(item);
  }
  function feedback(text) { message.textContent = text; }
  const rules = () => choices.find(item => item.skill === preset.value);
  function lapCount() { return rules()?.laps ?? (planned?.mode === 'circuit' ? Number(laps.value) : 1); }
  function showRules() {
    const rule = rules();
    byId('presetControl').hidden = !choices.length;
    byId('lapsControl').hidden = planned?.mode !== 'circuit' || !!rule;
    timed.textContent = rule ? 'Start ' + rule.title : 'Start time trial';
    presetNote.hidden = !rule;
    presetNote.textContent = !rule ? '' : rule.seconds ?
      'Finish within ' + rule.seconds + (rule.seconds===1 ? ' second.' : ' seconds.') +
        ' The clock starts after the countdown.' :
      'Drive ' + rule.laps + ' laps against the clock. Opponents are unavailable.';
  }
  function settings() {
    return {model: model.value, laps: Number(laps.value), guard: guard.checked,
      showGhost: ghost.checked, deadZone: Number(zone.value), resolution: Number(quality.value), volume: audio.level};
  }
  function storeSettings() {
    if (!profile) return;
    profile.putSettings(settings()).catch(error => { storage.textContent = error.message; });
  }
  function showSlot() {
    resumePreset.hidden = !presetSlot;
    if (presetSlot) {
      const available = presetSlot.city === data?.name;
      resumePreset.disabled = !available;
      resumePreset.textContent = available ? 'Load ' + presetSlot.skill + ' · ' + presetSlot.event + ' · ' + presetSlot.model :
        'Select ' + presetSlot.city + ' to load your event';
    }
    resume.hidden = !slot;
    if (!slot) return;
    const available = slot.city === data?.name;
    resume.disabled = !available;
    resume.textContent = available ? 'Load ' + slot.event + ' · ' + slot.model :
      'Select ' + slot.city + ' to load your save';
  }
  async function record() {
    const id = ++ranking;
    watch.hidden = true;
    bestLabel.textContent = '';
    if (!planned || !profile) return;
    try {
      const best = await profile.getBest(trialKey(planned, model.value, lapCount(), rules()?.skill));
      if (id !== ranking || !best) return;
      bestLabel.textContent = 'Best ' + formatSeconds(best.elapsed);
      watch.hidden = !best.ghost;
    } catch (error) { if (id === ranking) feedback(error.message); }
  }
  function lockSetup(locked) {
    audio.lock(locked);
    paint.lock(locked);
    for (const field of [race, model, point, guard, laps, ghost, zone, quality, watch, preset]) field.disabled = locked;
    start.disabled = locked || !prepared;
    timed.disabled = locked || !planned;
    resume.disabled = locked || slot?.city !== data?.name;
    resumePreset.disabled = locked || presetSlot?.city !== data?.name;
  }
  function running(state, result = false) {
    active = state;
    host?.running(active);
    pause.textContent = active ? 'Pause' : 'Resume';
    if (active) {
      view.focus();
      pending = win.requestAnimationFrame(tick);
    } else {
      win.cancelAnimationFrame(pending);
      touches.clear();
      session?.suspend(result);
      if (session) host?.state(completed ? 'debrief' : 'paused');
    }
  }
  function submit(run, result) {
    const time = formatSeconds(result.elapsed);
    function failed(error) {
      if (!completed || lastRun !== run) return;
      hud.draw({...run, record: null});
      feedback('Finished · ' + time + ' · Not saved · ' + error.message);
    }
    if (!profile) return failed(new Error('Profile unavailable'));
    feedback('Finished in ' + time);
    profile.submitBest(session.trial.key, result).then(record => {
      // Restart can reuse the same session before the write settles.
      if (!completed || lastRun !== run) return;
      hud.draw({...run, record});
      feedback((record.improved ? 'New best · ' : 'Finished · ') + time +
        (record.improved && !profile.persistent ? ' · This tab only' : '') +
        (result.ghost ? '' : ' · Replay unavailable for this run'));
    }, failed);
  }
  function tick(time) {
    if (!active) return;
    try {
      if (host && !host.ready(time)) {
        pending = win.requestAnimationFrame(tick);
        return;
      }
      session.step(time);
      if (lastRun?.course.finished || lastRun?.expired) {
        completed = true;
        running(false, document.hasFocus());
        pause.disabled = gear.disabled = save.disabled = true;
        const result = session.trial.result();
        if (lastRun.expired) feedback('Time up · ' + lastRun.course.passed + ' of ' + lastRun.course.total + ' gates');
        else if (!result) feedback('Replay complete');
        else submit(lastRun, result);
        return;
      }
      pending = win.requestAnimationFrame(tick);
    } catch (error) {
      running(false);
      feedback(error.message);
    }
  }
  function finish() {
    ++selection;
    dropLaunchKeys();
    clearRecovery();
    const wasDriving = !!session;
    running(false);
    session?.dispose();
    session = null;
    lastRun = null;
    completed = false;
    hud.clear();
    byId('runtime').hidden = true;
    host?.driving(false);
    if (wasDriving) host?.state('menu');
    byId('setup').hidden = false;
    byId('planPanel').hidden = false;
    feedback('');
    output.textContent = status.textContent = '';
    lockSetup(false);
    record();
  }
  function release() {
    paint.configure('', null);
    data = prepared = planned = slot = presetSlot = null;
    finish();
    for (const menu of [race, model, point, mark]) menu.replaceChildren();
    panel.hidden = true;
  }
  async function selectRace() {
    dropLaunchKeys();
    const id = ++selection;
    clearRecovery();
    timed.disabled = start.disabled = true;
    point.replaceChildren();
    mark.replaceChildren();
    prepared = planned = null;
    choices = [];
    preset.replaceChildren();
    showRules();
    courseLabel.textContent = '';
    record();
    feedback('Reading recorded positions…');
    try {
      const event = await loadRace(data.core, data.events.find(e => e.id === race.value));
      if (id !== selection) return;
      prepared = event;
      planned = planTrial(event, data.graph);
      choices = availableRules(planned);
      option(preset, 'trial', 'Time trial');
      for (const rule of choices) option(preset, rule.skill, rule.label);
      preset.value = 'trial';
      showRules();
      courseLabel.textContent = planned ?
        planned.checkpoints.length + ' checkpoints' + (event.mode === 'circuit' ? ' and a finish gate per lap' : '') +
        (planned.excluded.length ? ' · Disconnected points omitted from timed runs ' + planned.excluded.join(', ') : '') :
        'No continuous ground route found. Practice is available.';
      event.points.forEach((p, i) => {
        const label = i ? 'Point ' + i : 'Start';
        option(point, i, label);
        option(mark, i, label);
      });
      point.value = '0';
      mark.value = '1';
      lockSetup(false);
      feedback('');
      await record();
    } catch (error) {
      if (id === selection) feedback(error.message);
    }
  }
  async function configure({name, core, city, surfaces, entries}) {
    release();
    if (!core.files.some(f => f.name.toLowerCase() === 'tune/' + name + '.cinfo')) return;
    const id = selection;
    try {
      const events = await raceEntries(core, name);
      if (id !== selection || !events.length) return;
      const meshes = vehicleMeshEntries(core.files), bounds = boundsEntries(core.files);
      const models = [...entries.tunes.keys()].filter(m => entries.wheels.has(m) && meshes.has(m) && bounds.has(m)).sort();
      if (!models.length) return;
      let prefs;
      try {
        profile ??= await openProfile();
        const [preferences, run, savedEvent] = await Promise.all([
          profile.getSettings(), profile.getRun(), profile.getPreset().catch(() => null)]);
        if (id !== selection) return;
        prefs = preferences;
        slot = run;
        presetSlot = savedEvent;
        storage.textContent = profile.persistent ? 'Stored on this device' : 'Session only · Storage unavailable';
      } catch (error) {
        if (id !== selection) return;
        storage.textContent = error.message;
      }
      const [vehicles,cities] = await Promise.all([vehicleCatalog(core).catch(() => new Map()),
        cityCatalog(core).catch(() => new Map())]);
      if (id !== selection) return;
      const title = cities.get(name)?.description;
      byId('cityTitle').textContent = title ? title + ' · Solo events' : 'Solo events';
      data = {core, city, surfaces, entries, events, meshes, bounds, name, vehicles,
        graph: buildReachability(city, surfaces, 1, 1e-5, {guide: true})};
      for (const e of events) option(race, e.id, e.mode + ' · ' + e.name);
      for (const m of models) option(model, m, vehicles.has(m) ? vehicles.get(m).description + ' · ' + m : m);
      race.value = events[0].id;
      model.value = models.includes(prefs?.model) ? prefs.model : models[0];
      choosePaint();
      laps.value = String([1, 2, 3, 4].includes(prefs?.laps) ? prefs.laps : 1);
      zone.value = String([.05, .15, .25].includes(prefs?.deadZone) ? prefs.deadZone : .15);
      quality.value = String([640, 960, 1280].includes(prefs?.resolution) ? prefs.resolution : 960);
      audio.setLevel(prefs?.volume);
      ghost.checked = prefs?.showGhost !== false;
      guard.checked = prefs?.guard === true;
      showSlot();
      panel.hidden = false;
      await selectRace();
    } catch (error) {
      if (id === selection) { panel.hidden = false; feedback(error.message); }
    }
  }
  function telemetry({state, distance, body, visible, status: description, controls, run}) {
    lastRun = run;
    host?.presented();
    if (active && !run?.course.finished && !run?.expired) host?.state(run?.countdown ? 'loading' : 'gameplay');
    if (run) hud.draw(run);
    perspective.hidden = !visible;
    camera.hidden = !visible || !session?.hasPov;
    view.classList.toggle('mapOnly', !visible);
    if (status.textContent !== description) status.textContent = description;
    const parts = [state.reverse ? 'Reverse' : 'Drive', Math.abs(state.speed).toFixed(1) + ' m/s',
      distance === null ? 'Finished' : 'Marker ' + distance.toFixed(1) + ' m', state.support + ' wheels supported',
      'Steering ' + (controls.steering * 100).toFixed(0) + '%',
      'Throttle ' + (controls.throttle * 100).toFixed(0) + '%',
      'Brake ' + (Math.max(controls.brakes, controls.handBrake) * 100).toFixed(0) + '%'];
    if (body.clearance !== null) parts.push('Body gap ' + body.clearance.toFixed(2) + ' m');
    if (state.reason) parts.push(state.reason);
    const text = run?.replay ? 'Best run replay' : parts.join(' · ');
    if (text !== output.textContent) output.textContent = text;
  }
  async function begin(kind = 'practice', loaded = null, corrected = false) {
    if (start.disabled || !prepared || session) return;
    const challengeMode = kind !== 'practice';
    if (challengeMode && !planned) return;
    const id = ++selection;
    clearRecovery();
    const {core, city, surfaces, entries, bounds, meshes, graph} = data;
    const selected = model.value, index = Number(point.value);
    let startPoint = challengeMode ? prepared.start : prepared.points[index];
    let placement = '';
    const selectedTarget = prepared.points[Number(mark.value)], wallGuard = !challengeMode && guard.checked;
    const count = lapCount();
    const rule = challengeMode ? rules() : null;
    audio.unlock();
    lockSetup(true);
    if (!loaded && kind !== 'replay' && !document.hidden && document.hasFocus()) {
      launchKeys = new Set();
      panel.focus({preventScroll:true});
    }
    host?.state('loading');
    feedback('Preparing vehicle geometry…');
    let chase, sound, recoveryContext;
    try {
      const [tune, bound, packageBytes, wheels, best] = await Promise.all([
        core.read(entries.tunes.get(selected)).then(decodeTune),
        core.read(bounds.get(selected)).then(decodeBound),
        core.read(meshes.get(selected)),
        Promise.all(entries.wheels.get(selected).map(path => core.read(path).then(decodeWheel))),
        challengeMode && profile ? profile.getBest(trialKey(planned, selected, count, rule?.skill)) : null,
      ]);
      if (id !== selection) return;
      const walls = buildWalls(city);
      const probe = createBoundsQuery(city, surfaces);
      if (!challengeMode) {
        feedback('Checking ground, wheels and body clearance…');
        let slice = performance.now();
        const placed = await findPractice({surfaces,graph,wheels,bound,probe,walls,
          origin:prepared.start, point:startPoint, previous:prepared.points[index-1],
          next:prepared.points[index+1] ?? (prepared.mode === 'circuit' ? prepared.start : null),
          async yieldControl() {
            if (performance.now() - slice > 12 && win.setTimeout) {
              await new Promise(resolve => win.setTimeout(resolve,0));
              slice = performance.now();
            }
            return id === selection;
          }});
        if (id !== selection) return;
        if (!placed) throw new Error('No clear ground near this practice point for the selected vehicle');
        startPoint = placed.point;
        const notes = [index ? 'Point ' + index : 'Start'];
        if (placed.surface === 'sidewalk') notes.push('roadside start');
        if (placed.distance > .001) notes.push(placed.distance.toFixed(2) + ' m from marker');
        if (Math.abs(placed.turn) > .01) notes.push('heading adjusted ' + Math.abs(placed.turn).toFixed(1) + '°');
        if (placed.height > 1) notes.push('road ' + placed.height.toFixed(2) + ' m above marker');
        placement = ' · ' + notes.join(' · ');
      }
      if (loaded && !corrected && !rule) recoveryContext = {city,surfaces,graph,origin:racePose(prepared.start),
        wheels,bound,probe,walls,tune,race:planned,model:selected,laps:count};
      const mesh = decodeVehicleAssembly(packageBytes, wheels);
      const [colors, pov, buildings, streets, sky] = await Promise.all([
        paint.load(selected, async () => packageBytes, mesh), loadPov(core, selected, mesh),
        paint.buildings(city, walls, () => id === selection, core, prepared.city),
        paint.streets(city, surfaces, () => id === selection),
        paint.sky(core, prepared, rule?.skill, () => id === selection),
      ]);
      if (id !== selection) return;
      sound = await audio.load(selected, () => id === selection);
      if (id !== selection) { sound?.dispose(); return; }
      perspective.width = host?.resolution ?? Number(quality.value);
      perspective.height = perspective.width * 9 / 16;
      chase = createChase(perspective, city, surfaces, mesh, walls, colors, buildings, streets, sky);
      const width = 2 * Math.max(Math.abs(mesh.min[0]), Math.abs(mesh.max[0]),
        ...wheels.map(w => Math.abs(w.anchor[0]) + (w.max[0] - w.min[0]) / 2),
        ...bound.vertices.map(p => Math.abs(p[0])));
      const radar = createRadar(map, city, surfaces, (pose, target) => graph.guide(pose, target, width));
      const next = await createVehicleSession({city, surfaces, tune, wheels, bound, walls, probe,
        start: startPoint, target: selectedTarget, guard: wallGuard, chase, radar, telemetry,
        input: {deadZone: Number(zone.value)}, sound, focused: () => active && document.hasFocus(), pov,
        challenge: challengeMode ? {race: planned, model: selected, skill: rule?.skill, laps: count, resume: loaded,
          replay: kind === 'replay', best, showGhost: ghost.checked} : null,
        readGamepad() {
          if (!active || !document.hasFocus()) return null;
          if (host) return host.readGamepad();
          try { return Array.from(win.navigator.getGamepads?.() ?? []).find(p => p?.mapping === 'standard'); }
          catch { return null; }
        },
      });
      if (id !== selection) { next.dispose(); return; }
      session = next;
      // Transfer surviving presses once, before focusing #views blurs the
      // setup section. Ordinary keyup on either game surface releases them.
      const pressed = launchKeys;
      dropLaunchKeys();
      if (pressed && !document.hidden && document.hasFocus()) {
        for (const code of pressed) session.key(code, true);
      }
      camera.hidden = !pov;
      camera.textContent = 'Driver view · V';
      storeSettings();
      byId('markerControl').hidden = challengeMode;
      pause.disabled = false;
      gear.disabled = kind === 'replay';
      save.hidden = !challengeMode || kind === 'replay';
      save.disabled = !profile;
      byId('touch').hidden = kind === 'replay';
      byId('signal').hidden = !sound?.hasSignal;
      feedback('');
      byId('subject').textContent = (host ? host.driver + ' · ' : '') + (rule ? rule.title + ' · ' : '') +
        prepared.name + ' · ' + selected + placement;
      byId('runtime').hidden = false;
      byId('setup').hidden = true;
      byId('planPanel').hidden = true;
      host?.driving(true);
      if (loaded) {
        session.step(0);
        running(false);
        hud.draw({...lastRun, paused: true});
        feedback(corrected ? 'Corrected position loaded. Save run will replace the original.' :
          'Saved position loaded. Resume when ready.');
      } else running(true);
    } catch (error) {
      if (id === selection && session) finish();
      else {
        chase?.dispose();
        sound?.dispose();
        if (id !== selection) return;
      }
      dropLaunchKeys();
      if (recoveryContext && error.message === 'Incompatible motion save') {
        const copy = await recoverLegacy(loaded, recoveryContext);
        if (id !== selection) return;
        if (copy) {
          proposal = copy;
          byId('recoveryMessage').textContent = copy.message;
          recovery.hidden = false;
        }
      }
      host?.state('menu');
      lockSetup(false);
      feedback(proposal ? '' : error.message + (loaded ?
        '. Saved run unchanged.' : '. Choose another recorded position or event.'));
    }
  }
  function toggle() {
    if (!session || completed) return;
    if (!active) audio.unlock();
    running(!active);
    if (lastRun) hud.draw({...lastRun, paused: !active});
    feedback(active ? '' : 'Paused');
  }
  function shift() {
    if (session && !gear.disabled) feedback(session.shift() ? '' : 'Stop before shifting.');
  }
  function blur() {
    dropLaunchKeys();
    if (active) toggle();
    else if (completed) session?.suspend();
  }
  race.addEventListener('change', selectRace);
  preset.addEventListener('change', () => {
    clearRecovery();
    showRules();
    record();
  });
  model.addEventListener('change', choosePaint);
  point.addEventListener('change', () => {
    if (prepared) mark.value = String((Number(point.value) + 1) % prepared.points.length);
  });
  mark.addEventListener('change', () => {
    if (!session) return;
    session.mark(prepared.points[Number(mark.value)]);
    view.focus();
  });
  for (const control of [model, laps, guard, zone, quality, ghost, byId('volume')]) control.addEventListener('change', () => {
    clearRecovery();
    storeSettings();
    if (control === model || control === laps) record();
  });
  start.addEventListener('click', () => begin());
  timed.addEventListener('click', () => begin('trial'));
  watch.addEventListener('click', () => begin('replay'));
  save.addEventListener('click', async () => {
    if (!session?.trial || save.disabled || save.hidden) return;
    const id = selection;
    if (active) toggle();
    save.disabled = true;
    try {
      const snapshot = session.trial.save();
      if (snapshot.skill) await profile.putPreset(snapshot);
      else await profile.putRun(snapshot);
      if (id !== selection) return;
      if (snapshot.skill) presetSlot = snapshot;
      else slot = snapshot;
      showSlot();
      feedback(profile.persistent ? 'Run saved on this device.' : 'Run saved for this tab only.');
    } catch (error) { if (id === selection) feedback(error.message); }
    finally { if (id === selection) save.disabled = false; }
  });
  async function loadSlot(loaded, authored) {
    if ((authored ? resumePreset : resume).disabled || !loaded || session) return;
    if (!data.events.some(e => e.id === loaded.event) || !data.meshes.has(loaded.model) ||
        ![1, 2, 3, 4].includes(loaded.laps) ||
        !(authored ? ['amateur','pro'].includes(loaded.skill) : loaded.skill === undefined))
      return feedback('Saved course is unavailable in this archive.');
    audio.unlock();
    race.value = loaded.event;
    model.value = loaded.model;
    choosePaint();
    if (!authored) laps.value = String(loaded.laps);
    const opening = selectRace();
    const id = selection;
    await opening;
    if (id !== selection || !planned) return;
    if (authored) {
      if (!choices.some(r => r.skill === loaded.skill && r.laps === loaded.laps))
        return feedback('Saved preset is unavailable. Saved run unchanged.');
      preset.value = loaded.skill;
      showRules();
    }
    await begin('trial', loaded);
  }
  resume.addEventListener('click', () => loadSlot(slot,false));
  resumePreset.addEventListener('click', () => loadSlot(presetSlot,true));
  byId('recoverRun').addEventListener('click', async () => {
    if (!proposal || !slot || session || start.disabled) return;
    await begin('trial',proposal.resume,true);
  });
  byId('cancelRecovery').addEventListener('click', () => {
    if (!proposal) return;
    clearRecovery();
    feedback('Saved run unchanged.');
  });
  pause.addEventListener('click', toggle);
  gear.addEventListener('click', () => { shift(); view.focus(); });
  function switchView() {
    if (!session || !active || completed || camera.hidden) return;
    camera.textContent = session.switchView() ? 'Chase view · V' : 'Driver view · V';
    view.focus();
  }
  camera.addEventListener('click', switchView);
  reset.addEventListener('click', () => {
    if (!session) return;
    session.reset();
    lastRun = session.trial?.current() ?? null;
    completed = false;
    pause.disabled = false;
    gear.disabled = !!session.trial?.current().replay;
    save.disabled = !profile;
    feedback('');
    // Publish the new start before the next animation frame. A restart
    // during a live race must not leave the previous gameplay state or
    // finishing time visible while a fresh three-second count is running.
    if (lastRun?.countdown) host?.state('loading');
    if (lastRun) hud.draw(lastRun);
    if (!active) running(true);
    else view.focus();
  });
  stop.addEventListener('click', finish);
  win.addEventListener('blur', blur);
  document.addEventListener('visibilitychange', () => { if (document.hidden) blur(); });
  view.addEventListener('pointerdown', () => view.focus());
  // The hosted WebGL canvas is in a sibling slot, outside #views. The
  // framework focuses it at the transition from loading to gameplay.
  // Keep held input across that handoff and listen on both surfaces only.
  const inputSurfaces = host ? [view, perspective] : [view];
  function leaveSurface(event) {
    if (inputSurfaces.includes(event?.relatedTarget)) return;
    touches.clear();
    session?.suspend();
  }
  function driveKey(event, down) {
    if (!session || completed) return;
    const {code} = event;
    // A modifier pressed after W must not swallow the matching release.
    if (modified(event)) {
      if (!down && keys.has(code) && active) session.key(code, false);
      return;
    }
    if (!keys.has(code) && !['KeyP', 'Escape', 'KeyR', 'KeyV'].includes(code)) return;
    event.preventDefault();
    if (event.repeat) return;
    if (keys.has(code)) { if (active) session.key(code, down); }
    else if (down) {
      if (code === 'KeyR') shift();
      else if (code === 'KeyV') switchView();
      else toggle();
    }
  }
  for (const surface of inputSurfaces) {
    surface.addEventListener('blur', leaveSurface);
    surface.addEventListener('keydown', event => driveKey(event, true));
    surface.addEventListener('keyup', event => driveKey(event, false));
  }
  for (const button of document.querySelectorAll('#touch button')) {
    button.addEventListener('pointerdown', event => {
      if (!active) return;
      event.preventDefault();
      view.focus();
      button.setPointerCapture(event.pointerId);
      touches.set(event.pointerId, button.dataset.key);
      session.key(button.dataset.key, true, event.pointerId);
    });
    for (const type of ['pointerup', 'lostpointercapture', 'pointercancel']) {
      button.addEventListener(type, event => {
        const key = touches.get(event.pointerId);
        touches.delete(event.pointerId);
        if (key) session?.key(key, false, event.pointerId);
      });
    }
  }
  return {
    configure, release, clearAudio() { audio.reset(); paint.reset(); },
    contextLost() {
      dropLaunchKeys();
      if (!session || completed) return;
      blur();
      feedback('Graphics interrupted. Resume for the map view.');
    },
    contextRestored() {
      if (session && !active && !completed) feedback('Graphics restored. Resume when ready.');
    },
  };
}
