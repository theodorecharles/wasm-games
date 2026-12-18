import { createCourse } from './course.mjs';
import { createGhost, interpolateGhostFrame } from './ghost.mjs';
import { eventRules } from './event-rules.mjs';

// These are original time-trial rules. Use the selected path's recorded
// positions, with a fixed gate size independent of ambiguous CSV fields.
const radius = 10;
const maxReplay = 600;
// A timed challenge requires continuity from the starting surface. Keep all
// original positions available separately in the free-placement inspector.
export function planTrial(race, graph) {
  const report = graph.event(race);
  const excluded = [];
  const checkpoints = race.checkpoints.filter((point, i) => {
    if (report.legs[i].fromStart) return true;
    excluded.push(i + 1);
    return false;
  });
  if (!report.start || !checkpoints.length) return null;
  return {...race, excluded, checkpoints};
}
function requireData(ok, label) {
  if (!ok) throw new Error('Incompatible ' + label);
}

export function trialKey(race, model, laps, skill = 'trial') {
  const rules = eventRules(race, skill);
  requireData(!rules || rules.laps === laps, 'preset laps');
  const id = createCourse(race, {laps, radius}).save().course;
  const key = [race.city, race.id, model, laps, 'v1', id].join(':');
  return rules ? key + ':preset1:' + skill + ':' + (rules.seconds ?? 'laps') : key;
}

function readGhost(data, elapsed) {
  const ghost = createGhost();
  requireData(data?.start === 0 && data.end === elapsed && ghost.restore(data), 'ghost recording');
  return ghost;
}

function withPose(state, frame) {
  const next = {...state, ...frame};
  if ('heading' in state) next.heading = Math.atan2(-frame.pose[6], frame.pose[8]) + 0;
  return next;
}

// Long rigid vehicles can bridge a concave grade. Score and navigate on
// the indexed street, while retaining actual body height for rendering.
export function roadPose(state) {
  if (!Number.isFinite(state.deck) || state.pose[10] === state.deck) return state.pose;
  const pose = state.pose.slice();
  pose[10] = state.deck;
  return pose;
}

function finishFrame(previous, tick, seconds) {
  const fraction = (seconds - previous.seconds) / (tick.seconds - previous.seconds);
  const frame = interpolateGhostFrame(previous, tick, fraction);
  const speed = previous.speed + (tick.speed - previous.speed) * fraction;
  const result = withPose(tick, {...frame, seconds, speed});
  for (const field of ['deck','sideSpeed','yawRate']) {
    if (Number.isFinite(previous[field]) && Number.isFinite(tick[field])) {
      result[field] = previous[field] + (tick[field] - previous[field]) * fraction;
    }
  }
  return result;
}

export function createTrial(motion, {race, model, skill = 'trial', laps = 1, best = null, resume = null,
  replay = false, showGhost = true}) {
  const rules = eventRules(race,skill);
  const limit = rules?.seconds ?? Infinity;
  const key = trialKey(race, model, laps, skill);
  const gates = race.checkpoints.slice();
  if (race.mode === 'circuit') gates.push(race.start);
  else laps = 1;
  const following = progress => progress.passed + 1 < progress.total ?
    gates[(progress.passed + 1) % gates.length] : null;
  let reference = null;
  if (best) {
    requireData(best.elapsed <= limit && best.splits?.length === gates.length * laps && best.elapsed === best.splits.at(-1) &&
      best.splits.every((n, i) => Number.isFinite(n) && n > (best.splits[i - 1] ?? 0)), 'best splits');
    if (best.ghost) reference = readGhost(best.ghost, best.elapsed);
  }
  if (replay) requireData(reference && !resume, 'replay');
  let course, progress, recording, state, delay, expired;
  function reset() {
    if (progress?.finished && !replay && (!best || progress.elapsed < best.elapsed)) {
      best = result();
      reference = best.ghost ? readGhost(best.ghost, best.elapsed) : null;
    }
    course = createCourse(race, {laps, radius});
    progress = course.snapshot();
    state = motion.reset();
    delay = replay ? 0 : 3;
    expired = false;
    recording = createGhost();
    recording.record(0, state.pose, 0, 0);
    if (replay) play(0);
    return current();
  }
  function restore(data) {
    requireData(data?.version === 1 && data.key === key && data.skill === rules?.skill &&
      Number.isFinite(data.delay) && data.delay >= 0 && data.delay <= 3, 'trial save');
    const saved = course.restore(data.course);
    requireData(!saved.finished && saved.elapsed < limit && (!data.delay || saved.elapsed === 0) &&
      data.motion?.ticks === data.course.ticks, 'trial clock');
    const restored = motion.restore(data.motion);
    const deck = roadPose(restored);
    const matches = (pose, position) => position && pose.slice(9).every((v, i) => Math.abs(v - position[i]) < .001);
    if (saved.elapsed > 0) requireData(matches(deck, data.course.position), 'trial position');
    else requireData(matches(restored.pose, state.pose.slice(9)) && restored.speed === 0, 'trial start');
    const trace = data.ghost ? readGhost(data.ghost, saved.elapsed) : null;
    if (trace) {
      const end = trace.sample(saved.elapsed);
      // Before chassis lift, the saved ghost endpoint sat exactly on the
      // contact deck. Preserve those bytes only for an exact old record.
      const prior = deck[10] < restored.pose[10] && data.motion.y === deck[10] &&
        deck.slice(9).every((v, i) => end?.pose[i + 9] === v && data.course.position[i] === v) &&
        end.wheelAngle === Math.fround(restored.wheelAngle) &&
        end.signedDistance === Math.fround(restored.signedDistance);
      requireData(prior || matches(restored.pose, end?.pose.slice(9)), 'trial replay position');
    }
    state = restored;
    progress = saved;
    recording = trace;
    delay = data.delay;
  }
  function save() {
    if (replay || progress.finished || expired) throw new Error('Only an unfinished timed run can be saved');
    return {version: 1, key, city: race.city, event: race.id, model, laps, delay, ...(rules ? {skill} : {}),
      motion: motion.save(), course: course.save(), ghost: recording?.save() ?? null};
  }
  function result() {
    if (replay || expired || !progress.finished) return null;
    return {elapsed: progress.elapsed, splits: progress.splits.slice(), ghost: recording?.save() ?? null};
  }
  function current() {
    return {state, course: progress, following: following(progress), radius, rules, expired,
      remaining: rules?.seconds ? Math.max(0,limit-progress.elapsed) : null,
      best, countdown: delay || null, replay,
      ghost: showGhost && !replay ? reference?.sample(progress.elapsed) ?? null : null};
  }
  function play(dt) {
    // Presentation uses the recorded split times. Re-evaluating a compressed
    // path against gates could alter the result between samples.
    const elapsed = Math.min(best.elapsed, progress.elapsed + dt);
    const frame = reference.sample(elapsed);
    requireData(frame, 'replay frame');
    // V1 stores signed travel. Derive the final speed from the last
    // recorded segment so the result is independent of frame rate.
    const end = elapsed === best.elapsed;
    const start = end ? (best.ghost.count - 2) / best.ghost.hz : progress.elapsed;
    const travel = frame.signedDistance - (end ? reference.sample(start) : state).signedDistance;
    const delta = elapsed - start;
    const speed = delta > 0 ? travel / delta : state.speed;
    state = withPose(state, {...frame, seconds: elapsed, speed, reverse: speed < 0});
    const splits = best.splits.filter(t => t <= elapsed), passed = splits.length;
    const finished = passed === best.splits.length;
    const count = gates.length;
    const lap = Math.min(laps, Math.floor(passed / count) + 1);
    const lapTimes = [];
    for (let i = count - 1; i < passed; i += count) {
      lapTimes.push(splits[i] - (splits[i - count] ?? 0));
    }
    progress = {elapsed, lap, laps, lapTimes, lapTime: elapsed - (splits[(lap - 1) * count - 1] ?? 0),
      splits, passed, total: best.splits.length, finished, target: finished ? null : gates[passed % count]};
  }
  function advance(dt, controls) {
    requireData(Number.isFinite(dt) && dt >= 0, 'frame time');
    if (progress.finished || expired) return current();
    dt = Math.min(dt, .25);
    if (replay) {
      play(dt);
      return current();
    }
    if (delay) {
      const wait = Math.min(delay, dt);
      delay -= wait;
      dt -= wait;
    }
    if (dt > 0) {
      // A render frame can run several physics steps. Retain the immediately
      // preceding tick, including when no recording is available.
      let previous = state;
      const advanced = motion.advance(dt, controls, tick => {
        progress = course.advance(tick.seconds, roadPose(tick));
        // Limits are integral seconds on the same 120 Hz clock as motion.
        // A last gate entered on the final tick counts before expiration.
        if (!progress.finished && tick.seconds >= limit) {
          expired = true;
          return false;
        }
        previous = progress.finished && progress.elapsed < tick.seconds ?
          finishFrame(previous, tick, progress.elapsed) : tick;
        if (progress.elapsed > maxReplay ||
            !recording?.record(progress.elapsed, previous.pose, previous.wheelAngle, previous.signedDistance)) recording = null;
        return !progress.finished;
      });
      state = progress.finished ? previous : advanced;
    }
    return current();
  }
  reset();
  if (resume) restore(resume);
  return Object.freeze({key, reset, save, result, current, advance});
}
