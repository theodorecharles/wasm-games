// Standalone vehicle dynamics using the supplied wheel and tune records.
// The original vehCarSim methods are unavailable. Units, field mapping and
// defaults below are engineering assumptions for this independent model.
const frequency = 120;
const maxStep = 1;
let library;
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
function unit(v) {
  const length = Math.hypot(...v);
  if (!(length > 0 && Number.isFinite(length))) throw new Error('Invalid support normal');
  return v.map(n => n / length);
}

export function describeVehicle(tune, wheels) {
  if (![4, 6].includes(wheels.length)) throw new Error('Expected two or three wheel pairs');
  const anchors = wheels.map(wheel => wheel.anchor);
  const front = (anchors[0][2] + anchors[1][2]) / 2;
  // Represent tandem rear axles by a single effective axle midway between them.
  const tail = anchors.slice(2).reduce((total, p) => total + p[2], 0) / (anchors.length - 2);
  const radius = Math.max(...wheels.map(w => Math.abs(w.anchor[0]) + (w.max[0] - w.min[0]) / 2));
  const frontGrip = tune['WheelFront.StaticFric'];
  const backGrip = tune['WheelBack.StaticFric'] ?? frontGrip;
  const wheelbase = tail - front;
  const cgZ = tune.CenterOfGravity?.[2] ?? 0;
  const cgHeight = Math.max(.1, anchors[0][1] + (tune.CenterOfGravity?.[1] ?? 0));
  const [width, , depth] = tune.InertiaBox ?? [2 * radius, 0, wheelbase];
  const drivetrain = tune.DrivetrainType ?? 2;
  const speedSteer = tune.SSSValue ?? 0;
  // Assume 0 rear, 1 front and 2 both (split by available normal load).
  const driveFront = [0, 1, -1][drivetrain];
  const drag = tune['Aero.Drag'] ?? tune.Drag ?? .375;
  const yawDamping = tune['Aero.AngVelDamp']?.[1] ?? 0;
  const yawDamping2 = tune['Aero.AngVel2Damp']?.[1] ?? 0;
  if (!Number.isInteger(drivetrain) || driveFront === undefined ||
      !Number.isFinite(speedSteer) || speedSteer < 0 || speedSteer > 1 ||
      ![yawDamping, yawDamping2].every(n => Number.isFinite(n) && n >= 0) ||
      !Number.isFinite(drag) || drag < 0 || !Number.isFinite(cgZ) ||
      cgZ <= front || cgZ >= tail || !(width > 0 && depth > 0)) {
    throw new Error('Invalid vehicle tuning');
  }
  const spec = {
    mass: tune.Mass, power: tune['Engine.MaxHorsePower'], wheelbase,
    tail, steer: tune['WheelFront.SteeringLimit'], radius,
    friction: Math.min(frontGrip, backGrip), frontGrip, backGrip, cgHeight,
    inertia: (width * width + depth * depth) / 12,
    // Interpret the high-gear endpoint as miles per hour.
    topSpeed: .44704 * (tune['Trans.High'] ?? 180),
    frontSlide: tune['WheelFront.SlidingFric'] ?? frontGrip,
    backSlide: tune['WheelBack.SlidingFric'] ?? backGrip,
    frontSlip: tune['WheelFront.OptimumSlipPercent'] ?? .12,
    backSlip: tune['WheelBack.OptimumSlipPercent'] ?? .12,
    brake: tune['Drivetrain.BrakeDynamicCoef'] ?? 1,
    frontBrake: tune['WheelFront.BrakeCoef'] ?? 1,
    backBrake: tune['WheelBack.BrakeCoef'] ?? 1,
    frontHand: tune['WheelFront.HandbrakeCoef'] ?? .75,
    backHand: tune['WheelBack.HandbrakeCoef'] ?? 1.5,
  };
  if (!Object.values(spec).every(n => n > 0 && Number.isFinite(n)) ||
      spec.steer >= Math.PI / 2 || anchors.some(a => !a.every(Number.isFinite))) {
    throw new Error('Invalid vehicle dimensions or tuning');
  }
  return Object.freeze({...spec, cgZ, speedSteer, driveFront, dragArea: 2 * drag, yawDamping, yawDamping2});
}

// A wheel on a long vehicle may exceed the center height tolerance on a
// continuous hill. Follow the local support plane in short increments. A
// sampled gap, another deck, or a sharp edge must still stop the body.
function hillSupport(surfaces, center, x, z, dx, dz) {
  const [nx, ny, nz] = center.normal;
  const rise = -(dx * nx + dz * nz) / ny;
  if (Math.abs(rise) <= maxStep) return null;
  const count = Math.ceil(Math.hypot(dx, dz) / 0.5);
  if (count > 32) return null;
  let contact = center;
  for (let i = 1; i <= count; ++i) {
    const t = i / count;
    const hit = surfaces.below(x + t * dx, z + t * dz, contact.y + maxStep);
    if (!hit || contact.y - hit.y > maxStep || hit.normal[1] < 0.5 ||
        Math.abs(hit.y - (center.y + t * rise)) > 0.05 ||
        hit.normal[0] * nx + hit.normal[1] * ny + hit.normal[2] * nz < 0.98) return null;
    contact = hit;
  }
  return contact;
}

// A bus straddling a hill exit can have the rear axle above the center
// height tolerance while its front axle already rests on the flatter road.
// Walk the indexed faces. Local height change must agree with their measured
// gradients, including a bend between adjacent planes.
function connected(surfaces, center, x, z, dx, dz) {
  const steps = Math.ceil(Math.hypot(dx, dz) / .25);
  if (steps > 32 || !steps) return null;
  const rise = ([nx, ny, nz]) => -(nx * dx + nz * dz) / (ny * steps);
  let hit = center;
  for (let i = 1; i <= steps; ++i) {
    const next = surfaces.below(x + dx * i / steps, z + dz * i / steps, hit.y + .5);
    if (!next || next.normal[1] < .5 || next.face?.surface === 'roof') return null;
    const a = rise(hit.normal), b = rise(next.normal), delta = next.y - hit.y;
    if (delta < Math.min(a,b) - .005 || delta > Math.max(a,b) + .005) return null;
    hit = next;
  }
  return hit;
}

// A rigid long body needs room for both overhangs at a concave slope break.
// Fit a longitudinal chord through verified end contacts. Keep the actual
// center deck separate from the raised body for the next query and saves.
function overhang(surfaces, center, x, z, c, s, shape) {
  const {front, back, floor} = shape;
  const [nx, ny, nz] = center.normal;
  const longitudinal = (s * nx - c * nz) / ny;
  const transverse = -(c * nx + s * nz) / ny;
  const gap = v => {
    const hit = surfaces.below(x - v*s, z + v*c, center.y + Math.abs(v) + .5);
    return hit && hit.y - center.y - v * longitudinal;
  };
  if (!(gap(front) > .05 || gap(back) > .05)) return null;
  const a = connected(surfaces, center, x, z, -front*s, front*c);
  const b = connected(surfaces, center, x, z, -back*s, back*c);
  if (!a || !b) return null;
  const slope = (b.y - a.y) / (back - front);
  const lift = a.y - front*slope - center.y;
  if (!(lift > .01) || lift > 1.75) return null;
  return {up: unit([s*slope - c*transverse, 1, -c*slope - s*transverse]),
    y: center.y + Math.max(0, lift - floor + .1)};
}

// At a convex road crest the front axle can just reach the downhill face.
// Averaging unit normals then gives almost half the downhill pitch even
// when neither axle has dropped appreciably. Fit the wheel heights through
// the unchanged center, constrained to the two measured road gradients.
function crestNormal(surfaces, center, x, z, wheels, hits, c, s) {
  const n = center.normal;
  if (hits.length !== wheels.length ||
      !hits.some(h => Math.abs(h.normal[0] - n[0]) + Math.abs(h.normal[2] - n[2]) > 1e-4))
    return null;
  const road = hit => ['road','crosswalk','intersection'].includes(hit.face?.surface);
  if (!road(center) || !hits.every(road)) return null;
  const slopeX = -n[0] / n[1], slopeZ = -n[2] / n[1];
  let second, numerator = 0, denominator = 0;
  for (let i = 0; i < wheels.length; i++) {
    const {normal, y} = hits[i], {anchor:[u,,v]} = wheels[i];
    const dx = u*c - v*s, dz = u*s + v*c;
    const base = slopeX*dx + slopeZ*dz;
    const residual = y - center.y - base;
    const rx = -normal[0]/normal[1] - slopeX, rz = -normal[2]/normal[1] - slopeZ;
    if (Math.hypot(rx,rz) <= 1e-4) {
      if (Math.abs(residual) > .001) return null;
      continue;
    }
    const delta = dx*rx + dz*rz, height = residual - delta;
    if (delta >= -1e-4 || residual >= 0 || height < 0) return null;
    if (second && (Math.hypot(rx-second.rx, rz-second.rz) > 1e-4 ||
        Math.abs(height-second.height) > .001)) return null;
    second = {rx,rz,height};
    // Verify that both measured planes really meet under the vehicle.
    // A step or a missing span cannot be inferred to be a joined crest.
    const t = -height/delta;
    const side = Math.min(.02/Math.hypot(dx,dz), (1-t)/2);
    for (const q of [Math.max(0,t-side),t,t+side]) {
      const expected = center.y + q*base + Math.min(0,height + q*delta);
      const seam = surfaces.below(x+q*dx,z+q*dz,expected+.001);
      if (!seam || !road(seam) || Math.abs(seam.y-expected) > .001) return null;
    }
  }
  if (!second) return null;
  for (let i = 0; i < wheels.length; ++i) {
    const [u,,v] = wheels[i].anchor;
    const dx = u*c - v*s, dz = u*s + v*c;
    const delta = dx*second.rx + dz*second.rz;
    const residual = hits[i].y - center.y - slopeX*dx - slopeZ*dz;
    numerator += residual * delta;
    denominator += delta * delta;
  }
  const t = numerator / denominator;
  if (!(t > 0 && t < 1)) return null;
  return unit([-slopeX - t*second.rx, 1, -slopeZ - t*second.rz]);
}

export function ground(surfaces, x, y, z, yaw, wheels, drop = maxStep, rise = maxStep, shape = null) {
  const center = surfaces.below(x, z, y + rise);
  if (!center || y - center.y > drop || center.normal[1] < 0.5) return null;
  const c = Math.cos(yaw), s = Math.sin(yaw);
  const hits = [], missing = [];
  for (const {anchor: [u, , v]} of wheels) {
    const hit = surfaces.below(x + u * c - v * s, z + u * s + v * c, center.y + maxStep);
    if (hit && Math.abs(hit.y - center.y) <= maxStep && hit.normal[1] >= 0.5) hits.push(hit);
    else missing.push([u * c - v * s, u * s + v * c]);
  }
  if (shape || hits.length <= wheels.length / 2) {
    for (const [dx, dz] of missing) {
      const hit = shape ? connected(surfaces, center, x, z, dx, dz) :
        hillSupport(surfaces, center, x, z, dx, dz);
      if (hit) hits.push(hit);
    }
    if (hits.length <= wheels.length / 2) return null;
  }
  // Supplemental hill hits are appended after ordinary hits and no longer
  // have wheel order. Use the normal average for those and non-crest spans.
  const span = shape && hits.length === wheels.length && overhang(surfaces, center, x, z, c, s, shape);
  const up = span?.up || (!missing.length && crestNormal(surfaces, center, x, z, wheels, hits, c, s)) ||
    unit([0, 1, 2].map(i => hits.reduce((total, hit) => total + hit.normal[i], 0)));
  const back = unit([-s, (up[0] * s - up[2] * c) / up[1], c]);
  const right = cross(up, back);
  return {pose: Float32Array.from([...right, ...up, ...back, x, span?.y ?? center.y, z]),
    deck: Math.fround(center.y),
    grade: -back[1], support: hits.length, surface: center.face.surface};
}

export async function createMotion({tune, wheels, surfaces, pose, bound, edges = null, walls = null}) {
  if (pose?.length !== 12 || !Array.from(pose).every(Number.isFinite) ||
      Math.hypot(pose[6], pose[8]) < 0.001) throw new Error('Invalid initial pose');
  const vehicle = describeVehicle(tune, wheels);
  let shape = null;
  if (bound?.vertices?.length && vehicle.wheelbase > 4) {
    let front = 0, back = 0, floor = Infinity;
    for (const [,v,w] of bound.vertices) {
      front = Math.min(front, w);
      back = Math.max(back, w);
      floor = Math.min(floor, v);
    }
    if (front < 0 && back > 0 && floor > 0 && Number.isFinite(floor)) shape = {front, back, floor};
  }
  const contactAt = (x, y, z, yaw, drop, rise) => ground(
    (shape && surfaces.near?.(x,z,12)) || surfaces, x, y, z, yaw, wheels, drop, rise, shape);
  // When a tire crosses a mapped street edge at a shallow angle, remove
  // only the inward velocity. Steering, yaw and gate checks stay with the
  // driver. A wall normal alone never proves the next deck is drivable.
  function slide(next) {
    const dx = next[0] - body[0], dz = next[1] - body[1];
    const distance = Math.hypot(dx, dz);
    if (!distance) return null;
    const wheelAt = (state, u, v) => {
      const c = Math.cos(state[2]), s = Math.sin(state[2]);
      return [state[0] + u*c - v*s, support.deck, state[1] + u*s + v*c];
    };
    let hit;
    for (const {anchor:[u,,v]} of wheels) {
      const edge = edges.sweep(wheelAt(body, u, v), wheelAt(next, u, v), 0,
        segment => segment.kind === 'boundary');
      if (edge && (!hit || edge.t < hit.t)) hit = edge;
    }
    if (!hit) return null;
    const [nx,,nz] = hit.normal;
    const inward = -(nx*dx + nz*dz);
    if (inward <= 0 || inward > .5 * distance) return null;
    const remove = Math.min(inward, inward * (1 - hit.t) + .0001);
    const x = next[0] + nx * remove, z = next[1] + nz * remove;
    const candidate = contactAt(x, support.deck, z, next[2]);
    if (candidate?.support !== wheels.length) return null;
    const c = Math.cos(next[2]), s = Math.sin(next[2]);
    const forward = nx*s - nz*c, right = nx*c + nz*s;
    const closing = Math.max(0, -next[3]*forward - next[5]*right);
    const speed = next[3] + closing*forward;
    if (speed * next[3] <= 0 || (reverse && speed < -6)) return null;
    next[0] = x;
    next[1] = z;
    next[3] = speed;
    next[5] += closing*right;
    return candidate;
  }
  const {mass, power, wheelbase, tail, steer, radius, cgZ, cgHeight, inertia,
    speedSteer, driveFront, dragArea, topSpeed, yawDamping, yawDamping2, frontGrip, backGrip, frontSlide, backSlide,
    frontSlip, backSlip, brake, frontBrake, backBrake, frontHand, backHand} = vehicle;
  // Canonicalize negative zero the same way the JSON save does.
  const start = [pose[9], pose[11], Math.atan2(-pose[6], pose[8]) + 0, 0, 0, 0, 0];
  // Some recorded grid positions are over two units above a single surface.
  // Allow a larger initial downward projection only when first placing a car.
  const origin = contactAt(start[0], pose[10], start[1], start[2], 3);
  if (!origin) throw new Error('Insufficient indexed ground at the selected start');
  // tick() is synchronous. Its result is copied before the next call, so
  // separate vehicles can share one compiled module and retain private state.
  library ??= import('./mm2-motion.mjs').then(({default: create}) => create())
    .catch(error => { library = undefined; throw error; });
  const native = await library;
  // A stale cached 18-argument module interprets the new axle parameters
  // as controls and returns only five doubles. Refuse a mixed release.
  if (native._tick?.length !== 38) throw new Error('Incompatible motion module. Reload the vehicle test.');
  let body, support, remainder, ticks, reason, reverse, signedDistance;
  function reset() {
    body = start;
    support = origin;
    remainder = ticks = signedDistance = 0;
    reason = '';
    reverse = false;
    return snapshot();
  }
  function snapshot() {
    return {...support, pose: support.pose.slice(), speed: body[3], wheelAngle: body[4],
      sideSpeed: body[5], yawRate: body[6], heading: body[2],
      reverse, signedDistance, seconds: ticks / frequency, reason};
  }
  function shift() {
    if (Math.abs(body[3]) > 0.05) return false;
    body = [...body];
    body[3] = body[5] = body[6] = 0;
    reverse = !reverse;
    return true;
  }
  function save() {
    // Keep parked and straight-line records identical to older trial saves.
    const version = body[5] || body[6] ? 2 : 1;
    return {version, body: body.slice(0, version === 1 ? 5 : 7), y: support.deck, remainder,
      ticks, reason, reverse, signedDistance};
  }
  function restore(data) {
    const invalid = () => { throw new Error('Incompatible motion save'); };
    if (![1, 2].includes(data?.version) || !Array.isArray(data.body) ||
        data.body.length !== (data.version === 1 ? 5 : 7) ||
        ![...data.body, data.y, data.remainder, data.signedDistance].every(Number.isFinite) ||
        !Number.isSafeInteger(data.ticks) || data.ticks < 0 || typeof data.reverse !== 'boolean' ||
        data.remainder < -1e-8 || data.remainder >= 1 ||
        !['', 'Insufficient indexed ground', 'Boundary footprint'].includes(data.reason)) invalid();
    const [x, z, yaw, speed, angle, side = 0, rate = 0] = data.body;
    if (Math.abs(yaw) > Math.PI || Math.abs(angle) > steer + 1e-6 ||
        (data.reverse ? speed > 0 || speed < -6 : speed < 0 || speed > 2000) ||
        Math.abs(side) > 2000 || Math.abs(rate) > 100 ||
        (speed === 0 && (side !== 0 || rate !== 0)) ||
        Math.abs(data.signedDistance) > data.ticks * 2000 / frequency) invalid();
    // Re-query the saved deck, without snapping to a different stacked room.
    const contact = contactAt(x, data.y, z, yaw, .001, .001);
    if (!contact) invalid();
    body = [x, z, yaw, speed, angle, side, rate];
    support = contact;
    ({remainder, ticks, reason, reverse, signedDistance} = data);
    return snapshot();
  }
  function advance(seconds, controls = {}, afterTick) {
    if (!(Number.isFinite(seconds) && seconds >= 0)) throw new Error('Invalid motion interval');
    const {steering = 0, throttle = 0, brakes = 0, handBrake = 0} = controls;
    if (!(Number.isFinite(steering) && Math.abs(steering) <= 1 &&
      [throttle, brakes, handBrake].every(n => Number.isFinite(n) && n >= 0 && n <= 1))) {
      throw new Error('Invalid control axes');
    }
    // Never simulate an unbounded backlog after the tab was suspended.
    remainder += Math.min(seconds, 0.25) * frequency;
    while (remainder >= 1 - 1e-9) {
      remainder -= 1;
      ++ticks;
      const offset = native._tick(...body, mass, power, wheelbase, tail, cgZ, cgHeight, inertia,
        steer, speedSteer, driveFront, dragArea, topSpeed, yawDamping, yawDamping2,
        frontGrip, backGrip, frontSlide, backSlide,
        frontSlip, backSlip, brake, frontBrake, backBrake, frontHand, backHand,
        // Keep a stopped vehicle parked until the driver asks it to move.
        // Coasting at nonzero speed still follows gravity.
        steering, throttle, brakes, handBrake, !body[3] && !throttle ? 0 : support.grade, +reverse) / 8;
      const next = Array.from(native.HEAPF64.subarray(offset, offset + 7));
      if (!next.every(Number.isFinite)) throw new Error('Invalid motion result');
      if (body[0] === next[0] && body[1] === next[1] && body[2] === next[2]) {
        body = next;
        if (afterTick?.(snapshot()) === false) break;
        continue;
      }
      const [x, z, yaw] = next;
      let candidate = contactAt(x, support.deck, z, yaw);
      if (edges?.sweep && support.support === wheels.length && candidate?.support !== wheels.length)
        candidate = walls ? null : slide(next);
      const blocked = candidate && walls?.sweep(support.pose.subarray(9), candidate.pose.subarray(9), radius,
        (segment, hit) => segment.kind === 'boundary' && (hit.t > 0 ||
          hit.normal[0] * (x - body[0]) + hit.normal[2] * (z - body[1]) < 0));
      if (!candidate || blocked) {
        body = [body[0], body[1], body[2], 0, next[4], 0, 0];
        reason = blocked ? 'Boundary footprint' : 'Insufficient indexed ground';
      } else {
        signedDistance += (body[3] + next[3]) * 0.5 / frequency;
        body = next;
        support = candidate;
        reason = '';
      }
      if (afterTick?.(snapshot()) === false) break;
    }
    if (remainder >= 1) remainder %= 1;
    return snapshot();
  }
  reset();
  return Object.freeze({snapshot, reset, shift, advance, save, restore, vehicle});
}
