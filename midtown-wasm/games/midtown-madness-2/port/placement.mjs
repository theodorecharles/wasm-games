import {ground} from './motion.mjs';
import {racePose} from './races.mjs';

// The frame instance has not started during selection. Match Matrix34's
// single precision evaluation for the same bound probe used while driving.
export function worldFrame(pose) {
  const f = Math.fround;
  return {worldPoint(x,y,z) {
    const u=f(x), v=f(y), w=f(z);
    return [0,1,2].map(i=>f(f(f(f(u*pose[i])+f(v*pose[i+3]))+f(w*pose[i+6]))+pose[i+9]));
  }};
}

const boundary = segment => segment.kind === 'boundary';
const degrees = Math.PI/180;
function bearing(from,to) {
  return Math.atan2(to.x-from.x,from.z-to.z)/degrees;
}
function turn(a,b) {
  return ((a-b)%360+540)%360-180;
}

// Keep the recorded heading when possible. Road tangent, incoming and
// outgoing directions are alternatives for corners and narrow bridges.
function headings(point, previous, next) {
  const values = [point.angle];
  if (next) values.push(bearing(point,next));
  if (previous) values.push(bearing(previous,point));
  for (const value of [7.5,-7.5,15,-15,30,-30,45,-45,60,-60,75,-75,90,-90]) values.push(point.angle+value);
  return values.filter((a,i)=>Math.abs(turn(a,point.angle))<=90 &&
    values.slice(0,i).every(b=>Math.abs(turn(a,b))>.5))
    .sort((a,b)=>Math.abs(turn(a,point.angle))-Math.abs(turn(b,point.angle)));
}

function* positions(point) {
  yield [point.x,point.z];
  const theta=point.angle*degrees;
  // For each increasing radius try left and right first, then the rear,
  // forward and oblique samples. Stay inside the timed gate cylinder.
  for (const r of [.125,.25,.5,.75,1,1.5,2,2.5,3,3.5,4,4.5,5,5.5,6,6.5,7,7.5,8,8.5,9,9.5,9.95]) {
    const count=r<2 ? 8 : r<5 ? 16 : 32;
    for (let i=0;i<count;++i) {
      const index=i===1 ? count/2 : i===2 ? count/4 : i===3 ? 3*count/4 :
        i===0 ? 0 : i-3+Math.floor((i-4)/(count/4-1));
      const a=theta+index*2*Math.PI/count;
      yield [point.x+r*Math.cos(a),point.z+r*Math.sin(a)];
    }
  }
}

// A valid start has all wheels on indexed ground, enough body clearance,
// a clear boundary footprint and a supported path immediately ahead.
// No waypoint or timed run data is modified.
export async function findPractice({surfaces, graph, origin, point, previous, next, wheels,
    bound, probe, walls, yieldControl}) {
  const root=graph.component(surfaces.below(origin.x,origin.z,origin.y+1)?.face);
  if (root===null) return null;
  const local=surfaces.near(point.x,point.z,24);
  const width=Math.max(...wheels.map(w=>Math.abs(w.anchor[0])+(w.max[0]-w.min[0])/2),
    ...bound.vertices.map(p=>Math.abs(p[0])));
  const angles=headings(point,previous,next);
  function inspect(x,y,z,yaw) {
    const state=ground(local,x,y,z,yaw,wheels);
    if (state?.support!==wheels.length) return null;
    const hit=local.below(x,z,y+1);
    if (!hit || graph.component(hit.face)!==root) return null;
    return state;
  }
  function clear(state) {
    const result=probe(worldFrame(state.pose),bound,state.pose[10]+1);
    // Leave a small margin for single-precision rounding between probes.
    if (!(result.clearance>.005) || result.contacts) return false;
    const hull=result.footprint;
    return hull.length>=3 && !hull.some((p,i)=>walls.sweep(p,hull[(i+1)%hull.length],0,boundary));
  }
  function valid(x,y,z,angle) {
    const pose=racePose({x,y,z,angle});
    const yaw=Math.atan2(-pose[6],pose[8])+0;
    const origin=inspect(x,y,z,yaw);
    if (!origin || Math.abs(origin.pose[10]-y)>.001) return null;
    const dx=Math.sin(yaw), dz=-Math.cos(yaw);
    const start=origin.pose.subarray(9);
    if (walls.sweep(start,[x+dx*2,y,z+dz*2],width,boundary)) return null;
    const samples=[origin];
    let end=origin;
    for(let i=1;i<=8;i++) {
      end=inspect(x+dx*i/4,end.pose[10],z+dz*i/4,yaw);
      if(!end)return null;
      samples.push(end);
    }
    if(!samples.every(clear))return null;
    // Refine only after the cheap rejection pass. A front axle can change
    // planes briefly between the coarse quarter-unit samples at a curb.
    end=origin;
    for(let i=1;i<=64;i++) {
      end=inspect(x+dx*i/32,end.pose[10],z+dz*i/32,yaw);
      if(!end)return null;
      if(i%8) {
        if(!clear(end))return null;
      } else if(end.pose[10]!==samples[i/8].pose[10])return null;
    }
    return {point:{...point,x,y,z,angle},distance:Math.hypot(x-point.x,z-point.z),
      turn:turn(angle,point.angle),height:y-point.y,surface:origin.surface};
  }
  let checks=0;
  const shoulders=[];
  async function tryPoint(x,z,hit) {
    for (const angle of angles) {
      if (yieldControl && ++checks%4===0 && !await yieldControl()) return false;
      const result=valid(x,hit.y,z,angle);
      if(result)return result;
    }
    return null;
  }
  for(const [x,z] of positions(point)){
    // Search the gate's true vertical band. If a higher layer is present,
    // prefer the one nearest the recorded elevation. Reject other islands.
    const levels=[];
    let ceiling=point.y+3;
    for(let i=0;i<8;i++){
      const hit=local.below(x,z,ceiling);
      if(!hit || hit.y<point.y-3)break;
      ceiling=hit.y-.0001;
      if(graph.component(hit.face)===root) levels.push(hit);
    }
    levels.sort((a,b)=>Math.abs(a.y-point.y)-Math.abs(b.y-point.y));
    for (const hit of levels) {
      if (hit.face.surface==='sidewalk') {
        shoulders.push({x,z,hit});
        continue;
      }
      const result=await tryPoint(x,z,hit);
      if(result!==null)return result||null;
    }
  }
  // A recorded gate can graze only the raised side of a road strip.
  // Allow it only as a last resort, with an adjacent roadway from the
  // same primitive on the same connected deck. Never move the gate.
  for(const {x,z,hit} of shoulders) {
    for (let i=0;i<8;++i) {
      const a=i*Math.PI/4;
      const edge=local.below(x+5*Math.cos(a),z+5*Math.sin(a),hit.y+1);
      if(edge?.face.surface!=='road' || edge.face.room!==hit.face.room ||
         edge.face.offset!==hit.face.offset || Math.abs(edge.y-hit.y)>1 ||
         graph.component(edge.face)!==root)continue;
      const result=await tryPoint(x,z,hit);
      if(result!==null)return result||null;
      break;
    }
  }
  return null;
}
