import test from 'node:test';
import assert from 'node:assert/strict';
import {buildSurfaces} from './surfaces.mjs';
import {buildReachability} from './reach.mjs';
import {createBoundsQuery} from './bounds.mjs';
import {buildWalls} from './walls.mjs';
import {findPractice,worldFrame} from './placement.mjs';

const point=(x=0,y=0,z=0,angle=0)=>({x,y,z,angle});
const road=(left=-30,right=30,y=0,code=0x92)=>({left,right,y,code});
function setup(...rows) {
  const vertices=[],rooms=[null];
  for(const {left,right,y,code} of rows) {
    const first=vertices.length/3;
    const columns=code===0x82 ? [left,left+5,right-5,right] : [left,right];
    for(const z of [-40,40])for(const x of columns) vertices.push(x,y,z);
    const indices=Array.from({length:columns.length*2},(_,i)=>first+i);
    rooms.push({id:rooms.length,attributes:Uint16Array.of(code,...indices)});
  }
  const city={vertices:Float32Array.from(vertices),rooms};
  const surfaces=buildSurfaces(city),graph=buildReachability(city,surfaces);
  const wheels=[-1,1].flatMap(z=>[-.8,.8].map(x=>({anchor:[x,.25,z],min:[-.1,-.25,-.25],max:[.1,.25,.25]})));
  const bound={vertices:[[-1,.2,-1.5],[1,.2,-1.5],[1,.2,1.5],[-1,.2,1.5]],
    materials:[{}],polygons:[{indices:[0,1,2,3],material:0}]};
  return {point:point(),origin:point(15,0,20),surfaces,graph,wheels,bound,
    probe:createBoundsQuery(city,surfaces),walls:buildWalls(city)};
}

test('preserves a clear point, heading and all original event data',async()=>{
  const scene=setup(road());
  scene.point=Object.freeze({...point(2,0,-2,13),radius:31});
  const result=await findPractice(scene);
  assert.deepEqual(result.point,scene.point);
  assert.notEqual(result.point,scene.point);
  assert.equal(result.distance,0);
  assert.equal(result.turn,0);
  const pose=[1,0,0,0,1,0,0,0,1,4,5,6];
  assert.deepEqual(worldFrame(pose).worldPoint(1,2,3),[5,7,9]);
});

test('offsets unsupported waypoints without moving the route or landing on an isolated deck',async()=>{
  const scene=setup(road(-5,0),road(2));
  const result=await findPractice(scene);
  assert.equal(result.point.x,3);
  assert.equal(result.point.z,0);
  assert.equal(result.turn,0);
  assert.deepEqual(scene.point,point());
  assert.equal(await findPractice(setup(road(-5,0),road(11))),null);
  assert.equal(await findPractice({...scene,origin:point(150)}),null);
});

test('uses the real gate height band on a connected floor and rejects an overpass',async()=>{
  const scene=setup(road(-30,30,2.4));
  scene.origin=point(15,2.4,20);
  const adjusted=await findPractice(scene);
  assert.equal(adjusted.point.y,Math.fround(2.4));
  assert.equal(adjusted.distance,0);
  assert.equal(await findPractice({...scene,point:point(0,-1)}),null);
  const stacked=setup(road(),road(-30,30,2.4));
  assert.equal((await findPractice(stacked)).point.y,0);
});

test('a blocked approach or chassis overlap cannot be reported as a clear start',async()=>{
  const scene=setup(road());
  const result=await findPractice({...scene,probe(frame,...args){
    const [x,,z]=frame.worldPoint(0,0,0);
    const body=scene.probe(frame,...args);
    if(Math.abs(x)<.1&&Math.abs(z+.75)<.01)body.contacts++;
    return body;
  }});
  assert(result.turn||result.distance);
  const walls={sweep(){return {t:0};}};
  let count=0;
  assert.equal(await findPractice({...scene,walls,yieldControl(){++count;return false;}}),null);
  assert.equal(count,1);
  assert.equal(await findPractice({...scene,walls}),null);
});

test('rejects sub-centimetre contacts between the coarse samples',async()=>{
  const scene=setup(road());
  const result=await findPractice({...scene,probe(frame,...args){
    const [x,,z]=frame.worldPoint(0,0,0);
    const body=scene.probe(frame,...args);
    if(Math.abs(x)<.01&&Math.abs(z+.15625)<.01)body.clearance=.004;
    return body;
  }});
  assert(result.turn||result.distance);
});

test('only an actual same-strip roadside can serve when the lane misses the cylinder',async()=>{
  const scene=setup(road(7,35,0,0x82));
  const result=await findPractice(scene);
  assert.equal(result.surface,'sidewalk');
  assert.equal(result.point.x,8);
  assert.equal(result.turn,0);
  const disconnected=setup(road(7,12,0,0x8a),road(12,35));
  assert.equal(await findPractice(disconnected),null);
});

test('local sampler retains height ordering and ties inside and outside its filter',()=>{
  const scene=setup(road(),road(1,3,3),road(1,3,3),road(18,25,5));
  const local=scene.surfaces.near(2,1,5);
  for(const x of [-30,0,1,2,3,4,20,26,40])for(const y of [-1,0,1,3,Infinity]){
    const full=scene.surfaces.below(x,0,y),near=local.below(x,0,y);
    assert.deepEqual(near,full);
    assert.equal(near?.face,full?.face);
  }
});
