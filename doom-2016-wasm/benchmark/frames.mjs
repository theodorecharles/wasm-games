// Use the render worker's monotonic clock. Include only complete intervals.
// GPU submission intervals measure engine pacing, not monitor refreshes.
export function frames(){
 let previous=null,first,wait=0,bytes=0,reads=0,blocking=0,slow=0,overlap=0,dominated=0;
 let lastVisibility=null;
 const regularVisibility={count:0,sum:0},slowVisibility={count:0,sum:0};
 const deltas=[];
 return {
  read(start,end,size){
    if(previous===null)return;
    wait+=Math.max(0,end-Math.max(previous,start));bytes+=size;reads++;
  },
  present(now,visibilityMs=null){
    if(!Number.isFinite(now)||previous!==null&&now<previous)throw Error('Invalid frame time');
    if(previous===null)first=now;
    else {
      const dt=now-previous;
      deltas.push(dt);
      // Attribute completed query waits to the interval in which they were
      // reported. Concurrent queries can overlap each other and frame work.
      if(Number.isFinite(visibilityMs)&&lastVisibility!==null&&visibilityMs>=lastVisibility){
        const sample=dt>=50?slowVisibility:regularVisibility;
        sample.sum+=visibilityMs-lastVisibility;
        sample.count++;
      }
      if(dt>=50){
        slow++;
        if(wait>0)overlap++;
        if(wait>dt/2)dominated++;
      }
    }
    lastVisibility=Number.isFinite(visibilityMs)&&visibilityMs>=0?visibilityMs:null;
    blocking+=wait;wait=0;previous=now;
  },
  result(){
    const n=deltas.length,ms=previous-first;
    if(!n||!(ms>0))throw Error('No complete frame intervals');
    const sorted=deltas.slice().sort((a,b)=>a-b);
    const percentile=p=>sorted[Math.ceil(n*p)-1];
    const rounded=x=>Math.round(x*100)/100;
    const misses=rate=>deltas.filter(d=>d>1000/rate).length;
    const mean=bin=>bin.count?rounded(bin.sum/bin.count):null;
    return {frames:n,durationMs:rounded(ms),fps:rounded(n*1000/ms),median:rounded(percentile(.5)),
      p95:rounded(percentile(.95)),p99:rounded(percentile(.99)),worst:rounded(sorted[n-1]),
      visibility:{slowFrames:slowVisibility.count,regularFrames:regularVisibility.count,
        slowMeanMs:mean(slowVisibility),regularMeanMs:mean(regularVisibility)},
      missed45:misses(45),missed60:misses(60),slow,overlap,dominated,reads,bytes,blockedMs:rounded(blocking)};
  }
 };
}
