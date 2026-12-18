'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');

const directory = path.resolve(process.argv[2]);
const owner = path.resolve(process.argv[3]);
const files = require('../site/wasm-game-data.json').variants['cod2-mp'].files;
const createClient = require(path.join(directory, 'cod2_client_probe.js'));

(async () => {
  for (const entry of files) {
    const filename = path.join(owner, entry.path);
    const info = fs.lstatSync(filename);
    assert.ok(info.isFile(), entry.path);
    assert.equal(info.size, entry.size, entry.path);
    const digest = crypto.createHash('sha256');
    for await (const chunk of fs.createReadStream(filename)) digest.update(chunk);
    assert.equal(digest.digest('hex'), entry.sha256, entry.path);
  }
  console.log(`Verified ${files.length} owner archives by size and SHA-256`);
  const client = await createClient({ noInitialRun: true });
  client.FS.mkdir('/main');
  client.FS.mount(client.NODEFS, { root: path.join(owner, 'main') }, '/main');
  assert.equal(client._cod2_test_owner_files(), 0, 'configuration read failed at the indicated C line');
})().catch(error => { console.error(error); process.exitCode = 1; });
