import assert from 'node:assert/strict';
import test from 'node:test';
import { cameraView, terrainLevel, terrainMeshes } from './scene.mjs';
import { renderTerrain } from './render.mjs';
import { decodeFacades, facadeParts, positionMesh } from './facades.mjs';

const camera = { x: 0, y: 0, z: 0, fov: Math.PI / 2 };

test('quality limits, detail fallback, and fixed passes match mmCellRenderer', () => {
  assert.equal(terrainLevel(200, 3), 'H');
  assert.equal(terrainLevel(201, 3), 'M');
  assert.equal(terrainLevel(325, 3), 'M');
  assert.equal(terrainLevel(326, 3), 'L');
  assert.equal(terrainLevel(51, 0), 'M');
  const parts = { H: 'ground', M2: 'building', L2: 'far', A: 'a', A2: 'a2' };
  assert.deepEqual(terrainMeshes(parts, 'L'), ['a2', 'ground', 'a', 'far']);
  assert.deepEqual(terrainMeshes(parts, 'M'), ['a2', 'ground', 'a', 'building']);
});

test('view rays, sphere rejection and clip distances', () => {
  const view = cameraView(camera, 64, 64);
  assert.deepEqual(view.transform(1, 2, -3), [1, 2, 3]);
  assert(view.visible({ center: [4, 0, -4], radius: 1 }));
  assert(!view.visible({ center: [6, 0, -4], radius: 1 }));
  assert(!view.visible({ center: [0, 0, 2], radius: 1 }));
  assert(!view.visible({ center: [0, 0, -1002], radius: 1 }));
  const turned = cameraView({ ...camera, yaw: Math.PI / 2 }, 64, 64);
  assert(turned.visible({ center: [4, 0, 0], radius: 1 }));
  assert.throws(() => cameraView({ ...camera, y: NaN }, 64, 64), /camera/);
});

function triangle(z, rgba) {
  const texture = { width: 1, height: 1, levels: [{ width: 1, height: 1, rgba }] };
  return {
    positions: [-1, -1, z, 1, -1, z, 0, 1, z],
    indices: [0, 1, 2], maps: [null, texture], materials: [1],
  };
}

function render(meshes) {
  const sphere = { center: [0, 0, -2], radius: 3 };
  const cells = [{ id: 1, meshes, lod: sphere, sphere }];
  return renderTerrain({ cells }, camera, 32, 32);
}

test('near opaque surfaces occlude later geometry and transparent texels leave depth alone', () => {
  const front = triangle(-1, [10, 20, 30, 255]);
  const rear = triangle(-2, [40, 50, 60, 255]);
  const center = frame => [...frame.pixels.slice(2112, 2116)];
  assert.deepEqual(center(render({ H: front, A: rear })), [10, 20, 30, 255]);
  assert.deepEqual(center(render({ H: rear, A: front })), [10, 20, 30, 255]);
  front.maps[1].levels[0].rgba[3] = 0;
  assert.deepEqual(center(render({ H: front, A: rear })), [40, 50, 60, 255]);
});

test('partially clipped terrain remains visible, while geometry behind the camera does not', () => {
  const H = triangle(1, [0, 255, 0, 255]);
  assert.equal(render({ H }).covered, 0);
  H.positions[2] = H.positions[5] = -2;
  const frame = render({ H });
  assert(frame.covered > 0 && frame.covered < 32 * 32);
});

function facade(flags = 1) {
  const bytes = Buffer.alloc(53);
  bytes.writeUInt32LE(1);
  bytes.writeUInt16LE(17, 4);
  bytes.writeUInt16LE(flags, 6);
  [10, 2, 20, 10, 2, 26, 6, 2, 20, 3].forEach((n, i) => bytes.writeFloatLE(n, 8 + i * 4));
  bytes.write('wall', 48);
  return bytes;
}

test('facades and fixed buildings use different source axes and share mesh data', () => {
  const [wall] = decodeFacades(facade(1 | 8 | 32));
  const [building] = decodeFacades(facade(5));
  const source = { positions: [1, 5, 1], indices: [0] };
  assert.deepEqual([...positionMesh(source, wall).positions], [9, 7, 22]);
  assert.deepEqual([...positionMesh(source, building).positions], [6, 7, 26]);
  assert.equal(positionMesh(source, wall).indices, source.indices);
  const files = new Set(['BMS/WALL/FACADE_L.BMS', 'BMS/WALL/LEFT.BMS',
    'BMS/WALL/TOP_H.BMS', 'BMS/WALL/RIGHT.BMS']);
  assert.deepEqual(facadeParts(wall, files), [...files].slice(0, 3));
});

test('reject malformed facade records without losing synchronization', () => {
  assert.throws(() => decodeFacades(facade().slice(0, -1)), /name/);
  const bytes = facade();
  bytes.writeFloatLE(0, 44);
  assert.throws(() => decodeFacades(bytes), /transform/);
  assert.throws(() => decodeFacades(facade().slice(0, 16)), /Truncated/);
});

test('the sky follows the camera and is always behind foreground geometry', () => {
  const sky = triangle(-1, [20, 30, 255, 255]);
  const scene = { cells: [], sky };
  const first = renderTerrain(scene, camera, 32, 32);
  assert(first.skyPixels > 0 && first.skyPixels === first.covered);
  assert.deepEqual(renderTerrain(scene, { ...camera, x: 10, z: 20 }, 32, 32).pixels, first.pixels);
  const sphere = { center: [0, 0, -20], radius: 3 };
  scene.cells.push({ id: 1, meshes: { H: triangle(-20, [255, 0, 0, 255]) }, lod: sphere, sphere });
  const frame = renderTerrain(scene, camera, 32, 32);
  assert(frame.skyPixels < first.skyPixels);
  assert.deepEqual([...frame.pixels.slice(2112, 2116)], [255, 0, 0, 255]);
});
