'use strict';
// Extra offline check of the game's numeric field order, independent from
// the merged status serializer fixture. No gameplay or native library loading.
const assert=require('node:assert/strict');
const path=require('node:path');
const fs=require('node:fs');
const crypto=require('node:crypto');
const {execFileSync}=require('node:child_process');
require('node:dgram').createSocket=()=>{ throw Error('no transport'); };
const {parseMatch}=require('../server/quake4/status.cjs');
const patch=fs.readFileSync(path.join(__dirname,'../server/quake4/phase.patch'),'utf8');
const digest=crypto.createHash('sha256').update(patch).digest('hex');
assert.equal(digest,'4e8d4155dc7578ed3ae44c88eab68654c1e42e0817c180b92a79f725b03172b1');
const source=patch.split('@@ -14366,0 +14372,27 @@\n')[1].trimEnd().split('\n');
assert.equal(source.length,27);
assert.ok(source.every(l=>l[0]==='+'));
const producer=source.map(l=>l.slice(1)).join('\n');
const header=fs.readFileSync(path.join(process.env.IDTECH4_WORK_ROOT || path.join(__dirname,'../.work'),'openq4-game/src/mpgame/mp/MatchPhase.h'),'utf8');
const enumText=header.match(/typedef enum \{[^}]+} mpGameState_t;/)[0];
const test=`
#include <cassert>
#include <cstdio>
#include <cstring>
#include <string>
${enumText}
enum { CVAR_GAME=1,CVAR_ROM=2,CVAR_NOCHEAT=4 };
namespace idStr { inline auto snPrintf=std::snprintf; }
namespace idMath { int Ftoi(float x){ return int(x); } }
struct mpMatchReadinessView {
  int blockers, activeHumans, activeParticipants, readyParticipants, requiredReadyParticipants;
};
struct Session {
  int phase=WARMUP;
  mpMatchReadinessView view={9,0,1,0,0};
  auto EvaluateReadiness() const {return view;}
  int GetPhase() const{return phase;}
} matchSession;
struct State { int phase=WARMUP; int GetMPGameState(){return phase;} } gs,*gameState=&gs;
struct idEntity { bool isPlayer=true; bool IsType(int k){assert(k==1); return isPlayer;} };
struct idPlayer: idEntity {
  bool wantSpectate=false,spectating=false,fake=false;
  bool IsFakeClient()const{return fake;}
  static int GetClassType(){return 1;}
} player[8];
struct Slot { bool ingame=true; } playerState[8];
struct Manager { bool IsBot(int i){return i==1;} } botManager;
struct Info {
  bool warmup=false, useReady=false;
  int minimum=1;
  float threshold=0;
  bool GetBool(const char* key) {
    if (!strcmp(key,"si_warmup")) return warmup;
    assert(!strcmp(key,"si_useReady")); return useReady;
  }
  int GetInt(const char* key){assert(!strcmp(key,"si_minPlayers"));return minimum;}
  float GetFloat(const char* key){assert(!strcmp(key,"si_warmupReadyPercentage"));return threshold;}
};
struct Game {
  int framenum=0,numClients=8; idEntity *entities[8]={}; Info serverInfo;
} gameLocal;
struct CVars {
  int count=0;
  void SetCVarString(const char* name,const char* value,int flags) {
    assert(!strcmp(name,"browserMatch") && flags==7);
    assert(strlen(value)<192);
    ++count; puts(value);
  }
} var,*cvarSystem=&var;
bool matchSessionOperational=true, competitiveRulesValidForSession=true, frozen=false;
int competitiveRulesFailure=0,browserTransitionError=8;
bool IsGameplayFrozen(){return frozen;}
void tick(int frame) {
  gameLocal.framenum=frame;
${producer}
}
int main() {
  for(int i=0;i<8;i++)gameLocal.entities[i]=&player[i];
  player[0].wantSpectate=true;
  player[2].spectating=true;
  player[3].fake=true;
  player[4].isPlayer=false;
  playerState[5].ingame=false;
  gameLocal.entities[6]=nullptr;
  player[7].wantSpectate=true;
  tick(0);
  player[0].wantSpectate=false;
  matchSession.view={0,1,2,0,0};
  gs.phase=matchSession.phase=GAMEON;
  browserTransitionError=0;
  for(int i=1;i<16;i++)tick(i);
  assert(var.count==1);
  tick(16);
  gs.phase=COUNTDOWN;
  gameLocal.serverInfo={true,true,1,.51f};
  matchSession.view={0,1,2,2,2};
  tick(32);
  gs.phase=matchSession.phase=WARMUP;
  gameLocal.serverInfo={false,false,1,.51f};
  matchSession.view={3,1,2,0,0};
  competitiveRulesValidForSession=false;
  competitiveRulesFailure=17;
  frozen=true;
  tick(48);
  assert(var.count==4);
}
`;
const dir=fs.mkdtempSync(path.join(require('node:os').tmpdir(),'q4-summary-'));
try {
  const opts={cwd:dir,timeout:15000,env:{...process.env,TMPDIR:dir},encoding:'utf8'};
  fs.writeFileSync(path.join(dir,'report.cpp'),test);
  execFileSync('c++',['-std=c++17','-O0','-g0','report.cpp','-o','report'],opts);
  const reports=execFileSync('./report',[],opts).trimEnd().split('\n');
  assert.deepEqual(reports,[
    '1 1 1 1 1 0 9 0 1 0 0 0 1 8 0 0 0 1 0',
    '1 3 3 1 1 0 0 1 2 0 0 1 1 0 0 0 0 1 0',
    '1 2 3 1 1 0 0 1 2 2 2 1 1 0 0 1 1 1 5100',
    '1 1 1 1 0 17 3 1 2 0 0 1 1 0 1 0 0 1 5100'
  ]);
  const values=reports.map(parseMatch);
  assert.ok(values.every(Boolean));
  assert.equal(values[0].joinedBots,1);
  assert.equal(values[0].joinedHumans,0);
  assert.equal(values[1].phase,'gameon');
  assert.equal(values[2].phase,'countdown');
  assert.equal(values[2].sessionPhase,'gameon');
  assert.equal(values[3].ruleFailure,17);
  console.log(JSON.stringify({patch:digest,suppressedIntermediateFrames:15,values},null,2));
} finally { fs.rmSync(dir,{recursive:true}); }
