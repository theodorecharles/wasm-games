// Emscripten's MainLoop.pause() does not stop a pending Asyncify wakeup.
// Expose a terminal operation inside the module closure. Only link the
// reviewed Emscripten runtime shapes. The WASM and IDBFS routines are intact.
import { readFileSync, writeFileSync, renameSync, realpathSync, unlinkSync } from 'node:fs';
import { basename, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Script } from 'node:vm';

function installRuntimeStop(module, loop, terminate, events, sockets, sdl) {
  let stopped = false;
  module.idTech1StopRuntime = function (report) {
    if (stopped) return;
    stopped = true;
    // Do not call abort() or exit(). Both can invoke native/user callbacks.
    // ABORT is the gate in MainLoop, callUserCallback and handleSleep.
    terminate();
    function warn(error) {
      try { report?.(error); } catch (_) {}
    }
    function attempt(fn) {
      try { fn(); } catch (error) { warn(error); }
    }
    attempt(() => loop.pause());
    if (events) attempt(() => events.removeAllEventListeners());
    if (sockets) {
      // Only the module's Emscripten WebSocket handles. Remove callbacks
      // before closing so a late disconnect cannot enter the dead engine.
      for (const socket of sockets.allocated) {
        if (!socket) continue;
        attempt(() => { socket.onopen = socket.onmessage = socket.onerror = socket.onclose = null; });
        if (socket.readyState < 2) attempt(() => socket.close());
      }
    }
    if (sdl) {
      // SDL1 owns this AudioContext. Multiple pump timers can be pending,
      // so also withdraw SDL.audio and its Asyncify sleep callback.
      const audio = sdl.audio;
      sdl.audio = null;
      if (audio) {
        attempt(() => audio.callbackRemover?.());
        if (audio.timer != null) attempt(() => clearTimeout(audio.timer));
      }
      const context = sdl.audioContext;
      if (context && context.state !== 'closed') attempt(() => context.close()?.catch(warn));
    }
  };
}

// EXIT_RUNTIME=0 suppresses the normal onExit callback even for an
// explicit native exit. Keep the implicit callMain return and its loop alive.
// Notify the adapter only if Emscripten would skip it. Preserve _proc_exit
// and its ExitStatus unwind even if a host listener throws.
const exitTail = '_proc_exit(status)};var _exit=exitJS;';
const notifyExit = 'try{if(!implicit&&keepRuntimeAlive())Module["onExit"]?.(status)}finally{_proc_exit(status)}};var _exit=exitJS;';
const warning = 'if(keepRuntimeAlive()&&!implicit){var msg=`program exited';
const unhandled = 'if(keepRuntimeAlive()&&!implicit&&typeof Module["onExit"]!=="function"){var msg=`program exited';
const anchor = 'Module["pauseMainLoop"]=MainLoop.pause;Module["resumeMainLoop"]=MainLoop.resume;';
const input = 'receiveEvent(event){function unpressAllPressedKeys()';
const retired = 'receiveEvent(event){if(ABORT)return;function unpressAllPressedKeys()';
function shape(name) {
  if (!/^(crispy-(doom|heretic|hexen)|dsda-doom|zandronum)\.js$/.test(name))
    throw new Error('Unexpected id Tech 1 loader ' + name);
  const sdl1 = name === 'zandronum.js';
  const asyncify = name !== 'dsda-doom.js';
  const args = [sdl1 ? 'null' : 'JSEvents', asyncify ? 'webSockets' : 'null', sdl1 ? 'SDL' : 'null'];
  const hook = '\n(' + installRuntimeStop + ')(Module,MainLoop,()=>{ABORT=true},' + args.join(',') + ');\n';
  return { sdl1, asyncify, hook };
}
function once(text, token) {
  if (!text.includes(token) || text.indexOf(token) !== text.lastIndexOf(token))
    throw new Error('Review changed or ambiguous Emscripten loader hook ' + token);
}
function inspect(source, name, config) {
  if (source.includes('idTech1StopRuntime')) throw new Error('Already linked runtime stop');
  const tokens = ['var ABORT=false;', anchor, 'var noExitRuntime=true;',
    'var exitJS=(status,implicit)=>{EXITSTATUS=status;', exitTail, 'exitJS(ret,true);return ret',
    'var _proc_exit=code=>{EXITSTATUS=code;if(!keepRuntimeAlive()){Module["onExit"]?.(code);ABORT=true}quit_(code,new ExitStatus(code))};', 'var callUserCallback=func=>{if(ABORT){',
    'MainLoop.runner=function MainLoop_runner(){if(ABORT)return;',
    'pause(){MainLoop.scheduler=null;MainLoop.currentlyRunningMainloop++}',
    'syncfs(populate,callback){', 'syncfs:(mount,populate,callback)'];
  if (config.asyncify) {
    tokens.push('handleSleep(startAsync){', 'if(ABORT)return;Asyncify.handleSleepReturnValue=',
      'var webSockets=new HandleAllocator;', 'class HandleAllocator{allocated=[undefined];',
      'var _emscripten_websocket_new=createAttributes=>');
  } else if (source.includes('handleSleep(startAsync)') || source.includes('var webSockets=')) {
    throw new Error('Unexpected continuation or socket runtime in ' + name);
  }
  if (config.sdl1) {
    tokens.push(input, 'SDL.audioContext=new AudioContext', 'SDL.audio.caller=()=>{if(!SDL.audio)return;',
      'SDL.audio.callbackRemover=()=>', 'SDL.audio.queueNewAudioData=()=>{if(!SDL.audio)return;');
  } else {
    tokens.push(warning, 'var JSEvents={removeAllEventListeners(){');
  }
  for (const token of tokens) once(source, token);
}
function unlinkStop(source, name) {
  const config = shape(name);
  once(source, anchor + config.hook);
  let original = source.replace(config.hook, '');
  if (config.sdl1) {
    once(original, retired);
    original = original.replace(retired, input);
  }
  inspect(original, name, config);
  return original;
}
export function checkLoader(source, name) {
  once(source, notifyExit);
  let prior = source.replace(notifyExit, exitTail);
  if (!shape(name).sdl1) {
    once(prior, unhandled);
    prior = prior.replace(unhandled, warning);
  }
  unlinkStop(prior, name);
  new Script(source, {filename:name}); // Syntax only. Never execute the game.
}
export function linkLoader(source, name) {
  const config = shape(name);
  inspect(source, name, config);
  if (config.sdl1) source = source.replace(input, retired);
  if (!config.sdl1) source = source.replace(warning, unhandled);
  const result = source.replace(anchor, () => anchor + config.hook).replace(exitTail, notifyExit);
  checkLoader(result, name);
  return result;
}
// Packaging may start from an unlinked build, a reviewed stop-only
// release or an already current loader. Reject partial changes.
export function packageLoader(source, name) {
  if (source.includes(notifyExit)) {
    checkLoader(source, name);
    return source;
  }
  if (source.includes('idTech1StopRuntime')) source = unlinkStop(source, name);
  return linkLoader(source, name);
}
if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [mode, src, dest, ...extra] = process.argv.slice(2);
  if (mode === '--check' && src && !dest) {
    checkLoader(readFileSync(src, 'utf8'), basename(src));
  } else if (['--emit', '--package'].includes(mode) && src && dest && !extra.length && basename(src) === basename(dest) &&
      resolve(src) !== resolve(dest)) {
    const source = readFileSync(src, 'utf8');
    const result = (mode === '--package' ? packageLoader : linkLoader)(source, basename(src));
    const temp = dest + '.tmp.' + process.pid;
    writeFileSync(temp, result, {flag:'wx', mode:0o644});
    try { renameSync(temp, dest); } catch (error) { unlinkSync(temp); throw error; }
  } else throw new Error('Expected --emit or --package generated/name.js dist/name.js or --check dist/name.js');
}
