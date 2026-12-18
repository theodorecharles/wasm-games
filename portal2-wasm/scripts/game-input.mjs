// Resolve loose GAME files in the same precedence as the local archive
// fixture. Return relative names to the browser, never a path to a profile.
import {lstatSync,readFileSync,realpathSync,readdirSync} from 'node:fs';
import {join,relative} from 'node:path';
import {gameInputPattern,introScripts,laterScripts,secondMapScript,soundCache,displayInputs,surfaceFiles} from '../native/runtime-modules.mjs';
const mounts=['update','portal2_dlc2','portal2_dlc1','portal2'];
export function gameInputs(root,{second=false,campaign=false}={}) {
  root=realpathSync(root);
  const files=new Map();
  function resolve(path,script=false) {
    if(script?(!introScripts.includes(path) && !(campaign && laterScripts.includes(path)) && path!==secondMapScript):!gameInputPattern.test(path))
      throw Error('Unexpected game input '+path);
    if(files.has(path)) return files.get(path);
    for(const mount of mounts) {
      const file=join(root,mount,path);
      const info=lstatSync(file,{throwIfNoEntry:false});
      if(!info) continue;
      if(!info.isFile() || !info.size || info.size>4194304 || realpathSync(file)!==file)
        throw Error('Invalid local input '+path);
      files.set(path,file);
      return file;
    }
    throw Error('Missing local input '+path);
  }
  const manifest=readFileSync(resolve('scripts/game_sounds_manifest.txt'),'utf8');
  for(const [,path] of manifest.matchAll(/^\s*"precache_file"\s*"([^"]+)"/gmi))
    resolve(path.toLowerCase());
  const ambience=readFileSync(resolve('scripts/soundscapes_manifest.txt'),'utf8');
  for(const [,path] of ambience.matchAll(/^\s*"file"\s*"([^"]+)"/gmi))
    resolve(path.toLowerCase());
  resolve('scripts/surfaceproperties_manifest.txt');
  // The portal device model ships in the archive, but the files linking
  // it to the first-person view are loose files in the installed game.
  for(const name of ['weapon_manifest','weapon_portalgun','dsp_presets','soundmixers','sound_operator_stacks','global_actors',
    'actbusy','actremap','propdata','decals_subrect','vgui_screens','gameuianimations',
    'hudanimations','hudanimations_manifest','hud_textures','instructor_lessons','instructor_texturemanifest',
    'instructor_textures','mod_lessons','mod_textures','newbindings','signifier_textures','titles',
    'chapterbackgrounds','radialmenu','radialmenuplaytest','radialmenutaunt']) resolve('scripts/'+name+'.txt');
  resolve('scripts/vscripts/transitions/sp_lightboard_icons.txt');
  resolve('scripts/vscripts/transitions/lightboard_startup_sequences.txt');
  resolve('scripts/vscripts/coop/coop_lightboard_icons.txt');
  resolve('scenes/scenes.image');
  for(const script of introScripts) resolve(script,true);
  if(second) resolve(secondMapScript,true);
  if(campaign) for(const path of laterScripts) resolve(path,true);
  const cache=join(root,soundCache);
  const info=lstatSync(cache);
  if(!info.isFile() || !info.size || info.size>4194304 || realpathSync(cache)!==cache)
    throw Error('Invalid sound cache');
  files.set(soundCache,cache);
  return [...files].map(([path,file])=>({path,file}));
}

// Ordered input contract shared by the test driver and the local player.
// Only the metadata is serialized. The browser opens the installed files.
export function campaignInputs(root,paths,maps=['sp_a1_intro1.bsp'],{campaign=false}={}) {
  const game=realpathSync(root);
  if(!Array.isArray(paths) || !paths.length || paths.length>512 || new Set(paths).size!==paths.length ||
     paths.some(p=>!(/^(portal2(_dlc[12])?|update)\/pak01_(dir|[0-9]{3})\.vpk$/.test(p))))
    throw Error('Unexpected archive list');
  if(!Array.isArray(maps) || !maps.length || maps.length>63 || new Set(maps).size!==maps.length ||
     maps.some(p=>!/^sp_[a-z0-9_]+\.bsp$/.test(p))) throw Error('Unexpected map list');
  const script='scripts/vscripts/transitions/sp_transition_list.nut';
  const shaders=['fxc','psh','vsh'].flatMap(dir=>
    readdirSync(join(game,'platform/shaders',dir)).sort().filter(name=>/^[a-z0-9_]+\.vcs$/.test(name))
      .map(name=>'platform/shaders/'+dir+'/'+name));
  const extra=gameInputs(game,{second:maps.includes('sp_a1_intro2.bsp'),campaign});
  const gamePaths=extra.map(row=>row.path);
  const files=['portal2/'+script,'update/'+script,'platform/resource/linux_fonts/DejaVuSans.ttf',
    ...surfaceFiles.map(name=>'portal2/scripts/'+name),...displayInputs,
    ...extra.map(row=>relative(game,row.file)),...shaders,...paths,...maps.map(name=>'portal2/maps/'+name)
  ].map(name=>{
    if(!/^(?:[a-z0-9_]+\/)+[a-zA-Z0-9_]+\.[a-z]+$/.test(name)) throw Error('Unexpected owner path '+name);
    const path=join(game,name);
    const info=lstatSync(path);
    if(!info.isFile() || !info.size || info.size>=0x80000000 || realpathSync(path)!==path)
      throw Error('Invalid campaign file '+name);
    return [name,info.size];
  });
  return {files,shaders,gamePaths,paths};
}
