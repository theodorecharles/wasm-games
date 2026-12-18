// The compiler is a separate synchronous instance in the game worker.
// Only transfer source text and the resulting shader into its address space.
// D3DX accepts a few legacy forms which the SM3 compiler rejects. The
// canvas is single-sample, so a centroid also lies at the pixel center.
// Two light parameters sometimes name the same constant register. Preserve
// the binding (and the generated shader's reads) with a preprocessor alias.
export function normalizeHlsl(text,entry) {
  // The DX9 glow permutation stores the surface normal in the third row
  // of its tangent frame. Some generated variants still name a Normal field.
  if(entry==='Common_GlowPassVS' && text.includes('OUT.ObjToTangentSpace[2]=normalize(cross(') &&
     !/struct\s+streamPos\s*\{[^}]*\bNormal\s*;/.test(text)){
    text=text.replace(/\(const float3x4\)/g,'(float3x4)')
      .replace(/\bvertPassPos\.Normal\b/g,'vertPassPos.ObjToTangentSpace[2]')
  }
  // SM2 needs a predicated select for this fog integral. Keep the original
  // slope threshold and the limiting value at zero density.
  if(entry==='WaterSurfaceVS'){
    text=text.replace(/if\(abs\(cameraToWorldPos\.z\)>c_slopeThreshold\)\s*\{\s*float t=vfParams\.x\*cameraToWorldPos\.z;\s*fogInt\*=\(1\.0-exp\(-t\)\)\/t;\s*\}/,
      'float t=vfParams.x*cameraToWorldPos.z; fogInt*=(abs(cameraToWorldPos.z)>c_slopeThreshold && t!=0.0)?(1.0-exp(-t))/t:1.0;')
  }
  const bindings=new Map()
  return text.replace(/\b(TEXCOORD\d+|COLOR\d*)_centroid\b/gi,'$1')
    .replace(/\bfloat4\s+(\w+)\s*:\s*register\((c\d+)\);/g,(decl,name,reg)=>{
      if(bindings.has(reg))return '\n#define '+name+' '+bindings.get(reg)+'\n'
      bindings.set(reg,name)
      return decl
    })
    // Parallax helpers with dynamic early exits are parsed even for
    // materials that don't call them. Avoid speculative unrolling here.
    .replace(/\bfor\s*\(int i=0;\s*i<(?:numSteps|10);\s*i\+\+\)(?=\s*\{\s*\[flatten\]\s*if\b[^;]*break;)/g,'[loop]$&')
}
export async function compiler(createCompiler,wasmBinary,onFailure) {
  const encoder=new TextEncoder(),decoder=new TextDecoder()
  let instance=await createCompiler({wasmBinary,printErr:console.warn})
  let traps=0
  return (source,entry,profile)=>{
    try {
      if(!instance){
        instance={wasmBinary,printErr:console.warn}
        // With WASM_ASYNC_COMPILATION=0 the worker fills moduleArg synchronously.
        createCompiler(instance).then(m=>{if(!instance?._malloc)instance=m}).catch(e=>console.warn(e))
      }
      const m=instance
      const input=encoder.encode(normalizeHlsl(decoder.decode(new Uint8Array(source)),entry))
      const strings=[encoder.encode(entry+'\0'),encoder.encode(profile+'\0'),input]
      const base=m._malloc(strings.reduce((n,s)=>n+s.length,12))
      let pos=base+12
      const [name,target,text]=strings.map(s=>{const p=pos;pos+=s.length;m.HEAPU8.set(s,p);return p})
      const rc=m._ce_compile(text,input.length,name,target,base,base+4,base+8)
      const [data,n,log]=m.HEAPU32.subarray(base>>2,(base>>2)+3)
      const error=log?m.UTF8ToString(log):null
      const bytes=rc===0?m.HEAPU8.slice(data,data+n):null
      m._free(log);m._free(data);m._free(base)
      if(!bytes)onFailure?.(source,entry,profile,error)
      return {bytes,error}
    }catch(e){
      instance=null
      onFailure?.(source,entry,profile,String(e))
      if(traps++<4)console.warn('HLSL compiler stopped',entry,profile,String(e))
      return {bytes:null,error:'HLSL compilation failed for '+entry+' ('+profile+'): '+String(e)}
    }
  }
}
