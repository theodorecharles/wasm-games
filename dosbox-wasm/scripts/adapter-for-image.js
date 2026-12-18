'use strict';

// The suite and NFS use the shared adapter as written. Keep standalone
// packages for other titles independent of the NFS-only surface observer.
const { createHash } = require('node:crypto');
const fs = require('node:fs');

function adapterForImage(source, variant) {
  if (!['suite', 'nfs', 'jill1', 'jill2', 'jill3', 'jazz', 'duke1', 'duke2', 'gta', 'simcity2000'].includes(variant))
    throw new Error('Unknown DOSBox variant: ' + variant);
  function at(marker) {
    const i = source.indexOf(marker);
    if (i < 0 || i !== source.lastIndexOf(marker)) throw new Error('Unexpected DOSBox adapter: ' + marker);
    return i;
  }
  const start = at('  function releaseNfsCapture(surfaceReturn = false) {');
  const end = at('  function ownedKey(');
  // Never silently drop changes to anything between these two functions.
  const capture = source.slice(start, end);
  if (createHash('sha256').update(capture).digest('hex') !==
      '7bf90f7ebd5082f011f78e14bf4ac4fde083ca2b88abcbb73ff93451af247b58') {
    throw new Error('Review changes to NFS capture before packaging');
  }
  if (variant === 'suite' || variant === 'nfs') return source;
  function edit(before, after = '') {
    const i = at(before);
    source = source.slice(0, i) + after + source.slice(i + before.length);
  }
  edit(capture, `  function releaseNfsCapture() {
    const context = runtime.context;
    if (context?.variant !== 'nfs' || document.pointerLockElement !== context.elements.canvas) return;
    try { document.exitPointerLock?.(); }
    catch (_) { context.log('Press Escape to unlock the mouse.'); }
  }

`);
  edit('    stopSurfaceWatch: null, surfaceUnlockUntil: 0,\n');
  edit("    runtime.state = 'crashed';\n    runtime.stopSurfaceWatch?.();", "    runtime.state = 'crashed';");
  edit('        else watchNfsSurface(context);\n');
  edit(`      runtime.stopSurfaceWatch?.();
      runtime.captureLossPending = !runtime.freeMouse && Date.now() >= runtime.surfaceUnlockUntil;
      runtime.surfaceUnlockUntil = 0;`, '      runtime.captureLossPending = !runtime.freeMouse;');
  if (/watchNfsSurface|stopSurfaceWatch|surfaceUnlockUntil/.test(source)) throw new Error('Partial NFS observer');
  return source;
}

if (require.main === module) {
  const [file, variant] = process.argv.slice(2);
  process.stdout.write(adapterForImage(fs.readFileSync(file, 'utf8'), variant));
}
module.exports = { adapterForImage };
