// Input is either the speed1 border-runtime module or the glue containing it.
// Keep all writes on the real GL context. The mirror serves only sampler2D
// metadata for the shader border conversion. Never intercept gl.getUniform.
export function optimizeUniforms(source) {
  function change(before, after) {
    const i = source.indexOf(before);
    if (i < 0 || source.indexOf(before, i + before.length) >= 0) {
      throw Error('Unexpected speed1 uniform hook: ' + before.slice(0, 56));
    }
    source = source.slice(0, i) + after + source.slice(i + before.length);
  }
  change('slots:null, uniformsDirty:true, version:-1',
    'slots:null, uniformsDirty:true, version:-1, epoch:0, unitValues:new Map(), queryUnits:true');
  change('if (state.linked) { state.slots = null; state.uniformsDirty = true; state.version = -1; }',
    ['if (state.linked) {',
     '        state.slots = null; state.uniformsDirty = true; state.version = -1;',
     '        // A successful link invalidates locations and zero-initializes all uniforms.',
     '        ++state.epoch; state.unitValues.clear(); state.queryUnits = false;',
     '      }'].join('\n'));
  change('if (location) locations.set(location,{program,name});',
    'if (location) locations.set(location,{program,name,epoch:record(program).epoch});');
  const begin = source.indexOf('  function dirtyUniform(location, value) {');
  const end = source.indexOf('  function reflect(program, state) {',begin);
  if (begin < 0 || end < begin || !source.slice(begin,end).includes('slot.name === owner.name && slot.unit === value')) {
    throw Error('Expected speed1 sampler scalar guard');
  }
  change(source.slice(begin,end),[
    '  // A base name and its first element refer to the same sampler.',
    "  const samplerKey = name => name.replace(/\\[0\\]$/, '');",
    '  function dirtyUniform(location, value) {',
    '    if (!location || !currentProgram) return;',
    '    const owner = locations.get(location);',
    '    const state = record(currentProgram);',
    '    if (owner && (owner.program !== currentProgram || owner.epoch !== state.epoch)) return;',
    '    if (state.queryUnits) return; // Pending readback includes this real write.',
    '    if (owner && typeof owner.name === "string" && Number.isInteger(value) && value >= 0 && value < maxUnits',
    '        && /^[A-Za-z_]\\w*(?:\\[(?:0|[1-9]\\d*)\\])?$/.test(owner.name)) {',
    '      const key = samplerKey(owner.name);',
    '      if ((state.unitValues.get(key) ?? 0) === value) return;',
    '      state.unitValues.set(key,value);',
    '    } else {',
    '      // Ranged writes, unknown locations, noncanonical names and invalid',
    '      // arguments require actual post-validation state on the next draw.',
    '      state.queryUnits = true;',
    '    }',
    '    state.uniformsDirty = true;',
    '  }',
    ''
  ].join('\n'));
  change('      slot.unit = gl.getUniform(currentProgram,slot.sampler);',[
    '      const key = samplerKey(slot.name);',
    '      slot.unit = state.queryUnits ? gl.getUniform(currentProgram,slot.sampler) : (state.unitValues.get(key) ?? 0);',
    '      if (state.queryUnits) state.unitValues.set(key,slot.unit);'
  ].join('\n'));
  change('    state.uniformsDirty = false; state.version = version;',
    '    state.uniformsDirty = false; state.queryUnits = false; state.version = version;');
  return source;
}
