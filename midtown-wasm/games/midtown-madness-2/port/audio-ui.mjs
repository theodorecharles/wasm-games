import {openArchive} from './archive.mjs';
import {createSound} from './sound.mjs';

// Local files and audio resources live only for this open archive. Selecting
// the optional files is the opt-in. The start gesture unlocks the output.
export function installAudio(document) {
  const win = document.defaultView;
  const input = document.querySelector('#soundFiles'), volume = document.querySelector('#volume');
  const label = document.querySelector('#audioInfo'), clear = document.querySelector('#clearSound');
  let context, master, files = [], loading, revision = 0;
  function setLevel(value) {
    volume.value = String(Number.isFinite(value) && value >= 0 && value <= 100 ? value : 50);
    if (master) master.gain.value = (Number(volume.value) / 100) ** 2;
  }
  function reset() {
    ++revision;
    files = [];
    input.value = '';
    label.textContent = '';
    if (context) {
      master?.disconnect();
      context.close().catch(() => {});
    }
    context = master = loading = null;
  }
  input.addEventListener('change', () => {
    const selected = Array.from(input.files);
    reset();
    if (!selected.length) return;
    if (selected.length > 2) { label.textContent = 'Choose one or two audio archives.'; return; }
    const id = revision;
    files = selected;
    label.textContent = 'Reading audio index…';
    loading = Promise.all(selected.map(file => openArchive(file))).then(archives => {
      if (id === revision) label.textContent = selected.map(f => f.name).join(' + ');
      return archives;
    }).catch(error => {
      if (id === revision) { label.textContent = error.message; files = []; }
      return [];
    });
    return loading;
  });
  clear.addEventListener('click', reset);
  volume.addEventListener('input', () => setLevel(Number(volume.value)));
  function unlock() {
    if (!files.length) return;
    try {
      if (!context || context.state === 'closed') {
        context = new win.AudioContext();
        master = context.createGain();
        master.connect(context.destination);
        setLevel(Number(volume.value));
      }
      if (context.state !== 'running') {
        const id = revision;
        context.resume().catch(error => { if (id === revision) label.textContent = error.message; });
      }
    } catch { label.textContent = 'This browser cannot start Web Audio.'; }
  }
  async function load(model, current) {
    if (!context || !master || !files.length) return null;
    const id = revision;
    try {
      const archives = await loading;
      if (id !== revision || !current() || !archives.length) return null;
      const track = await createSound(archives, model, {audioContext: context, destination: master});
      if (id !== revision || !current()) { track?.dispose(); return null; }
      label.textContent = track ? 'Local engine audio · ' + model + (track.hasSignal ? ' · H for horn' : '') :
        'No matching engine samples for ' + model;
      return track;
    } catch (error) {
      if (id === revision && current()) label.textContent = 'Audio unavailable. ' + error.message;
      return null;
    }
  }
  return {reset, setLevel, unlock, load, get level() { return Number(volume.value); },
    lock(locked) { input.disabled = clear.disabled = locked; }};
}
