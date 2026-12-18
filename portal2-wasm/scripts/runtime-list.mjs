import {modules,names} from '../native/runtime-modules.mjs';
import {strict as assert} from 'node:assert';
assert(names.length && names[0]==='filesystem_stdio');
for(const name of names) {
  assert.match(name,/^[a-z0-9_]+$/);
  assert.match(modules[name],/^[a-zA-Z0-9_]+$/);
}
if(process.argv[2]==='cpp') {
  for(const name of names) console.log('    {"'+name+'.wasm","'+modules[name]+'"},');
} else if(process.argv[2]==='systems') {
  console.log(names.filter(name=>!['engine','client','server'].includes(name)).join('\n'));
} else {
  console.log(names.join('\n'));
}
