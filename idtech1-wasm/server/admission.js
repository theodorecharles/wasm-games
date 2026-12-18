'use strict';

// Only dedicated servers inherit this pipe. Their normal output can contain
// player names and chat, so it must never drive the idle timer.
function admissionOptions() {
  return { env: { ...process.env, IDTECH1_ADMISSION_FD: '3' },
    stdio: ['ignore', 'pipe', 'pipe', 'pipe'] };
}

function watchAdmission(handle, child, onPopulation, onFailure) {
  let partial = '';
  const fail = error => {
    if (handle.stopping || handle.failure) return;
    handle.failure = error;
    onFailure?.(error, handle);
  };
  const stream = child.stdio?.[3];
  if (!stream) {
    // A failed spawn can omit all pipes. Preserve the child's native error.
    if (child.pid) fail(new Error('Missing native admission pipe'));
    return;
  }
  stream.once('error', fail);
  stream.once('close', () => fail(new Error('Native admission pipe closed')));
  stream.on('data', chunk => {
    if (handle.stopping || handle.failure || child.signalCode !== null || child.exitCode !== null) return;
    const frames = (partial + chunk.toString('utf8')).split('\n');
    partial = frames.pop();
    for (const frame of frames) {
      if (!/^\d{1,3} \d{1,3}$/.test(frame)) return fail(new Error('Invalid native admission frame'));
      const [humans, bots] = frame.split(' ').map(Number);
      if (humans + bots > 256) return fail(new Error('Invalid native slot count'));
      if (handle.population?.humans === humans && handle.population.bots === bots) continue;
      handle.population = { humans, bots };
      onPopulation?.(handle);
    }
    if (partial.length > 7) fail(new Error('Oversized native admission frame'));
  });
}

module.exports = { admissionOptions, watchAdmission };
