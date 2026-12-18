'use strict';

const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const assert = require('node:assert/strict');

function metadata(directory) {
  const pkg = require(path.join(directory, 'package.json'));
  assert.equal(pkg.version, '0.9.6');
  const framework = require(path.join(directory, 'dist/wasm-game-framework.js'));
  for (const feature of ['publicUrl', 'publicBasePath', 'createOwnerDataSet', 'createContainerDataClient']) {
    assert.equal(typeof framework[feature], 'function', 'Framework must implement ' + feature);
  }
  const digest = name => crypto.createHash('sha256').update(fs.readFileSync(path.join(directory, 'dist', name))).digest('hex');
  return {
    package: pkg.name, version: pkg.version,
    javascriptSha256: digest('wasm-game-framework.js'),
    stylesheetSha256: digest('wasm-game-framework.css'),
    bootstrapSha256: digest('wasm-game-bootstrap.js'),
    documentSha256: digest('index.html')
  };
}

module.exports = metadata;
