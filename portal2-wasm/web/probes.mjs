// Shared by Chrome and the offline tests. No network or storage access.
export function trace(vm, script) {
  if (!script.length || script.length>1024*1024 || vm._vm_smoke()!==16) throw Error('Invalid script input or VM');
  const input=vm._malloc(script.length+1), capacity=8192, output=vm._malloc(capacity);
  try {
    if (!input || !output) throw Error('Insufficient VM memory');
    vm.HEAPU8.set(script,input);
    vm.HEAPU8[input+script.length]=0;
    const n=vm._trace_route(input,script.length,output,capacity);
    if (n<=0 || n>=capacity) throw Error('Campaign trace failed, status '+n);
    const route=new TextDecoder().decode(vm.HEAPU8.subarray(output,output+n)).trim().split('\n');
    if (route[0]!=='sp_a1_intro1' || route[1]!=='sp_a1_intro2' || route.at(-1)!=='sp_a4_finale4' ||
        new Set(route).size!==route.length || route.some(id=>!/^sp_[a-z0-9_]+$/.test(id)))
      throw Error('Unexpected solo route');
    return route;
  } finally {vm._free(output);vm._free(input);}
}

export function drop(vm, blob, [x,y,z]) {
  if (!blob.length || blob.length>8*1024*1024) throw Error('Invalid surface size');
  const raw=vm._malloc(blob.length+15), output=vm._malloc(180*4);
  try {
    if (!raw || !output) throw Error('Insufficient IVP memory');
    // The generated allocator can return an eight-byte boundary. IVP needs 16.
    const input=(raw+15)&~15;
    vm.HEAPU8.set(blob,input);
    const status=vm._floor_probe(input,blob.length,x,y,z+32,output);
    if (status!==0) throw Error('Invalid IVP layout, status '+status);
    const floor=new Float32Array(vm.HEAPU8.buffer,output,1)[0];
    const rc=vm._drop_probe(input,blob.length,x,y,z+32,output);
    if (rc!==0) throw Error('IVP simulation failed, status '+rc);
    const samples=new Float32Array(vm.HEAPU8.buffer,output,180).slice();
    const last=samples.at(-1);
    if (!samples.every(Number.isFinite) || Math.abs(samples[0]-z-32)>1 ||
        samples[10]>=samples[0] || Math.min(...samples)<floor+3 ||
        samples.slice(-30).some(v=>Math.abs(v-floor-4)>1))
      throw Error('Unexpected IVP contact or motion');
    return {initial:samples[0],floor,final:last,steps:samples.length};
  } finally {vm._free(output);vm._free(raw);}
}

export async function browserChecks(url) {
  const bytes=async path=>{
    const response=await fetch(url(path),{headers:{'X-Lab-Client':'portal2'},cache:'no-store',signal:AbortSignal.timeout(8000)});
    if (!response.ok) throw Error('Local probe unavailable: '+path);
    return new Uint8Array(await response.arrayBuffer());
  };
  const [scriptVM,physicsVM,script,solid,world]=await Promise.all([
    import(url('private/script-check.mjs')).then(m=>m.default()),
    import(url('private/collision.mjs')).then(m=>m.default()),
    bytes('private/transitions'),bytes('private/surface'),bytes('world')
  ]);
  const route=trace(scriptVM,script);
  const motion=drop(physicsVM,solid,new Float32Array(world.buffer,0,3));
  return {route,motion};
}
