'use strict';
// Authentication is applied by the existing supervisor before invoking this handler.
function createMatchApi({runtime,relay,publicOrigin,clock=Date.now}){
  let retryAt=0;
  const result=(code,value)=>({code,value});
  return async function respond(request,path) {
    if(path==='/api/quake4/status' && request.method==='GET')
      return result(200,{...runtime.status(),relay:relay.stats()});
    if(path!=='/api/quake4/wake')return result(404,{error:'Unknown managed endpoint.'});
    if(request.method!=='POST')return result(405,{error:'POST required.'});
    if(request.headers.origin){
      let valid=false;
      try {
        const expected=new URL(publicOrigin ||
          (request.socket.encrypted?'https://':'http://')+request.headers.host);
        valid=request.headers.origin===expected.origin && ['http:','https:'].includes(expected.protocol);
      } catch {}
      if(!valid)return result(403,{error:'Wrong request origin.'});
    }
    if(!/^application\/json(?:\s*;|$)/i.test(request.headers['content-type']||''))
      return result(415,{error:'JSON required.'});
    let bytes=0;
    const chunks=[];
    for await (const chunk of request) {
      bytes+=chunk.length;
      if(bytes>4096)return result(413,{error:'Wake request too large.'});
      chunks.push(chunk);
    }
    try {
      const body=JSON.parse(Buffer.concat(chunks).toString('utf8'));
      if(!body || typeof body!=='object' || Array.isArray(body) || Object.keys(body).length)
        return result(400,{error:'Expected an empty JSON object.'});
    } catch {return result(400,{error:'Invalid wake request.'});}
    if (clock()<retryAt)return result(429,{error:'Retry after a short delay.'});
    try {
      await runtime.wake();
      const match=runtime.status();
      if(match.state!=='running')throw new Error('Not running.');
      return result(200,match);
    } catch(error) {
      retryAt=clock()+1500;
      return error?.statusCode===409 ? result(409,{error:'Quake 4 files are missing or invalid.'}) :
        result(503,{error:'The Quake 4 match could not start.'});
    }
  };
}
module.exports={createMatchApi};
