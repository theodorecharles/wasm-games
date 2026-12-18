#!/usr/bin/env node
// Host-only regression. Extract production client transitions from a private
// overlay and compile them with in-memory session, GUI and prediction stubs.
// No game process, datagram peer, browser runtime or content is needed.
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import vm from 'node:vm';

const here = path.dirname(fileURLToPath(import.meta.url));
const work = path.resolve(process.env.IDTECH4_WORK_ROOT || path.join(here, '..', '.work'));
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'q4-managed-state-'));
const run = (tool, args, overrides={}) => execFileSync(tool, args, {
  env:{...process.env, TMPDIR:tmp, ...overrides}, cwd:tmp, timeout:30000, encoding:'utf8'
});
try {
  const root = process.argv[2] ? path.resolve(process.argv[2]) : path.join(tmp,'overlay');
  if (!process.argv[2]) {
    run(process.execPath, [path.join(here, 'stage-capture-sources.mjs'), 'q4', work, root],
        {ID4_Q4_MANAGED_MP:'1'});
  }
  const read = file => fs.readFileSync(path.join(root, 'openq4/src', file), 'latin1');
  const main = read('sys/linux/main.cpp');
  const client = read('framework/async/AsyncClient.cpp');
  const menu = read('framework/Session_menu.cpp');
  const sha = text => createHash('sha256').update(text, 'latin1').digest('hex');
  const unique = (text, pattern) => {
    const rows = Array.from(text.matchAll(new RegExp(pattern.source,'gm')));
    assert.equal(rows.length, 1, 'Missing or ambiguous overlay fragment ' + pattern);
    return rows[0][0];
  };
  function method(text, start) {
    const pos = text.indexOf(start);
    const end = text.indexOf('\n}', pos);
    assert.ok(pos >= 0 && pos === text.lastIndexOf(start) && end > pos, start);
    return text.slice(pos,end+2);
  }
  const call = start => method(client,'void idAsyncClient::' + start);
  const clear = call('Clear( void )');
  const connect = call('ConnectToServer( const netadr_t adr )');
  const init = call('InitGame(');
  const disconnect = call('DisconnectFromServer( void )');
  const response = call('ProcessConnectResponseMessage(');
  const snapshot = call('ProcessUnreliableServerMessage(');
  const frame = call('RunFrame( bool allowBlocking )');
  assert.match(connect, /Clear\(\);[\s\S]*clientState = CS_CHALLENGING;[\s\S]*active = true;/);
  assert.match(response, /clientState = CS_CONNECTED;[\s\S]*InitGame\( serverGameInitId[^\n]*\n[\s\S]*sessLocal\.ExecuteMapChange\(\);/);
  assert.match(snapshot, /if \( !game->ClientReadSnapshot\([\s\S]*DisconnectFromServer\(\);[\s\S]*clientState = CS_INGAME;/);
  assert.match(frame, /if \( clientState < CS_INGAME \)[\s\S]*while \( snapshotGameFrame < gameFrame \)[\s\S]*game->ClientPrediction\(/);
  assert.equal((client.match(/ID4WASM_WaitingForPlayer\s*=/g)||[]).length, 6,
    'Unexpected waiting flag writer, review every reset and set');
  const flag = unique(client, /^bool ID4WASM_WaitingForPlayer = false;/);
  const reset = text => unique(text, /active = false;\s+ID4WASM_WaitingForPlayer = false;/);
  const begin = unique(connect, /clientState = CS_CHALLENGING;\s+active = true;\s+ID4WASM_WaitingForPlayer = [^\n]+;/);
  const restart = unique(init, /gameInitId = serverGameInitId;\s+ID4WASM_WaitingForPlayer = [^\n]+;/);
  const validate = unique(snapshot, /if \( !game->ClientReadSnapshot\([\s\S]*?DisconnectFromServer\(\);\s+return;\s+}/);
  const accepted = unique(snapshot, /if \( clientState == CS_CONNECTED \) \{\s+gameTimeResidual = 0;\s+clientState = CS_INGAME;/);
  const early = unique(frame, /if \( clientState < CS_INGAME \) \{\s+Idle\(\);\s+gameTimeResidual = 0;\s+return;\s+}/);
  const predict = unique(frame, /bool lastPredictFrame = [^\n]+;\s+\/\/ run client prediction\s+gameReturn_t ret = game->ClientPrediction\([^;]+;\s+idAsyncNetwork::ExecuteSessionCommand\( ret\.sessionCommand \);\s+if \( lastPredictFrame \) ID4WASM_WaitingForPlayer = false;/);
  const dispatch = unique(method(menu,'void idSessionLocal::DispatchCommand('),
    /if \( game && guiActive && guiActive->State\(\)\.GetBool\( "gameDraw" \) \) \{\s+idCmdArgs mpArgs;[\s\S]*?if \( !cmd \) \{\s+guiActive = NULL;\s+}/);
  const report = method(main, 'static void Q4WASM_ReportBrowserState( void )');
  const intent = method(main, 'void ID4WASM_MenuIntent( int kind )');
  const jsReport = unique(report,/EM_ASM\( \{[\s\S]*?\}, state, resumeAvailable \);/);
  const jsIntent = unique(intent,/EM_ASM\( \{[\s\S]*?\}, kind \);/);

  // Exercise the unmodified embedded postMessage payloads separately.
  function message(asm, $0, $1) {
    const sent = [];
    const body = asm.slice(asm.indexOf('{')+1, asm.lastIndexOf('}'));
    vm.runInNewContext(body, {$0, $1, postMessage: event=>sent.push({...event})}, {timeout:1000});
    assert.equal(sent.length,1);
    return sent[0];
  }
  const states = ['menu','gameplay','paused','paused','paused','loading','loading'];
  const modes = ['menu','gameplay','menu','console','continue','cinematic','connecting'];
  for (let i=0; i<states.length; i++) for (const value of [0,1]) {
    assert.deepEqual(message(jsReport,i,value), {
      type:'engine-state', state:states[i], inputMode:modes[i], resumeAvailable:!!value
    });
  }
  for (const [i,action] of ['map','join','resume'].entries())
    assert.deepEqual(message(jsIntent,i+1), {type:'capture-intent',action});

  const cpp = `
#include <cassert>
#include <cstdlib>
#include <cstdio>
#include <cstring>
#include <strings.h>
#include <string>
#include <sstream>
#include <vector>

static bool managed = true;
extern "C" int Q4WASM_ManagedNetwork() { return managed; }
${flag}
struct idWinVar { const char *c_str() const { return "0"; } };
struct idWindow {
  idWinVar zero;
  idWinVar *GetWinVarByName(const char *) { return &zero; }
};
struct Gui {
  bool gameDraw = false, ingame = false;
  idWindow desktop;
  Gui &State() { return *this; }
  bool GetBool(const char *key) { assert(!strcmp(key,"gameDraw")); return gameDraw; }
  int GetStateInt(const char *key,const char *) { assert(!strcmp(key,"ingame")); return ingame; }
  idWindow *GetDesktop() { return &desktop; }
} mp, dialog, intro, mainMenu, submenu;
struct Session {
  bool spawned = false, continued = false, guiTest = false;
  int browserLoadingContinueFrames = 0;
  Gui *guiActive = nullptr, *guiMsg = &dialog, *guiIntro = &intro, *guiMainMenu = &mainMenu;
  bool IsBrowserLoadingContinueActive() { return continued; }
  bool IsMapSpawned() { return spawned; }
  bool IsGUIActive() { return guiActive != nullptr; }
} sessLocal;
struct Console { bool open=false; bool Active(){ return open; } } con, *console=&con;
struct idCmdArgs {
  // Synthetic menu inputs use the plain word commands of mpmain.gui.
  std::vector<std::string> words;
  void TokenizeString(const char *text,bool keep) {
    assert(!keep);
    std::istringstream stream(text);
    for (std::string word; stream >> word;) words.push_back(word);
  }
  int Argc() const { return int(words.size()); }
  const char *Argv(int n) const { return words.at(n).c_str(); }
};
struct idStr { static int Icmp(const char *s,const char *t){ return strcasecmp(s,t); } };
struct gameReturn_t { const char *sessionCommand; };
struct Game {
  bool cinematic = false, valid = true;
  const char *next = "", *response = nullptr;
  int predictions = 0;
  bool InCinematic() { return cinematic; }
  bool ClientReadSnapshot(int,int,int,int,int,int,int) { return valid; }
  gameReturn_t ClientPrediction(int,int,bool) { predictions++; return {next}; }
  const char *HandleGuiCommands(const char *) { return response; }
} model, *game=&model;
struct Log { void Warning(const char *, int){} } logger, *common=&logger;
struct idAsyncNetwork {
  static void ExecuteSessionCommand(const char *cmd) {
    if (!strcmp(cmd,"game_startmenu")) {
      assert(ID4WASM_WaitingForPlayer);
      sessLocal.guiActive = &mp;
    }
  }
};
int lastState=-1,lastResume=-1,reports=0,intents=0;
void emit(int state,int resume){ lastState=state; lastResume=resume; reports++; }
void capture(int kind){ assert(kind==3); intents++; }
${unique(main,/^static int q4wasmLastBrowserState = -1;/)}
${unique(main,/^static int q4wasmLastResumeAvailable = -1;/)}
${intent.replace(jsIntent,'capture(kind);')}
${method(main,'static bool Q4WASM_MainMenuCanResume()')}
${method(main,'static int Q4WASM_CurrentBrowserState()')}
${report.replace(jsReport,'emit(state,resumeAvailable);')}

enum { CS_DISCONNECTED, CS_CHALLENGING, CS_CONNECTED, CS_INGAME, MAX_USERCMD_BACKUP=8 };
int gameInitId=0,clientState=CS_DISCONNECTED,gameTimeResidual=0,idles=0;
bool active=false;
void Clear(){ ${reset(clear)} }
void connect(){ Clear(); ${begin} }
void initGame(int serverGameInitId){ ${restart} }
void DisconnectFromServer(){ clientState=CS_DISCONNECTED; ${reset(disconnect)} }
void readSnapshot(bool valid) {
  model.valid=valid;
  int clientNum=0,snapshotSequence=1,snapshotGameFrame=2,snapshotGameTime=32;
  int numDuplicatedUsercmds=0,aheadOfServer=0,msg=0;
  ${validate}
  ${accepted} }
}
int AsyncClient_NextGameFrameMsec(int){ return 16; }
void Idle(){ idles++; }
void predict(int snapshotGameFrame,int gameFrame,int residual=0) {
  int clientPredictTime=0, clientNum=0,userCmds[MAX_USERCMD_BACKUP]={};
  gameTimeResidual=residual;
  ${early}
  ${predict}
}
void dispatch(const char *menuCommand,const char *response=nullptr) {
  auto &guiActive=sessLocal.guiActive;
  game->response=response;
  ${dispatch}
  }
}
int checks=0;
void expect(int state,int resume=0) {
  Q4WASM_ReportBrowserState();
  assert(lastState==state && lastResume==resume);
  int previous=reports;
  Q4WASM_ReportBrowserState();
  assert(reports==previous);
  checks++;
}
int main() {
  assert(!ID4WASM_WaitingForPlayer);
  mp.gameDraw=true;
  expect(0);
  connect();
  assert(active && clientState==CS_CHALLENGING);
  expect(6);
  sessLocal.guiActive=&dialog;
  expect(0);
  sessLocal.guiActive=nullptr;
  clientState=CS_CONNECTED;
  initGame(1);
  sessLocal.spawned=true;
  expect(6);
  predict(2,3);
  assert(idles==1 && model.predictions==0);
  expect(6);
  sessLocal.guiActive=&dialog;
  expect(2);
  sessLocal.guiActive=nullptr;
  expect(6);
  readSnapshot(true);
  assert(clientState==CS_INGAME);
  expect(6);
  predict(2,4);
  expect(6);
  predict(3,4,16);
  expect(6);
  model.next="game_startmenu";
  predict(4,5);
  assert(!ID4WASM_WaitingForPlayer && model.predictions==3);
  expect(2,1);
  assert(intents==0);
  dispatch("play main_menu_selection join auto close","main");
  assert(sessLocal.guiActive==&mp && !intents);
  expect(2,1);
  dispatch("play main_menu_selection join auto close");
  assert(sessLocal.guiActive==nullptr && intents==1);
  expect(1);

  sessLocal.guiActive=&mp;
  expect(2,1);
  dispatch("play main_menu_selection join spectator close");
  assert(intents==2 && sessLocal.guiActive==nullptr);
  expect(1);
  sessLocal.guiActive=&mp;
  dispatch("close");
  assert(intents==3);
  int before=reports;
  expect(1);
  assert(reports==before+1);
  sessLocal.guiActive=&mp;
  dispatch("close settings");
  assert(intents==3);
  sessLocal.guiActive=&mp;
  dispatch("");
  assert(intents==3);
  sessLocal.guiActive=&submenu;
  dispatch("close");
  assert(sessLocal.guiActive==&submenu && intents==3);
  expect(2);
  sessLocal.guiActive=nullptr;
  model.next="";
  initGame(2);
  expect(6);
  predict(8,9);
  expect(1);
  initGame(3);
  expect(6);
  DisconnectFromServer();
  sessLocal.spawned=false;
  assert(!active && !ID4WASM_WaitingForPlayer);
  expect(0);
  connect();
  clientState=CS_CONNECTED;
  initGame(4);
  readSnapshot(false);
  assert(clientState==CS_DISCONNECTED && !active && !ID4WASM_WaitingForPlayer);
  expect(0);
  connect();
  assert(ID4WASM_WaitingForPlayer);
  Clear();
  assert(!active && !ID4WASM_WaitingForPlayer);
  expect(0);

  managed=false;
  connect();
  initGame(5);
  assert(!ID4WASM_WaitingForPlayer);
  expect(0);
  sessLocal.spawned=true;
  sessLocal.guiActive=&mp;
  expect(2);
  dispatch("close");
  assert(intents==3);
  expect(1);
  sessLocal.guiActive=&mainMenu;
  expect(2);
  mainMenu.ingame=true;
  expect(2,1);
  sessLocal.guiActive=&intro;
  expect(5);
  sessLocal.guiActive=nullptr;
  model.cinematic=true;
  expect(5);
  model.cinematic=false;
  con.open=true;
  expect(3,1);
  sessLocal.continued=true;
  expect(4);
  sessLocal.browserLoadingContinueFrames=2;
  expect(4,1);
  std::printf("%d %d %d",checks,reports,intents);
}
`;
  const source = path.join(tmp,'client-state.cpp');
  const exe = path.join(tmp,'client-state');
  fs.writeFileSync(source,cpp,'latin1');
  run('c++', ['-std=c++17','-g0','-O0',source,'-o',exe]);
  const [checks, reports, intents] = run(exe,[]).split(' ').map(Number);
  assert.ok(checks>=30 && reports>=20 && intents===3);
  console.log(JSON.stringify({checks,reports,intents,embeddedMessages:17,
    inputs:{main:sha(main),client:sha(client),menu:sha(menu)}},null,2));
} finally {
  fs.rmSync(tmp,{recursive:true});
}
