// Optional local metadata inventory. No audio payloads or audio devices.
import {openAsBlob} from 'node:fs';
import {openArchive} from './archive.mjs';
import {soundProfile} from './sound.mjs';

const archives = [];
for (const path of process.argv.slice(2)) {
  const archive = await openArchive(await openAsBlob(path));
  archives.push({files: archive.files, async read(name) {
    if (!/\.csv$/i.test(name)) throw new Error('Expected CSV metadata only');
    return archive.read(name);
  }});
}

const models = new Set();
for (const {files} of archives) {
  for (const {name} of files) {
    const match = /^aud\/cardata\/player\/(vp[a-z0-9_-]+)\.csv$/i.exec(name.replaceAll('\\', '/'));
    if (match) models.add(match[1].toLowerCase());
  }
}
if (!models.size) throw new Error('No named player sound profiles. Include MM2AUD.AR.');
const report = {models: models.size, engineLayers: 0, alternateEngines: 0};
const skidPaths = new Set(), enginePaths = new Set();
for (const model of models) {
  const profile = await soundProfile(archives, model);
  if (!profile) throw new Error('Missing engine mapping for ' + model);
  for (const layer of profile.engine) {
    report.engineLayers++;
    enginePaths.add(layer.files[0].path);
    if (layer.files.length > 1) report.alternateEngines++;
  }
  for (const skid of profile.skids) skidPaths.add(skid.files[0].path);
}
console.log({...report, distinctEngines: enginePaths.size, distinctSkids: skidPaths.size});
