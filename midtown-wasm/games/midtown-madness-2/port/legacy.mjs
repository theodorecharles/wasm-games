import {createGhost} from './ghost.mjs';
import {createMotion} from './motion.mjs';
import {worldFrame} from './placement.mjs';
import {buildSurfaces} from './surfaces.mjs';
import {createTrial, trialKey} from './trial.mjs';

// Only the compatibility path needs the discarded sidewalk triangles. Keep
// this separate from the current graph, floor sampler and collision query.
const previous = new WeakMap();
const maxDrop = .05; // The largest measured shift at the four London gates was .0468 m.

// Compare with the complete canonical save written by the trial. An unknown
// property, sparse array, missing field or silently normalized value fails.
function identical(input, canonical) {
  if (!canonical || typeof canonical !== 'object') return input === canonical;
  if (!input || typeof input !== 'object' || Object.getPrototypeOf(input) !== Object.getPrototypeOf(canonical))
    return false;
  const keys = Reflect.ownKeys(canonical);
  return keys.length === Reflect.ownKeys(input).length && keys.every(key => {
    const field = Object.getOwnPropertyDescriptor(input, key);
    return field && Object.hasOwn(field, 'value') && identical(field.value, canonical[key]);
  });
}

function matchingPosition(position, pose) {
  return position.length === 3 && position.every((v,i) => v === pose[i+9]);
}

// A restored ghost keeps a provisional endpoint between its regular 10 Hz
// samples. Re-record at the exact same time, preserving every earlier frame.
function adjustRecording(resume, start, oldState, state) {
  const time = oldState.seconds;
  if (time > 600) return resume.ghost === null;
  const ghost = createGhost();
  if (!ghost.restore(resume.ghost)) return false;
  const initial = ghost.sample(0);
  if (!initial || initial.wheelAngle !== 0 || initial.signedDistance !== 0 ||
      !matchingPosition(initial.pose.subarray(9), start.pose)) return false;
  const replace = s => ghost.record(time, s.pose, s.wheelAngle, s.signedDistance);
  // Require the exact old orientation, position, steering and travel before
  // replacing any bytes. createTrial alone allows a small position tolerance.
  if (!replace(oldState) || !identical(resume.ghost, ghost.save()) || !replace(state)) return false;
  const next = ghost.save();
  // 36 bytes per frame encode to 48 base64 characters with no padding.
  if (next.count !== resume.ghost.count || next.data.slice(0,-48) !== resume.ghost.data.slice(0,-48))
    return false;
  resume.ghost = next;
  return true;
}

// Called only after a normal restore failed. This proposes a new in-memory
// record. The caller owns confirmation and any subsequent explicit save.
export async function recoverLegacy(data, context) {
  try {
    const {city, surfaces, graph, origin, wheels, bound, probe, walls, tune, race, model, laps} = context;
    if (data?.city !== race.city || data.event !== race.id || data.model !== model ||
        data.laps !== laps || data.key !== trialKey(race,model,laps) || data.delay !== 0 ||
        !(data.motion?.ticks > 0) || !surfaces.stats.remoteSidewalks) return null;
    const {body, y} = data.motion;
    const [x,z] = body;
    if (![x,y,z].every(Number.isFinite)) return null;
    const road = surfaces.below(x,z,y+.001);
    if (road?.face.surface !== 'road' || road.face.instance ||
        !(y-road.y > .001 && y-road.y <= maxDrop) || !city.contains(road.face.room,x,z)) return null;
    const root = graph.component(surfaces.below(origin[9],origin[11],origin[10]+1)?.face);
    if (!Number.isInteger(root) || root < 0 || graph.component(road.face) !== root) return null;

    if (!previous.has(city)) previous.set(city, buildSurfaces(city,{legacySidewalks:true}));
    const legacy = previous.get(city);
    const removed = legacy.below(x,z,y+.001);
    if (removed?.face.surface !== 'sidewalk' || removed.face.instance || Math.fround(removed.y) !== y ||
        city.contains(removed.face.room,x,z) || surfaces.triangles.some(face =>
          face.room === removed.face.room && face.offset === removed.face.offset && face.surface === 'sidewalk'))
      return null;

    const motion = floors => createMotion({tune,wheels,surfaces:floors,pose:origin});
    const before = await motion(legacy);
    const start = before.snapshot();
    const original = createTrial(before,{race,model,laps,resume:data});
    const oldState = original.current().state;
    const resume = original.save();
    if (!identical(data,resume) || oldState.support !== wheels.length ||
        !matchingPosition(resume.course.position,oldState.pose)) return null;

    // Start from independent, validated copies. The only allowed changes are
    // the center height, corresponding course Y and final ghost transform.
    const after = await motion(surfaces);
    resume.motion.y = Math.fround(road.y);
    const state = after.restore(resume.motion);
    const point = state.pose.subarray(9);
    if (state.support !== wheels.length || state.surface !== 'road' || point[1] !== resume.motion.y)
      return null;
    const chassis = probe(worldFrame(state.pose),bound,point[1]+1);
    const radius = Math.max(after.vehicle.radius,...bound.vertices.map(p=>Math.abs(p[0])));
    const hull = chassis.footprint;
    const boundary = segment => segment.kind === 'boundary';
    if (chassis.contacts !== 0 || !Number.isFinite(chassis.clearance) || chassis.clearance <= 1e-6 ||
        walls.sweep(point,point,radius,boundary) || hull.length < 3 ||
        hull.some((p,i)=>walls.sweep(p,hull[(i+1)%hull.length],0,boundary))) return null;
    resume.course.position[1] = point[1];
    if (!matchingPosition(resume.course.position,state.pose) ||
        !adjustRecording(resume,start,oldState,state)) return null;
    const corrected = createTrial(after,{race,model,laps,resume});
    if (!identical(resume,corrected.save())) return null;
    return {resume, message:'An older sidewalk placed the car just above the road. ' +
      'Resume at the same location on the corrected road? Your original save stays unchanged until you save again.'};
  } catch {
    // An invalid old trial, unusable floor or incompatible replacement must
    // leave the existing slot and the normal restore error intact.
    return null;
  }
}
