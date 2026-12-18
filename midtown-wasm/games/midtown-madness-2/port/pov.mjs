// Match only the vehicle's direct camPovCS. The supplied OpenMM2 headers
// describe camPovCS::FileIO and UpdatePOV but do not implement them.
// A fixed local camera can honor the unambiguous static subset.
export function readPov(bytes, mesh) {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength > 4096)
    throw new Error('Invalid POV record size');
  const lines = new TextDecoder('utf-8', {fatal:true}).decode(bytes).trim().split(/\r?\n/);
  if (lines.shift()?.trim() !== 'type: a' || lines.shift()?.trim() !== 'camPovCS {' ||
      lines.pop()?.trim() !== '}') throw new Error('Invalid POV header');
  const fields = new Map();
  for (const line of lines) {
    const [key, ...words] = line.trim().split(/\s+/);
    if (fields.has(key) || !words.length || !words.every(word => /^[+-]?\d+(\.\d+)?$/.test(word)))
      throw new Error('Invalid POV fields');
    fields.set(key,words.map(Number));
  }
  const scalar = key => {
    const values = fields.get(key);
    if (values?.length !== 1 || !Number.isFinite(values[0])) throw new Error('Missing POV ' + key);
    return values[0];
  };
  if (scalar('Pitch') || scalar('LookAt') || scalar('ApproachOn') || scalar('POVJitterAmp'))
    throw new Error('Unsupported animated POV');
  const offset = fields.get('Offset');
  if (offset?.length !== 3 || !offset.every((v,i) => v >= mesh.min[i] && v <= mesh.max[i]))
    throw new Error('Unconfirmed POV placement');
  const fov = scalar('CameraFOV'), near = scalar('CameraNear'), far = scalar('CameraFar');
  if (fov <= 0 || fov >= 180 || near <= 0 || far <= near) throw new Error('Invalid POV projection');
  return {offset, fov, near, far};
}

export async function loadPov(core, name, mesh) {
  const expected = 'tune/camera/' + name.toLowerCase() + '.campovcs';
  const record = core.files.find(f => f.name.toLowerCase() === expected);
  if (!record || record.size > 4096) return null;
  try { return readPov(await core.read(record.name), mesh); }
  catch { return null; }
}
