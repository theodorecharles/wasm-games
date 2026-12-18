// Match agigl/glpipe.cpp's texture search order. The TEXP software
// renderer uses separate indexed-color lookup tables.
export function hardwareTexture(archive, name) {
  for (const directory of ['TEX16A', 'TEX16O', 'TEX16']) {
    const path = directory + '/' + name + '.DDS';
    if (archive.has(path)) return path;
  }
  return null;
}

export function decodeTexture(bytes) {
  const v = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const u32 = offset => v.getUint32(offset, true);
  if (bytes.length < 128 || u32(0) !== 0x20534444 || u32(4) !== 124 || u32(76) !== 32) {
    throw new Error('Invalid DDS header');
  }
  const height = u32(12), width = u32(16), count = u32(28) || 1;
  if (!height || !width || count > 1 + Math.floor(Math.log2(Math.max(width, height))) ||
      u32(20) !== width * 2 || u32(112) !== 0) throw new Error('Invalid DDS dimensions');
  const alpha = u32(80) === 0x41 && u32(92) === 0xf00 && u32(96) === 0xf0 &&
    u32(100) === 0xf && u32(104) === 0xf000;
  const opaque = u32(80) === 0x40 && u32(92) === 0xf800 && u32(96) === 0x7e0 &&
    u32(100) === 0x1f && u32(104) === 0;
  if (u32(84) !== 0 || u32(88) !== 16 || !(alpha || opaque)) {
    throw new Error('Expected an ARGB4444 or RGB565 hardware texture');
  }
  const levels = [];
  let offset = 128, w = width, h = height;
  for (let level = 0; level < count; ++level) {
    if (w * h * 2 > bytes.length - offset) throw new Error('Truncated DDS mip level');
    const rgba = new Uint8Array(w * h * 4);
    for (let i = 0; i < rgba.length; i += 4) {
      const pixel = v.getUint16(offset, true);
      offset += 2;
      if (alpha) {
        rgba[i] = (pixel >> 8 & 15) * 17;
        rgba[i + 1] = (pixel >> 4 & 15) * 17;
        rgba[i + 2] = (pixel & 15) * 17;
        rgba[i + 3] = (pixel >> 12) * 17;
      } else {
        const red = pixel >> 11, green = pixel >> 5 & 63, blue = pixel & 31;
        rgba[i] = red << 3 | red >> 2;
        rgba[i + 1] = green << 2 | green >> 4;
        rgba[i + 2] = blue << 3 | blue >> 2;
        rgba[i + 3] = 255;
      }
    }
    levels.push({ width: w, height: h, rgba });
    w = Math.max(1, Math.floor(w / 2));
    h = Math.max(1, Math.floor(h / 2));
  }
  if (offset !== bytes.length) throw new Error('Unexpected DDS data');
  return { width, height, alpha, levels };
}
