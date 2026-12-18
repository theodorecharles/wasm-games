import { createCityCamera } from './camera.mjs';
import { openArchive } from './archive.mjs';
import { cityEntries, decodeCity } from './city.mjs';
import { buildSurfaces } from './surfaces.mjs';
import { createFrame } from './frame.mjs';
import { drivingEntries, decodeRoute, decodeTune, decodeWheel, inspectPose } from './driving.mjs';
import { buildMedians } from './medians.mjs';
import { installBench } from './bench.mjs';
import { appendInstanceSurfaces } from './instance.mjs';
import { appendRoofSurfaces } from './roofs.mjs';

// Top-down orthographic camera. Keep the same scale in X and Z so a
// pointer maps back to world units even when the canvas is CSS-scaled.
export function cityPlan(camera, city, width, height) {
  const { min, max } = city.bounds;
  const x = (min[0] + max[0]) / 2, z = (min[2] + max[2]) / 2;
  const scale = Math.min(width / (max[0] - min[0]), height / (max[2] - min[2])) * 0.94;
  if (!(scale > 0 && Number.isFinite(scale))) throw new Error('Invalid city extent');
  const local = [1, 0, 0, 0, 0, -1, 0, 1, 0, x, max[1] + 1, z];
  const projection = [2 * scale / width, 0, 0, 0, 0, 2 * scale / height, 0, 0,
    0, 0, -1 / (max[1] - min[1] + 1), 0, 0, 0, 0, 1];
  const clip = camera.project(city.vertices, { local, projection });
  const surfaces = buildSurfaces(city);
  const points = new Float32Array(city.vertices.length / 3 * 2);
  for (let i = 0; i < clip.length; i += 4) {
    points[i / 2] = (clip[i] + 1) * width / 2;
    points[i / 2 + 1] = (1 - clip[i + 1]) * height / 2;
  }
  return {
    points, surfaces, medians: buildMedians(city),
    screen(wx, wz) {
      return [width / 2 + (wx - x) * scale, height / 2 + (wz - z) * scale];
    },
    roomsAt(px, py) {
      return city.roomsAt(x + (px - width / 2) / scale, z + (py - height / 2) / scale);
    },
    surfaceAt(px, py) {
      return surfaces.below(x + (px - width / 2) / scale, z + (py - height / 2) / scale);
    },
  };
}

const colors = {ground: '#28423d', sidewalk: '#45576c', road: '#a0b7cb',
  intersection: '#a0b7cb', crosswalk: '#dee7ef', median: '#805835', roof: '#574b59'};

function drawBase(ctx, city, plan) {
  const {points} = plan;
  // Sort by elevation once per map so upper decks cover the ground beneath.
  const height = f => city.vertices[f.a * 3 + 1] + city.vertices[f.b * 3 + 1] + city.vertices[f.c * 3 + 1];
  const sorted = plan.surfaces.triangles.concat(plan.medians.triangles).sort((a, b) => height(a) - height(b));
  for (const face of sorted) {
    ctx.beginPath();
    ctx.moveTo(points[2 * face.a], points[2 * face.a + 1]);
    ctx.lineTo(points[2 * face.b], points[2 * face.b + 1]);
    ctx.lineTo(points[2 * face.c], points[2 * face.c + 1]);
    ctx.closePath();
    ctx.fillStyle = colors[face.surface];
    ctx.fill();
  }
}

export function installInspector(document, host) {
  const bench = document.querySelector('#bench') ? installBench(document, host) : null;
  const input = document.querySelector('#archive');
  const status = document.querySelector('#status');
  const panel = document.querySelector('#inspector');
  const select = document.querySelector('#city');
  const canvas = document.querySelector('#map');
  const output = document.querySelector('#room');
  const close = document.querySelector('#close');
  const controls = document.querySelector('#routes');
  const paths = document.querySelector('#route');
  const models = document.querySelector('#model');
  const previous = document.querySelector('#previous');
  const next = document.querySelector('#next');
  const position = document.querySelector('#position');
  const ctx = canvas.getContext('2d');
  let camera, core, city, plan, base, frame, entries;
  let pointer, route, sample = 0, wheels = [], tune;
  function busy(loading) {
    input.disabled = select.disabled = close.disabled = loading;
    paths.disabled = loading;
    models.disabled = loading || !models.children.length;
    previous.disabled = loading || !route || sample === 0;
    next.disabled = loading || !route || sample === route.length - 1;
  }
  function clearRoute() {
    route = tune = null;
    sample = 0;
    wheels = [];
    position.textContent = '';
    frame?.clearInput();
  }
  function release() {
    bench?.release();
    bench?.clearAudio();
    clearRoute();
    core = city = plan = base = pointer = entries = null;
    panel.hidden = true;
    select.replaceChildren();
    paths.replaceChildren();
    models.replaceChildren();
    input.value = output.textContent = '';
    ctx?.clearRect(0, 0, canvas.width, canvas.height);
    status.textContent = 'Files stay in this browser tab.';
  }
  function clear() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
  }
  function drawBackground() {
    if (base) ctx.drawImage(base, 0, 0);
    else drawBase(ctx, city, plan);
  }
  function draw() {
    const rooms = pointer ? plan.roomsAt(...pointer) : [];
    const hit = pointer ? plan.surfaceAt(...pointer) : null;
    const selected = new Set(rooms.map(room => room.id));
    const neighbors = new Set();
    for (const room of rooms) for (const id of room.adjacent) if (id) neighbors.add(id);
    ctx.strokeStyle = '#597b98';
    for (const room of city.rooms.slice(1)) {
      const { perimeter } = room;
      ctx.beginPath();
      for (let i = 0; i < perimeter.length; ++i) {
        const index = perimeter[i] * 2;
        const x = plan.points[index], y = plan.points[index + 1];
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.closePath();
      if (selected.has(room.id) || neighbors.has(room.id)) {
        ctx.fillStyle = selected.has(room.id) ? '#ffe887cc' : '#59c5bb99';
        ctx.fill();
      }
      ctx.stroke();
    }
    const labels = rooms.map(r => 'Room ' + r.id + ' · ' + r.perimeter.length + ' edges');
    if (hit) labels.push((hit.face.instance ?? hit.face.surface) + ' · Y ' + hit.y.toFixed(2));
    output.textContent = labels.join(' / ');
  }
  function foreground() {
    if (route) {
      ctx.beginPath();
      for (const [i, {x, z}] of route.entries()) {
        const screen = plan.screen(x, z);
        if (i === 0) ctx.moveTo(...screen);
        else ctx.lineTo(...screen);
      }
      ctx.strokeStyle = '#ff9559';
      ctx.stroke();
      const {x, z} = route[sample];
      const [px, py] = plan.screen(x, z);
      ctx.fillStyle = '#fff083';
      ctx.fillRect(px - 4, py - 4, 8, 8);
    }
  }
  function events(batch) {
    for (const event of batch) {
      if (event.type === 'move') pointer = [event.x, event.y];
      if (!route || event.type !== 'keydown') continue;
      if (event.code === 203) sample = Math.max(0, sample - 1);
      if (event.code === 205) sample = Math.min(route.length - 1, sample + 1);
    }
  }
  function update() {
    if (!route) return;
    const pose = inspectPose(frame, plan.surfaces, route, sample, wheels);
    const {point, surface} = pose.origin;
    const parts = ['Point ' + (sample + 1) + ' / ' + route.length,
      'XYZ ' + Array.from(point, v => v.toFixed(2)).join(', '),
      surface ? surface.face.surface + ' Y ' + surface.y.toFixed(2) : 'No surface in range'];
    if (tune) {
      const hits = pose.wheels.filter(probe => probe.surface).length;
      parts.push(hits + ' / ' + wheels.length + ' wheel probes over surfaces',
        'Mass ' + tune.Mass, 'Max RPM ' + tune['Engine.MaxRPM']);
    }
    position.textContent = parts.join(' · ');
    previous.disabled = sample === 0;
    next.disabled = sample === route.length - 1;
  }
  function option(menu, value, text = value) {
    const item = document.createElement('option');
    item.value = value;
    item.textContent = text;
    menu.append(item);
  }
  function chooseCity() {
    bench?.release();
    pointer = null;
    clearRoute();
    paths.replaceChildren();
    const name = select.value.split('/').at(-1).replace(/\.psdl$/i, '').toLowerCase();
    const routes = entries.routes.get(name) ?? [];
    controls.hidden = routes.length === 0;
    option(paths, '', 'None');
    for (const path of routes) option(paths, path, path.split('/').at(-1));
    paths.value = '';
    return name;
  }
  async function loadRoute(keepSample = false) {
    if (!plan || input.disabled) return;
    busy(true);
    const current = sample;
    clearRoute();
    try {
      if (paths.value) {
        route = decodeRoute(await core.read(paths.value));
        if (keepSample) sample = Math.min(current, route.length - 1);
        if (models.value) {
          tune = decodeTune(await core.read(entries.tunes.get(models.value)));
          for (const path of entries.wheels.get(models.value)) wheels.push(decodeWheel(await core.read(path)));
        }
      }
      frame.step(0);
    } catch (error) {
      clearRoute();
      paths.value = '';
      position.textContent = error.message;
      frame.step(0);
    } finally {
      busy(false);
    }
  }
  async function load(file) {
    if (input.disabled) return;
    busy(true);
    host?.state('loading');
    delete status.dataset.error;
    try {
      if (!ctx) throw new Error('Canvas drawing is unavailable');
      if (file) {
        release();
        status.textContent = 'Reading archive index…';
        core = await openArchive(file);
        const files = cityEntries(core.files);
        if (!files.length) throw new Error('No city maps found. Select MM2CORE.AR.');
        for (const name of files) option(select, name);
        entries = drivingEntries(core.files);
        const matched = [...entries.tunes.keys()].filter(model => entries.wheels.has(model)).sort();
        for (const model of matched) option(models, model);
        models.value = matched[0] ?? '';
        select.value = files.find(name => /\/london\.psdl$/i.test(name)) ?? files[0];
      }
      status.textContent = 'Projecting city geometry…';
      camera ??= await createCityCamera();
      frame ??= await createFrame({events, update, clear, background: drawBackground, draw, foreground});
      frame.begin();
      const name = chooseCity();
      city = appendRoofSurfaces(await appendInstanceSurfaces(core, name, decodeCity(await core.read(select.value))));
      plan = cityPlan(camera, city, canvas.width, canvas.height);
      base = document.createElement('canvas');
      base.width = canvas.width;
      base.height = canvas.height;
      const background = base.getContext?.('2d');
      if (background) drawBase(background, city, plan);
      else base = null;
      frame.step(0);
      await bench?.configure({name, core, city, surfaces: plan.surfaces, entries});
      panel.hidden = false;
      status.textContent = (city.rooms.length - 1) + ' rooms · ' + city.vertices.length / 3 + ' vertices · ' +
        plan.surfaces.triangles.length + ' surface triangles · ' + city.instanceStats.placed + ' placed bounds';
    } catch (error) {
      release();
      status.dataset.error = 'true';
      status.textContent = error.message;
    } finally {
      busy(false);
      host?.state('menu');
    }
  }
  input.addEventListener('change', () => input.files.length && load(input.files[0]));
  select.addEventListener('change', () => load());
  paths.addEventListener('change', () => loadRoute());
  models.addEventListener('change', () => loadRoute(true));
  close.addEventListener('click', release);
  canvas.addEventListener('pointermove', event => {
    if (!plan || input.disabled) return;
    const { left, top, width, height } = canvas.getBoundingClientRect();
    if (!(width > 0 && height > 0)) return;
    const px = (event.clientX - left) * canvas.width / width, py = (event.clientY - top) * canvas.height / height;
    if (frame.pointer(px, py)) frame.step(event.timeStamp ?? 0);
  });
  canvas.addEventListener('pointerleave', () => {
    pointer = null;
    if (plan && !input.disabled) frame.step(0);
  });
  function jump(code) {
    if (!route || input.disabled) return;
    frame.key(code, true);
    frame.key(code, false);
    frame.step(0);
  }
  previous.addEventListener('click', () => jump('ArrowLeft'));
  next.addEventListener('click', () => jump('ArrowRight'));
  for (const type of ['keydown', 'keyup']) canvas.addEventListener(type, event => {
    if (!route || input.disabled || !['ArrowLeft', 'ArrowRight'].includes(event.code)) return;
    event.preventDefault();
    frame.key(event.code, type === 'keydown');
    frame.step(event.timeStamp ?? 0);
  });
  canvas.addEventListener('blur', () => frame?.clearInput());
  return bench;
}
