import test from 'node:test';
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { Rooms } from '../coop/rooms.mjs';
import { preview } from '../scripts/preview.mjs';

test('only members renew and closing the host evicts both seats', () => {
  const rooms = new Rooms({limit:1});
  const host=rooms.act('host'), {id}=host.room;
  assert.deepEqual(rooms.list(),[host.room]);
  assert.equal(JSON.stringify(rooms.list()).includes(host.token),false);
  assert.equal(rooms.act('host').status,429);
  const join=rooms.act('join',{id});
  assert.notEqual(join.token,host.token);
  assert.equal(join.room.players,2);
  assert.deepEqual(rooms.list(),[]);
  assert.equal(rooms.act('join',{id}).status,409);
  for (const action of ['renew','leave']) {
    assert.equal(rooms.act(action,{id}).status,410);
    assert.equal(rooms.act(action,{id,token:id}).status,410);
  }
  assert.equal(rooms.act('renew',{id,token:join.token}).role,'partner');
  assert.equal(rooms.act('leave',{id,token:host.token}).status,200);
  assert.equal(rooms.act('renew',{id,token:join.token}).status,410);
  assert.equal(rooms.act('host').status,201);
});

test('a lost partner frees a slot and a lost host removes the room', () => {
  let now=0;
  const rooms=new Rooms({clock:()=>now,leaseMs:100});
  const host=rooms.act('host'), {id}=host.room;
  const old=rooms.act('join',{id});
  now=60;
  rooms.act('renew',{id,token:host.token});
  now=100;
  assert.deepEqual(rooms.list(),[host.room]);
  const replacement=rooms.act('join',{id});
  assert.equal(rooms.act('leave',{id,token:old.token}).status,410);
  assert.equal(rooms.act('leave',{id,token:replacement.token}).status,200);
  assert.deepEqual(rooms.list(),[host.room]);
  now=160;
  assert.deepEqual(rooms.list(),[]);
  assert.equal(rooms.act('join',{id}).status,409);
});

async function listen(t) {
  const server=preview().listen(0,'127.0.0.1');
  await once(server,'listening');
  t.after(()=>{server.close();server.closeAllConnections();});
  const origin='http://127.0.0.1:'+server.address().port;
  const get=(url,options)=>fetch(origin+'/portal2/'+url,options);
  const post=(action,extra)=>get('rooms/'+action,{method:'POST',headers:{origin,'X-Lab-Client':'portal2',...extra}});
  return {post,get};
}

test('simultaneous requests reserve the final seat exactly once',async t=>{
  const {post,get}=await listen(t);
  const host=await (await post('host')).json();
  const join=()=>post('join',{'X-Room':host.room.id});
  const pair=await Promise.all([join(),join()]);
  assert.deepEqual(pair.map(x=>x.status).sort(),[200,409]);
  assert.deepEqual(await (await get('rooms')).json(),[]);
  const member=await pair.find(x=>x.ok).json();
  assert.equal((await post('leave',{'X-Room':host.room.id,'X-Member':member.token})).status,200);
  assert.deepEqual(await (await get('rooms')).json(),[host.room]);
});

test('development server restricts local data and serves framework assets under the prefix',async t=>{
  const {post,get}=await listen(t);
  assert.equal((await get('rooms/host',{method:'POST'})).status,403);
  assert.equal((await post('host',{origin:'https://example.invalid'})).status,403);
  assert.equal((await get('world')).status,403);
  for(const path of ['private/surface','private/transitions','private/collision.mjs','private/script-check.wasm',
      'private/movie-worker.mjs','private/movie-check.wasm','private/video-data','private/media/portal2/valve.webm']){
    assert.equal((await get(path)).status,403);
  }
  assert.equal((await get('world?map=../test',{headers:{'X-Lab-Client':'portal2'}})).status,400);
  for(const path of ['private/factories/engine.wasm','private/factories/factory-worker.mjs','private/qa-opening-map',
    'private/campaign-inputs','private/campaign.mjs',
    'private/base-transitions','private/portal2/pak01_dir.vpk','private/factories/archives-full.json']) {
    const response=await get(path,{headers:{'Sec-Fetch-Site':'same-origin','X-Lab-Client':'portal2'}});
    assert([403,404].includes(response.status),path);
  }
  for (const path of ['.work/source/README.md','source','games/portal2/sources.json','../','package.json','appmanifest_620.acf']) {
    assert.equal((await get(path)).status,404,path);
  }
  for (const path of ['', 'app.webmanifest','service-worker.js','shared-shell/wasm-game-framework.js','game-adapter.js','viewer.mjs']) {
    const response=await get(path);
    assert.equal(response.status,200,path);
    assert.equal(response.headers.get('cache-control'),'no-store');
    assert((await response.text()).length>0);
  }
});
