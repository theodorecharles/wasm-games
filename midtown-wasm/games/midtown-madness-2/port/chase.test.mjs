import assert from 'node:assert/strict';
import test from 'node:test';
import { createChase } from './chase.mjs';
import { createGhost } from './ghost.mjs';
import { sample, syntheticVehicle } from './fixtures.mjs';
import { decodeVehicleAssembly } from './vehiclemesh.mjs';
import { decodeCity } from './city.mjs';
import { buildSurfaces } from './surfaces.mjs';
import { buildWalls } from './walls.mjs';
import { loadFacades } from './facades.mjs';
import { loadStreets } from './streets.mjs';

const city = {vertices: new Float32Array([0, 1, 0, 4, 1, 0, 0, 1, 4, 4, 1, 4, 5, 1, 0])};
const surfaces = {triangles: [
  {a: 0, b: 1, c: 2, surface: 'road'},
  {a: 1, b: 3, c: 4, surface: 'sidewalk'},
  {a: 1, b: 2, c: 3, surface: 'road'},
]};
const walls = {segments: [{kind: 'boundary', a: 0, b: 1}, {kind: 'facade', a: 0, b: 1}]};
const mesh = {
  positions: new Float32Array([-1, 0, 2, 1, 0, 2, 0, 2, -2]),
  normals: new Float32Array([0, 1, 0, 0, 1, 0, 0, 1, 0]),
  indices: new Uint32Array([0, 1, 2]), min: [-1, 0, -2], max: [1, 2, 2],
};
const pose = new Float32Array([1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]);

// Record the actual buffers and uniforms passed to WebGL without a browser.
function recorder() {
  const live = new Set();
  function create() { const item = {}; live.add(item); return item; }
  function remove(item) { assert.ok(live.delete(item)); }
  const noop = () => {};
  return {
    live, uploads: [], draws: [], uniforms: {}, enabled: new Set(), images: [], attributes: [], unpack: [],
    UNPACK_FLIP_Y_WEBGL: 37440, UNPACK_PREMULTIPLY_ALPHA_WEBGL: 37441,
    pixelStorei(field, value) { this.unpack.push([field,value]); },
    REPEAT:10497, CLAMP_TO_EDGE:33071, TEXTURE_WRAP_S:10242, TEXTURE_WRAP_T:10243, modes: [],
    texParameteri(_, axis, value) { if (axis) this.modes.push([axis,value]); },
    TEXTURE0:33984, TEXTURE1:33985, TEXTURE_2D_ARRAY:35866, RGBA8:32856, active:33984,
    arrays: [], layers: [], sources: [],
    activeTexture(unit) { this.active=unit; },
    texStorage3D(target,levels,format,w,h,n) {
      assert.equal(this.active,this.TEXTURE1);
      assert.equal(target,this.TEXTURE_2D_ARRAY);
      assert.equal(format,this.RGBA8);
      this.arrays.push([levels,w,h,n]);
    },
    texSubImage3D(target,level,x,y,z,w,h,d,format,type,pixels) {
      assert.equal(target,this.TEXTURE_2D_ARRAY);
      assert.deepEqual([x,y,d],[0,0,1]);
      assert.equal(w*h*4,pixels.length);
      this.layers.push([level,z,w,h,pixels[0]]);
    },
    createTexture: create, deleteTexture: remove,
    texImage2D(target, level, internal, width, height, border, format, type, data) {
      assert.equal(width * height * 4, data.length);
      this.images.push({level,width,height});
    },
    bindTexture(target, texture) { this.bound = texture; },
    uniform1i(id, value) { this.uniforms[id] = value; },
    BLEND: 3042, LESS: 513, EQUAL: 514, SRC_ALPHA: 770, ONE_MINUS_SRC_ALPHA: 771,
    depth: 513, write: true, visible: true,
    TRIANGLES: 4, LINES: 1, UNSIGNED_INT: 5125, DEPTH_TEST: 2929, POLYGON_OFFSET_FILL: 32823,
    drawingBufferWidth: 800, drawingBufferHeight: 450,
    createProgram: create, createShader: create, createBuffer: create, createVertexArray: create,
    deleteProgram: remove, deleteShader: remove, deleteBuffer: remove, deleteVertexArray: remove,
    shaderSource(shader,text) { this.sources.push(text); }, compileShader: noop, getShaderParameter: () => true, attachShader: noop,
    linkProgram: noop, getProgramParameter: () => true, getUniformLocation: (_, name) => name,
    blendFunc(source, dest) { assert.deepEqual([source, dest], [770, 771]); },
    colorMask(...values) { assert.equal(new Set(values).size, 1); this.visible = values[0]; },
    depthFunc(value) { this.depth = value; },
    depthMask(value) { this.write = value; },
    bindVertexArray(vao) { this.vao = vao; }, bindBuffer: noop, enableVertexAttribArray: noop,
    vertexAttribPointer(location, size) { this.attributes.push([location, size]); },
    bufferData(target, data) { this.uploads.push(data); },
    getError: () => 0, NO_ERROR: 0, clearColor: noop, clear: noop, polygonOffset: noop,
    enable(id) { this.enabled.add(id); }, disable(id) { this.enabled.delete(id); },
    viewport(...args) { this.rect = args; },
    useProgram: noop,
    uniformMatrix4fv(id, transpose, values) {
      assert.equal(transpose, false);
      this.uniforms[id] = values.slice();
    },
    uniform1f(id, value) { this.uniforms[id] = value; },
    uniform3fv(id, color) { assert.ok(color.every(Number.isFinite)); this.uniforms[id] = color; },
    drawElements(mode, count, type, offset) {
      assert.ok(this.enabled.has(this.DEPTH_TEST));
      assert.equal(type, this.UNSIGNED_INT);
      this.draws.push([mode, count, offset, this.uniforms.model, {
        unit: this.active, vao: this.vao, depth: this.depth, write: this.write, visible: this.visible,
        blending: this.enabled.has(this.BLEND), bound: this.bound, ...this.uniforms,
      }]);
    },
  };
}

class Canvas extends EventTarget {
  constructor(gl) { super(); this.gl = gl; }
  getContext(type) { assert.equal(type, 'webgl2'); return this.gl; }
  setAttribute(key, value) { this[key] = value; }
}

test('paint packets use authored UVs, exact index ranges and one upload per unique mip chain', () => {
  const gl = recorder(), canvas = new Canvas(gl);
  const assembly = decodeVehicleAssembly(syntheticVehicle(), []);
  const pixels = [{width:2,height:1,rgba:new Uint8Array(8),environment:1}, {width:1,height:1,rgba:new Uint8Array(4)}];
  const view = createChase(canvas, city, surfaces, assembly, null, [null, null, pixels, pixels]);
  assert.ok(view.available, view.status);
  assert.equal(gl.images.length, 2);
  assert.deepEqual(gl.modes, [[10242,33071],[10243,10497]]);
  assert.deepEqual(gl.images.map(i => i.level), [0,1]);
  assert.deepEqual(gl.unpack, [[37440,false],[37441,false]]);
  assert.deepEqual(gl.attributes.at(-1), [2,2]);
  assert(gl.uploads.includes(assembly.uvs));
  assert(view.draw(pose, 0, 0, {ghost: {pose, wheelAngle:0, signedDistance:0}}));
  const [road, , first, second, ghost] = gl.draws;
  assert.equal(first[4].painted, 1);
  assert.equal(second[4].bound, first[4].bound);
  assert.deepEqual(first.slice(0,3), [4,3,0]);
  assert.deepEqual(second.slice(0,3), [4,3,12]);
  assert(!road[4].painted && !ghost[4].painted);
  assert(!gl.enabled.has(gl.BLEND));
  assert(view.draw(pose));
  assert.equal(gl.images.length, 2);
  canvas.dispatchEvent(new Event('webglcontextlost'));
  assert.equal(gl.live.size, 0);
  canvas.dispatchEvent(new Event('webglcontextrestored'));
  assert.equal(gl.images.length, 4);
  view.dispose();
  assert.equal(gl.live.size, 0);
});

test('untextured packet and GPU failure stay scoped to the vehicle', () => {
  const gl = recorder(), canvas = new Canvas(gl);
  const assembly = decodeVehicleAssembly(syntheticVehicle(), []);
  const frames = [{width:1,height:1,rgba:new Uint8Array(4)}];
  const view = createChase(canvas, city, surfaces, assembly, null, [null, null, frames, null]);
  assert(view.draw(pose));
  assert.deepEqual(gl.draws.slice(-2).map(d => d[4].painted), [1,0]);
  view.dispose();
  gl.createTexture = () => null;
  const failed = createChase(canvas, city, surfaces, assembly, null, [frames]);
  assert(!failed.available);
  assert.match(failed.status,/allocation failed/);
  failed.dispose();
  assert.equal(gl.live.size, 0);
});

function point(matrix, x, y, z) {
  return [0, 1, 2, 3].map(i => matrix[i] * x + matrix[i + 4] * y + matrix[i + 8] * z + matrix[i + 12]);
}
function project(matrix, ...xyz) {
  const [x, y, z, w] = point(matrix, ...xyz);
  assert.ok(w > 0, 'point in front of camera');
  return [x / w, y / w, z / w];
}

test('a synthetic PSD0 room feeds decoded surfaces and boundary endpoints to the renderer', () => {
  const room = decodeCity(sample({attributes: [0x3c, 63, 2, 0, 1, 0xb2, 0, 1, 2, 3]}));
  room.heights = new Float32Array([0, 4, 8]);
  const gl = recorder();
  const view = createChase(new Canvas(gl), room, buildSurfaces(room), null, buildWalls(room));
  assert.ok(view.draw(pose));
  assert.deepEqual([...gl.uploads[1]], [0, 1, 2, 0, 2, 3, 0, 1]);
  assert.deepEqual(gl.draws.map(d => d.slice(0, 3)), [[4, 6, 0], [1, 2, 24]]);
  view.dispose();
});

test('landmark mesh hides only its own bound in the render pass and leaves support intact', () => {
  const shape = {triangles: surfaces.triangles.map((face, i) => ({...face, instance: 'park', room: 2+i}))};
  const original = structuredClone(shape);
  const gl = recorder(), buildings = {...mesh, groups:[{images:[],first:0,count:3}],
    stats:{landmarks:1,facade:0,sliver:0,textures:0},hiddenBounds:new Set(['3/park','2/other'])};
  const view = createChase(new Canvas(gl),city,shape,null,null,null,buildings);
  assert.ok(view.available,view.status);
  assert.ok(view.draw(pose));
  assert.deepEqual([...gl.uploads[1]], [0,1,2,1,2,3]);
  assert.equal(gl.uploads[2],mesh.positions);
  assert.deepEqual(shape,original);
  assert.match(view.status,/1 landmark/);
  view.dispose();
  assert.equal(gl.live.size,0);
});

test('city batches preserve triangle indices and draw only authored boundary pairs', () => {
  const gl = recorder();
  const view = createChase(new Canvas(gl), city, surfaces, mesh, walls);
  assert.ok(view.available, view.status);
  assert.ok(view.draw(pose));
  assert.equal(gl.uploads[0], city.vertices);
  assert.deepEqual([...gl.uploads[1]], [0, 1, 2, 1, 2, 3, 1, 3, 4, 0, 1]);
  assert.deepEqual(gl.uploads.slice(2), [mesh.positions, mesh.normals, mesh.indices]);
  assert.deepEqual(gl.draws.map(d => d.slice(0, 3)), [[4, 6, 0], [4, 3, 24], [1, 2, 36], [4, 3, 0]]);
  assert.ok(!gl.enabled.has(gl.POLYGON_OFFSET_FILL));
  assert.ok(view.draw(pose));
  assert.equal(gl.uploads.length, 5);
  view.dispose();
  view.dispose();
  assert.equal(gl.live.size, 0);
  assert.ok(!view.available && !view.draw(pose));
});

test('camera looks down local -Z and follows translated and rotated Matrix34 poses', () => {
  const gl = recorder(), view = createChase(new Canvas(gl), city, surfaces, mesh);
  assert.ok(view.draw(pose));
  const centered = project(gl.uniforms.clip, 0, 1, 0);
  assert.ok(Math.abs(centered[0]) < 1e-6 && centered[1] < 0);
  const forward = project(gl.uniforms.clip, 0, 1, -25);
  assert.ok(forward[1] > centered[1] && forward[2] > centered[2] && forward[2] < 1);
  assert.ok(project(gl.uniforms.clip, 1, 1, 0)[0] > 0);
  assert.ok(point(gl.uniforms.clip, 0, 1, 10)[3] < 0);
  const rotated = new Float32Array([0, 0, 1, 0, 1, 0, -1, 0, 0, 1200, -15, 300]);
  assert.ok(view.draw(rotated));
  assert.deepEqual(point(gl.draws.at(-1)[3], 2, 3, -4), [1204, -12, 302, 1]);
  assert.deepEqual(point(gl.draws.at(-2)[3], 2, 3, -4), [2, 3, -4, 1]);
  const translated = project(gl.uniforms.clip, 1225, -14, 300);
  assert.ok(translated.every((value, i) => Math.abs(forward[i] - value) < 1e-5));
  view.dispose();
});

test('a fixed driver camera uses the local eye, FOV and clipping and hides the exterior shell', () => {
  const gl = recorder(), view = createChase(new Canvas(gl), city, surfaces, mesh);
  const pov = {offset:[0,1.1,-.5], fov:90, near:.25, far:200};
  const ghost = {pose, wheelAngle:0, signedDistance:0};
  assert.ok(view.draw(pose,0,0,{pov,ghost}));
  assert.equal(gl.draws.length,2);
  const clip = gl.uniforms.clip;
  close(project(clip,0,1.1,-.75),[0,0,-1]);
  close(project(clip,0,1.1,-200.5),[0,0,1]);
  close(project(clip,0,2.1,-1.5).slice(0,2),[0,1]);
  const moved = new Float32Array([0,0,1,0,1,0,-1,0,0,1200,-15,300]);
  assert.ok(view.draw(moved,0,0,{pov}));
  close(project(gl.uniforms.clip,1210.5,-13.9,300).slice(0,2), [0,0]);
  assert.ok(view.draw(moved,0,0,{pov,pan:1}));
  close(project(gl.uniforms.clip,1200.5,-13.9,310).slice(0,2), [0,0]);
  assert.ok(view.draw(pose));
  assert.equal(gl.draws.length,9);
  view.dispose();
});

test('resize keeps a long body inside clip bounds and invalid poses skip drawing', () => {
  const gl = recorder(), bounds = {min: [-1.4, -1, -7], max: [1.4, 3, 7]};
  const view = createChase(new Canvas(gl), city, surfaces, {...mesh, ...bounds});
  assert.equal(view.draw(null), false);
  assert.equal(view.draw([0, 1, 2]), false);
  assert.equal(view.draw(new Float32Array(12)), false);
  assert.equal(view.draw(pose.map((v, i) => i === 9 ? NaN : v)), false);
  assert.equal(gl.draws.length, 0);
  for (const w of [800, 160]) {
    gl.drawingBufferWidth = w;
    assert.ok(view.draw(pose));
    assert.deepEqual(gl.rect, [0, 0, w, 450]);
    for (const x of [-1.4, 1.4]) for (const y of [-1, 3]) for (const z of [-7, 7]) {
      assert.ok(project(gl.uniforms.clip, x, y, z).every(value => Math.abs(value) < 1));
    }
  }
  view.dispose();
});

test('missing body draws only surfaces, and context restoration rebuilds released resources', () => {
  const gl = recorder(), canvas = new Canvas(gl);
  const view = createChase(canvas, city, surfaces, null);
  assert.match(view.status, /no vehicle mesh/);
  assert.ok(view.draw(pose));
  assert.equal(gl.draws.length, 2);
  const loss = new Event('webglcontextlost', {cancelable: true});
  canvas.dispatchEvent(loss);
  assert.ok(loss.defaultPrevented && !view.available && !view.draw(pose));
  assert.equal(gl.live.size, 0);
  canvas.dispatchEvent(new Event('webglcontextrestored'));
  assert.ok(view.available && view.draw(pose));
  assert.equal(gl.uploads.length, 4);
  view.dispose();
  canvas.dispatchEvent(new Event('webglcontextrestored'));
  assert.equal(gl.live.size, 0);
});

test('WebGL 2 absence and failed initialization report limitations and release resources', () => {
  for (const gl of [null, {...recorder(), getShaderParameter: () => false}, {...recorder(), getError: () => 1}]) {
    const canvas = new Canvas(gl);
    const view = createChase(canvas, city, surfaces);
    assert.ok(!view.available && !view.draw(pose));
    assert.match(view.status, /unavailable/);
    assert.equal(canvas['aria-label'], view.status);
    assert.equal(gl?.live.size ?? 0, 0);
    view.dispose();
  }
});

// The synthetic package has four anchor records but only two wheel parts.
const assembly = decodeVehicleAssembly(syntheticVehicle(['BODY_H', 'WHL0_H', 'WHL2_H']),
  [[-1, 0.5, -2], [1, 0.5, -2], [1, 1, 2], [-1, 1, 2]].map(anchor =>
    ({anchor, min: [0, 0, 0], max: [1, 1, 1]})));
const [front, rear] = assembly.wheels;
function close(actual, expected) {
  assert.equal(actual.length, expected.length);
  assert.ok(actual.every((v, i) => Math.abs(v - expected[i]) < 1e-6),
    String(actual) + ' differs from ' + String(expected));
}

test('only supplied wheel meshes mount at body-local anchors and only front wheels steer', () => {
  const gl = recorder(), {wheels} = assembly;
  const view = createChase(new Canvas(gl), city, surfaces, assembly);
  assert.match(view.status, /2\/4 wheels/);
  assert.ok(view.draw(pose));
  assert.equal(gl.draws.length, 5);
  assert.equal(gl.uploads.length, 11);
  for (let i = 0; i < wheels.length; ++i) {
    const wheel = wheels[i], model = gl.draws[3 + i][3];
    assert.equal(gl.uploads[5 + i * 3], wheel.positions);
    assert.equal(gl.uploads[7 + i * 3], wheel.indices);
    close(point(model, 0, 0, 0), [...wheel.anchor, 1]);
  }
  // Local forward maps to world +X, and local right maps to world +Z.
  const rotated = new Float32Array([0, 0, 1, 0, 1, 0, -1, 0, 0, 10, 3, 15]);
  for (const sign of [1, -1]) {
    assert.ok(view.draw(rotated, sign * Math.PI / 6));
    const steered = gl.draws.at(-2)[3], fixed = gl.draws.at(-1)[3];
    close(point(steered, 0, 0, 0), [12, 3.5, 14, 1]);
    close(point(steered, 0, 0, -1), [12 + Math.sqrt(3) / 2, 3.5, 14 + sign * 0.5, 1]);
    close(point(fixed, 0, 0, -1), [9, 4, 16, 1]);
  }
  assert.equal(gl.uploads.length, 11);
  view.dispose();
  assert.equal(gl.live.size, 0);
});

test('signed cumulative distance rolls each wheel by its radius after full turns and in reverse', () => {
  const gl = recorder();
  const view = createChase(new Canvas(gl), city, surfaces, {...assembly, wheels: [front, {...rear, radius: 1}]});
  for (const sign of [1, 1, -1]) {
    assert.ok(view.draw(pose, Math.PI / 6, sign * (2 * Math.PI + Math.PI / 4)));
    // A quarter turn for the front wheel and an eighth turn for the larger rear.
    close(point(gl.draws.at(-2)[3], 0, 0.5, 0), [-1 + sign / 4, 0.5, -2 - sign * Math.sqrt(3) / 4, 1]);
    close(point(gl.draws.at(-1)[3], 0, 1, 0), [1, 1 + Math.SQRT1_2, 2 - sign * Math.SQRT1_2, 1]);
  }
  assert.ok(view.draw(pose));
  close(point(gl.draws.at(-2)[3], 0, 0.5, 0), [-1, 1, -2, 1]);
  assert.equal(view.draw(pose, NaN, 2), false);
  assert.equal(view.draw(pose, 0, Infinity), false);
  view.dispose();
});

test('missing wheel records and invalid radii leave the supplied body visible', () => {
  const gl = recorder();
  const view = createChase(new Canvas(gl), city, surfaces,
    {...mesh, wheels: [null, {...front, radius: 0}], wheelCount: 4});
  assert.match(view.status, /0\/4 wheels/);
  assert.ok(view.draw(pose, 0, -1));
  assert.equal(gl.draws.length, 3);
  assert.equal(gl.uploads.length, 5);
  view.dispose();
});

test('positive camera pan looks right without turning the player or altering the support plane', () => {
  const gl = recorder();
  const roofs = {triangles: [...surfaces.triangles, {a: 0, b: 2, c: 4, surface: 'roof'}]};
  const view = createChase(new Canvas(gl), city, roofs, mesh);
  assert.ok(view.draw(pose));
  const [road, , roof, player] = gl.draws;
  assert.notDeepEqual(roof[4].tint, road[4].tint);
  close(point(road[4].footprint, 0, 0, 0), [0, 0, 0, 1]);
  assert.ok(point(road[4].footprint, 0, 1, 0)[1] > 1);
  assert.ok(point(player[4].footprint, 0, 0, 0)[1] > 1);
  for (const pan of [-1, -0.5, 0.5, 1]) {
    assert.ok(view.draw(pose, 0, 0, {pan}));
    const angle = pan * Math.PI / 2;
    const [x, , z] = project(gl.uniforms.clip, Math.sin(angle) * 25, 1, -Math.cos(angle) * 25);
    assert.ok(Math.abs(x) < 1e-6 && z < 1);
    assert.deepEqual(gl.draws.at(-1)[3], player[3]);
    assert.deepEqual(gl.draws.at(-4)[4].footprint, road[4].footprint);
  }
  assert.ok(!view.draw(pose, 0, 0, {pan: NaN}));
  assert.ok(view.draw(pose));
  assert.deepEqual(gl.uniforms.clip, player[4].clip);
  view.dispose();
});

test('translucent ghost reuses the body and wheels with separate steering, roll and pose', () => {
  const gl = recorder(), view = createChase(new Canvas(gl), city, surfaces, assembly);
  const recording = createGhost(), otherPose = pose.slice();
  otherPose[11] = -12;
  assert.ok(recording.record(0, otherPose, Math.PI / 6, Math.PI / 4));
  const ghost = recording.sample(0);
  assert.ok(view.draw(pose, 0, 0, {ghost}));
  assert.equal(gl.uploads.length, 11);
  assert.equal(gl.draws.length, 11);
  for (let index = 2; index < 5; ++index) {
    const player = gl.draws[index][4], depth = gl.draws[index + 3][4], echo = gl.draws[index + 6][4];
    assert.equal(echo.vao, player.vao);
    assert.notDeepEqual(echo.tint, player.tint);
    assert.ok(!depth.visible && depth.write && depth.depth === gl.LESS);
    assert.ok(echo.visible && echo.blending && echo.depth === gl.EQUAL);
    assert.ok(echo.opacity > 0 && echo.opacity < 1);
    assert.deepEqual(echo.model, depth.model);
    assert.deepEqual(echo.clip, player.clip);
  }
  close(point(gl.draws[8][3], 0, 0, 0), [0, 0, -12, 1]);
  close(point(gl.draws[9][3], 0, 0.5, 0), [-0.75, 0.5, -14 - Math.sqrt(3) / 4, 1]);
  close(point(gl.draws[3][3], 0, 0.5, 0), [-1, 1, -2, 1]);
  assert.ok(!gl.enabled.has(gl.BLEND) && gl.depth === gl.LESS && gl.visible);
  assert.ok(view.draw(pose, 0, 0, {ghost: {...ghost, pose: null}}));
  assert.equal(gl.draws.length, 16);
  assert.equal(gl.draws.at(-1)[4].opacity, 1);
  view.dispose();
  assert.equal(gl.live.size, 0);
});

test('checkpoint band matches world radius and the chevron faces the camera independently of pan', () => {
  const gl = recorder(), canvas = new Canvas(gl), view = createChase(canvas, city, surfaces);
  const target = {x: 12, y: 3, z: -12};
  assert.ok(view.draw(pose, 0, 0, {target, radius: 6, pan: 0.5}));
  const band = gl.draws.at(-3), outline = gl.draws.at(-2), face = gl.draws.at(-1);
  assert.ok(band[4].blending && !band[4].write);
  assert.deepEqual(band.slice(0, 3), [gl.TRIANGLES, 64 * 6, 12 * 4]);
  close(point(band[3], 1, 0, 0), [18, 3, -12, 1]);
  close(point(band[3], 0, 0, 1), [12, 3, -6, 1]);
  assert.notDeepEqual(outline[4].tint, face[4].tint);
  const left = project(face[4].clip, ...point(face[3], -1, 0, 0));
  const right = project(face[4].clip, ...point(face[3], 1, 0, 0));
  assert.ok(left[0] < right[0] && Math.abs(left[1] - right[1]) < 1e-6);
  assert.ok(gl.write && !gl.enabled.has(gl.BLEND));
  assert.ok(view.draw(pose, 0, 0, {target}));
  assert.equal(gl.draws.length, 9);
  assert.equal(gl.uploads.length, 4);
  assert.ok(view.draw(pose, 0, 0, {target: {...target, x: NaN}, radius: 3}));
  assert.equal(gl.draws.length, 11);
  canvas.dispatchEvent(new Event('webglcontextlost', {cancelable: true}));
  canvas.dispatchEvent(new Event('webglcontextrestored'));
  assert.ok(view.draw(pose, 0, 0, {target, radius: 6}));
  assert.notEqual(gl.draws.at(-1)[4].vao, face[4].vao);
  view.dispose();
  assert.equal(gl.live.size, 0);
});

test('a distant checkpoint retains its near-plane cue without drawing one behind the viewer', () => {
  const gl = recorder(), view = createChase(new Canvas(gl), city, surfaces);
  const target = {x: 0, y: 0, z: -1000};
  assert.ok(view.draw(pose, 0, 0, {target}));
  const face = gl.draws.at(-1)[4];
  assert.ok(project(gl.uniforms.clip, 0, 0, target.z)[2] > 1);
  const [x, y, z] = project(face.clip, ...point(face.model, 0, 0, 0));
  assert.ok(Math.abs(x) < 1e-6 && Math.abs(y) < 1 && z === -1);
  const count = gl.draws.length;
  assert.ok(view.draw(pose, 0, 0, {target: {...target, z: 1000}}));
  assert.equal(gl.draws.length, count + 2);
  assert.ok(gl.write && gl.visible);
  view.dispose();
});

async function sampleFacades(texture=true) {
  const world = {...city, heights: [0,4], textures: [null,'tower','wall']};
  const segments = [{kind:'boundary',a:0,b:1,room:1}];
  for(const index of [1,2,0]) segments.push({
    kind:'facade',a:0,b:1,room:1,texture:index,parameters:[0,1,2,1],
  });
  const bytes = n => {
    const b=Buffer.alloc(26);
    b.writeUInt16LE(2); b.writeUInt16LE(1,2); b.writeUInt16LE(18,4);
    b.writeUInt16LE(2,6); b.writeUInt16LE(1,8);
    b.fill(n,14);
    return b;
  };
  const files = ['tower','wall'].map(x=>({name:'texture/'+x+'.tex',size:26,stored:26}));
  return loadFacades(world,{segments},texture?{files,async read(path){return bytes(path===files[0].name?7:33);}}:null);
}

test('city layers and paint stay independent across draws, context recovery and ghost passes', async () => {
  const gl=recorder(), canvas=new Canvas(gl), scene=await sampleFacades();
  const vehicle=decodeVehicleAssembly(syntheticVehicle(),[]);
  const image=[{width:1,height:1,rgba:new Uint8Array(4)}];
  const view=createChase(canvas,city,surfaces,vehicle,null,[null,null,image,image],scene);
  assert(view.available,view.status);
  assert.match(view.status,/2 building textures/);
  assert(gl.sources.every(text=>text.includes('#define CITY_FACADES') && text.includes('#define VEHICLE_PAINT')));
  assert.deepEqual(gl.arrays,[[2,2,1,2]]);
  const expected=[[0,0,2,1,7],[1,0,1,1,7],[0,1,2,1,33],[1,1,1,1,33]];
  assert.deepEqual(gl.layers,expected);
  assert(gl.uploads.includes(scene.positions) && gl.uploads.includes(scene.uvLayers));
  assert(gl.attributes.some(([loc,n])=>loc===2&&n===3));
  assert.equal(gl.uniforms.walls,1);
  assert.equal(gl.uniforms.paint,0);
  assert(view.draw(pose,0,0,{ghost:{pose,wheelAngle:0,signedDistance:1}}));
  const [,,textured,plain,body,,ghost]=gl.draws;
  assert.deepEqual(textured.slice(0,3),[gl.TRIANGLES,12,0]);
  assert.deepEqual(plain.slice(0,3),[gl.TRIANGLES,6,48]);
  assert.equal(textured[4].facadeMode,2);
  assert.equal(textured[4].unit,gl.TEXTURE1);
  assert.equal(plain[4].facadeMode,1);
  assert.equal(body[4].facadeMode,0);
  assert.equal(body[4].unit,gl.TEXTURE0);
  assert.equal(body[4].painted,1);
  assert.equal(ghost[4].facadeMode,0);
  assert.equal(ghost[4].painted,0);
  const before=gl.uploads.length;
  assert(view.draw(pose,0,0,{pov:{near:.1,far:200,offset:[0,1,0],fov:70}}));
  assert.equal(gl.draws.at(-1)[4].facadeMode,1);
  assert.equal(gl.uploads.length,before);
  assert.deepEqual(gl.layers,expected);
  canvas.dispatchEvent(new Event('webglcontextlost',{cancelable:true}));
  assert.equal(gl.live.size,0);
  canvas.dispatchEvent(new Event('webglcontextrestored'));
  assert.deepEqual(gl.layers,[...expected,...expected]);
  assert(view.draw(pose));
  view.dispose();
  assert.equal(gl.live.size,0);
});

test('buildings have a shaded fallback without TEX and release resources on array failures', async () => {
  const gl=recorder(), scene=await sampleFacades(false);
  const view=createChase(new Canvas(gl),city,surfaces,mesh,null,null,scene);
  assert(view.draw(pose));
  assert.equal(gl.arrays.length,0);
  assert(gl.sources.every(text => !text.includes('#define CITY_TEXTURES')));
  assert.equal(gl.uniforms.walls,undefined);
  assert.equal(gl.draws[2][4].facadeMode,1);
  assert.equal(gl.draws.at(-1)[4].facadeMode,0);
  view.dispose();
  assert.equal(gl.live.size,0);
  gl.texStorage3D=()=>{ throw Error('array upload failed'); };
  const failure=createChase(new Canvas(gl),city,surfaces,null,null,null,await sampleFacades());
  assert(!failure.available);
  assert.match(failure.status,/array upload failed/);
  assert.equal(gl.live.size,0);
  failure.dispose();
});

test('textured streets replace flat triangles exactly once and retain contact shading before walls and paint',async()=>{
  const scene={...city,textures:[null,'r2_demo'],rooms:[null,
    {id:1,attributes:Uint16Array.of(0x50,1,0x92,0,1,2,3)},
    {id:2,attributes:Uint16Array.of(0xb1,1,4,3)}]};
  const s=buildSurfaces(scene);
  const file={name:'texture/r2_demo.tex',size:18,stored:18};
  const bytes=Buffer.alloc(18);
  bytes.writeUInt16LE(1); bytes.writeUInt16LE(1,2); bytes.writeUInt16LE(18,4);
  bytes.writeUInt16LE(1,6); bytes.writeUInt16LE(1,8); bytes.fill(227,14);
  const streets=await loadStreets(scene,s,{files:[file],async read(){return bytes;}});
  const img=[{width:1,height:1,rgba:new Uint8Array(4)}];
  const gl=recorder(),canvas=new Canvas(gl),body=decodeVehicleAssembly(syntheticVehicle(),[]);
  const filtering = [];
  gl.getExtension = name => {
    assert.equal(name,'EXT_texture_filter_anisotropic');
    return {TEXTURE_MAX_ANISOTROPY_EXT:34046, MAX_TEXTURE_MAX_ANISOTROPY_EXT:34047};
  };
  gl.getParameter = key => { assert.equal(key,34047); return filtering.length ? 2 : 16; };
  gl.texParameterf = (target,key,value) => filtering.push([target,key,value]);
  const view=createChase(canvas,scene,s,body,walls,[null,null,img,img],await sampleFacades(),streets);
  assert.deepEqual(filtering,[[gl.TEXTURE_2D_ARRAY,34046,4]]);
  assert(view.available,view.status);
  assert.match(view.status,/1 street textures/);
  assert.deepEqual(gl.arrays,[[2,2,1,2],[1,1,1,1]]);
  assert(gl.uploads.includes(streets.positions) && gl.uploads.includes(streets.uvLayers));
  assert(view.draw(pose));
  const [plain,road,line,wall,,car]=gl.draws;
  assert.deepEqual([plain[1],road[1]],[3,6]);
  assert.equal(plain[1]+road[1],s.triangles.length*3);
  assert.equal(road[4].facadeMode,3);
  assert.equal(road[4].unit,gl.TEXTURE1);
  assert.notEqual(road[4].bound,wall[4].bound);
  assert.deepEqual(plain[4].footprint,road[4].footprint);
  assert.notDeepEqual(road[4].footprint,wall[4].footprint);
  assert.equal(line[4].vao,plain[4].vao);
  assert.equal(line[4].facadeMode,0);
  assert.equal(wall[4].facadeMode,2);
  assert.equal(car[4].facadeMode,0);
  assert.equal(car[4].painted,1);
  assert.equal(car[4].unit,gl.TEXTURE0);
  const before=gl.layers.length;
  assert(view.draw(pose));
  assert.equal(gl.layers.length,before);
  canvas.dispatchEvent(new Event('webglcontextlost',{cancelable:true}));
  assert.equal(gl.live.size,0);
  canvas.dispatchEvent(new Event('webglcontextrestored'));
  assert(view.draw(pose));
  assert.equal(gl.layers.length,before*2);
  assert.deepEqual(filtering[1],[gl.TEXTURE_2D_ARRAY,34046,2]);
  view.dispose();
  assert.equal(gl.live.size,0);

  const solo=recorder(), roadOnly=createChase(new Canvas(solo),scene,s,null,null,null,null,streets);
  assert(roadOnly.draw(pose));
  assert.equal(solo.uniforms.walls,1);
  assert.equal(solo.draws[1][4].facadeMode,3);
  assert(solo.sources.every(x=>x.includes('#define CITY_TEXTURES')));
  assert.equal(solo.active,solo.TEXTURE0);
  roadOnly.dispose();
  assert.equal(solo.live.size,0);
});

test('event sky follows camera rotation only, writes no depth and restores street draw state',async()=>{
  const gl=recorder(), canvas=new Canvas(gl);
  const sky={
    positions:Float32Array.of(-1,0,-1, 1,0,-1, 0,1,0),
    indices:Uint32Array.of(0,1,2),uvLayers:Float32Array.of(0,0,0, 7,0,0, 3.5,1,0),
    horizon:[0.66,0.65,0.82],
    groups:[{first:0,count:3,images:[[{width:2,height:2,environment:65536,rgba:new Uint8Array(16)}]]}],
  };
  gl.clearColor=(...values)=>{gl.clearValues=values;};
  const view=createChase(canvas,city,surfaces,mesh,null,null,null,null,sky);
  assert(view.available,view.status);
  assert.match(view.status,/static event sky/);
  assert.deepEqual(gl.clearValues,[...sky.horizon,1]);
  assert.deepEqual(gl.uniforms.haze,sky.horizon);
  assert.deepEqual(gl.arrays,[[1,2,2,1]]);
  assert.match(gl.sources[0],/gl_Position = clip \* vec4\(position, 0\.0\)/);
  assert.match(gl.sources[0],/gl_Position.z = 0\.0/);
  assert(view.draw(pose));
  const [dome,road,,body]=gl.draws;
  assert.equal(dome[4].facadeMode,4);
  assert.equal(dome[4].unit,gl.TEXTURE1);
  assert.equal(dome[4].write,false);
  assert.equal(road[4].facadeMode,0);
  assert.equal(road[4].unit,gl.TEXTURE0);
  assert(road[4].write && body[4].write);
  const moved=pose.slice();
  moved.set([150,-42,340],9);
  assert(view.draw(moved));
  const stationary=gl.draws[4][4].clip;
  assert.deepEqual(stationary.slice(0,12),dome[4].clip.slice(0,12));
  assert.notDeepEqual(stationary.slice(12),dome[4].clip.slice(12));
  assert(view.draw(moved,0,0,{pan:1}));
  assert.notDeepEqual(gl.draws[8][4].clip.slice(0,12),stationary.slice(0,12));
  assert.equal(gl.arrays.length,1);
  canvas.dispatchEvent(new Event('webglcontextlost',{cancelable:true}));
  assert.equal(gl.live.size,0);
  canvas.dispatchEvent(new Event('webglcontextrestored'));
  assert(view.draw(pose,0,0,{pov:{near:.1,far:1000,offset:[0,1,0],fov:70}}));
  assert.equal(gl.arrays.length,2);
  assert.equal(gl.draws[12][4].facadeMode,4);
  assert(gl.write);
  view.dispose();
  assert.equal(gl.live.size,0);
});

test('reviewed divided-road footprints close sky gaps only in rendering', () => {
  for (const [profile,expected] of [[38,6],[0,0]]) {
    const room={textures:[null,'r4_f'],vertices:Float32Array.from(
      Array.from({length:12},(_,i)=>[i%6, i<6?1:2, i<6?0:4]).flat()),
      rooms:[null,{id:1,attributes:Uint16Array.of(0x50,1,0xc2,35522,profile,0,1,2,3,4,5,6,7,8,9,10,11)}]};
    const s=buildSurfaces(room), before=structuredClone(s.triangles);
    const gl=recorder(), view=createChase(new Canvas(gl),room,s);
    assert.ok(view.available,view.status);
    assert.ok(view.draw(pose));
    assert.deepEqual(s.triangles,before);
    assert.equal(s.below(2.5,2),null);
    assert.equal(gl.uploads[0],room.vertices);
    assert.equal(gl.uploads[1].length,before.length*3+expected);
    if (expected) assert.deepEqual([...gl.uploads[1].slice(-6)],[2,8,3,8,9,3]);
    assert.equal(gl.draws.reduce((n,d)=>n+d[1],0),before.length*3+expected);
    view.dispose();
    assert.equal(gl.live.size,0);
  }
});
