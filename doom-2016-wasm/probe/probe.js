const report = {browser:navigator.userAgent.match(/Chrome\/[\d.]+/)?.[0], checks:{}};
const results = document.querySelector('#results');
async function check(title, task) {
  const item = document.createElement('li');
  const status = document.createElement('b');
  status.textContent = 'Testing';
  const label = document.createElement('div');
  label.textContent = title;
  const detail = document.createElement('small');
  label.append(detail);
  item.append(status, label);
  results.append(item);
  const start = performance.now();
  let timer;
  try {
    const value = await Promise.race([task(), new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error('Timed out')), 12000);
    })]);
    status.textContent = 'Passed';
    report.checks[title] = {ok:true, value, ms:Math.round(performance.now() - start)};
    detail.textContent = value.summary;
  } catch (e) {
    status.className = 'fail';
    status.textContent = 'Failed';
    detail.textContent = e.message;
    report.checks[title] = {ok:false, error:e.message};
  } finally { clearTimeout(timer); }
}

async function worker(task, memory) {
  const w = new Worker('worker.js');
  let timer, wake;
  try {
    return await new Promise((resolve, reject) => {
      timer = setTimeout(() => reject(Error('Worker timed out')), 9500);
      w.onerror = e => reject(Error(e.message));
      w.onmessage = ({data}) => {
        if (data.waiting) {
          const words = new Int32Array(memory.buffer);
          if (Atomics.load(words, 1) !== 123) return reject(Error('Shared write not visible'));
          // The worker posts before blocking. Retry notification until it is waiting.
          Atomics.store(words, 2, 234);
          wake = setInterval(() => {
            if (Atomics.notify(words, 0) === 1) clearInterval(wake);
          }, 5);
        } else if (data.error) reject(Error(data.error));
        else resolve(data.result);
      };
      w.postMessage({task, memory});
    });
  } finally { clearTimeout(timer); clearInterval(wake); w.terminate(); }
}

async function graphics() {
  if (!navigator.gpu) throw Error('No WebGPU on this browser configuration');
  const adapter = await navigator.gpu.requestAdapter({powerPreference:'high-performance'});
  if (!adapter) throw Error('Chrome did not provide a WebGPU adapter');
  const capabilities = {
    features:Array.from(adapter.features).sort(),
    limits:Object.fromEntries(['maxBufferSize','maxTextureDimension2D','maxBindGroups',
      'maxStorageBuffersPerShaderStage','maxStorageBufferBindingSize','maxComputeInvocationsPerWorkgroup',
      'maxComputeWorkgroupStorageSize','maxSampledTexturesPerShaderStage','maxUniformBufferBindingSize']
      .map(k => [k, adapter.limits[k]])),
    fallback:adapter.info?.isFallbackAdapter, architecture:adapter.info?.architecture,
  };
  report.adapter = capabilities;
  const device = await adapter.requestDevice();
  const B = GPUBufferUsage;
  const T = GPUTextureUsage;
  device.pushErrorScope('validation');
  try {
    const indirect = device.createBuffer({size:20, usage:B.STORAGE | B.INDIRECT | B.COPY_SRC});
    const indices = device.createBuffer({size:12, usage:B.INDEX | B.COPY_DST});
    device.queue.writeBuffer(indices, 0, new Uint32Array([0,1,2]));
    const color = device.createTexture({size:[1,1], format:'rgba8unorm', usage:T.RENDER_ATTACHMENT | T.COPY_SRC});
    const result = device.createBuffer({size:512, usage:B.MAP_READ | B.COPY_DST});
    const module = device.createShaderModule({code:`
      @group(0) @binding(0) var<storage,read_write> args:array<u32,5>;
      @compute @workgroup_size(1) fn makeDraw() {
        args[0]=3u; args[1]=1u; args[2]=0u; args[3]=0u; args[4]=0u;
      }
      @vertex fn vert(@builtin(vertex_index) i:u32) -> @builtin(position) vec4f {
        let p=array<vec2f,3>(vec2f(-1,-1),vec2f(3,-1),vec2f(-1,3));
        return vec4f(p[i],0,1);
      }
      @fragment fn frag() -> @location(0) vec4f { return vec4f(0,1,0,1); }
    `});
    const compute = await device.createComputePipelineAsync({layout:'auto',compute:{module,entryPoint:'makeDraw'}});
    const pipeline = await device.createRenderPipelineAsync({layout:'auto',vertex:{module,entryPoint:'vert'},
      fragment:{module,entryPoint:'frag',targets:[{format:'rgba8unorm'}]}});
    const group = device.createBindGroup({layout:compute.getBindGroupLayout(0),
      entries:[{binding:0,resource:{buffer:indirect}}]});
    const commands = device.createCommandEncoder();
    const pass = commands.beginComputePass();
    pass.setPipeline(compute);
    pass.setBindGroup(0, group);
    pass.dispatchWorkgroups(1);
    pass.end();
    const draw = commands.beginRenderPass({colorAttachments:[{view:color.createView(),
      loadOp:'clear',clearValue:[0,0,0,1],storeOp:'store'}]});
    draw.setPipeline(pipeline);
    draw.setIndexBuffer(indices,'uint32');
    draw.drawIndexedIndirect(indirect,0);
    draw.end();
    commands.copyBufferToBuffer(indirect,0,result,0,20);
    commands.copyTextureToBuffer({texture:color},{buffer:result,offset:256,bytesPerRow:256},[1,1]);
    device.queue.submit([commands.finish()]);
    const error = await device.popErrorScope();
    if (error) throw error;
    await result.mapAsync(GPUMapMode.READ);
    const buffer = result.getMappedRange();
    const args = Array.from(new Uint32Array(buffer,0,5));
    const pixel = Array.from(new Uint8Array(buffer,256,4));
    result.unmap();
    if (args.join() !== '3,1,0,0,0' || pixel.join() !== '0,255,0,255') throw Error('Unexpected GPU result');
    return {args, pixel, summary:'Compute wrote indexed draw arguments and the output pixel matched.'};
  } finally { device.destroy(); }
}

await check('Shared memory and worker wakeup', async () => {
  if (!isSecureContext || !crossOriginIsolated) throw Error('Requires an isolated secure context');
  const memory = new WebAssembly.Memory({initial:1, maximum:1, shared:true});
  await worker('shared', memory);
  return {summary:'Main thread and worker exchanged values through shared Wasm memory.'};
});
await check('Memory64', async () => {
  const result = await worker('addresses');
  return {...result, summary:'Six addresses verified, including an unaligned page crossing and both DLL bases.'};
});
await check('64-bit HTTP ranges', async () => {
  const result = await worker('ranges');
  return {...result, summary:result.bytes + ' bytes checked across four windows. Invalid range returned 416.'};
});
await check('WebGPU compute and indexed indirect draw', graphics);
document.querySelector('#state').textContent = report.browser + ' · Check complete';
await fetch('/report', {method:'POST',body:JSON.stringify(report)});
