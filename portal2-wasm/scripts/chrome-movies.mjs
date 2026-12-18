import assert from 'node:assert/strict';
import {writeFileSync} from 'node:fs';
import {join} from 'node:path';

// Drive the actual WASM buffer for every item, including the DLC override,
// a one-frame movie, and both multi-track and silent files.
export async function scanMovies(page,out){
  const worker=await page.evaluate(async()=>{
    if(!crossOriginIsolated) throw Error('Multithreaded playback needs cross-origin isolation');
    const url=path=>new URL(path,location.href).href;
    const {createVideoHost}=await import(url('web-video.mjs'));
    const {default:load}=await import(url('private/movie-worker.mjs'));
    const items=await fetch(url('private/video-data'),{headers:{'X-Lab-Client':'portal2'}}).then(r=>r.json());
    const host=createVideoHost(items,url);
    const player=await load({portal2Video:host,locateFile:name=>url('private/'+name)});
    if(!player._worker_check()) throw Error('Could not create movie worker');
    const deadline=performance.now()+8500;
    while(player._worker_result()===1 && performance.now()<deadline)
      await new Promise(requestAnimationFrame);
    host.dispose();
    return player._worker_result();
  });
  console.log('WASM worker returned frame',worker);
  assert.equal(worker,33,'Movie worker did not decode, seek, preload and evict');
  writeFileSync(join(out,'worker.json'),JSON.stringify({frame:worker})+'\n');
  const records=await page.evaluate(async()=>{
    const url=path=>new URL(path,location.href).href;
    const {createVideoHost}=await import(url('web-video.mjs'));
    const {default:load}=await import(url('private/movie-check.mjs'));
    const items=await fetch(url('private/video-data'),{headers:{'X-Lab-Client':'portal2'}}).then(r=>r.json());
    const host=createVideoHost(items,url);
    const player=await load({portal2Video:host,locateFile:name=>url('private/'+name)});
    const records=[];
    for(const meta of items) {
      const ref=meta.mount+'/'+meta.path;
      const id=player.ccall('start_movie','number',['string','number'],[ref,4]);
      const row={id:meta.id};
      records.push(row);
      try {
        if(!id) throw Error('Cannot open '+ref);
        const take=async target=>{
          const deadline=performance.now()+3000;
          while(performance.now()<deadline) {
            const frame=player._ready_movie()?player._tick_movie():0;
            if(frame<0) throw Error(host.error(id)||'Movie ended before seek');
            if(frame && (!target || frame===target+1)){
              const bytes=player.HEAPU8,ptr=player._pixels();
              const last=ptr+meta.width*meta.height*4;
              if(!ptr||last>bytes.length||bytes[last-1]!==255) throw Error('Invalid pixels');
              return frame;
            }
            await new Promise(requestAnimationFrame);
          }
          throw Error('Timed out seeking to '+target);
        };
        row.initial=await take(0);
        player._pause_movie(1);
        if(meta.frames>1){
          const target=Math.floor(meta.frames/2);
          player._seek_movie(target);
          row.middle=await take(target);
        }
      } catch(e) {row.error=e.message;}
      finally {player._end_movie();}
      if(records.filter(item=>item.error).length>=3) break;
    }
    host.dispose();
    return records;
  });
  writeFileSync(join(out,'scan.json'),JSON.stringify(records,null,2)+'\n');
  const failures=records.filter(row=>row.error);
  console.log(records.length,'movies scanned, failures',failures.length,failures.slice(0,4));
  assert.equal(records.length,59);
  assert.equal(failures.length,0);
}

export async function checkMovies(page,out) {
  const select=page.getByLabel('Movie',{exact:true});
  await select.waitFor();
  // Monitor PCM on this isolated, muted QA page only. Do not rely on a
  // timeline moving as evidence that Chrome decoded the soundtrack.
  await page.evaluate(()=>{
    const play=HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play=function(...args){
      if(!this.muted && window.meter?.element!==this){
        const context=new AudioContext();
        const source=context.createMediaElementSource(this);
        const analyser=context.createAnalyser();
        source.connect(analyser).connect(context.destination);
        const data=new Float32Array(analyser.fftSize);
        const meter=window.meter={element:this,context,peak:0};
        const sample=()=>{
          if(!this.hasAttribute('src')) {void context.close();return;}
          analyser.getFloatTimeDomainData(data);
          for(const value of data) meter.peak=Math.max(meter.peak,Math.abs(value));
          requestAnimationFrame(sample);
        };
        sample();
      }
      return play.apply(this,args);
    };
  });
  const records=[];
  const begin=async name=>{
    await select.selectOption('portal2/'+name+'.webm');
    const request=page.waitForResponse(r=>r.url().endsWith('/'+name+'.webm') && r.status()===206);
    await page.getByRole('button',{name:'Check movie'}).click();
    await request;
    await page.getByText(/WASM · \d+ \//).waitFor();
  };
  const pause=()=>page.getByRole('button',{name:'Pause',exact:true}).click();
  const seek=async n=>{
    await page.getByLabel('Movie frame').evaluate((input,n)=>{
      input.value=String(n);input.dispatchEvent(new Event('input'));
    },n);
    await page.getByText(new RegExp('WASM · '+(n+1)+' /')).waitFor();
  };
  const pixels=()=>page.locator('[aria-label="Movie inspection"] canvas').evaluate(canvas=>{
    const {width:w,height:h}=canvas;
    const image=canvas.getContext('2d').getImageData(0,0,w,h).data;
    let hash=0,low=255,high=0;
    for(let i=0;i<image.length;i+=4*151){
      hash=Math.imul(hash^image[i],16777619);
      low=Math.min(low,image[i]); high=Math.max(high,image[i]);
    }
    return {w,h,hash,contrast:high-low};
  });
  const audio=async()=>{
    await page.waitForFunction(()=>window.meter?.peak>0.0001,undefined,{timeout:5500});
    return page.evaluate(()=>window.meter.peak);
  };
  const leave=async()=>{
    await page.keyboard.press('Escape');
    await select.waitFor();
    assert(await page.evaluate(()=>!window.meter?.element.hasAttribute('src')));
  };
  await begin('e1912_end');
  const peak=await audio();
  await pause();
  await page.getByLabel('Movie volume').evaluate(input=>{
    input.value='0.25';input.dispatchEvent(new Event('input'));
  });
  assert.equal(await page.evaluate(()=>window.meter.element.volume),0.25);
  await seek(22);
  const first=await pixels();
  assert(first.contrast>10);
  await page.waitForTimeout(240);
  assert.deepEqual(await pixels(),first,'Paused pixels changed');
  await seek(54);
  const second=await pixels();
  assert.notEqual(second.hash,first.hash,'Seeking did not change the WASM pixels');
  await page.getByRole('button',{name:'Resume',exact:true}).click();
  await page.getByRole('button',{name:'Replay',exact:true}).click();
  await page.getByText(/WASM · (?:[1-9]|[1-3]\d) \/ 81/).waitFor();
  assert(await page.evaluate(()=>!window.meter.element.paused));
  records.push({file:'e1912_end',peak,first,second});
  await leave();

  await begin('coop_intro');
  await pause();
  await seek(250);
  await page.getByRole('button',{name:'Resume',exact:true}).click();
  const surround=await audio();
  await page.waitForTimeout(1050);
  const frame=await pixels();
  assert(frame.contrast>10);
  records.push({file:'coop_intro',peak:surround,frame});
  await leave();

  await begin('coop_black_screen');
  assert(await page.getByLabel('Movie volume').isDisabled());
  await page.getByRole('button',{name:'Replay',exact:true}).waitFor();
  records.push({file:'coop_black_screen',frame:await pixels()});
  await leave();
  console.log(records);
  writeFileSync(join(out,'movies.json'),JSON.stringify(records,null,2)+'\n');
}
