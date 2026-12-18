// SDL2's Emscripten driver embeds its output callbacks in EM_ASM. Keep their
// numeric addresses and WASM call signatures intact. Fingerprint the bodies,
// since link addresses vary by game and unrelated source changes.
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, realpathSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { Script } from 'node:vm';

const scheduler = readFileSync(new URL('./sdl-output.js', import.meta.url), 'utf8').trim();
const openOutput = '($0,$1,$2,$3)=>{(' + scheduler +
  ')(Module["SDL2"],$0,$1,()=>dynCall("vp",$2,[$3]),()=>ABORT)}';
const closeOutput = 'if(SDL2.audio.stopOutput){SDL2.audio.stopOutput()}';
const legacyClose = 'if(SDL2.audio.scriptProcessorNode!=undefined){SDL2.audio.scriptProcessorNode.disconnect()}' +
  'if(SDL2.audio.silenceTimer!==undefined){clearInterval(SDL2.audio.silenceTimer)}';

// Reviewed with Emscripten 6.0.6, Release, ASSERTIONS=1. Review the generated
// SDL code and run the playback tests before accepting a different toolchain.
const hooks = {
  init:  ['SDL2.audio={}', 'a7b8f9087b4e0295fe4ed701c26e63f5189abc3686148765ba683ecffb670d02'],
  open:  ['SDL2.audio.scriptProcessorNode=SDL2.audioContext', 'cab784eb726bddd0f1c4cf5786685c7966972285a38a53584dc149a9a345c17e'],
  copy:  ['var numChannels=SDL2.audio.currentOutputBuffer', '62f229b5ae2fe369cee456ef3ab10b58dda4337c386f20e57f06ad453922c150'],
  close: ['if(SDL2.audio.scriptProcessorNode!=undefined)', 'a3623c22e70f97db24bae4ced74be78a84625f9bf2b3146a9c0c3a5ebbffc42e']
};

function inspect(source, installed) {
  const drift = hook => {
    throw new Error('Unexpected Crispy SDL ' + hook + ' hook. Review the SDK output in generated/ before updating link.mjs.');
  };
  for (const name of ['var ASM_CONSTS={', 'var ABORT=false;', 'var dynCall='])
    if (!source.includes(name)) drift('runtime');
  const entries = source.split(/[,\{]\d+:(?=[($])/);
  const found = {};
  for (const [name, [marker, hash]] of Object.entries(hooks)) {
    const needle = installed && name === 'open' ? 'function startCrispyOutput' :
      installed && name === 'close' ? 'if(SDL2.audio.stopOutput)' : marker;
    const matches = entries.filter(code => code.includes(needle));
    if (matches.length !== 1) drift(name);
    const code = found[name] = matches[0];
    if (installed && name === 'open') {
      if (code !== openOutput || source.includes(marker)) drift(name);
    } else {
      const original = installed && name === 'close' ? code.replace(closeOutput, legacyClose) : code;
      if (createHash('sha256').update(original).digest('hex') !== hash) drift(name);
    }
  }
  return found;
}

export function checkLoader(source) {
  inspect(source, true);
  new Script(source); // Parse without running any game or browser code.
}

export function linkLoader(source) {
  const { open, close } = inspect(source, false);
  const result = source.replace(open, () => openOutput)
    .replace(close, () => close.replace(legacyClose, closeOutput));
  checkLoader(result);
  return result;
}

if (process.argv[1] && existsSync(process.argv[1]) && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [mode, input, output, ...extra] = process.argv.slice(2);
  if (mode === '--check' && input && !output) {
    checkLoader(readFileSync(input, 'utf8'));
  } else if (mode === '--emit' && input && output && !extra.length) {
    // CMake moved the raw link result into generated/. A failed check leaves
    // the target absent, so an incremental build cannot accept a raw loader.
    const result = linkLoader(readFileSync(input, 'utf8'));
    writeFileSync(output, result, { flag: 'wx' });
  } else {
    throw new Error('Expected --emit linked.js output.js or --check output.js');
  }
}
