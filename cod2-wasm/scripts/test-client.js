'use strict';
const assert = require('node:assert/strict');
const path = require('node:path');
const directory = path.resolve(process.argv[2]);
const createClient = require(path.join(directory, 'cod2_client_probe.js'));
const browserGlue = require('node:fs').readFileSync(path.join(directory, 'cod2.js'), 'utf8');
for (const binding of ['createCod2Client', 'WORKERFS', 'FileReaderSync', 'callMain']) {
  assert.ok(browserGlue.includes(binding), `Missing ${binding} in browser client`);
}
assert.ok(!browserGlue.includes('require("node:fs")'), 'Node filesystems belong only in the separate test executable');

// A deterministic, deflated ZIP entry containing only the probe's test string.
const fixture = Buffer.from('UEsDBBQAAAAIAAAAIQBAwdV8JQAAACMAAAAIAAAAdGVzdC50eHQrrswryUgtyUxWSM7PLShKLS5OTVFILErOyCxLVchNzU1KLQIAUEsBAhQDFAAAAAgAAAAhAEDB1XwlAAAAIwAAAAgAAAAAAAAAAAAAAIABAAAAAHRlc3QudHh0UEsFBgAAAAABAAEANgAAAEsAAAAAAA==', 'base64');
(async () => {
  const client = await createClient({ noInitialRun: true });
  client.FS.writeFile('/test.iwd', fixture);
  assert.equal(client._cod2_test_client(), 0, 'private client probe failed at the indicated C line');
  console.log('CoD2 compressed IWD reads, preferences, sound channel state and dvar tests passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
