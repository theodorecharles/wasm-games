// Independent timed-run display. All times and positions come from the
// session. Rendering never advances a timer or changes course progress.
const validTime = value => Number.isFinite(value) && value >= 0;
const millis = value => Math.round(value * 1000);
const count = value => Number.isSafeInteger(value) && value >= 0 ? value : 0;

// Use the same rounding for the menu, result message and HUD. Direct
// toFixed on a half-millisecond can disagree with the clock by 1 ms.
export function formatSeconds(seconds) {
  return (millis(seconds) / 1000).toFixed(3) + ' s';
}

function clock(seconds) {
  if (!validTime(seconds)) return '—';
  const ms = millis(seconds);
  return Math.floor(ms / 60000) + ':' + String(Math.floor(ms / 1000) % 60).padStart(2, '0') +
    '.' + String(ms % 1000).padStart(3, '0');
}

function comparison(course, best, record, replay) {
  const index = (course.splits?.length ?? 0) - 1;
  // A ghost has no opponent to compare with. Show the time spent
  // between the last two gates (from the start for the first gate).
  if (replay) {
    if (index < 0) return ['—', 'First gate', 'none'];
    const sector = course.splits[index] - (course.splits[index - 1] ?? 0);
    return [clock(sector), 'Gate ' + (index + 1), 'none'];
  }
  if (course.finished && !record) return ['—', record === null ? 'Not saved' : 'Checking best', 'none'];
  const current = course.finished ? course.elapsed : course.splits?.[index];
  const prior = course.finished ? record.previous : best?.splits?.[index];
  if (course.finished && prior === null) return ['—', 'First finish', 'none'];
  if (!validTime(current) || !validTime(prior)) {
    const reason = !validTime(best?.elapsed) ? 'No best yet' : index < 0 ? 'First gate' : 'No prior split';
    return ['—', reason, 'none'];
  }
  // Compare at the same precision as the displayed clocks, including ties.
  const diff = millis(current) - millis(prior);
  const text = (diff < 0 ? '−' : diff > 0 ? '+' : '') + (Math.abs(diff) / 1000).toFixed(3) + ' s';
  if (course.finished && record.improved) {
    return [diff === 0 ? '<1 ms' : text, 'vs prior best', 'ahead'];
  }
  if (diff < 0) return [text, 'Ahead of best', 'ahead'];
  if (diff > 0) return [text, 'Behind best', 'behind'];
  return [text, 'Even with best', 'even'];
}

const directions = ['Ahead', 'Ahead right', 'Right', 'Behind right', 'Behind', 'Behind left', 'Left', 'Ahead left'];
function bearing(target, pose) {
  if (!target || pose?.length !== 12) return ['—', 'No target', null];
  const dx = target.x - pose[9], dz = target.z - pose[11];
  const distance = Math.hypot(dx, dz);
  if (!Number.isFinite(distance)) return ['—', 'No target', null];
  if (distance < 0.5) return ['0 m', 'At gate', null];
  const range = distance >= 999.5 ? (distance / 1000).toFixed(2) + ' km' : Math.round(distance) + ' m';
  // Matrix34 row 2 is the local back axis. Project -Z into XZ, ignoring
  // pitch and roll. Screen clockwise is positive, irrespective of gear.
  const fx = -pose[6], fz = -pose[8];
  if (!(Math.hypot(fx, fz) > 1e-6)) return [range, 'No bearing', null];
  const angle = Math.atan2(fx * dz - fz * dx, fx * dx + fz * dz);
  const sector = (Math.round(angle * 4 / Math.PI) + 8) % 8;
  return [range, directions[sector], Math.round(angle * 180 / Math.PI)];
}

/** Create once for #challengeHud. draw() takes seconds and a motion snapshot. */
export function createHud(container) {
  const make = (parent, name, label = '') => {
    const node = container.ownerDocument.createElement('span');
    node.className = 'run-' + name;
    if (label) node.textContent = label;
    parent.append(node);
    return node;
  };
  function metric(parent, name) {
    const node = make(parent, name);
    return {node, label: make(node, 'label'), value: make(node, 'value'), note: make(node, 'note')};
  }
  function text(node, value) {
    if (node.textContent !== value) node.textContent = value;
  }
  function set(field, label, value, note) {
    text(field.label, label);
    text(field.value, value);
    text(field.note, note);
  }

  container.replaceChildren();
  container.setAttribute('role', 'group');
  container.setAttribute('aria-label', 'Timed run');
  // Keep size containment on the instruments so the cue can center on the view.
  const instruments = make(container, 'instruments');
  const strip = make(instruments, 'strip');
  const timer = metric(strip, 'clock'), lap = metric(strip, 'lap'), nav = metric(strip, 'nav');
  const gap = metric(strip, 'gap'), speed = metric(strip, 'speed');
  timer.value.setAttribute('role', 'timer');
  const dial = make(nav.node, 'dial'), needle = make(dial, 'needle');
  dial.setAttribute('aria-hidden', 'true');
  const track = make(instruments, 'track'), progress = make(track, 'progress');
  track.setAttribute('role', 'progressbar');
  track.setAttribute('aria-label', 'Gates passed');
  const cue = make(container, 'cue');
  cue.setAttribute('aria-hidden', 'true'); // Announce once through the status below.
  const recovery = make(container, 'recovery');
  recovery.setAttribute('aria-hidden', 'true');
  const status = make(container, 'status');
  status.setAttribute('role', 'status');
  status.setAttribute('aria-atomic', 'true');

  let previousMode, previousGap, previousGear, previousAngle, previousPassed, previousTotal;
  let armed = false;
  function startCue(label) {
    if (cue.hidden !== !label) cue.hidden = !label;
    if (cue.textContent === label) return;
    text(cue, label);
    cue.setAttribute('data-phase', label === 'GO' ? 'go' : 'count');
  }
  function clear() {
    armed = false;
    startCue('');
    recovery.hidden = true;
    text(recovery, '');
    container.hidden = true;
    text(status, '');
  }
  function draw({course, state, best, countdown = null, paused = false, expired = false,
      remaining = null, replay = false, record}) {
    if (!course || !state) return clear();
    const total = count(course.total), passed = Math.min(total, count(course.passed));
    const laps = count(course.laps) || 1, current = Math.min(laps, count(course.lap) || 1);
    const finished = course.finished;
    const [delta, description, comparisonState] = comparison(course, best, record, replay);
    const live = !finished && !paused && !expired && !replay;
    const counting = live && validTime(countdown) && countdown > 0;
    // The trial can step directly from a positive delay to elapsed race time.
    // An early saved run or a replay must never imply a new start.
    const go = live && armed && (countdown === null || countdown === 0) &&
      validTime(course.elapsed) && course.elapsed < 0.8;
    armed = counting || go;
    startCue(counting ? String(Math.ceil(countdown)) : go ? 'GO' : '');
    const waiting = counting || (go && countdown === 0);
    const limited = !replay && !finished && validTime(remaining);
    const warning = limited && remaining > 0 && remaining <= 10;
    const mode = expired ? 'expired' : finished ? 'finished' : paused ? 'paused' : waiting ? 'ready'
      : warning ? 'warning' : 'racing';
    const title = expired ? 'Time up' : replay ? paused ? 'Paused' : 'Replay'
      : finished ? record?.improved ? 'New best' : 'Finished'
      : paused ? 'Paused' : waiting && countdown > 0 ? 'Start in' : limited ? 'Time left' : 'Run time';
    const time = waiting ? (countdown > 0 ? String(Math.ceil(countdown)) : 'Go') :
      clock(limited ? remaining : course.elapsed);
    const bestTime = finished && record ? (record.improved ? course.elapsed : record.previous) : best?.elapsed;
    set(timer, title, time, 'Best ' + clock(bestTime));
    if (laps > 1) {
      const lapTime = finished && validTime(course.lapTimes?.at(-1)) ? course.lapTimes.at(-1) : course.lapTime;
      set(lap, 'Lap ' + current + ' / ' + laps, clock(lapTime), passed + '/' + total + ' gates');
    } else {
      set(lap, 'Gates', passed + ' / ' + total, total - passed + ' left');
    }
    set(gap, replay ? 'Last sector' : finished ? 'Final gap' : 'Split', delta, description);

    const target = passed + 1 === total ? 'Finish gate' : 'Gate ' + (passed + 1);
    const [range, direction, angle] = bearing(finished ? null : course.target, state.pose);
    if (!finished) set(nav, target, range, direction);
    else if (laps > 1 && course.lapTimes?.length) {
      let fastest = 0;
      for (let i = 1; i < course.lapTimes.length; i++) {
        if (course.lapTimes[i] < course.lapTimes[fastest]) fastest = i;
      }
      set(nav, 'Fastest lap', clock(course.lapTimes[fastest]), 'Lap ' + (fastest + 1));
    } else {
      set(nav, 'Finish', 'Complete', 'All gates');
    }
    const reverse = state.reverse ?? state.speed < 0;
    const velocity = Number.isFinite(state.speed) ? String(Math.round(Math.abs(state.speed) * 3.6)) : '—';
    set(speed, reverse ? 'R · Reverse' : 'D · Drive', velocity, 'km/h');
    const blocked = live && !waiting && state.speed === 0 &&
      (state.reason === 'Boundary footprint' || state.reason === 'Insufficient indexed ground');
    const hint = !blocked ? '' : reverse
      ? 'Reverse selected. Accelerate to back out or press R for drive.'
      : 'Road edge. Press R for reverse, then accelerate to back out.';
    if (recovery.hidden !== !hint) recovery.hidden = !hint;
    text(recovery, hint);

    // Keep DOM nodes stable and avoid announcing the ticking clock on every frame.
    if (previousMode !== mode) {
      strip.setAttribute('data-mode', mode);
      previousMode = mode;
    }
    if (previousGap !== comparisonState) {
      gap.node.setAttribute('data-gap', comparisonState);
      previousGap = comparisonState;
    }
    if (previousGear !== reverse) {
      speed.node.setAttribute('data-gear', reverse ? 'R' : 'D');
      previousGear = reverse;
    }
    if (previousAngle !== angle) {
      needle.hidden = angle === null;
      if (angle !== null) needle.style.transform = 'rotate(' + angle + 'deg)';
      previousAngle = angle;
    }
    if (previousPassed !== passed || previousTotal !== total) {
      track.setAttribute('aria-valuemax', String(total || 1));
      track.setAttribute('aria-valuenow', String(passed));
      progress.style.width = (total ? passed / total * 100 : 0) + '%';
      previousPassed = passed;
      previousTotal = total;
    }
    if (container.hidden) container.hidden = false;
    text(status, expired ? 'Time up. ' + passed + ' of ' + total + ' gates.' :
      finished ? (replay ? 'Replay complete' : title) + ' in ' + time + '. ' +
        description + (delta === '—' ? '' : (replay ? ' sector ' : ' ') + delta)
      : paused ? title : go ? 'Go' : counting ? title + ' ' + time
      : (replay ? 'Replay. ' : warning ? 'Final ten seconds. ' : '') + 'Lap ' + current + ' of ' + laps + '. ' + target +
        (delta === '—' ? '' : '. ' + description + (replay ? ' sector ' : ' ') + delta) + (hint ? '. ' + hint : ''));
  }
  clear();
  return Object.freeze({draw, clear});
}
