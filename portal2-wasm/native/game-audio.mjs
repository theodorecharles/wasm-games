// The engine paints signed 16-bit stereo into a 16,384-frame DMA ring.
// Only the worker accesses native memory. Transfer whole frames, not the heap.
const rate=44100, quantum=256, maxFrames=8192;
export function mixerPump(wasm,send,now=performance.now()) {
  return time=>{
    const due=Math.floor((time-now)*rate/(1000*quantum))*quantum;
    if(due<quantum) return;
    const frames=Math.min(maxFrames,due);
    now=due>maxFrames?time:now+frames*1000/rate;
    const n=wasm._read_game_audio(frames);
    if(n===0) return; // Engine paused.
    if(n!==frames) throw Error('Game mixer unavailable ('+n+')');
    const pcm=new Int16Array(frames*2);
    pcm.set(new Int16Array(wasm.HEAPU8.buffer,wasm._input_buffer(),pcm.length));
    send(pcm);
  };
}

// Run on the page from a user gesture. The channel count and source rate
// are fixed by the native device. Web Audio resamples for the real output.
export async function openGameAudio(context=new AudioContext({latencyHint:'interactive'})) {
  await context.resume();
  if(context.state!=='running') throw Error('Audio output suspended');
  const output=context.createGain();
  output.connect(context.destination);
  let end=0;
  const metrics={frames:0,blocks:0,resyncs:0,peak:0};
  function queue(pcm) {
    if(!(pcm instanceof Int16Array) || !pcm.length || pcm.length%2 || pcm.length>maxFrames*2)
      throw Error('Invalid game audio block');
    if(context.state!=='running') return;
    const now=context.currentTime;
    if(end-now>0.25) return; // Bound latency after a stalled page.
    const buffer=context.createBuffer(2,pcm.length/2,rate);
    const left=buffer.getChannelData(0),right=buffer.getChannelData(1);
    for(let i=0;i<left.length;i++) {
      left[i]=pcm[i*2]/32768;
      right[i]=pcm[i*2+1]/32768;
      metrics.peak=Math.max(metrics.peak,Math.abs(left[i]),Math.abs(right[i]));
    }
    if(end<=now+0.005) {
      if(end) metrics.resyncs++;
      end=now+0.075;
    }
    const source=context.createBufferSource();
    source.buffer=buffer;
    source.connect(output);
    source.onended=()=>source.disconnect();
    source.start(end);
    end+=buffer.duration;
    metrics.frames+=left.length;
    metrics.blocks++;
  }
  return {context,output,metrics,queue,
    async close() {
      output.disconnect();
      if(context.state!=='closed') await context.close();
    }};
}
