// Use the render worker's monotonic clock. Include only complete intervals.
// GPU submission intervals measure engine pacing, not monitor refreshes.
export function frames(){
 let previous=null,first,wait=0,bytes=0,reads=0,blocking=0,slow=0,overlap=0,dominated=0;
 const deltas=[];
 return {
  read(start,end,size){
    if(previous===null)return;
    wait+=Math.max(0,end-Math.max(previous,start));bytes+=size;reads++;
  },
  present(now){
    if(!Number.isFinite(now)||previous!==null&&now<previous)throw Error('Invalid frame time');
    if(previous===null)first=now;
    else {
      const dt=now-previous;
      deltas.push(dt);
      if(dt>=50){
        slow++;
        if(wait>0)overlap++;
        if(wait>dt/2)dominated++;
      }
    }
    blocking+=wait;wait=0;previous=now;
  },
  result(){
    const n=deltas.length,ms=previous-first;
    if(!n||!(ms>0))throw Error('No complete frame intervals');
    const sorted=deltas.slice().sort((a,b)=>a-b);
    const percentile=p=>sorted[Math.ceil(n*p)-1];
    const rounded=x=>Math.round(x*100)/100;
    const misses=rate=>deltas.filter(d=>d>1000/rate).length;
    return {frames:n,durationMs:rounded(ms),fps:rounded(n*1000/ms),median:rounded(percentile(.5)),
      p95:rounded(percentile(.95)),p99:rounded(percentile(.99)),worst:rounded(sorted[n-1]),
      missed45:misses(45),missed60:misses(60),slow,overlap,dominated,reads,bytes,blockedMs:rounded(blocking)};
  }
 };
}
