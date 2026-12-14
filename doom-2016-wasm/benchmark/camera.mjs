// [duration in ms since previous pose, east, north, height, yaw, pitch].
// Interpolate by elapsed time, never input repeat rate or capture fps.
export function track(points){
 if(points.length<1||points.length>512||points[0][0]!==0)throw Error('Missing first pose');
 let time=0;
 const path=points.map(([dt,x,y,z,yaw,pitch],k)=>{
  if(![dt,x,y,z,yaw,pitch].every(Number.isFinite)||Math.abs(pitch)>90||k&&dt<=0)throw Error('Invalid camera key');
  time+=dt;
  return {t:time,v:[x,y,z,yaw,pitch]};
 });
 for(let j=1;j<path.length;j++){
   const a=path[j-1].v[3],b=path[j].v[3];
   path[j].v[3]=a+((b-a+180)%360+360)%360-180;
 }
 // Cubic Hermite interpolation, avoiding overshoot at direction changes.
 const tangents=path.map(({t,v},j)=>v.map((p,k)=>{
  if(!j||j===path.length-1)return 0;
  const a=path[j-1],b=path[j+1];
  const before=(p-a.v[k])/(t-a.t),after=(b.v[k]-p)/(b.t-t);
  return before*after>0?2*before*after/(before+after):0;
 }));
 return {duration:time,sample(elapsed){
   if(elapsed<=0)return path[0].v;
   if(elapsed>=time)return path.at(-1).v;
   const n=path.findIndex(point=>point.t>=elapsed),a=path[n-1],b=path[n];
   const h=b.t-a.t,u=(elapsed-a.t)/h;
   return a.v.map((p,k)=>p+(b.v[k]-p)*u*u*(3-2*u)+u*(1-u)*h*((1-u)*tangents[n-1][k]-u*tangents[n][k]));
 }};
}
