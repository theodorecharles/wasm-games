import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import {withQ4ManagedReadyPrompt} from './q4-ready-prompt.mjs';

// No SDK edits, no build. Compare both supplied inputs and model only the new
// formatting block. A side-module compile and a browser run are separate tests.
const work = path.resolve(process.env.IDTECH4_WORK_ROOT || '.work');
const read = file => readFileSync(path.join(work, file), 'latin1');
const digest = text => createHash('sha256').update(text, 'latin1').digest('hex');
const file = 'src/mpgame/MultiplayerGame.cpp';
const sdk = read('openq4-game/' + file);
const stage = read('openq4/.tmp/gamelibs_stage/' + file);
assert.equal(digest(sdk), '54e655ed67a88c1909da0205d0bb40fb45e2a944f9dcdcef27fec69ff5df793f');
assert.ok(stage === sdk);
const projected = withQ4ManagedReadyPrompt(stage);
assert.equal(digest(projected),'f44d1dd965ef9ff1c65e4d74139673bca6fed5d845b09428e03d1570a5524aed');
const first = 412641, last = 413478;
assert.ok(projected.startsWith(sdk.slice(0, first)) && projected.endsWith(sdk.slice(last)));
const block = projected.slice(first, projected.length - (sdk.length - last));
assert.doesNotMatch(block, /SetBinding|SetCVar|SendReady|ToggleReady|SubmitMatch|return\s/);
assert.equal(digest(withQ4ManagedReadyPrompt('\xff' + sdk + '\xa9')), digest('\xff' + projected + '\xa9'));
assert.throws(() => withQ4ManagedReadyPrompt({}), /latin1/);
assert.throws(() => withQ4ManagedReadyPrompt('\u2600' + sdk), /latin1/);
for (const changed of [sdk + sdk, sdk.slice(0, first), sdk.slice(0, first) + ' ' + sdk.slice(first), projected])
  assert.throws(() => withQ4ManagedReadyPrompt(changed), /original/);

// Translate declaration syntax for this fixed, hash-checked expression only.
// The game-facing methods below are read-only mocks. This checks prompt choice,
// branching and formatting, not the C++ compiler or a running native module.
const model = block
  .replace(/const char \*commands\[\] = \{(.*?)\};/, 'const commands = [$1];')
  .replaceAll('const char *key = NULL;', 'let key = null;')
  .replaceAll('const char *', 'const ')
  .replaceAll('const bool ', 'const ')
  .replaceAll('const int ', 'const ')
  .replace('for ( int ', 'for ( let ')
  .replaceAll('->', '.')
  .replaceAll('idStr::Cmp', 'idStr.Cmp')
  .replaceAll('*reason = ', 'reason.value = ')
  .replace('label && *label', 'label && label[0]');
const choose = new vm.Script('(function(reason, gameLocal, common, idStr, va, GAME_TOURNEY){\n' +
  model + '\n})').runInNewContext({}, {timeout: 500});
const token = '<localized-unbound>';
let scenarios = 0;
function check({ready=false, tourney=false, player=true, reason=true, keys={}}, expected) {
  const out = {value:null};
  const calls = [];
  const common = {
    GetLocalizedString: id => id === '#str_07133' ? token : id,
    KeysFromBindingForPrompt: command => {
      calls.push(command);
      return Object.hasOwn(keys,command) ? keys[command] : token;
    }
  };
  const gameLocal = {gameType:tourney ? 9 : 0, GetLocalPlayer:() => player ? {IsReady:()=>ready} : null};
  choose(reason ? out : null, gameLocal, common, {Cmp:(a,b)=>a===b?0:1}, (id,key)=>id+' '+key, 9);
  assert.equal(out.value, expected);
  if (!player || !reason) assert.equal(calls.length, 0);
  assert.ok(!calls.includes(ready ? 'ready' : 'notready'));
  if (!ready) assert.ok(!calls.includes('unready'));
  scenarios++;
}
check({keys:{ready:'F3'}}, '#str_107710 F3');
check({ready:true,keys:{ready:'F3'}}, '#str_41324');
check({tourney:true,keys:{ready:'K'}}, '#str_110017 K');
check({ready:true,tourney:true,keys:{notready:'T'}}, '#str_110018 T');
check({ready:true,keys:{unready:'U'}}, '#str_107711 U');
check({keys:{unready:'U',notready:'N'}}, '#str_104248');
check({keys:{ready:'R',readyup:'Y',_impulse17:'I'}}, '#str_107710 R');
check({ready:true,keys:{notready:'N',readyup:'Y',_impulse17:'I'}}, '#str_107711 N');
check({keys:{readyup:'Y',_impulse17:'I'}}, '#str_107710 Y');
check({ready:true,keys:{readyup:'Y'}}, '#str_107711 Y');
check({keys:{ready:null,readyup:'',_impulse17:'pad'}}, '#str_107710 pad');
check({ready:true,keys:{_impulse17:'pad'}}, '#str_107711 pad');
check({keys:{ready:token}}, '#str_104248');
check({ready:true}, '#str_41324');
check({player:false}, null);
check({reason:false}, null);
console.log(JSON.stringify({source:digest(sdk), stage:digest(stage), projected:digest(projected),
  projectedBytes:projected.length, unchangedOutsideReason:true, modeledScenarios:scenarios,
  rejectedInputs:6, nativeBuild:false, browser:false}, null, 2));
