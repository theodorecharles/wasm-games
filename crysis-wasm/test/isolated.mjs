import {compiler,normalizeHlsl} from '../browser/shader-compiler.mjs'
import create from '../.work/runtime/hlsl.mjs'
import {readFileSync} from 'node:fs'
import assert from 'node:assert/strict'
const translate=await compiler(create,readFileSync(new URL('../.work/runtime/hlsl.wasm',import.meta.url)))
const go=text=>translate(new TextEncoder().encode(text),'shade','ps_3_0')
assert.equal(go('no').bytes,null)
const result=go('float4 shade(float2 uv:TEXCOORD0):COLOR0{return float4(uv,1,1);}')
assert(result.bytes?.length>8,result.error)
const old='float4 a:register(c3);\nfloat4 b:register(c3);\nfloat4 shade(float2 uv:TEXCOORD0_centroid):COLOR0{return a+b+uv.x;}'
const legacy=go(old)
assert(legacy.bytes?.length>8,legacy.error)
assert.match(normalizeHlsl(old),/#define b a/)
assert(!normalizeHlsl(old).includes('_centroid'))
const shared=new Uint8Array(new SharedArrayBuffer(old.length))
shared.set(new TextEncoder().encode(old))
assert.deepEqual(translate(shared,'shade','ps_3_0').bytes,legacy.bytes)
// Exercise small equivalents of both Village vertex presets and ensure
// the compatibility changes do not alter unrelated shader entry points.
const fog=`float4 WaterSurfaceVS(float4 cameraToWorldPos:POSITION):POSITION{
 float4 vfParams=cameraToWorldPos;
 float c_slopeThreshold=0.0001;
 float fogInt=1.0;
 if(abs(cameraToWorldPos.z)>c_slopeThreshold){
   float t=vfParams.x*cameraToWorldPos.z;
   fogInt*=(1.0-exp(-t))/t;
 }
 return cameraToWorldPos*fogInt;
}`
const glow=`struct streamPos { float3x3 ObjToTangentSpace; };
float4 Common_GlowPassVS(float4 v:POSITION):POSITION{
 streamPos OUT;
 OUT.ObjToTangentSpace[0]=v.xyz;
 OUT.ObjToTangentSpace[1]=v.yzx;
 OUT.ObjToTangentSpace[2]=normalize(cross(v.xyz,v.yzx));
 streamPos vertPassPos=OUT;
 return float4(vertPassPos.Normal,1);
}`
for(const [source,entry] of [[fog,'WaterSurfaceVS'],[glow,'Common_GlowPassVS']]){
  assert.equal(normalizeHlsl(source,'OtherVS'),source)
  const fixed=normalizeHlsl(source,entry)
  assert.notEqual(fixed,source)
  assert.equal(normalizeHlsl(fixed,entry),fixed)
  const program=translate(new TextEncoder().encode(source),entry,'vs_2_0')
  assert(program.bytes?.length>8,program.error)
}
const normal=glow.replace('struct streamPos {','struct streamPos { float3 Normal;')
assert.equal(normalizeHlsl(normal,'Common_GlowPassVS'),normal)
assert.match(normalizeHlsl(glow+'(const float3x4)','Common_GlowPassVS'),/\(float3x4\)/)
console.log('PASS isolated compiler',result.bytes.length,'legacy',legacy.bytes.length)
