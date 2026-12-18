// JS imports cannot carry v128 values. Emscripten can generate such imports
// even when a side module defines the function itself. Inspect actual ABI
// types, since a C++ name may also mention a vector passed by pointer.
// Input is an already validated wasm32 module from the pinned compiler.
export function vectorImports(bytes) {
  let p=8;
  function byte() {
    if(p>=bytes.length) throw Error('Short WASM section');
    return bytes[p++];
  }
  function u32() {
    let n=0;
    for(let i=0;i<5;i++) {
      const b=byte();
      n+=(b&127)*2**(i*7);
      if(b<128) return n;
    }
    throw Error('Invalid WASM integer');
  }
  function list() {
    const size=u32(), start=p;
    p+=size;
    if(p>bytes.length) throw Error('Short WASM vector');
    return bytes.subarray(start,p);
  }
  function limits() {
    const flags=u32();
    if(flags&~3) throw Error('Expected wasm32 memory');
    u32();
    if(flags&1) u32();
  }
  const types=[],result=[];
  while(p<bytes.length) {
    const id=byte(),length=u32(),end=p+length;
    if(id===1) {
      for(let i=u32();i>0;i--) {
        if(byte()!==0x60) throw Error('Unexpected WASM function type');
        const params=list(),results=list();
        types.push(params.includes(0x7b)||results.includes(0x7b));
      }
    } else if(id===2) {
      const text=new TextDecoder();
      for(let i=u32();i>0;i--) {
        list(); // import module
        const name=list();
        switch(byte()) {
          case 0: if(types[u32()]) result.push(text.decode(name)); break;
          case 1: byte(); limits(); break;
          case 2: limits(); break;
          case 3: byte(); byte(); break;
          case 4: byte(); u32(); break;
          default: throw Error('Unknown WASM import kind');
        }
      }
    } else p=end;
    if(p!==end || end>bytes.length) throw Error('Unexpected WASM section size');
    if(id===2) break;
  }
  return result;
}
