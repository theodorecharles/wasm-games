#!/usr/bin/env node
// Emscripten 4.0.9 legacy-GL hooks replace functions after their .sig metadata
// was attached. MAIN_MODULE uses that metadata when populating the Wasm table.
import fs from 'node:fs';
const file = process.argv[2];
if (!file) throw Error('Usage: fix-legacy-gl-signatures.mjs nolf2_engine.js');
let source = fs.readFileSync(file, 'utf8');
const marker = '/* nolf2: preserve legacy GL function signatures */';
if (!source.includes(marker)) {
  const seam = 'GLImmediate.setupFuncs();';
  if (source.split(seam).length !== 2) throw Error('Unexpected legacy GL initialization');
  const signatures = new Map();
  for (const match of source.matchAll(/(_(?:emscripten_)?gl[A-Za-z0-9_]+)\.sig="([A-Za-z0-9]+)"/g)) {
    if (signatures.has(match[1]) && signatures.get(match[1]) !== match[2]) throw Error('Conflicting GL signature');
    signatures.set(match[1], match[2]);
  }
  if (signatures.get('_glActiveTexture') !== 'vi' || signatures.get('_glEnable') !== 'vi') throw Error('GL signature metadata is absent');
  const restore = [...signatures].map(([name, sig]) => `${name}.sig=${JSON.stringify(sig)};`).join('');
  source = source.replace(seam, seam + marker + restore);
  fs.writeFileSync(file, source);
  console.log(`Preserved ${signatures.size} legacy GL signatures for dynamic linking.`);
}
