import { ensure } from './reads.mjs';

export async function verifyGPU(bytes, checksum, gpu = navigator.gpu) {
  ensure(gpu, 'WebGPU is unavailable in this browser');
  const adapter = await gpu.requestAdapter({ powerPreference:'high-performance' });
  ensure(adapter, 'The browser did not return a WebGPU adapter');
  const device = await adapter.requestDevice();
  try {
    device.pushErrorScope('validation');
    const code = [
      '@group(0) @binding(0) var<storage, read> words:array<u32>;',
      '@group(0) @binding(1) var<storage, read_write> result:array<u32>;',
      '@compute @workgroup_size(1) fn main() {',
      ' var sum = 2166136261u;',
      ' for (var i=0u; i<arrayLength(&words); i++) {',
      '   let word = words[i];',
      '   for(var shift=0u; shift<32u; shift+=8u) {',
      '     sum = (sum ^ ((word >> shift) & 255u)) * 16777619u;',
      '   }',
      ' }',
      ' result[0] = sum;',
      '}'
    ].join('\n');
    const pipeline = await device.createComputePipelineAsync({layout:'auto',
      compute:{module:device.createShaderModule({code}),entryPoint:'main'}});
    const usage = GPUBufferUsage;
    const src = device.createBuffer({size:bytes.length, usage:usage.COPY_DST | usage.STORAGE});
    const dst = device.createBuffer({size:4, usage:usage.COPY_SRC | usage.STORAGE});
    const read = device.createBuffer({size:4, usage:usage.COPY_DST | usage.MAP_READ});
    device.queue.writeBuffer(src, 0, bytes);
    const group = device.createBindGroup({layout:pipeline.getBindGroupLayout(0),
      entries:[{binding:0, resource:{buffer:src}}, {binding:1, resource:{buffer:dst}}]});
    const encoder = device.createCommandEncoder();
    const compute = encoder.beginComputePass();
    compute.setPipeline(pipeline);
    compute.setBindGroup(0, group);
    compute.dispatchWorkgroups(1);
    compute.end();
    encoder.copyBufferToBuffer(dst, 0, read, 0, 4);
    device.queue.submit([encoder.finish()]);
    const validation = await device.popErrorScope();
    if (validation) throw validation;
    await read.mapAsync(GPUMapMode.READ);
    const actual = new Uint32Array(read.getMappedRange())[0];
    read.unmap();
    ensure(actual === checksum, 'GPU readback differed from the WebAssembly checksum');
    return '64 KiB transfer matched on ' + (adapter.info?.architecture || 'the GPU');
  } finally {
    device.destroy();
  }
}
