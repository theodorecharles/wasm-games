import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
import { createDave, sample, bundleDave } from './fixtures.mjs';

const { createCityCamera } = await import(pathToFileURL(process.argv[2]));
const { cityPlan, installInspector } = await import(new URL('inspector.mjs', pathToFileURL(process.argv[2])));
const camera = await createCityCamera();
const scale = [2, 0, 0, 0, 0, 3, 0, 0, 0, 0, 4, 1, 0, 0, 0, 0];
const local = [1, 0, 0, 0, 1, 0, 0, 0, 1, 1, 2, 3];
const parent = [0, 0, -1, 0, 1, 0, 1, 0, 0, 10, 1, 20];
const inputs = new Float32Array([19, 5, 15, 13, 3, 19]);
const projected = camera.project(inputs, { local, parent, projection: scale });
assert.deepEqual([...projected], [8, 6, 24, 6, 0, 0, 0, 0]);

const projection = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
const testCity = sample({attributes: [0x50, 2, 0xb2, 0, 1, 3, 5]});
const archive = new Blob([createDave(Buffer.from('City\\Test.psdl'), testCity, true)]);
const view = await camera.load(archive, 'city/test.psdl');
assert.equal(view.city.rooms.length, 3);
const plan = cityPlan(camera, view.city, 200, 100);
assert.deepEqual([...plan.points.slice(0, 4)].map(Math.round), [53, 3, 147, 3]);
assert.deepEqual(plan.roomsAt(120, 70).map(r => r.id), [2]);
assert.deepEqual(plan.roomsAt(100, 50).map(r => r.id), [1, 2]);
assert.equal(plan.surfaceAt(85, 20).face.texture, 2);
assert.equal(plan.surfaceAt(120, 70), null);
const clip = view.project({ projection });
assert.equal(clip.length, 7 * 4);
assert.deepEqual([...clip.slice(4, 12)], [2, 0, 0, 1, 2, 0, 1, 1]);
assert.throws(() => camera.project(new Float32Array(2), { projection }), /PSDL/);
assert.throws(() => camera.project(new Float32Array(65537 * 3), { projection }), /PSDL/);
assert.throws(() => camera.project(inputs, { local: local.map(n => n * 2), projection }), /rigid/);
assert.throws(() => camera.project(inputs, { projection: projection.map(() => NaN) }), /camera/);
// A second projection must not mutate the previous result or project input in place.
const last = new Float32Array(65536 * 3);
last.set([1, 2, 3], last.length - 3);
assert.deepEqual([...camera.project(last, { projection }).slice(-4)], [1, 2, 3, 1]);
assert.deepEqual([...projected], [8, 6, 24, 6, 0, 0, 0, 0]);
assert.deepEqual([...inputs], [19, 5, 15, 13, 3, 19]);

const elements = {};
for (const id of ['archive', 'status', 'inspector', 'city', 'map', 'room', 'close',
  'routes', 'route', 'model', 'next', 'previous', 'position']) {
  elements['#' + id] = {
    dataset: {}, children: [], addEventListener(type, handler) { this[type] = handler; },
    append(option) { this.children.push(option); }, replaceChildren() { this.children.length = 0; },
  };
}
let filled = 0, projectedFaces = 0, blits = 0;
const canvas = elements['#map'];
Object.assign(canvas, {
  width: 200, height: 100,
  getBoundingClientRect: () => ({ left: 10, top: 5, width: 400, height: 200 }),
  getContext: () => ({
    clearRect() { filled = 0; }, beginPath() {}, closePath() {}, stroke() {},
    moveTo(x, y) { assert(Number.isFinite(x) && Number.isFinite(y)); },
    lineTo(x, y) { assert(Number.isFinite(x) && Number.isFinite(y)); },
    fill() { ++filled; },
    fillRect(x, y, w, h) { assert([x, y, w, h].every(Number.isFinite)); },
    drawImage(base, x, y) {
      assert.deepEqual([base.width, base.height, x, y], [200, 100, 0, 0]);
      ++blits;
    },
  }),
});
installInspector({
  querySelector: selector => elements[selector],
  createElement: kind => kind === 'canvas'
    ? {getContext: type => ({...canvas.getContext(type), fill() { ++projectedFaces; }})}
    : {},
});
const input = elements['#archive'];
input.files = [new Blob(['invalid'])];
await input.change();
assert.equal(elements['#status'].dataset.error, 'true');
assert.equal(input.disabled, false);
input.files = [archive];
await input.change();
assert.equal(elements['#inspector'].hidden, false, elements['#status'].textContent);
assert.equal(projectedFaces, 2);
assert.equal(blits, 1);
assert.match(elements['#status'].textContent, /2 surface triangles/);
canvas.pointermove({ clientX: 180, clientY: 45 });
assert.match(elements['#room'].textContent, /ground · Y 0.00/);
assert.equal(filled, 2);
canvas.pointermove({ clientX: 250, clientY: 145 });
assert.match(elements['#room'].textContent, /Room 2/);
canvas.pointerleave();
assert.equal(blits, 4);
assert.equal(projectedFaces, 2, 'pointer updates reuse the cached mesh');
assert.equal(elements['#room'].textContent, '');
assert.equal(elements['#routes'].hidden, true);
const header = 'x,y,z,brake,forward offset,side offset,target speed,speed start,side start\n';
const first = '0.5,0,0.5,0,0,0,0,0,0\n';
input.files = [bundleDave({
  'city/test.psdl': testCity,
  'race/test/a.opp': Buffer.from(header + first + '8,0,8,0,0,0,0,0,0\n'),
  'race/test/b.opp': Buffer.from(header + first + first),
  'tune/vehicle/test.vehcarsim': Buffer.from('type: a\nvehCarSim {\n Mass 1000\n InertiaBox 1 1 1\n' +
    ' CenterOfGravity 0 0 0\n Engine {\n  MaxRPM 6000\n }\n}\n'),
  'geometry/Test_whl0.mtx': Buffer.alloc(48),
})];
await input.change();
assert.equal(elements['#routes'].hidden, false);
assert.equal(elements['#model'].value, 'test');
const paths = elements['#route'];
const position = elements['#position'];
paths.value = 'race/test/b.opp';
await paths.change();
assert.match(position.textContent, /no distinct XZ/);
paths.value = 'race/test/a.opp';
await paths.change();
assert.match(position.textContent, /Point 1 \/ 2.*1 \/ 1 wheel probes.*Mass 1000/);
assert(elements['#previous'].disabled);
let prevented = 0;
const right = {code: 'ArrowRight', preventDefault() { ++prevented; }};
canvas.keydown(right);
canvas.keyup(right);
assert.equal(prevented, 2);
assert.match(position.textContent, /Point 2 \/ 2.*No surface in range/);
assert(elements['#next'].disabled);
await elements['#model'].change();
assert.match(position.textContent, /Point 2 \/ 2/);
elements['#previous'].click();
assert.match(position.textContent, /Point 1 \/ 2/);
canvas.blur();
elements['#close'].click();
assert.equal(position.textContent, '');
assert.equal(filled, 0);
assert.equal(elements['#inspector'].hidden, true);
console.log('OpenMM2 WASM projection, room, surface, path and model selection, cached redraw and release passed.');
