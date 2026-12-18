// Deterministic transform for the pinned OpenQ4 Emscripten legacy renderer.
// The lookups change only within this private cache. WebGL inputs are untouched.
export function optimizeKeys(source) {
  function replace(from, to) {
    if (source.split(from).length !== 2) throw Error('Unexpected OpenQ4 key path: ' + from.slice(0,60));
    source = source.replace(from, () => to);
  }
  function span(start,end) {
    const i=source.indexOf(start), j=source.indexOf(end,i);
    if(i<0 || j<i) throw Error('Missing renderer section');
    return source.slice(i,j);
  }
  replace(span('        /**\n       * A naive implementation of a map backed by an array,',
    '        /**\n       * A tree of map nodes.'),'');
  replace(span('            var map = new CNaiveListMap();','            this.value = undefined;'),
`            const children = new Map();
            this.child = function CNLNode_child(keyFrag) {
              const key = keyFrag | 0;
              let node = children.get(key);
              if (!node) {
                node = new CNLNode();
                children.set(key, node);
              }
              return node;
            };

`);
  replace(`            for (var texUnit of s_texUnits) {
              texUnit.traverseState(keyView);
            }`,`            // OpenQ4 caps this renderer at 28 texture units. The mask
            // records exactly where disabled zero entries used to occur.
            // Enabled units retain both key words in ascending order.
            let mask = 0;
            for (let i = 0; i < s_texUnits.length; ++i) {
              if (s_texUnits[i].texTypesEnabled) mask |= 1 << i;
            }
            keyView.next(mask);
            while (mask) {
              const i = 31 - Math.clz32(mask & -mask);
              s_texUnits[i].traverseState(keyView);
              mask &= mask - 1;
            }`);
  if (!source.includes('GLImmediate.MAX_TEXTURES = Math.min(maxTextureUnits, 28);') ||
      !source.includes('GLImmediate.TexEnvJIT.init(GLctx, GLImmediate.MAX_TEXTURES);') ||
      !source.includes('keyView.next(this.texTypesEnabled | (this.env.key0 << 4));')) {
    throw Error('Unexpected OpenQ4 texture key format or upper bound');
  }
  return source;
}

// The metadata arrays are owned four-lane Float32Arrays. Their contents
// are replaced wholesale by setTextureSampler and never mutated in place.
export function optimizeSampler(source) {
  function replace(from, to) {
    if (source.split(from).length !== 2) throw Error('Unexpected sampler integration point: '+from.slice(0,60));
    source=source.replace(from,()=>to);
  }
  replace('const same = (a,b) => a && a.length === b.length && a.every((value,index) => value === b[index]);',
    `const same = (a,b) => a === b || (a !== null &&
    a[0] === b[0] && a[1] === b[1] && a[2] === b[2] && a[3] === b[3]);`);
  replace('if (location) locations.set(location,{program,name,epoch:record(program).epoch});',
    String.raw`if (location) {
        const key = typeof name === 'string' && /^[A-Za-z_]\w*(?:\[(?:0|[1-9]\d*)\])?$/.test(name)
          ? samplerKey(name) : null;
        locations.set(location,{program,key,epoch:record(program).epoch});
      }`);
  replace(String.raw`if (owner && typeof owner.name === "string" && Number.isInteger(value) && value >= 0 && value < maxUnits
        && /^[A-Za-z_]\w*(?:\[(?:0|[1-9]\d*)\])?$/.test(owner.name)) {
      const key = samplerKey(owner.name);`,
    `if (owner && owner.key !== null && Number.isInteger(value) && value >= 0 && value < maxUnits) {
      const key = owner.key;`);
  replace('state.slots.push({name:base+suffix, sampler,',
    'state.slots.push({name:base+suffix, key:samplerKey(base+suffix), sampler,');
  replace('const key = samplerKey(slot.name);', 'const key = slot.key;');
  return source;
}
