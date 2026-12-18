// Private v66 client. All scene, camera, dialogue, save and audio data
// comes from the mounted campaign module, never from viewer bookmarks.
import {createStoryText} from './popup.mjs';
import {createControls} from './controls.mjs';
import {createAudio} from './audio.mjs';
import {createDialogue} from './dialogue.mjs';
import {createCheckpoints} from './checkpoints.mjs';
import {drawHud, briefingPages} from './hud.mjs';

const Objective = 2, Diagnostic = 5, Transmission = 6, MissionText = 7,
  MissionFailed = 8, Fade = 9, Credits = 10, Popup = 11, PopupScaleFX = 12;
const audioKinds = new Set([1, Transmission, 13, 14, 16, 17, 18]);
const title = 'No One Lives Forever';

export function createPreview({module: m, ctx, host = globalThis, notice, persistence, bindings}) {
  const {canvas} = ctx.elements;
  const surface = canvas.getContext('2d', {alpha:false});
  if (!surface) throw new Error('The campaign needs a two-dimensional canvas.');
  const checkpoints = createCheckpoints({module:m, persistence});
  // Audio completions run outside readBatch(), so no live event index is
  // overwritten when the native timeline emits more events on completion.
  const dialogue = createDialogue({module:m, onError:warn, onFinished:() => events()});
  const audio = createAudio({module:m, host, onError:warn,
    onDialogueEnd(event) {
      if (disposed) return;
      try { if (dialogue.onDialogueEnd(event)) sync(); }
      catch (error) { crash(error); }
    },
    onScoreInfo:detail => ctx.log(detail),
    onSoundEnd(event) {
      if (disposed) return;
      const ptr = m.stringToNewUTF8(event.target);
      if (!ptr) return;
      try { m._nolf_campaign_sound_finished(ptr); }
      finally { m._free(ptr); }
    }
  });
  const controls = createControls({
    canvas, host, bindings, isPopup:() => popupOpen(),
    onAction(action, event) {
      try { handleAction(action, event); } catch (error) { crash(error); }
    },
    onGesture() {
      if (mode === 'world') void audio.resume().catch(warn);
      usePad(false);
    }
  });

  let running = false, disposed = false, gamepad = false, dirty = true;
  let raf, lastFrame, nextFrame, frameMs = 1000 / 60, pixels, missionCount = 0;
  let engine = 'loading', mode = 'menu', world = '', message = '', lifetime = 0;
  let noticeVersion = 0, deferredWarning = '';
  let opacity = 0, fadeSpeed = 0;
  let objectives = [], showObjectives = false, reviewing = '';
  let missionTitle = '', briefing = '', page = 0;
  let zones = [], pressing = null, items = [], selected = 0;
  let paintedChoice = null;
  let menuReturn = '', transferBlocked = false;

  const string = ptr => ptr ? m.UTF8ToString(ptr) : '';
  const text = (id, fallback = '') => string(m._nolf_campaign_text(id)) || fallback;
  const story = createStoryText(surface, text);
  const popupOpen = () => mode === 'world' && story.active();
  const canSave = () => !story.active() && !transferBlocked &&
    (mode === 'pause' || (mode === 'briefing' && (!reviewing || reviewing === 'pause')) || mode === 'world') &&
    !m._nolf_campaign_exiting();
  const canLoad = () => checkpoints.available() && !checkpoints.pending();
  const deciding = () => mode === 'world' && Boolean(dialogue.current()?.choices.length);

  function say(value, duration = 4) {
    noticeVersion++;
    message = value;
    lifetime = value ? duration : 0;
    dirty = true;
  }
  function warn(error) {
    if (disposed) return;
    ctx.log(String(error));
    const warning = String(error?.message || error);
    // Keep authored text readable when resuming audio reports a warning.
    if (message || story.caption() || story.active()) deferredWarning = warning;
    else say(warning);
  }
  function crash(error) {
    if (disposed) return;
    const message = String(error?.message || error).slice(0, 320);
    engine = 'crashed';
    dispose();
    ctx.persistence?.discard?.();
    ctx.log(message);
    ctx.setEngineState(engine, {message});
  }
  function usePad(next) {
    if (gamepad === next) return;
    gamepad = next;
    dirty = true;
  }
  function preferencesChanged(values) {
    const width = values?.qualityProfile === 'fast' ? 320 : 640;
    const fps = Number(values?.targetFps);
    const period = 1000 / ([30, 60, 120].includes(fps) ? fps : 60);
    if (frameMs !== period) nextFrame = undefined;
    frameMs = period;
    if (!pixels || canvas.width !== width || canvas.height !== width * .75) {
      canvas.width = width;
      canvas.height = width * .75;
      pixels = surface.createImageData(canvas.width, canvas.height);
      zones = [];
      pressing = null;
    }
    if (values?.bindings) controls.setBindings(values.bindings);
    if (Number.isFinite(values?.volume)) audio.setVolume(values.volume);
    dirty = true;
  }
  function sync(event) {
    // A pending choice releases the pointer but does not pause the timeline.
    const next = mode === 'world' ? (popupOpen() || deciding() ? 'menu' : 'gameplay') :
      mode === 'pause' || mode === 'briefing' ? 'paused' : mode === 'menu' ? 'menu' : 'debrief';
    if (next === engine || disposed) return;
    engine = next;
    controls.setGameplay(engine === 'gameplay');
    zones = [];
    pressing = null;
    const capture = engine === 'gameplay' && event?.type === 'keydown' && !event.repeat;
    ctx.setEngineState(engine, capture ? {capture:true, event} : undefined);
  }
  // Native routes use authored mission IDs. The legacy preview assumed
  // consecutive records, with an opening at zero and the first mission at one.
  function firstMission(opening) {
    if (m._nolf_campaign_first_mission) return m._nolf_campaign_first_mission(+opening);
    return opening ? 0 : missionCount > 1 ? 1 : 0;
  }
  function nextMission() {
    if (m._nolf_campaign_next_mission) return m._nolf_campaign_next_mission();
    const next = m._nolf_campaign_mission() + 1;
    return next < missionCount ? next : -1;
  }
  function canRestartLevel() {
    return m._nolf_campaign_level() > 0 && !!m._nolf_campaign_restart_level &&
      !!m._nolf_campaign_can_restart_level?.();
  }
  function updateItems() {
    const load = {label:text(mode === 'menu' ? 102 : 22, 'Load game'), action:'load', disabled:!canLoad()};
    const back = {label:'Main menu', action:'menu'};
    if (mode === 'menu') {
      items = [
        {label:text(21, 'New game').replace(/^select mission$/i, 'Start first mission'), action:'start', disabled:firstMission(false) < 0},
        {label:'Opening sequence', action:'intro', disabled:firstMission(true) < 0},
        load
      ];
      if (menuReturn) {
        const label = menuReturn === 'resume' ? text(101, 'Resume') :
          menuReturn === 'transfer' ? 'Retry transfer' : 'Continue';
        items.unshift({label, action:menuReturn});
      } else if (canLoad()) load.label = 'Continue saved game';
    } else if (mode === 'pause' && transferBlocked) {
      items = [{label:'Retry transfer', action:'transfer'}, load, back];
    } else if (mode === 'pause') {
      items = [
        {label:text(101, 'Resume'), action:'resume'},
        {label:text(23, 'Save game'), action:'save', disabled:!canSave()}, load,
        {label:'Review objectives', action:'objectives', disabled:!objectives.length},
        {label:'Mission briefing', action:'briefing', disabled:!briefing},
        back
      ];
    } else if (mode === 'failure') {
      items = [{label:'Restart mission', action:'restart'}, load, back];
      if (canRestartLevel()) items.unshift({label:'Restart level', action:'level'});
    } else if (mode === 'summary') {
      const label = m._nolf_campaign_is_transition?.() ? 'Continue' : 'Next mission';
      items = nextMission() >= 0 ? [{label, action:'next'}, back] : [back];
    } else items = [];
    if (objectives.length && (mode === 'failure' || mode === 'summary'))
      items.push({label:'Review objectives', action:'objectives'});
    if (items[selected]?.disabled || selected >= items.length)
      selected = Math.max(0, items.findIndex(item => !item.disabled));
  }
  function switchTo(next, event) {
    if (disposed) return;
    // Returning to the menu must not discard a live scene or a pending
    // mission handoff. A completed final mission has no successor.
    menuReturn = '';
    if (next === 'menu') {
      if (mode === 'pause') menuReturn = transferBlocked ? 'transfer' : 'resume';
      else if (mode === 'summary' && nextMission() >= 0) menuReturn = 'next';
    }
    mode = next;
    if (next !== 'briefing') reviewing = '';
    page = 0;
    selected = 0;
    showObjectives = next === 'pause';
    dirty = true;
    lastFrame = undefined;
    zones = [];
    pressing = null;
    controls.reset();
    if (mode === 'world') void audio.resume().catch(warn);
    else void audio.pause().catch(warn);
    if (mode === 'menu') {
      if (menuReturn === 'resume') say('');
      else {
        clearScene();
        world = '';
      }
    }
    updateItems();
    sync(event);
    canvas.focus({preventScroll:true});
  }
  function readObjectives() {
    objectives = [];
    for (let i = 0; i < m._nolf_campaign_objective_count(); i++) {
      const id = m._nolf_campaign_objective(i);
      objectives.push({text:text(id, '[' + id + ']'), complete:!!m._nolf_campaign_has_objective(id, 1)});
    }
  }
  function events(pending = false) {
    audio.setListener([0, 1, 2].map(i => m._nolf_campaign_listener(i)), m._nolf_campaign_yaw());
    if (pending) {
      readBatch(m._nolf_campaign_pending_dialogue());
      readBatch(m._nolf_campaign_pending_sounds());
    } else readBatch(m._nolf_campaign_events());
    audio.syncScore();
  }
  function readBatch(count) {
    // Open each stream before advancing the native batch. The same object
    // identifies its subtitle and the matching, asynchronous audio callback.
    for (let i = 0; i < count && !disposed; i++) {
      const kind = m._nolf_campaign_event_kind(i);
      if (kind === 0 || kind === 15) continue; // Native routing and transforms.
      const amount = m._nolf_campaign_event_value(i, 3);
      if (kind === Objective) readObjectives();
      else if (kind === Transmission) say(amount ? text(amount) : '', 9);
      else if (kind === Credits) {
        // The native renderer composites the active card before the HUD.
        if (amount && !m._nolf_campaign_credit_count(amount))
          ctx.log('The requested credits or fonts are unavailable.');
        dirty = true;
      }
      else if (kind === MissionText || kind === Popup || kind === PopupScaleFX) {
        const effect = kind === PopupScaleFX ? string(m._nolf_campaign_event_payload(i)) : '';
        story.consume(kind, amount, effect);
        if (kind !== PopupScaleFX) noticeVersion++;
        if (kind === Popup) { controls.reset(); zones = []; pressing = null; }
        dirty = true;
      }
      else if (kind === MissionFailed) say(text(amount, 'Mission failed'), Infinity);
      else if (kind === Diagnostic) ctx.log(string(m._nolf_campaign_event_payload(i)));
      else if (kind === Fade) {
        const inward = string(m._nolf_campaign_event_payload(i)) === 'in';
        opacity = Number(amount > 0 ? inward : !inward);
        fadeSpeed = amount > 0 ? (inward ? -1 : 1) / amount : 0;
      }
      if (!audioKinds.has(kind)) continue;
      const event = {
        index:i, kind, amount, target:string(m._nolf_campaign_event_target(i)),
        innerRadius:m._nolf_campaign_event_value(i, 4), volume:m._nolf_campaign_event_value(i, 5),
        pitchShift:m._nolf_campaign_event_value(i, 6), ambient:!!m._nolf_campaign_event_value(i, 7),
        playAttached:!!m._nolf_campaign_event_value(i, 8), priority:m._nolf_campaign_event_value(i, 9),
        cutoffHz:m._nolf_campaign_event_value(i, 10),
        reverbTimeMs:m._nolf_campaign_event_value(i, 11), reverbMix:m._nolf_campaign_event_value(i, 12),
        voiced:!!m._nolf_campaign_event_value(i, 13), textOnly:!!m._nolf_campaign_event_value(i, 14),
        owner:string(m._nolf_campaign_event_owner(i)), payload:string(m._nolf_campaign_event_payload(i)),
        role:kind === 13 ? string(m._nolf_campaign_event_role?.(i)) : '',
        choices:string(m._nolf_campaign_event_choices(i)), overrideName:string(m._nolf_campaign_event_override(i)),
        mood:m._nolf_campaign_event_mood(i), slot:m._nolf_campaign_event_slot(i),
        position:[0, 1, 2].map(axis => m._nolf_campaign_event_value(i, axis))
      };
      dialogue.consume(event);
      if (!event.voiced) audio.consume(event);
    }
  }
  function clearScene() {
    story.reset();
    audio.reset();
    dialogue.reset();
    objectives = [];
    deferredWarning = '';
    opacity = fadeSpeed = 0;
    say('');
  }
  function enter(event, restored = false) {
    transferBlocked = false;
    world = string(m._nolf_campaign_world()).replace(/^WORLDS\//, '');
    missionTitle = text(m._nolf_campaign_title());
    briefing = [...new Set([text(m._nolf_campaign_description()),
      text(m._nolf_campaign_briefing())].filter(Boolean))].join('\n\n');
    readObjectives();
    audio.prepareScene();
    events(restored);
    switchTo(m._nolf_campaign_failed() ? 'failure' : 'world', event);
  }
  function begin(id, event) {
    if (id < 0 || !m._nolf_campaign_start(id)) {
      say('Could not load the mission. Select it again to retry.');
      return;
    }
    clearScene();
    enter(event);
  }
  function restartLevel(event) {
    if (!canRestartLevel() || !m._nolf_campaign_restart_level()) {
      say('Could not restart this level.');
      updateItems();
      return;
    }
    clearScene();
    enter(event);
  }
  function transfer(event) {
    // A rejected native load leaves the source world intact. Wait for an
    // explicit retry instead of ticking an exhausted exit every frame.
    const result = m._nolf_campaign_next();
    if (result !== 1 && result !== 2) {
      transferBlocked = true;
      say('Could not load the next level.');
      switchTo('pause');
      return;
    }
    transferBlocked = false;
    clearScene();
    if (result === 1) enter(event);
    else {
      readObjectives();
      switchTo('summary');
    }
  }
  function restore(event) {
    if (!canLoad()) {
      say(checkpoints.pending() ? 'Waiting for the pending save.' : 'No saved campaign yet.');
      return;
    }
    // Native restore is transactional. Do not disturb the old UI on failure.
    if (!checkpoints.restore()) {
      say(text(902, 'Could not restore the checkpoint.'));
      updateItems();
      return;
    }
    clearScene();
    // The ABI already restored the camera, including the player's look behind
    // any current cinematic. Restoring the effective view would overwrite it.
    enter(event, true);
  }
  async function persist(retry = false) {
    const requestedAt = noticeVersion;
    try {
      const operation = retry ? checkpoints.retry() : checkpoints.save({
        mission:m._nolf_campaign_mission(), level:m._nolf_campaign_level(),
        yaw:m._nolf_campaign_yaw(), pitch:m._nolf_campaign_pitch()
      });
      updateItems();
      dirty = true;
      await operation;
      if (!disposed) {
        notice.clear();
        // A delayed save must not replace a newer scene or failure notice.
        if (canSave() && requestedAt === noticeVersion) say(text(914, 'Checkpoint saved.'));
      }
      return true;
    } catch (error) {
      if (!disposed) notice.error(error, retrySave);
      return false;
    } finally {
      if (!disposed) {
        updateItems();
        dirty = true;
      }
    }
  }
  function retrySave() {
    return checkpoints.pending() ? persist(true) : canSave() ? persist() : Promise.resolve(false);
  }
  function action(name, event) {
    switch (name) {
      case 'start': begin(firstMission(false), event); break;
      case 'intro': begin(firstMission(true), event); break;
      case 'restart': begin(m._nolf_campaign_mission(), event); break;
      case 'level': restartLevel(event); break;
      case 'next': begin(nextMission(), event); break;
      case 'transfer': transfer(event); break;
      case 'menu': switchTo('menu'); break;
      case 'resume': switchTo('world', event); break;
      case 'briefing': switchTo('briefing'); break;
      case 'load': restore(event); break;
      case 'save': if (canSave()) void persist(); break;
      case 'objectives':
        reviewing = mode;
        switchTo('briefing');
        break;
    }
  }
  function pageText() {
    if (!reviewing) return briefing;
    return [...objectives].sort((a, b) => +a.complete - +b.complete)
      .map(({text, complete}) => (complete ? '✓ ' : '□ ') + text).join('\n\n');
  }
  function turnPage(delta) {
    page = Math.min(briefingPages(surface, pageText()) - 1, Math.max(0, page + delta));
    dirty = true;
  }
  function handleAction(name, event) {
    if (!running || disposed) return;
    if (event?.type === 'keydown') usePad(false);
    else if (event?.detail?.gamepad) usePad(true);
    dirty = true;
    if (popupOpen()) {
      story.action(name);
      zones = [];
      pressing = null;
      if (!story.active()) { controls.reset(); sync(event); }
      return;
    }
    if (name === 'save' || name === 'load') return action(name, event);
    if (mode === 'briefing') {
      if (name === 'back' || name === 'accept' || name === 'pause') switchTo(reviewing || 'pause');
      if (name === 'left' || name === 'up') turnPage(-1);
      if (name === 'right' || name === 'down') turnPage(1);
      return;
    }
    if (name === 'back' || name === 'pause') {
      if (mode === 'world') switchTo('pause');
      else if (mode === 'pause' && !transferBlocked) switchTo('world', event);
      else if (mode !== 'menu') switchTo('menu');
      return;
    }
    const delta = name === 'up' || name === 'left' ? -1 : name === 'down' || name === 'right' ? 1 : 0;
    if (deciding()) {
      // Two prompts can replace one another without changing engine mode.
      if (dialogue.choiceEvent() !== paintedChoice) return;
      if (delta) dialogue.move(delta);
      if (name === 'accept' && dialogue.choose()) {
        // A queued answer is locked until the current speaker finishes.
        zones = [];
        pressing = null;
        sync(event);
      }
    } else if (mode === 'world') {
      if (name === 'activate' && !m._nolf_campaign_exiting()) {
        const yaw = m._nolf_campaign_yaw(), pitch = m._nolf_campaign_pitch();
        const flat = Math.cos(pitch);
        if (m._nolf_campaign_activate(Math.sin(yaw) * flat, Math.sin(pitch), Math.cos(yaw) * flat)) {
          // A scene skip may synchronously stop speech and start the next
          // scene. Consume those events before another audio callback fires.
          events();
          if (!showFailure()) sync(event);
        }
      }
    } else if (items.some(item => !item.disabled)) {
      if (delta) {
        do { selected = (selected + delta + items.length) % items.length; }
        while (items[selected].disabled);
      }
      if (name === 'accept' && !items[selected].disabled) action(items[selected].action, event);
    }
  }
  function hit(detail) {
    if (!running || disposed || detail.inside === false || detail.captured) return;
    const x = detail.x * canvas.width / 640, y = detail.y * canvas.height / 480;
    return zones.find(z => x >= z.x && x < z.x + z.width && y >= z.y && y < z.y + z.height);
  }
  function pointerMove(detail) {
    const zone = hit(detail);
    if (!zone) return;
    usePad(false);
    if (zone.kind === 'choice') {
      const current = dialogue.current();
      if (current && dialogue.choiceEvent() === paintedChoice) dialogue.move(zone.index - current.selected);
    } else if (zone.kind === 'menu') selected = zone.index;
    dirty = true;
  }
  function pointerButton(detail) {
    if (detail.button !== 0) return;
    const zone = hit(detail);
    if (detail.pressed) {
      pressing = zone;
      return;
    }
    const old = pressing;
    pressing = null;
    if (!zone || zone.index !== old?.index || zone.kind !== old.kind) return;
    pointerMove(detail);
    if (zone.kind === 'popup') return handleAction(['back', 'left', 'right'][zone.index]);
    if (zone.kind === 'briefing')
      return zone.index === 0 ? switchTo(reviewing || 'pause') : turnPage(zone.index === 1 ? -1 : 1);
    handleAction('accept');
  }
  function move(input, dt) {
    m._nolf_campaign_look(input.yaw, input.pitch);
    const swimming = m._nolf_campaign_swimming();
    if ((!input.forward && !input.right && !(swimming && input.up)) || !dt) return;
    const yaw = m._nolf_campaign_yaw(), pitch = swimming ? m._nolf_campaign_pitch() : 0;
    const ahead = input.forward * Math.cos(pitch);
    const vertical = swimming ? input.up + input.forward * Math.sin(pitch) : 0;
    const step = (input.run ? 160 : 90) * dt / Math.max(1, Math.hypot(ahead, input.right, vertical));
    const dx = (Math.sin(yaw) * ahead + Math.cos(yaw) * input.right) * step;
    const dz = (Math.cos(yaw) * ahead - Math.sin(yaw) * input.right) * step;
    if (swimming) m._nolf_campaign_swim(dx, vertical * step, dz);
    else m._nolf_campaign_walk(dx, dz);
  }
  function showFailure() {
    if (!m._nolf_campaign_failed()) return false;
    audio.reset();
    dialogue.reset();
    switchTo('failure');
    return true;
  }
  function advance(input, dt) {
    if (engine === 'gameplay' && !m._nolf_campaign_exiting() && !m._nolf_campaign_failed())
      move(input, dt);
    if (!m._nolf_campaign_failed() && !m._nolf_campaign_tick(dt))
      throw new Error('Could not advance the campaign.');
    opacity = Math.max(0, Math.min(1, opacity + fadeSpeed * dt));
    events();
    if (showFailure()) return;
    if (m._nolf_campaign_exiting()) {
      const left = m._nolf_campaign_fade_remaining();
      if (left > 0) opacity = 1 - left / m._nolf_campaign_fade_seconds();
      else transfer();
    }
    sync();
  }
  function paint() {
    const {width, height} = canvas;
    const pointer = mode === 'menu' ? m._nolf_campaign_menu(width, height)
      : m._nolf_campaign_render(width, height);
    if (!pointer || pointer + pixels.data.length > m.HEAPU8.length)
      throw new Error('Could not present the campaign frame.');
    // Texture loading may have grown WASM memory during render.
    pixels.data.set(m.HEAPU8.subarray(pointer, pointer + pixels.data.length));
    surface.putImageData(pixels, 0, 0);
    audio.frameReady();
    const choice = mode === 'world' && !popupOpen() ? dialogue.choiceEvent() : null;
    if (choice !== paintedChoice && pressing?.kind === 'choice') pressing = null;
    paintedChoice = choice;
    zones = popupOpen() ? story.draw(gamepad, controls.activateKey()) : drawHud(surface, {
      mission:story.caption(),
      mode, title:mode === 'menu' ? title : missionTitle, briefing:pageText(), reviewing:!!reviewing, page,
      world:mode === 'menu' ? '' : world, items, selected,
      dialogue:dialogue.current(), objectives, showObjectives, notice:message,
      fade:mode === 'world' ? opacity : 0, gamepad, canSave:canSave(), canLoad:canLoad(),
      canSkip:mode === 'world' && !m._nolf_campaign_exiting() && !!m._nolf_campaign_can_skip(),
      canInteract:mode === 'world' && !m._nolf_campaign_exiting() && !m._nolf_campaign_camera_active(),
      interaction:mode === 'world' && !choice ? m._nolf_campaign_interaction?.() || 0 : 0,
      activateKey:controls.activateKey(),
      saveKey:controls.shortcut('save'), loadKey:controls.shortcut('load')
    });
    dirty = false;
  }
  function frame(time) {
    if (!running || disposed) return;
    try {
      const elapsed = lastFrame == null ? 0 : time - lastFrame;
      if (lastFrame == null || nextFrame == null || time + .5 >= nextFrame) {
        // Keep presentation cadence independent of the physical refresh rate.
        // Simulation uses real elapsed time. Never replay missed frames after
        // a pause or a stall longer than one additional frame interval.
        const restart = lastFrame == null || nextFrame == null || time - nextFrame >= frameMs;
        nextFrame = (restart ? time : nextFrame) + frameMs;
        lastFrame = time;
        const dt = Math.max(0, Math.min(.1, elapsed / 1000));
        if (lifetime > 0 && (lifetime -= dt) <= 0) {
          say(deferredWarning);
          deferredWarning = '';
        }
        const input = controls.sample(dt);
        if (mode === 'world') {
          story.tick(dt);
          if (deferredWarning && !message && !story.active() && !story.caption()) {
            say(deferredWarning);
            deferredWarning = '';
          }
          advance(input, dt);
          dirty = true;
        }
        if (dirty && !disposed) paint();
      }
      if (!disposed) raf = host.requestAnimationFrame(frame);
    } catch (error) { crash(error); }
  }
  function captureLost() {
    if (running && !disposed && engine === 'gameplay') switchTo('pause');
  }
  function cancelPress() { pressing = null; }
  function visibilityChanged() {
    if (canvas.ownerDocument?.hidden) blur();
  }
  function blur() {
    cancelPress();
    if (running && !disposed && mode === 'world') switchTo('pause');
  }
  function start() {
    if (running || disposed) throw new Error('This campaign preview is no longer available.');
    missionCount = m._nolf_campaign_init();
    if (!missionCount) throw new Error('Could not read the NOLF campaign index.');
    preferencesChanged(ctx.preferences?.values?.());
    updateItems();
    paint();
    running = true;
    engine = 'menu';
    ctx.showRuntime(engine);
    canvas.focus({preventScroll:true});
    host.addEventListener('blur', blur);
    host.addEventListener('pointercancel', cancelPress);
    canvas.ownerDocument?.addEventListener('visibilitychange', visibilityChanged);
    raf = host.requestAnimationFrame(frame);
  }
  function dispose() {
    if (disposed) return;
    disposed = true;
    running = false;
    if (raf != null) host.cancelAnimationFrame(raf);
    host.removeEventListener('blur', blur);
    host.removeEventListener('pointercancel', cancelPress);
    canvas.ownerDocument?.removeEventListener('visibilitychange', visibilityChanged);
    controls.dispose();
    dialogue.reset();
    void audio.dispose().catch(error => ctx.log(String(error)));
  }
  return {
    start, dispose, preferencesChanged, pointerMove, pointerButton, captureLost, retrySave,
    state:() => engine,
    captureIntent:() => !disposed && engine === 'gameplay',
    controllerChanged(detail) {
      if (detail?.activeIndex == null || detail.selection === 'disabled') usePad(false);
    },
    controllerFrame({gamepad:pad} = {}) {
      if (pad?.buttons?.some(b => b?.pressed) || pad?.axes?.some(v => Math.abs(v) > .3))
        usePad(true);
    }
  };
}
