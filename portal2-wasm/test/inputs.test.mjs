import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { installation, mapChecker, soloReport } from '../scripts/inspect.mjs';
import { worldGeometry } from '../scripts/world.mjs';

function temp(t) {
  const dir=mkdtempSync(join(tmpdir(),'portal2-unit-'));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  return dir;
}

test('ignore unrelated Steam metadata and do not read partial installs', t=>{
  const dir=temp(t);
  const put=(app,flags,build)=>writeFileSync(join(dir,'appmanifest_620.acf'),
    ['"appid" "'+app+'"','"StateFlags" "'+flags+'"','"installdir" "Portal 2"',
     '"buildid" "'+build+'"','"LastOwner" "private"'].join('\r\n'));
  assert.equal(installation(dir).status,'absent');
  put(400,4,9);
  assert.equal(installation(dir).status,'wrong-install');
  for (const [flag,build] of [[1026,0],[4,0],[6,123]]) {
    put(620,flag,build);
    assert.equal(soloReport(dir).checked,false);
  }
  put(620,4,123);
  assert.deepEqual(installation(dir),{status:'installed',build:'123',target:undefined});
  assert.throws(()=>soloReport(dir),/gameinfo/);
});

test('WASM checks every lump, alternate HDR faces and truncated repeated reads', t=>{
  const path=join(temp(t),'test.bsp'), check=mapChecker();
  const valid=Buffer.alloc(1040);
  valid.write('VBSP'); valid.writeUInt32LE(21,4);
  [0,3,58,14].forEach((lump,i)=>{
    valid.writeUInt32LE(1036+i,8+16*lump);
    valid.writeUInt32LE(1,12+16*lump);
  });
  writeFileSync(path,valid);
  assert.equal(check(path).bsp,21);
  writeFileSync(path,valid.subarray(0,1035));
  assert.throws(()=>check(path),/Truncated/);
  for (const [offset,value,error] of [[0,0,/signature/],[4,22,/version/],[12,0,/required/],
    [8,1,/outside/],[12,0xffffffff,/outside/],[8,0xffffffff,/outside/],[12+16*63,1,/outside/]]) {
    const data=Buffer.from(valid);
    data.writeUInt32LE(value,offset);
    writeFileSync(path,data);
    assert.throws(()=>check(path),error);
  }
});

test('world coordinates preserve reversed edges and triangle winding',()=>{
  const data={vertices:Buffer.alloc(36),surface:Buffer.alloc(12),edges:Buffer.alloc(16),
    faces:Buffer.alloc(56),models:Buffer.alloc(48),materials:Buffer.alloc(72)};
  data.vertices.writeFloatLE(2,12);
  data.vertices.writeFloatLE(3,28);
  data.models.writeInt32LE(1,44);
  data.faces.writeInt16LE(3,8);
  [1,-2,3].forEach((n,i)=>{
    data.surface.writeInt32LE(n,i*4);
    data.edges.writeUInt16LE(i,Math.abs(n)*4+(n<0?2:0));
  });
  assert.deepEqual([...worldGeometry(data)],[0,0,0,2,0,0,0,3,0]);
  data.materials.writeUInt32LE(128,64);
  assert.throws(()=>worldGeometry(data),/visible/);
  data.materials.fill(0);
  data.vertices.writeFloatLE(NaN,0);
  assert.throws(()=>worldGeometry(data),/Invalid vertex/);
  data.faces.writeInt16LE(4,8);
  assert.throws(()=>worldGeometry(data),/surface range/);
  data.models.writeInt32LE(2,44);
  assert.throws(()=>worldGeometry(data),/face range/);
});
