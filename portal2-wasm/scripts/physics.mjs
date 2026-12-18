// Only model zero is the static world. Dynamic bodies need VPhysics and
// cannot be inferred from the world solids.
export function worldSolids(bytes) {
  if (bytes.length < 16 || bytes.readInt32LE(0)!==0) throw Error('Missing world model');
  const size=bytes.readInt32LE(4), keys=bytes.readInt32LE(8), count=bytes.readInt32LE(12);
  const end=16+size;
  if (size<=0 || keys<0 || end+keys>bytes.length || count<1 || count>1024)
    throw Error('Invalid model length');
  let offset=16;
  const solids=[];
  for (let i=0; i<count; i++) {
    if (offset+32>end) throw Error('Short VPHY header');
    const len=bytes.readInt32LE(offset);
    const start=offset+32;
    if (len<76 || offset+4+len>end || bytes.toString('ascii',offset+4,offset+8)!=='VPHY' ||
        bytes.readUInt32LE(offset+8)!==0x100 || bytes.readUInt32LE(offset+12)!==len-28 ||
        bytes.readUInt32LE(offset+28)!==0 || bytes.toString('ascii',start+44,start+48)!=='IVPS')
      throw Error('Unexpected VPHY surface');
    offset+=len+4;
    solids.push(bytes.subarray(start,offset));
  }
  if (offset!==end) throw Error('Extra world bytes');
  return solids;
}

export function probeWorld(vm,solids,[x,y,z]) {
  const largest=Math.max(...solids.map(s=>s.length));
  if (!largest || largest>8*1024*1024) throw Error('Unexpected IVP size');
  const raw=vm._malloc(largest+15);
  if (!raw) throw Error('Insufficient IVP memory');
  const input=(raw+15)&~15;
  const output=vm._malloc(12);
  try {
    if(!output) throw Error('Insufficient IVP memory');
    let floor=null, ledges=0, triangles=0;
    for(const blob of solids){
      vm.HEAPU8.set(blob,input);
      const status=vm._floor_probe(input,blob.length,x,y,z+64,output);
      if (status) throw Error('Invalid IVP layout, status '+status);
      const [height,parts,tris]=new Float32Array(vm.HEAPU8.buffer,output,3);
      if (height>-1e9 && (floor===null || height>floor)) floor=height;
      ledges+=parts; triangles+=tris;
    }
    return {solids:solids.length,ledges,triangles,spawnZ:z,floor};
  } finally {vm._free(output);vm._free(raw);}
}
