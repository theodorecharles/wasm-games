#!/usr/bin/env node
'use strict';

// Isolate the production save observer. No engine, browser or real persistent data.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const test = require('node:test');
const web = path.resolve(process.argv[2] || path.join(__dirname, '../web'));
const source = fs.readFileSync(path.join(web, 'game-adapter.js'), 'utf8');
const start = source.indexOf('  function showSaveState()');
const end = source.indexOf('  function applyProfile(');
assert(start >= 0 && end > start);
const observer = new vm.Script(source.slice(start, end) + '\ntrackPersistentWrites;');
const home = '/dosbox-session';
const file = name => home + '/game/' + name;

function fixture(variant = 'jill1') {
  const root = '/persistent/dosbox/' + variant;
  const backing = name => root + '/game/' + name;
  const nodes = new Map(), status = {setAttribute() {}};
  let bytesToCopy = Infinity;
  const FS = {
    mkdirTree() {}, utime() {},
    analyzePath(p) { return {path: p, exists: nodes.has(p), object: nodes.get(p)}; },
    stat(p) { return {size: nodes.get(p).data.length, mtime: 1}; },
    readFile(p) { return Buffer.from(nodes.get(p).data); },
    writeFile(p, data) {
      const bytes = Buffer.from(data);
      nodes.set(p, {data: bytes.subarray(0, bytesToCopy)});
      bytesToCopy = Infinity;
    },
    open(p, flags) {
      if (!nodes.has(p)) nodes.set(p, {data: Buffer.alloc(0)});
      const node = nodes.get(p);
      if (flags === 'w') node.data = Buffer.alloc(0);
      return {node, path: p};
    },
    write(stream, bytes, offset, length) {
      const n = Math.min(length, stream.limit ?? length);
      stream.node.data = Buffer.concat([stream.node.data, bytes.subarray(offset, offset + n)]);
      return n;
    },
    close(stream) { if (stream.broken) throw new Error('close interrupted'); },
    rename(a, b) { nodes.set(b, nodes.get(a)); if (a !== b) nodes.delete(a); },
    unlink(p) { nodes.delete(p); },
    syncfs(_populate, done) { FS.finish = done; }
  };
  const runtime = {state: 'guest-running', saveStatus: status};
  const track = observer.runInNewContext({home, runtime});
  track(FS, {variant, log() {}, persistence: {root, markDirty() {}, save() {}}}, () => true);
  const open = (name, data) => {
    const stream = FS.open(file(name), 'w');
    if (data != null) FS.write(stream, Buffer.from(data), 0, data.length);
    return stream;
  };
  const save = (name, data) => FS.close(open(name, data));
  const read = name => nodes.get(backing(name))?.data.toString();
  const move = (a, b) => FS.rename(file(a), file(b));
  return {FS, status, read, save, open, move, limit(n) { bytesToCopy = n; }};
}

test('an open rename keeps both prior versions until the final writer closes', () => {
  const {FS, open, save, read, move} = fixture();
  save('A', 'first');
  save('B', 'prior');
  const a = open('A', 'next');
  const second = FS.open(file('A'), 'r+');
  FS.write(second, Buffer.from('!'), 0, 1);
  move('A', 'B');
  FS.close(a);
  assert.deepEqual([read('A'), read('B')], ['first', 'prior']);
  FS.close(second);
  assert.deepEqual([read('A'), read('B')], [undefined, 'next!']);
});

test('chained renames defer backing unlinks during a sync and preserve reused names', () => {
  const {FS, open, save, read, move} = fixture();
  save('A', 'old A');
  save('B', 'old B');
  const a = open('A', 'final C');
  move('A', 'B');
  move('B', 'C');
  FS.syncfs(false, () => {});
  FS.close(a);
  assert.deepEqual([read('A'), read('B'), read('C')], ['old A', 'old B', 'final C']);
  const replacement = open('A', 'fresh A');
  FS.finish(null);
  assert.deepEqual([read('A'), read('B')], ['old A', undefined]);
  FS.close(replacement);
  assert.equal(read('A'), 'fresh A');
});

test('rename cycles never delete a new file that took the old path', () => {
  const {FS, open, save, read, move} = fixture();
  save('A', 'previous A');
  const a = open('A', 'updated');
  move('A', 'B');
  move('B', 'A');
  save('B', 'new B');
  FS.close(a);
  assert.deepEqual([read('A'), read('B')], ['updated', 'new B']);
});

test('failed close after a rename preserves recovery copies through an unrelated save', () => {
  const {FS, open, save, read, move, status} = fixture();
  save('A', 'old A');
  save('B', 'old B');
  const a = open('A', 'partial');
  move('A', 'B');
  a.broken = true;
  assert.throws(() => FS.close(a), /close interrupted/);
  save('C', 'other');
  assert.match(status.textContent, /failed/);
  assert.deepEqual([read('A'), read('B')], ['old A', 'old B']);
  save('B', 'complete');
  assert.deepEqual([read('A'), read('B')], [undefined, 'complete']);
  assert(status.hidden);
});

for (const count of [0, 2]) {
  test('write returning ' + count + ' of 9 cannot replace a complete save by rename', () => {
    const {FS, open, save, move, read, status} = fixture('gta');
    save('SLOT', 'intact');
    const stream = open('TEMP');
    stream.limit = count;
    assert.equal(FS.write(stream, Buffer.from('new bytes'), 0, 9), count);
    FS.close(stream);
    move('TEMP', 'SLOT');
    assert.equal(read('SLOT'), 'intact');
    assert.match(status.textContent, /failed/);
    save('SLOT', 'repaired');
    assert(status.hidden);
    assert.equal(read('SLOT'), 'repaired');
  });
}

test('a short guest write survives neither another close nor a second writer', () => {
  const {FS, open, save, read, status} = fixture();
  save('A', 'prior');
  const a = open('A'), b = FS.open(file('A'), 'r+');
  a.limit = 2;
  FS.write(a, Buffer.from('new bytes'), 0, 9);
  FS.write(b, Buffer.from('remaining'), 0, 9);
  FS.close(a);
  FS.close(b);
  assert.equal(read('A'), 'prior');
  assert.match(status.textContent, /failed/);
  save('A', 'complete');
  assert.equal(read('A'), 'complete');
  assert(status.hidden);
});

test('a short backing copy cannot replace the destination or retire its source', () => {
  const {FS, open, save, move, read, limit, status} = fixture();
  save('A', 'first');
  save('B', 'previous');
  const a = open('A', 'next');
  move('A', 'B');
  limit(2);
  FS.close(a);
  assert.match(status.textContent, /failed/);
  assert.deepEqual([read('A'), read('B')], ['first', 'previous']);
  save('B', 'retry');
  assert.deepEqual([read('A'), read('B')], [undefined, 'retry']);
  assert(status.hidden);
});

test('a zero length request succeeds when the complete file is empty', () => {
  const {FS, open, read, status} = fixture();
  const a = open('empty');
  assert.equal(FS.write(a, Buffer.alloc(0), 0, 0), 0);
  FS.close(a);
  assert.equal(read('empty'), '');
  assert(status.hidden);
});
