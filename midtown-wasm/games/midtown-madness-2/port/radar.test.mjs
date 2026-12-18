import test from 'node:test';
import assert from 'node:assert/strict';
import {createRadar} from './radar.mjs';

function fixture(faces = [], routeFn = null, arcs = true) {
  const paths = [], labels = [], boxes = [], rings = [], text = [];
  let path, circle;
  const ctx = {
    beginPath() { path = []; circle = null; },
    moveTo(x, y) { assert(Number.isFinite(x) && Number.isFinite(y)); path.push([x, y]); },
    lineTo(x, y) { this.moveTo(x, y); },
    closePath() {},
    arc(...args) {
      assert(args.every(Number.isFinite));
      circle = args;
      rings.push(args);
    },
    fill() { paths.push({fill: this.fillStyle, points: path, circle}); },
    stroke() { paths.push({stroke: this.strokeStyle, points: path, circle, width: this.lineWidth}); },
    fillRect(...box) { assert(box.every(Number.isFinite)); boxes.push(box); },
    fillText(label, x, y) {
      labels.push(label);
      text.push({label, x, y, font:this.font});
    }
  };
  if (!arcs) delete ctx.arc;
  const canvas = {width: 420, height: 420, getContext: type => type === '2d' ? ctx : null};
  const city = {vertices: Float32Array.from(faces.flatMap(f => f.points.flat()))};
  const surfaces = {triangles: faces.map(({surface}, i) => ({a: 3*i, b: 3*i+1, c: 3*i+2, surface}))};
  const radar = createRadar(canvas, city, surfaces, routeFn);
  return function draw(...args) {
    paths.length = labels.length = boxes.length = rings.length = text.length = 0;
    radar.draw(...args);
    const fills = color => paths.filter(p => p.fill === color).map(p => p.points);
    return {paths, boxes, labels, rings, text, fills};
  };
}
const pose = (x = 0, z = 0) => new Float32Array([1,0,0, 0,1,0, 0,0,1, x,0,z]);

test('north is negative Z and the view preserves scale for road triangles and the vehicle outline', () => {
  const points = [[5,0,10], [25,0,10], [25,0,30]];
  const draw = fixture([{surface:'road', points}]);
  const view = draw(pose(15,20), points, null);
  const expected = [[189,189], [231,189], [231,231]];
  assert.deepEqual(view.fills('#a0b7cb'), [expected]);
  assert.deepEqual(view.fills('#47ffdb')[0], expected);
  assert.deepEqual(view.fills('#47ffdb')[1][0], [210,188]);
  assert.deepEqual(view.labels, ['N','20 m']);
  assert(view.boxes.some(([, , width]) => width === 42));
  assert.deepEqual(view.fills('#ffb657'), []);
});

test('the frame rotation changes heading while the city stays north up', () => {
  const draw = fixture([{surface:'ground', points:[[0,0,0], [5,0,10], [5,0,-5]]}]);
  const east = pose();
  east.set([0,0,1, 0,1,0, -1,0,0]);
  const before = draw(pose()).fills('#28423d');
  const after = draw(east);
  assert.deepEqual(after.fills('#28423d'), before);
  assert.deepEqual(after.fills('#47ffdb')[0][0], [232,210]);
  assert.equal(after.boxes.at(-1)[2], 4);
});

test('targets use the true location on-screen and preserve bearing along all four edges', () => {
  const draw = fixture();
  const target = (x, z) => draw(pose(10, -5), null, {x:x + 10, y:22, z:z - 5});
  assert.deepEqual(target(20, -20).paths.find(p => p.stroke === '#ffb657').points,
    [[252,158], [262,168], [252,178], [242,168]]);
  for (const [x,z,tip] of [[500,0,[410,210]], [-500,0,[10,210]], [0,-500,[210,10]],
    [0,500,[210,410]], [600,-300,[410,110]]]) {
    assert.deepEqual(target(x,z).fills('#ffb657')[0][0], tip);
  }
  assert.deepEqual(target(NaN,1).fills('#ffb657'), []);
  assert(!draw(pose(), null, null).paths.some(p => p.stroke === '#ffb657' || p.fill === '#ffb657'));
});

test('elevation ordering, clipping by bounds, buffered panning and jumps do not introduce unseen streets', () => {
  const draw = fixture([
    {surface:'sidewalk',points:[[-2,5,0], [2,5,0], [2,5,2]]},
    {surface:'road',points:[[-500,0,0], [500,0,0], [500,0,5]]},
    {surface:'ground',points:[[120,0,0], [125,0,0], [125,0,5]]},
    {surface:'crosswalk',points:[[650,0,0], [655,0,0], [655,0,5]]}
  ]);
  const first = draw(pose());
  assert.deepEqual(first.paths.filter(p => p.fill).slice(0,2).map(p => p.fill), ['#a0b7cb','#45576c']);
  assert.equal(first.fills('#28423d').length, 0);
  assert.equal(draw(pose(25)).fills('#28423d').length, 1);
  const moved = draw(pose(650));
  assert.equal(moved.fills('#dee7ef').length, 1);
  assert.equal(moved.fills('#a0b7cb').length, 0);
  assert.equal(draw(pose(1000)).fills('#dee7ef').length, 0);
  assert.equal(draw(pose()).fills('#a0b7cb').length, 1);
});

test('invalid transforms and triangle references are rejected before drawing', () => {
  assert.throws(() => createRadar({getContext: () => null}, {}, {}), /canvas/);
  assert.throws(() => fixture([{surface:'road',points:[[1,2,3]]}]), /triangle/);
  const draw = fixture();
  assert.throws(() => draw(pose(NaN)), /pose/);
  assert.throws(() => draw(new Float32Array(11)), /pose/);
  const vertical = pose();
  vertical[8] = 0;
  assert.equal(draw(vertical).fills('#47ffdb').length, 0);
});

test('radius is drawn around the true checkpoint and matched to world scale, including partial clipping', () => {
  const draw = fixture();
  const local = draw(pose(10, 8), null, {x: 40, y: 10, z: -32}, {radius: 10});
  assert.deepEqual(local.rings, [[273, 126, 21, 0, Math.PI * 2]]);
  assert.equal(local.labels.at(-1), 'NE 50 m · Radius 10 m');
  assert(local.text.every(item => item.font.includes('19px')));
  assert(local.text.at(-1).y > 360, 'readout stays on the opposite edge');
  const clipped = draw(pose(), [], {x: 105, y: 0, z: 0}, {radius: 12.5});
  assert.deepEqual(clipped.rings[0].slice(0, 3), [430.5, 210, 26.25]);
  assert.deepEqual(clipped.fills('#ffb657')[0][0], [410, 210]);
  assert.equal(clipped.labels.at(-1), 'E 105 m · Radius 12.5 m');
  const far = draw(pose(), [], {x: -300, z: 400}, {radius: 12});
  assert.equal(far.labels.at(-1), 'SW 500 m · Radius 12 m');
  assert.equal(far.rings.length, 0);
  assert.deepEqual(far.fills('#ffb657')[0][0], [60, 410]);
  assert(far.text.at(-1).y < 60);
});

test('ghost uses the sampled translation and heading without moving the player or drawing a route', () => {
  const draw = fixture();
  const sample = pose(24, -20);
  sample.set([0,0,1, 0,1,0, -1,0,0]);
  const ghost = {pose: sample, wheelAngle: 5, signedDistance: -100};
  const view = draw(pose(4, 10), null, null, {ghost});
  assert.deepEqual(view.paths.find(path => path.stroke === '#e1b5ff').points,
    [[244,158], [261,147], [244,136]]);
  assert.deepEqual(view.fills('#47ffdb')[0][0], [210,188]);
  for (const bad of [null, {}, {pose: pose(Infinity)}, {pose: pose(150)}, {pose: new Float32Array(12)}]) {
    const scene = draw(pose(), null, null, {ghost: bad});
    assert(!scene.paths.some(path => path.stroke === '#e1b5ff'));
  }
});

test('next checkpoint is a separate marker with no inferred street segment or competing direction', () => {
  const draw = fixture();
  const target = {x: 60, z: 0};
  const following = {x: -70, y: 10, z: -80};
  const count = draw(pose(), null, target).paths.length;
  const view = draw(pose(), null, target, {following});
  assert.equal(view.paths.length, count, 'no connecting strokes');
  assert.deepEqual(view.text.find(t => t.label === '2'), {label: '2', x: 63, y: 49, font: 'bold 19px monospace'});
  for (const other of [target, {x: 120, z: 0}, {x: NaN, z: 10}, null]) {
    assert(!draw(pose(), null, target, {following: other}).labels.includes('2'));
  }
  const complete = draw(pose(), null, null, {following, radius: 12});
  assert.deepEqual(complete.labels, ['N', '20 m']);
  assert.equal(complete.rings.length, 0);
});

test('elevated roofs are legible above lower terrain and invalid radii are ignored', () => {
  const draw = fixture([
    {surface:'roof', points:[[0,8,0], [1,8,0], [0,8,1]]},
    {surface:'road', points:[[0,0,0], [1,0,0], [0,0,1]]},
  ]);
  for (const radius of [0, null, -1, Infinity, NaN]) {
    const view = draw(pose(), null, {x: 0, z: 0}, {radius});
    assert.deepEqual(view.paths.filter(p => p.fill).slice(0,2).map(p => p.fill), ['#a0b7cb','#927962']);
    assert.equal(view.rings.length, 0);
    assert.equal(view.labels.at(-1), '0 m');
  }
});

const mark = (x, z, y = 0) => ({x,y,z});
const dots = view => view.paths.filter(path => path.fill === '#45eaff').map(path => path.circle.slice(0,3));

test('guide follows supplied bends with even spacing and ends without extending toward the checkpoint', () => {
  const draw = fixture();
  const guide = Object.freeze([mark(15,10),mark(25,10),mark(35,10),mark(35,10,2),mark(35,-10,2)]
    .map(p => Object.freeze(p)));
  const view = draw(pose(15,10), null, mark(-45,-80), {guide});
  assert.deepEqual(dots(view).map(dot => dot.map(v => Number(v.toFixed(9)))), [
    [217,210,4],[231,210,4],[245,210,4],
    [252,203,4],[252,189,4],[252,175,4]
  ]);
  assert.deepEqual(dots(draw(pose(15,10), null, null, {guide})), dots(view));
  assert.deepEqual(dots(draw(pose(15,10), null, mark(-45,-80))), []);
});

test('guide dots have dark outlines above streets and below checkpoint, ghost and vehicle symbols', () => {
  const draw = fixture([{surface:'road',points:[[0,0,0],[60,0,0],[0,0,20]]}]);
  const guide = [mark(0,0),mark(60,0)];
  const view = draw(pose(), null, mark(40,0), {guide,radius:10,ghost:{pose:pose(20,0)}});
  const {paths} = view;
  const first = paths.findIndex(p => p.fill === '#45eaff');
  const last = paths.findLastIndex(p => p.fill === '#45eaff');
  assert(first > paths.findIndex(p => p.fill === '#a0b7cb'));
  for (let i = first; i <= last; i += 2) {
    assert.equal(paths[i].fill,'#45eaff');
    assert.equal(paths[i-1].stroke,'#081623');
    assert.equal(paths[i-1].width,4);
    assert.equal(paths[i-1].circle,paths[i].circle);
  }
  for (const color of ['#ffb65733','#e1b5ff','#ffb657','#47ffdb']) {
    assert(paths.findIndex(p => p.stroke === color || p.fill === color) > last);
  }
  const polygons = fixture([],null,false)(pose(),null,null,{guide}).fills('#45eaff');
  assert.equal(polygons.length,dots(view).length);
  assert(polygons.every(p => p.length === 48));
});

test('a route provider receives the live pose and target and explicit guides override it, including null', () => {
  const p = pose(), target = mark(40,-60), calls = [];
  const draw = fixture([], (location, waypoint) => {
    calls.push([location,waypoint]);
    return [mark(0,0),mark(0,-8)];
  });
  assert.deepEqual(dots(draw(p,null,target)),[[210,203,4]]);
  assert.equal(calls[0][0],p);
  assert.equal(calls[0][1],target);
  assert.deepEqual(dots(draw(p,null,target,{guide:[mark(0,0),mark(8,0)]})),[[217,210,4]]);
  assert.deepEqual(dots(draw(p,null,target,{guide:null})),[]);
  assert.deepEqual(dots(draw(p,null,null)),[]);
  assert.deepEqual(dots(draw(p,null,mark(NaN,0))),[]);
  assert.equal(calls.length,1);
  assert.deepEqual(dots(fixture([],()=>null)(p,null,target)),[]);
});

test('unsupported, disconnected and broken samples cannot create shortcuts', () => {
  const draw = fixture(), a = mark(0,0), b = mark(20,0);
  const view = guide => dots(draw(pose(),null,mark(0,-80),{guide}));
  for (const bad of [null,{},[],[a],[null,b],[a,a],[a,mark(0,0,20)],[mark(1,0),b],
    [a,mark(20,NaN)],[a,mark(Infinity,20)],[a,mark(20,0,NaN)],[a,{x:20,z:1}],[a,null,b]]) {
    assert.deepEqual(view(bad),[]);
  }
  assert.deepEqual(view([a,b,undefined,mark(30,30),mark(50,30)]),view([a,b]));
});

test('guide clipping bounds projected dots, distance and work even for oversized input', () => {
  const draw = fixture(), a = mark(0,0), b = mark(50,0);
  const view = guide => dots(draw(pose(),null,null,{guide}));
  for (const edge of [mark(1e300,0),mark(0,-1e300),mark(0,1e300),mark(-1e300,0)]) {
    const visible = view([a,edge]);
    assert.equal(visible.length,15);
    assert(visible.every(([x,y]) => x >= 0 && x <= 420 && y >= 0 && y <= 420));
  }
  assert.equal(view([a,b,a,b,a,b,a,b]).length,30);
  const oversized = Array(512).fill(a);
  Object.defineProperty(oversized,512,{get(){assert.fail('unbounded guide scan');}});
  assert.deepEqual(view(oversized),[]);
});
