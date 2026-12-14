import { verifyGPU } from './gpu.mjs';
import { ensure } from './reads.mjs';

const recording = location.hash === '#record';
const hold = ms => recording ? new Promise(resolve => setTimeout(resolve, ms)) : Promise.resolve();
let finish;
const stages = ['runtime', 'archive', 'shared', 'gpu'];
const progress = document.querySelector('progress');
const status = document.querySelector('#status');

function show(id, state, message) {
  const row = document.getElementById(id);
  row.dataset.state = state;
  row.querySelector('small').textContent = message;
  row.querySelector('b').textContent = state;
}

function pass(id, description) {
  ensure(id === stages[progress.value], 'Unexpected worker response');
  show(id, 'Pass', description);
  ++progress.value;
  if (progress.value < stages.length) show(stages[progress.value], 'Running', 'Checking…');
}

async function run() {
  const source = await (await fetch('./source.json')).json();
  if (source.checksums) {
    const gib = (Number(source.size) / 2 ** 30).toFixed(2);
    document.querySelector('main p').textContent = 'Four reads from an installed ' + gib + ' GiB stream archive. No game code runs.';
    document.querySelector('main').dataset.source = 'Installed stream archive   /   ' + gib + ' GiB   /   Read-only';
  }
  if (recording) finish = await (await import('./record.mjs')).record();
  await hold(1000);
  show('runtime', 'Running', 'Checking…');
  ensure(crossOriginIsolated, 'This test needs cross-origin isolation');
  const worker = new Worker('./worker.mjs', {type:'module'});
  try {
    const {shared, reads} = await new Promise((resolve, reject) => {
      worker.onmessage = ({data}) => {
        try {
          if (data.error) throw Error(data.error);
          pass(data.step, data.detail);
          if (data.shared) resolve(data);
        } catch (err) { reject(err); }
      };
      worker.onerror = event => reject(new Error(event.message || 'Worker failed to start'));
      worker.postMessage({recording,source});
    });
    await hold(1200);
    ensure(shared instanceof SharedArrayBuffer && reads.length === 4, 'Missing shared data');
    for (const row of reads) {
      const bytes = new Uint8Array(shared, row.offset, row.count);
      let digest = 2166136261;
      for (const byte of bytes) digest = Math.imul(digest ^ byte, 16777619) >>> 0;
      ensure(digest === row.digest, 'A read changed during transfer');
    }
    pass('shared', 'All four checksums matched on the main thread');
    await hold(1150);
    const row = reads[1];
    pass('gpu', await verifyGPU(new Uint8Array(shared, row.offset, row.count).slice(), row.digest));
    status.textContent = 'All checks passed';
  } finally {
    worker.terminate();
  }
}

let finished = false;
const timer = setTimeout(() => {
  if (!finished) status.textContent = 'Still waiting for ' + stages[progress.value];
}, 10000);
run().catch(error => {
  status.textContent = 'Check failed';
  show(stages[progress.value], 'Failed', error.message);
}).finally(async () => {
  clearTimeout(timer);
  finished = true;
  const button = document.querySelector('button');
  button.disabled = false;
  if (finish) {
    await hold(2300);
    await finish();
  }
  if (location.hash === '#check' || recording) {
    const checks = Object.fromEntries(stages.map(name => {
      const row = document.getElementById(name);
      return [name, { state:row.dataset.state || 'Waiting', detail:row.querySelector('small').textContent }];
    }));
    fetch('/result', {method:'POST', body:JSON.stringify(checks)}).catch(() => {
      status.textContent = 'Could not return results';
    });
  }
});
document.querySelector('button').onclick = () => location.reload();
