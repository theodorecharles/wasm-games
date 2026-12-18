import {loadArchitecture} from './architecture.mjs';
import {loadStreets} from './streets.mjs';
import {loadSky} from './sky.mjs';
import {openArchive} from './archive.mjs';
import {vehicleMaterials, loadPaint} from './materials.mjs';

export function installPaint(document) {
  const file = document.querySelector('#textureFiles');
  const clear = document.querySelector('#clearPaint');
  const style = document.querySelector('#paintStyle');
  const status = document.querySelector('#paintInfo');
  let archive, model, read, busy = false, version = 0, index, pending;
  function lock(value) {
    busy = value;
    clear.disabled = file.disabled = value;
    style.disabled = busy || !index || index.length < 2;
  }
  function reset() {
    ++version;
    archive = index = pending = null;
    style.replaceChildren();
    status.textContent = file.value = '';
    lock(busy);
  }
  function configure(name, readPackage) {
    const id = ++version;
    const selected = model === name ? Number(style.value) : 0;
    model = name;
    read = readPackage;
    index = null;
    pending = null;
    style.replaceChildren();
    lock(busy);
    if (!archive || !read) return;
    status.textContent = 'Reading paint options…';
    pending = Promise.all([read(), archive]).then(([bytes, textures]) => {
      if (version !== id) return;
      if (!textures.files.some(f => /^texture\/.+\.tex$/i.test(f.name))) throw new Error('Select MM2TEX.AR.');
      index = vehicleMaterials(bytes);
      for (const [i, row] of index.entries()) {
        const option = document.createElement('option');
        option.value = String(i);
        // Preserve the package's own stem for identification. No inferred
        // color names or mapping between two different vehicle families.
        option.textContent = (i + 1) + ' · ' + (row.find(name => name) || 'Unnamed');
        style.append(option);
      }
      style.value = String(index[selected] ? selected : 0);
      status.textContent = index.length + ' shader sets · ' + model;
      lock(busy);
    }).catch(error => {
      if (id === version) status.textContent = 'Paint options unavailable. ' + error.message;
    });
    return pending;
  }
  file.addEventListener('change', () => {
    const selected = file.files[0];
    if (!selected || !read || busy) return;
    reset();
    status.textContent = 'Reading texture archive…';
    archive = openArchive(selected);
    return configure(model, read);
  });
  clear.addEventListener('click', reset);
  async function load(name, readPackage, mesh) {
    if (!archive) return null;
    if (name !== model) configure(name, readPackage);
    const id = version;
    try {
      const [textures] = await Promise.all([archive, pending]);
      if (id !== version || !index) return null;
      const paint = await loadPaint(textures, mesh, index, Number(style.value));
      if (id !== version) return null;
      status.textContent = new Set(paint.filter(Boolean)).size + ' vehicle textures · ' + name;
      return paint;
    } catch (error) {
      if (id === version) status.textContent = 'Paint unavailable. ' + error.message;
      return null;
    }
  }
  async function buildings(city, walls, active, core, name) {
    const id = version;
    // The same file may provide city materials even when a car has no paint.
    const source = await archive?.catch(() => null);
    return loadArchitecture(city, walls, source, () => id === version && active(), core, name);
  }
  async function streets(city, surfaces, active) {
    const id = version;
    const source = await archive?.catch(() => null);
    return loadStreets(city, surfaces, source, () => id === version && active());
  }
  async function sky(core, event, skill, active) {
    const id = version;
    const source = await archive?.catch(() => null);
    return loadSky(core, source, event, skill, () => id === version && active());
  }
  return {lock, reset, configure, load, buildings, streets, sky};
}
