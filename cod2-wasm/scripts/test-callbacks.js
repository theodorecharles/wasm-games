'use strict';

// No game or runtime imports are needed. The fixture deliberately imports one
// unavailable function, exports two others and names a third through -g2 data.
const assert = require('node:assert/strict');
const check = require('./check-callbacks');
const string = value => [value.length, ...Buffer.from(value)];
const section = (id, data) => [id, data.length, ...data];
const bytes = Buffer.from([
  0, 97, 115, 109, 1, 0, 0, 0,
  ...section(1, [2, 0x60, 2, 127, 127, 0, 0x60, 1, 127, 1, 127]),
  ...section(2, [1, ...string('env'), ...string('absent'), 0, 0]),
  ...section(3, [3, 0, 1, 0]),
  ...section(7, [2, ...string('update'), 0, 1, ...string('width'), 0, 2]),
  ...section(10, [3, 2, 0, 11, 4, 0, 32, 0, 11, 2, 0, 11]),
  ...section(0, [...string('name'), ...section(1, [1, 3, ...string('draw_row')])])
]);
assert.equal(check(bytes, { update: 'vii', width: 'ii', 'draw_*': 'vii' }), 3);
assert.throws(() => check(bytes, { update: 'iii', width: 'vi', missing: 'v' }), error =>
  error.message.includes('update [1] expected iii, got vii') &&
  error.message.includes('width [2] expected vi, got ii') &&
  error.message.includes('No defined callback matched missing'));
assert.throws(() => check(bytes, { width: 'iiv' }), /Invalid callback contract/);
assert.throws(() => check(bytes, {}), /nonempty JSON object/);
console.log('Passed offline WebAssembly callback contract tests');
