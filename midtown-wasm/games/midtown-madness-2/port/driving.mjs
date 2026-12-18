// Read only directly named vehicle and race records from the selected archive.
// OPP samples describe opponent paths. They are neither input nor replay frames.
export function drivingEntries(files) {
  const tunes = new Map(), wheels = new Map(), routes = new Map();
  for (const {name} of files) {
    const tune = /^tune\/vehicle\/([^/]+)\.vehcarsim$/i.exec(name);
    if (tune) tunes.set(tune[1].toLowerCase(), name);
    const wheel = /^geometry\/([^/]+)_whl(\d)\.mtx$/i.exec(name);
    if (wheel) {
      const model = wheel[1].toLowerCase();
      if (!wheels.has(model)) wheels.set(model, []);
      wheels.get(model).push(name);
    }
    const route = /^race\/([^/]+)\/[^/]+\.opp$/i.exec(name);
    if (route) {
      const city = route[1].toLowerCase();
      if (!routes.has(city)) routes.set(city, []);
      routes.get(city).push(name);
    }
  }
  for (const paths of routes.values()) paths.sort();
  for (const paths of wheels.values()) paths.sort((a, b) => a.at(-5) - b.at(-5));
  return {tunes, wheels, routes};
}

function lines(bytes) {
  if (!(bytes instanceof Uint8Array) || bytes.length > 256 * 1024) throw new Error('Invalid record size');
  return new TextDecoder('utf-8', {fatal: true}).decode(bytes).trim().split(/\r?\n/);
}

function numbers(fields, count) {
  if (fields.length !== count) throw new Error('Invalid field count');
  return fields.map(field => {
    const value = Number(field);
    if (!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(field.trim()) ||
        !Number.isFinite(Math.fround(value))) throw new Error('Invalid numeric field');
    return value;
  });
}

export function decodeTune(bytes) {
  const rows = lines(bytes);
  if (rows[0]?.trim() !== 'type: a' || rows[1]?.trim() !== 'vehCarSim {') throw new Error('Invalid tune header');
  const stack = ['vehCarSim'];
  const widths = new Map([['Mass', 1], ['InertiaBox', 3], ['CenterOfGravity', 3],
    ['DrivetrainType', 1], ['Engine.MaxRPM', 1], ['Engine.MaxHorsePower', 1],
    ['WheelFront.SteeringLimit', 1], ['WheelFront.StaticFric', 1],
    ['WheelBack.StaticFric', 1], ['Drivetrain.BrakeDynamicCoef', 1],
    ['SSSValue', 1], ['Aero.Drag', 1], ['Drag', 1], ['Trans.High', 1],
    ['Aero.AngVelDamp', 3], ['Aero.AngVel2Damp', 3]]);
  for (const axle of ['WheelFront', 'WheelBack']) {
    for (const field of ['SlidingFric', 'OptimumSlipPercent', 'BrakeCoef', 'HandbrakeCoef'])
      widths.set(axle + '.' + field, 1);
  }
  const tune = {};
  for (const row of rows.slice(2)) {
    const [field, ...args] = row.trim().split(/\s+/);
    if (!field) continue;
    if (!stack.length) throw new Error('Unexpected tune data');
    if (field === '}') { stack.pop(); continue; }
    if (args.at(-1) === '{') { stack.push(field); continue; }
    // Other blocks can use identical names, e.g. wheel and chassis Mass.
    if (stack.length > 2 || field.includes('.')) continue;
    const name = stack.length === 1 ? field : stack[1] + '.' + field;
    if (!widths.has(name)) continue;
    if (Object.hasOwn(tune, name)) throw new Error('Duplicate tune field');
    const values = numbers(args, widths.get(name));
    tune[name] = values.length === 1 ? values[0] : values;
  }
  if (stack.length || !(tune.Mass > 0) || !tune.InertiaBox || !tune.CenterOfGravity ||
      !(tune['Engine.MaxRPM'] > 0)) throw new Error('Incomplete vehicle tune');
  return tune;
}

// The supplied WHL records contain four XYZ triples, not an orthonormal
// Matrix34. Treat the final triple as the local wheel anchor for inspection.
export function decodeWheel(bytes) {
  if (!(bytes instanceof Uint8Array) || bytes.length !== 48) throw new Error('Invalid wheel record size');
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
  const values = Array.from({length: 12}, (_, i) => view.getFloat32(i * 4, true));
  const min = values.slice(0, 3), max = values.slice(3, 6);
  if (!values.every(Number.isFinite) || min.some((v, i) => v > max[i])) throw new Error('Invalid wheel bounds');
  return {min, max, auxiliary: values.slice(6, 9), anchor: values.slice(9)};
}

const columns = 'x,y,z,brake,forward offset,side offset,target speed,speed start,side start';
export function decodeRoute(bytes) {
  const rows = lines(bytes);
  if (rows[0] !== columns || rows.length < 3 || rows.length > 4097) throw new Error('Invalid route');
  return rows.slice(1).map(row => {
    const [x, y, z, brake, forwardOffset, sideOffset, targetSpeed, speedStart, sideStart] = numbers(row.split(','), 9);
    return {x, y, z, brake, forwardOffset, sideOffset, targetSpeed, speedStart, sideStart};
  });
}

// Inspect one recorded position. Yaw is inferred from adjacent XZ samples
// with local -Z forward. No dynamics, interpolation or ground snapping.
export function inspectPose(frame, surfaces, route, index, wheels = []) {
  if (!Number.isInteger(index) || !route[index]) throw new Error('Invalid route index');
  const {x, y, z} = route[index];
  let dx, dz, distance;
  for (const sign of [1, -1]) {
    for (let i = index + sign; route[i]; i += sign) {
      dx = (route[i].x - x) * sign;
      dz = (route[i].z - z) * sign;
      distance = Math.hypot(dx, dz);
      if (distance > 0) break;
    }
    if (distance > 0) break;
  }
  if (!(distance > 0)) throw new Error('Route has no distinct XZ samples');
  dx /= distance;
  dz /= distance;
  frame.setPose([-dz, 0, dx, 0, 1, 0, -dx, 0, -dz, x, y, z]);
  function probe(local) {
    const point = frame.worldPoint(...local);
    // Limit the height search to one world unit above the supplied sample.
    // This keeps higher decks from shadowing points in tunnels.
    return {point, surface: surfaces.below(point[0], point[2], y + 1)};
  }
  return {origin: probe([0, 0, 0]), wheels: wheels.map(wheel => probe(wheel.anchor))};
}
