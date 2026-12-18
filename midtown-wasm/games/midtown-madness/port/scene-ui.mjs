import { openArchive } from './archive.mjs';
import { loadChicago } from './geometry.mjs';
import { prepareScene } from './scene.mjs';
import { renderTerrain } from './render.mjs';
import { groundHeight } from './ground.mjs';

const views = [
  { x: 2, y: 1.8, z: 40, yaw: 0, pitch: 0 },
  { x: -760, y: 2, z: -20, yaw: Math.PI / 2, pitch: 0 },
  { x: 0, y: 200, z: 0, yaw: 0, pitch: -1.5 },
];

export function installScenePreview(document, module) {
  const input = document.querySelector('#scene-files');
  const canvas = document.querySelector('#scene');
  const controls = document.querySelector('#scene-controls');
  const status = document.querySelector('#scene-status');
  const view = document.querySelector('#view');
  const release = document.querySelector('#release');
  const height = document.querySelector('#ground');
  let scene, camera;
  function close() {
    if (scene) canvas.getContext('2d')?.clearRect(0, 0, canvas.width, canvas.height);
    scene = null;
    controls.hidden = true;
    input.value = '';
    status.textContent = '';
  }
  function draw() {
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Canvas drawing is unavailable');
    const frame = renderTerrain(scene, camera, canvas.width, canvas.height);
    const image = ctx.createImageData(canvas.width, canvas.height);
    image.data.set(frame.pixels);
    ctx.putImageData(image, 0, 0);
    const ground = groundHeight(module, scene.cells, camera.x, camera.z, camera.y);
    height.textContent = ground === null ? 'No terrain sampled below this point.' :
      'Height above terrain ' + (camera.y - ground).toFixed(2) + ' m';
  }
  function reset() {
    if (!scene) return;
    camera = { ...views[Number(view.value)] };
    draw();
    canvas.focus();
  }
  input.addEventListener('change', async () => {
    if (input.disabled || !input.files.length) return;
    const files = Array.from(input.files);
    input.disabled = true;
    close();
    status.textContent = 'Loading city cells, buildings and textures…';
    try {
      const file = files.find(f => /^core\.ar$/i.test(f.name));
      const extra = files.find(f => /^1560\.ar$/i.test(f.name));
      if (!file) throw new Error('Select CORE.AR to load Chicago.');
      const core = await openArchive(file, module);
      const companion = extra ? await openArchive(extra, module) : null;
      const city = await loadChicago(core, companion);
      scene = await prepareScene(city, core);
      view.value = '0';
      controls.hidden = false;
      reset();
      const missing = [...scene.missing].map(([name, count]) => name + ' × ' + count);
      status.textContent = scene.cells.length + ' cells, ' + scene.facades.length +
        ' facades, ' + scene.textures.size + ' textures. Skipped portal links ' + city.skipped +
        '.' + (missing.length ? ' Missing models ' + missing.join(', ') + '.' : '');
    } catch (error) {
      close();
      status.textContent = error.message;
    } finally {
      input.disabled = false;
    }
  });
  release.addEventListener('click', close);
  view.addEventListener('change', reset);
  canvas.addEventListener('keydown', event => {
    if (!scene || event.metaKey || event.altKey || event.ctrlKey) return;
    const key = event.key.toLowerCase();
    if (key === 'home') { event.preventDefault(); reset(); return; }
    if (!['w', 'a', 's', 'd', 'q', 'e', 'arrowleft', 'arrowright', 'arrowup', 'arrowdown'].includes(key)) return;
    event.preventDefault();
    const forward = Number(key === 'w') - Number(key === 's');
    const right = Number(key === 'd') - Number(key === 'a');
    camera.x += 2 * (forward * Math.sin(camera.yaw) + right * Math.cos(camera.yaw));
    camera.z += 2 * (right * Math.sin(camera.yaw) - forward * Math.cos(camera.yaw));
    camera.y += Number(key === 'e') - Number(key === 'q');
    camera.yaw += 0.05 * (Number(key === 'arrowright') - Number(key === 'arrowleft'));
    camera.pitch += 0.05 * (Number(key === 'arrowup') - Number(key === 'arrowdown'));
    camera.pitch = Math.max(-Math.PI / 2, Math.min(Math.PI / 2, camera.pitch));
    draw();
  });
}
