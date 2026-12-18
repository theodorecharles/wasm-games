#!/usr/bin/env node
'use strict';
// Host-only test. Use an unmodified openq4/src/framework/async/AsyncServer.cpp
// in IDTECH4_WORK_ROOT (default .work). Apply the dedicated roster patch
// in memory and exercise the production writer against the production parser.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const crypto=require('node:crypto');
const {execFileSync}=require('node:child_process');
require('node:dgram').createSocket=()=>{throw Error('Sockets disabled for this fixture');};
const {parseInfo,infoRequest}=require('../server/quake4/status.cjs');
process.umask(0o077);
const root=path.resolve(__dirname,'..');
const work=path.resolve(process.env.IDTECH4_WORK_ROOT || path.join(root,'.work'));
const source=path.join(work,'openq4','src');
const read=p=>fs.readFileSync(p,'utf8');
const digest=t=>crypto.createHash('sha256').update(t).digest('hex');
const src=p=>read(path.join(source,p));
const server=p=>read(path.join(root,'server','quake4',p));
const original=src('framework/async/AsyncServer.cpp');
const bits=src('idlib/BitMsg.cpp');
const inline=src('idlib/BitMsg.h');
const patch=server('roster.patch');
assert.equal(digest(original),'b4c8fdaa161f7ceb45fb8a5be92f7231e70629b86c722f84589d6b9289d94928');
assert.equal(digest(bits),'5ef7b8fc9788902ed048bf3279d966c34c67959a502950b074b6e6a2ace5f7ad');
assert.equal(digest(inline),'fc41a4eedb7bf9ecea1d5d31c9eabdc3c457fc3ac1a77b923c17680a79c129ef');
const [a,b,hunk,...lines]=patch.trimEnd().split('\n');
assert.equal(a,'--- a/src/framework/async/AsyncServer.cpp');
assert.equal(b,'+++ b/src/framework/async/AsyncServer.cpp');
const [,start,oldLen='1',newStart,newLen='1']=hunk.match(/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@$/);
assert.equal(start,newStart);
assert.ok(lines.every(l=>' +-'.includes(l[0])));
const before=lines.filter(l=>l[0]!=='+').map(l=>l.slice(1));
const after=lines.filter(l=>l[0]!=='-').map(l=>l.slice(1));
const contents=original.split('\n');
assert.equal(before.length,+oldLen);assert.equal(after.length,+newLen);
assert.deepEqual(contents.splice(+start-1,+oldLen,...after),before);
const patched=contents.join('\n');
assert.equal(digest(patched),'da0914cebe0835208d5a2b9c88f7fea47dc00714fe9ae302432f66a6a6696fef',
  'Expected the reviewed dedicated server source after applying roster.patch');
function section(text,start) {
  const i=text.indexOf(start);
  const j=text.indexOf('\n}',i);
  assert.ok(i>=0 && j>i,start);
  return text.slice(i,j+2);
}
const handler=section(patched,'void idAsyncServer::ProcessGetInfoMessage(');
const defs=[
  src('framework/licensee.h').match(/^#define\s+ASYNC_PROTOCOL_MAJOR\s+\d+/m)[0],
  src('framework/async/MsgChannel.h').match(/^#define\s+MAX_MESSAGE_SIZE\s+\d+/m)[0],
  src('framework/async/MsgChannel.h').match(/^#define\s+CONNECTIONLESS_MESSAGE_ID\s+-?\d+/m)[0],
  ...src('framework/async/AsyncNetwork.h').match(/^const int (?:ASYNC_PROTOCOL_MINOR|ASYNC_PROTOCOL_VERSION|MAX_ASYNC_CLIENTS)\b.*?;/gm),
  src('framework/async/AsyncServer.h').match(/typedef enum \{\s*SCS_FREE,[^}]*\} serverClientState_t;/)[0],
].join('\n');
const functions=[
  ...['Init( byte *','GetData(','GetMaxSize(','GetSize(','GetNumBitsWritten(','GetRemainingWriteBits(',
      'GetNumBitsRead(','GetRemainingReadBits(','BeginWriting(','WriteByteAlign(','WriteByte(',
      'WriteShort(','WriteLong(','ReadLong('].map(fn=>{
    const head=inline.lastIndexOf('\nID_INLINE',inline.indexOf('idBitMsg::'+fn))+1;
    const code=section(inline.slice(head),'ID_INLINE');
    assert.ok(code.includes('idBitMsg::'+fn));return code;
  }),
  ...['idBitMsg::idBitMsg()', 'bool idBitMsg::CheckOverflow(', 'byte *idBitMsg::GetByteSpace(',
      'void idBitMsg::WriteBits(', 'void idBitMsg::WriteString(', 'void idBitMsg::WriteData(',
      'bool idBitMsg::WriteDeltaDict(', 'int idBitMsg::ReadBits('].map(fn=>section(bits,fn)),
  handler
].join('\n');
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'q4-roster-'));
try {
  fs.writeFileSync(path.join(temp,'definitions.inc'),defs+'\n');
  fs.writeFileSync(path.join(temp,'functions.inc'),functions+'\n');
  const exe=path.join(temp,'writer');
  execFileSync('c++',['-std=c++17','-O0','-g0','-I',temp,path.join(root,'tests','q4-native-status.cpp'),'-o',exe],
               {cwd:temp,env:{...process.env,TMPDIR:temp},timeout:30000});
  const challenge=0xdf238f62;
  const request=infoRequest(challenge);
  assert.equal(request.length,14);
  assert.equal(request.readUInt32LE(10),challenge);
  const packet=(slots,capacity,...summary)=>execFileSync(exe,[slots,String(capacity),...summary],
    {cwd:temp,input:request.subarray(10),maxBuffer:16384,timeout:3000});
  assert.equal(packet('HB','inactive').length,0);
  const checks=[];
  const scenarios=[
    ['empty','',0,0],['human','H',1,0],['bots','BB',0,2],
    ['zombies','ZZFZ',0,0],['waiting','PPF',0,0],['pending','CC',0,0],
    ['mixed','HFZCBPHB',2,2],['slot31','F'.repeat(31)+'H',1,0],
    ['full','HB'.repeat(16),16,16],
  ];
  for (const [label,slots,humans,bots] of scenarios) {
    const capacity=slots.length>8?32:8;
    const bytes=packet(slots,capacity);
    const result=parseInfo(bytes,challenge);
    assert.deepEqual(result,{protocol:'2.41',map:'fixture',gameType:'DM',capacity,humans,bots});
    // Independently verify the slot list. Connected clients are listed but
    // excluded from admissions. Zombies and pre-connection slots are absent.
    const lastField=Buffer.from('browserBots\0'+bots+'\0\0\0');
    let offset=bytes.indexOf(lastField);
    assert.ok(offset>0);
    offset+=lastField.length;
    const observed=[];
    while(bytes[offset]!==32) {
      assert.ok(offset<bytes.length-5);
      observed.push(bytes[offset]);
      assert.equal(bytes.readUInt16LE(offset+1),48);
      assert.equal(bytes.readUInt32LE(offset+3),16000);
      const end=bytes.indexOf(0,offset+7);
      assert.equal(bytes.toString('utf8',offset+7,end),'synthetic');
      offset=end+1;
    }
    assert.equal(offset+5,bytes.length);
    assert.equal(bytes.readUInt32LE(offset+1),0x13579bdf);
    assert.deepEqual(observed,[...slots].flatMap((c,i)=>'HBC'.includes(c)?[i]:[]));
    checks.push({label,humans,bots,listed:observed.length,size:bytes.length});
  }
  const good=packet('HFZCBPHB',8);
  // The summary CVar is optional while the map is initializing. Empty and
  // absent values must emit identical legacy bytes without a synthetic phase.
  assert.deepEqual(packet('HFZCBPHB',8,''),good);
  assert.equal(good.includes(Buffer.from('browserMatch\0')),false);
  const legacy=parseInfo(packet('HBC',8),challenge);
  assert.deepEqual(legacy,{protocol:'2.41',map:'fixture',gameType:'DM',capacity:8,humans:1,bots:1});
  const live='1 3 3 1 1 0 0 1 2 0 0 1 1 0 0 0 0 1 0';
  const match={version:1,phase:'gameon',sessionPhase:'gameon',operational:true,rulesValid:true,
    ruleFailure:0,blockers:0,activeHumans:1,activeParticipants:2,ready:0,required:0,
    joinedHumans:1,joinedBots:1,lastRejection:0,frozen:false,warmup:false,useReady:false,
    minimumHumans:1,thresholdBasisPoints:0};
  const reports=[
    [live,match],
    // The game module and session phases are distinct. A server can be
    // admitting the human before the match counts a playing human.
    ['1 1 1 1 1 0 9 0 1 0 0 0 1 8 0 0 0 1 0',
      {...match,phase:'warmup',sessionPhase:'warmup',blockers:9,activeHumans:0,
        activeParticipants:1,joinedHumans:0,lastRejection:8}],
    ['1 2 3 1 1 0 0 1 2 2 2 1 1 0 0 1 1 1 5100',
      {...match,phase:'countdown',ready:2,required:2,warmup:true,useReady:true,thresholdBasisPoints:5100}],
    ['1 1 1 1 0 17 3 1 2 0 0 1 1 0 1 0 0 1 5100',
      {...match,phase:'warmup',sessionPhase:'warmup',rulesValid:false,ruleFailure:17,
        blockers:3,frozen:true,thresholdBasisPoints:5100}]
  ];
  for (const [summary,expected] of reports) {
    const bytes=packet('HBC',8,summary);
    assert.ok(bytes.includes(Buffer.from('browserMatch\0'+summary+'\0\0\0')));
    assert.deepEqual(parseInfo(bytes,challenge),{...legacy,match:expected});
  }
  // Invalid optional telemetry cannot create a phase or alter the roster.
  const invalid=['not numeric', live.slice(0,-2),live+' 1', '0'+live, '1'.repeat(192)];
  for (const [index,value] of [[0,2],[1,7],[2,7],[3,2],[4,2],[5,1024],[6,2048],
       [7,3],[8,33],[9,3],[10,33],[11,32],[12,32],[13,1024],[14,2],[15,2],
       [16,2],[17,33],[18,10001]]) {
    const fields=live.split(' ');
    fields[index]=String(value);
    invalid.push(fields.join(' '));
  }
  for(const summary of invalid) {
    const bytes=packet('HBC',8,summary);
    assert.ok(bytes.includes(Buffer.from('browserMatch\0')));
    assert.deepEqual(parseInfo(bytes,challenge),legacy);
  }
  const rich=packet('HBC',8,live);
  for(let n=0;n<rich.length;n++) assert.throws(()=>parseInfo(rich.subarray(0,n),challenge));
  for (const key of ['browserHumans','browserBots','si_maxPlayers']) {
    const start=good.indexOf(Buffer.from(key+'\0'));
    const end=good.indexOf(0,start+key.length+1);
    assert.ok(start>0 && end>start);
    const missing=Buffer.concat([good.subarray(0,start),good.subarray(end+1)]);
    assert.throws(()=>parseInfo(missing,challenge),/Missing native admission count/);
  }
  for (let n=0;n<good.length;n++)
    assert.throws(()=>parseInfo(good.subarray(0,n),challenge),/Truncated Quake 4 status|Invalid Quake 4 status string/);
  assert.throws(()=>parseInfo(good,challenge+1),/Unsolicited/);
  assert.throws(()=>parseInfo(Buffer.concat([good,Buffer.of(0)]),challenge),/Trailing/);
  assert.throws(()=>parseInfo(packet('HBC',2),challenge),/Unexpected native population/);
  console.log(JSON.stringify({patch:digest(patch),patchedSource:digest(patched),parser:digest(server('status.cjs')),
       checks,missingCountsRejected:3,truncatedPrefixesRejected:good.length,
       matchSummaries:reports.length,malformedSummariesOmitted:invalid.length,
       richPrefixesRejected:rich.length,emptySummaryMatchesLegacy:true,
       inactiveSuppressed:true,wrongChallengeRejected:true,trailingRejected:true,overCapacityRejected:true},null,2));
} finally {
  fs.rmSync(temp,{recursive:true});
}
