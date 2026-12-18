// Retail MM2 TEX. The on-disk IDs differ from gfxImage::gfxImageFormat.
// The top mip is returned in source row order, with straight alpha.
export function decodeTexture(bytes) {
  return textureLevels(bytes, false)[0];
}

// Include the original lower-detail levels when uploading to WebGL2.
// A duplicate terminal level cannot be addressed by the hardware sampler.
export function textureLevels(bytes, complete = true) {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength < 14) throw new Error('Invalid TEX header');
  const data = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const word = offset => data.getUint16(offset, true);
  const width = word(0), height = word(2), format = word(4), levels = word(6);
  const indexed = format === 1 || format === 14;
  if (!indexed && format !== 17 && format !== 18) throw new Error('Unsupported TEX format');
  // Two opaque indexed retail maps repeat the terminal 1x1 level.
  const repeatedTail = format === 1 && width === height && (width === 16 || width === 32);
  const limit = Math.floor(Math.log2(Math.max(width, height))) + (repeatedTail ? 2 : 1);
  if (!width || !height || width * height > 4096 * 4096 ||
      !levels || levels > limit || word(8) !== 1)
    throw new Error('Invalid TEX dimensions or levels');

  const first = indexed ? 14 + 256 * 4 : 14;
  const stride = indexed ? 1 : format === 17 ? 3 : 4;
  let size = first;
  for (let i = 0; i < levels; ++i)
    size += Math.max(1, width >> i) * Math.max(1, height >> i) * stride;
  if (size !== bytes.byteLength) throw new Error('Invalid TEX payload length');

  // The direct four-channel records are RGBA. Paired paint and damage maps
  // show their red/blue order is the reverse of the BGRA palette records.
  const result = [];
  let start = first;
  for (let mip = 0; mip < levels; ++mip) {
    const w = Math.max(1, width >> mip), h = Math.max(1, height >> mip);
    const rgba = new Uint8Array(w * h * 4);
    if (format === 18) {
      rgba.set(bytes.subarray(start, start + rgba.length));
    } else {
      for (let i = 0, p = start; i < rgba.length; i += 4, p += stride) {
        const k = indexed ? 14 + 4 * bytes[p] : p;
        rgba[i] = bytes[k + 2];
        rgba[i + 1] = bytes[k + 1];
        rgba[i + 2] = bytes[k];
        rgba[i + 3] = format === 14 ? bytes[k + 3] : 255;
      }
    }
    result.push({width: w, height: h, rgba});
    if (complete && mip === 0) result[0].environment = data.getUint32(10, true);
    if (!complete || (w === 1 && h === 1)) break;
    start += w * h * stride;
  }
  return result;
}
