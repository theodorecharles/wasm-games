'use strict';

// Audit a linked WebAssembly binary without starting it. A JSON object maps
// exact names or trailing-* prefixes to Emscripten signatures (result first,
// then arguments, e.g. "vii" means (i32, i32) -> void). Unexported functions
// need a retained name section, such as Emscripten's -g2 output.
const fs = require('node:fs');

function reader(input) {
  let offset = 0;
  function take(length) {
    const begin = offset;
    offset += length;
    if (offset > input.length) throw new Error('Truncated WebAssembly section');
    return input.subarray(begin, offset);
  }
  function uint() {
    let value = 0;
    for (let shift = 0; shift < 35; shift += 7) {
      const byte = take(1)[0];
      value += (byte & 127) * (2 ** shift);
      if (byte < 128) return value;
    }
    throw new Error('Invalid WebAssembly integer');
  }
  function string() { return Buffer.from(take(uint())).toString('utf8'); }
  function vector(read) { return Array.from({ length: uint() }, read); }
  function section(id) {
    while (offset < input.length) {
      const kind = uint();
      const data = take(uint());
      if (kind === id) return reader(data);
    }
    return null;
  }
  return { uint, string, take, vector, section };
}

function functionTypes(bytes, module) {
  function section(id) {
    const wasm = reader(bytes);
    wasm.take(8); // WebAssembly.Module has already validated magic and version.
    return wasm.section(id);
  }
  const types = section(1);
  const functions = section(3);
  if (!types || !functions) throw new Error('No defined functions in WebAssembly module');
  const valueType = () => ({ 127: 'i', 126: 'j', 125: 'f', 124: 'd' }[types.uint()] || '?');
  const signatures = types.vector(() => {
    if (types.uint() !== 0x60) throw new Error('Expected scalar WebAssembly function types');
    const args = types.vector(valueType);
    const results = types.vector(valueType);
    return (results.length > 1 ? '?' : results[0] || 'v') + args.join('');
  });
  const indices = functions.vector(functions.uint);
  const imported = WebAssembly.Module.imports(module).filter(x => x.kind === 'function').length;
  const names = new Map();
  function add(name, index) {
    if (index < imported) return;
    const signature = signatures[indices[index - imported]];
    if (!signature) throw new Error('Invalid WebAssembly function index for ' + name);
    if (!names.has(name)) names.set(name, new Map());
    names.get(name).set(index, signature);
  }
  const exports = section(7);
  exports?.vector(() => {
    const name = exports.string();
    const kind = exports.uint();
    const index = exports.uint();
    if (!kind) add(name, index);
  });
  for (const data of WebAssembly.Module.customSections(module, 'name')) {
    const entries = reader(new Uint8Array(data)).section(1);
    entries?.vector(() => {
      const index = entries.uint();
      add(entries.string(), index);
    });
  }
  return names;
}

function checkCallbacks(bytes, contracts, module = new WebAssembly.Module(bytes)) {
  if (!contracts || typeof contracts !== 'object' || Array.isArray(contracts) || !Object.keys(contracts).length) {
    throw new Error('Expected a nonempty JSON object of callback signatures');
  }
  const functions = functionTypes(bytes, module);
  const errors = [];
  const matched = new Set();
  for (const [selector, expected] of Object.entries(contracts)) {
    if (!selector || selector.slice(0, -1).includes('*') || typeof expected !== 'string' ||
        !/^[vijfd][ijfd]*$/.test(expected)) {
      errors.push('Invalid callback contract ' + selector + ' = ' + expected);
      continue;
    }
    const prefix = selector.endsWith('*');
    let count = 0;
    for (const [name, entries] of functions) {
      if (prefix ? !name.startsWith(selector.slice(0, -1)) : name !== selector) continue;
      for (const [index, actual] of entries) {
        count++;
        matched.add(index);
        if (actual !== expected) errors.push(name + ' [' + index + '] expected ' + expected + ', got ' + actual);
      }
    }
    if (!count) errors.push('No defined callback matched ' + selector + ' (check exports or retain -g2 names)');
  }
  if (errors.length) throw new Error(errors.join('\n'));
  return matched.size;
}

module.exports = checkCallbacks;
if (require.main === module) {
  try {
    if (process.argv.length !== 4) throw new Error('Usage: node check-callbacks.js client.wasm callbacks.json');
    const bytes = fs.readFileSync(process.argv[2]);
    const contracts = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
    console.log('Verified ' + checkCallbacks(bytes, contracts) + ' linked callback signatures');
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
