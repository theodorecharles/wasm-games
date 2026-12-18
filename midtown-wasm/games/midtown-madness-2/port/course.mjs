// Original time trial. A gate is a cylinder around a supplied point, with
// no heading restriction. The radius is the challenge setting, independent
// of the original file's ambiguous fifth column. Times use simulation ticks.
const hz = 120;
const halfHeight = 3;
const maxSplits = 65536;
const coordinate = n => Number.isFinite(n) && Number.isFinite(Math.fround(n));

function check(condition, field) {
  if (!condition) throw new Error('Invalid course ' + field);
}

function point(p) {
  check(p && [p.x, p.y, p.z].every(coordinate), 'point');
  return {...p};
}

// Keep the save independent of the archive. This short checksum identifies
// a changed layout or challenge setting, without serializing the route.
function courseId(race, start, gates, laps, radius) {
  const description = JSON.stringify([race.city, race.id, race.mode, laps, radius,
    [start, ...gates].map(p => [p.x, p.y, p.z])]);
  let hash = 2166136261;
  for (let i = 0; i < description.length; ++i) {
    hash = Math.imul(hash ^ description.charCodeAt(i), 16777619);
  }
  return (hash >>> 0).toString(16).padStart(8, '0');
}

// Intersect the horizontal chord interval with the height interval.
// Moving only vertically or waiting in a gate never earns a split.
function entryTime(a, b, gate, radius, cursor) {
  const dx = b[0] - a[0], dy = b[1] - a[1], dz = b[2] - a[2];
  const length = Math.hypot(dx, dz);
  if (!length) return null;
  const ux = dx / length, uz = dz / length;
  const x = gate.x - a[0], y = gate.y - a[1], z = gate.z - a[2];
  // Test actual occupancy before computing the chord. For an exact
  // boundary start, subtracting nearly equal projections can yield a
  // tiny positive time and incorrectly award a split on the first move.
  if (Math.hypot(x - dx * cursor, z - dz * cursor) <= radius &&
      Math.abs(y - dy * cursor) <= halfHeight) return null;
  const along = x * ux + z * uz, across = x * uz - z * ux;
  if (Math.abs(across) > radius) return null;
  const reach = Math.sqrt(radius * radius - across * across);
  let enter = (along - reach) / length, leave = (along + reach) / length;
  if (dy) {
    const t0 = (y - halfHeight) / dy, t1 = (y + halfHeight) / dy;
    enter = Math.max(enter, Math.min(t0, t1));
    leave = Math.min(leave, Math.max(t0, t1));
  } else if (Math.abs(y) > halfHeight) return null;
  return enter <= 1 && enter <= leave ? enter : null;
}

export function createCourse(race, {laps = 1, radius = 10} = {}) {
  check(Array.isArray(race?.checkpoints) && race.checkpoints.length > 0 &&
    race.checkpoints.length <= maxSplits, 'markers');
  check(Number.isSafeInteger(laps) && laps > 0, 'laps');
  check(coordinate(radius) && Math.fround(radius) > 0, 'radius');
  const start = point(race.start);
  const gates = Array.from(race.checkpoints, point);
  if (race.mode === 'circuit') gates.push(start);
  else laps = 1;
  const count = gates.length, total = count * laps;
  check(total <= maxSplits, 'split count');
  const course = courseId(race, start, gates, laps, radius);
  const origin = [start.x, start.y, start.z];
  let ticks = 0, position = origin, splits = [];

  function snapshot() {
    const passed = splits.length, finished = passed === total;
    const elapsed = finished ? splits.at(-1) : ticks / hz;
    const lap = Math.min(laps, Math.floor(passed / count) + 1);
    const lapTimes = [];
    for (let i = count - 1; i < passed; i += count) {
      lapTimes.push(splits[i] - (i < count ? 0 : splits[i - count]));
    }
    const lapTime = elapsed - (lap === 1 ? 0 : splits[(lap - 1) * count - 1]);
    return {elapsed, lap, laps, lapTime, lapTimes, splits: splits.slice(), passed, total,
      target: finished ? null : {...gates[passed % count]}, finished};
  }

  function advance(seconds, pose) {
    check(Number.isFinite(seconds) && seconds >= 0, 'time');
    const next = Math.round(seconds * hz);
    check(Number.isSafeInteger(next) && next >= ticks && Math.abs(next - seconds * hz) < 1e-6,
      'simulation tick');
    check((Array.isArray(pose) || ArrayBuffer.isView(pose)) && pose.length === 12 &&
      Array.from(pose).every(coordinate), 'pose');
    if (next === ticks || splits.length === total) return snapshot();
    const end = [pose[9], pose[10], pose[11]];
    let cursor = 0;
    while (splits.length < total) {
      const t = entryTime(position, end, gates[splits.length % count], radius, cursor);
      // A newly active gate that already contains the player requires exit
      // and re-entry. Distinct gates can be crossed in one long update.
      if (t === null || t <= cursor) break;
      const split = (ticks + (next - ticks) * t) / hz;
      if (split <= (splits.at(-1) ?? 0)) break;
      splits.push(split);
      cursor = t;
    }
    ticks = next;
    position = end;
    return snapshot();
  }

  function save() {
    return {version: 1, course, ticks, position: position.slice(), splits: splits.slice()};
  }

  function restore(data) {
    check(data?.version === 1 && data.course === course, 'save layout');
    check(Number.isSafeInteger(data.ticks) && data.ticks >= 0, 'save time');
    check(Array.isArray(data.position) && data.position.length === 3 &&
      origin.every((value, i) => coordinate(data.position[i]) &&
        (data.ticks > 0 || value === data.position[i])), 'save position');
    check(Array.isArray(data.splits) && data.splits.length <= total, 'save splits');
    let last = 0;
    for (const split of data.splits) {
      check(Number.isFinite(split) && split > last && split <= data.ticks / hz, 'save split time');
      last = split;
    }
    // All presentation fields, including lap counters, are derived.
    ticks = data.ticks;
    position = data.position.slice();
    splits = data.splits.slice();
    return snapshot();
  }

  return Object.freeze({advance, snapshot, save, restore});
}
