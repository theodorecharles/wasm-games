// Source bytes and decoded interleaved PCM never leave the local browser.
export function decode(codec,entry,bytes){
  const [, ,size,frames,rate,channels,format]=entry
  if(!frames || frames>12000000 || bytes.length!==size || channels<1 || channels>4 ||
     size>32000000 || rate<3000 || rate>96000)throw Error('Invalid audio sample metadata')
  const src=codec._malloc(size),dst=codec._malloc(frames*channels*2)
  try{
    if(!src || !dst)throw Error('Audio allocation failed')
    codec.HEAPU8.set(bytes,src)
    const count=codec._decode_audio({mpeg:0,ima:1,pcm:2}[format]??-1,src,size,dst,frames,channels,rate)
    if(!count)throw Error('Could not decode '+format)
    return codec.HEAP16.slice(dst>>>1,(dst>>>1)+count*channels)
  }finally{codec._free(src);codec._free(dst)}
}
