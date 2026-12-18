import initialize from './codec.mjs'
import {decode} from './decode.mjs'
const codec=initialize()
let files
self.onmessage=async({data})=>{
  if(data.files){files=data.files;return}
  const {n,entry}=data
  try{
    const [archive,start,size]=entry
    const file=files[archive]
    if(!file || start<0 || size<1 || start+size>file.size)throw Error('Missing audio data')
    const data=new Uint8Array(await file.slice(start,start+size).arrayBuffer())
    const pcm=decode(await codec,entry,data)
    self.postMessage({n,pcm},[pcm.buffer])
  }catch(error){self.postMessage({n,error:error.stack || String(error)})}
}
