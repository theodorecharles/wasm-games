// Local QA only. The engine consumes network packets and recorded view angles.
// Never expose arbitrary demo names or Source console commands as URL options.
import { Buffer } from 'node:buffer';

const MAX_BYTES = 32 * 1024 * 1024;
const HEADER = 1072;
const MAPS = new Map([
  ['portal', /^(?:testchmb_a_(?:0[0-9]|1[01345]|(?:0[89]|1[0134])_advanced)|escape_0[0-2])$/],
  ['hl2', /^[a-z0-9_]+$/i],
  ['episodic', /^ep1_(?:citadel|c17)_[a-z0-9_]+$/i],
  ['lostcoast', /^d2_lostcoast$/i],
  ['ep2', /^ep2_outland_[a-z0-9_]+$/i]
]);

export function prepareDemo(input) {
  if (!Buffer.isBuffer(input) || input.length < HEADER || input.length > MAX_BYTES ||
      input.toString('latin1', 0, 8) !== 'HL2DEMO\0') throw Error('Invalid HL2 demo header or size');
  const protocol = input.readInt32LE(12);
  const field = i => input.toString('latin1', i, i + 260).split('\0')[0];
  const map = field(536), variant = field(796);
  // The original Portal inbounds runs used protocol 15. The demo reader
  // retains that protocol for local playback. Other titles stay on 24/25.
  if (input.readInt32LE(8) !== 3 || !([24, 25].includes(protocol) || (variant === 'portal' && protocol === 15)))
    throw Error('Unexpected Source demo format or network protocol');
  if (!MAPS.get(variant)?.test(map)) throw Error('Expected a Half-Life 2 map for the recorded game');
  // Only local first-person recordings can use the player entity as the
  // camera. Preserve edited origins, special angles and camera cuts.
  let playerCamera = /^localhost(?::[0-9]+)?$/i.test(field(16));

  // Bound data by the actual packet stream. A changelevel can reset the
  // header clock and make its duration negative. Stop tags in 32-bit demos
  // sometimes store only the low three bytes of the last tick.
  const data = Buffer.alloc(input.length + 4);
  input.copy(data, 0, 0, HEADER);
  let cursor = HEADER, output = HEADER, packets = 0, skipped = 0, ticks = 0;
  let synchronized = false;
  function advance(bytes) {
    if (bytes < 0 || bytes > input.length - cursor) throw Error('Truncated demo command');
    cursor += bytes;
  }
  while (cursor < input.length && input[cursor] !== 7) {
    const start = cursor;
    advance(5);
    const tag = input[start], tick = input.readInt32LE(start + 1);
    if (tag === 3) synchronized = true;
    else {
      if (tag === 1 || tag === 2) advance(84);
      else if (tag === 5) advance(4);
      else if (![4, 6, 8].includes(tag)) throw Error('Unsupported demo command');
      advance(4);
      advance(input.readInt32LE(cursor - 4));
      if (tag === 4) { skipped++; continue; }
      if (tag === 2) {
        if (input.readUInt32LE(start + 5) !== 0) playerCamera = false;
        packets++;
        ticks = Math.max(ticks, tick);
      }
    }
    output += input.copy(data, output, start, cursor);
  }
  if (!synchronized || !packets || input[cursor] !== 7 || input.length - cursor < 4) throw Error('Incomplete demo');
  data[output] = 7;
  data.writeInt32LE(ticks, output + 1);
  if (data.readInt32LE(1060) < 0) {
    data.writeFloatLE(ticks * 0.015, 1056);
    data.writeInt32LE(ticks, 1060);
  }
  return { variant, map, protocol, packets, ticks, skipped, playerCamera, bytes: data.subarray(0, output + 5) };
}

/** Install before navigation in a fresh Playwright context with serviceWorkers: 'block'. */
export async function stageDemos(page, base, inputs) {
  const root = new URL(base);
  if (!['127.0.0.1', 'localhost', '[::1]'].includes(root.hostname) || !['http:', 'https:'].includes(root.protocol) ||
      root.pathname !== '/' || root.search || root.hash || root.username || root.password) {
    throw Error('Use the root of the local HL2 preview');
  }
  if (!Array.isArray(inputs) || !inputs.length || inputs.length > 32 ||
      inputs.reduce((n, bytes) => n + bytes.length, 0) > 64 * 1024 * 1024) throw Error('Expected 1–32 demos totalling at most 64 MiB');
  const demos = inputs.map(prepareDemo);
  const { variant } = demos[0];
  if (demos.some(d => d.variant !== variant)) throw Error('All demos must belong to the same game');
  // The POSIX launcher has 512 bytes for everything, including the regular
  // engine arguments. Keep all 32 names in a single argument under 96 bytes.
  const names = demos.map((_, i) => 't' + i.toString(36));
  // In single-player the legacy delay applies cl_interp a second time to
  // the recorded origin. The eye offset then crouches ahead of the jump.
  // Match the one-tick client delay and keep view interpolation enabled.
  const args = ['-source-wasm-demo-once'];
  if (demos.every(d => d.playerCamera)) args.push('+demo_legacy_rollback', '0');
  args.push(demos.length === 1 ? '+playdemo' : '+startdemos', names.join(' '));
  const adapter = new URL('game-adapter.js', root);
  const response = await page.request.get(adapter.href);
  if (!response.ok()) throw Error('Cannot read local game adapter');
  const script = await response.text();
  const mounted = 'installMountedMapHandler(module, context);';
  const start = 'module.callMain(engineArgs(context.variant, persistRoot, module))';
  if ([mounted, start].some(key => script.split(key).length !== 2)) throw Error('Unrecognized local game adapter');
  const source = script.replace(mounted, `
    if (context.variant !== ${JSON.stringify(variant)}) throw Error('Demo does not match the selected game');
    const localDemos = ${JSON.stringify(names)};
    for (let i = 0; i < localDemos.length; i++) {
      const response = await fetch('/local-test-' + i + '.dem');
      if (!response.ok) throw Error('Missing local demo');
      module.FS.writeFile('/game/' + context.variant + '/' + localDemos[i] + '.dem', new Uint8Array(await response.arrayBuffer()));
    }
    ${mounted}`).replace(start,
      'module.callMain(engineArgs(context.variant, persistRoot, module).concat(' + JSON.stringify(args) + '))');
  await page.route(adapter.href + '*', route => route.fulfill({ body: source, contentType: 'application/javascript' }));
  for (const [i, demo] of demos.entries()) {
    await page.route(new URL('local-test-' + i + '.dem', root).href, route =>
      route.fulfill({ body: demo.bytes, contentType: 'application/octet-stream' }));
  }
  return demos.map(({ map, protocol, ticks, packets, skipped }, i) =>
    ({ name: names[i] + '.dem', variant, map, protocol, ticks, packets, skipped }));
}

// Inspect the native stop commands. A one-tick changelevel recording can
// complete while the shell is still displaying the loading screen.
export function verifyDemoPlayback(expected, lines) {
  if (!expected.length) throw Error('Expected a nonempty playlist');
  let count = 0, ticks = 0;
  for (const line of lines) {
    if (!line.startsWith('[hl2-demo] finished')) continue;
    const file = expected[count];
    if (!file || line !== `[hl2-demo] finished ${file.name} tick ${file.ticks}`)
      throw Error(`Unexpected demo completion at position ${count + 1}: ${line}`);
    ++count;
    ticks += file.ticks;
  }
  if (count !== expected.length)
    throw Error(`Incomplete playback (${count}/${expected.length}), waiting for ${expected[count].name}`);
  return { count, ticks, maps: [...new Set(expected.map(file => file.map))] };
}
