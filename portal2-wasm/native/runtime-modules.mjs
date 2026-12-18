// The load order also determines constructor order. Keep the browser, the
// strict link, and the interface checks on the same list of actual modules.
export const modules=Object.freeze({
  filesystem_stdio:'VFileSystem017',
  datacache:'VDataCache003',
  inputsystem:'InputSystemVersion001',
  studiorender:'VStudioRender026',
  shaderapidx9:'ShaderDeviceMgr001',
  materialsystem:'VMaterialSystem080',
  stdshader_dbg:'ShaderDLL004',
  stdshader_dx9:'ShaderDLL004',
  scenefilecache:'SceneFileCache002',
  soundemittersystem:'VSoundEmitter003',
  vscript:'VScriptManager009',
  vphysics:'VPhysics031',
  vgui2:'VGUI_ivgui008',
  vguimatsurface:'VGUI_Surface031',
  matchmaking:'MATCHFRAMEWORK_001',
  engine:'VENGINE_LAUNCHER_API_VERSION004',
  client:'VClient016',
  server:'ServerGameDLL005'
});
export const displayInputs=Object.freeze(['portal2/cfg/model_substitution.txt','portal2/gameinfo.txt',
  'platform/resource/vgui_english.txt','portal2/resource/portal2_english.txt','portal2/resource/basemodui_english.txt',
  'portal2/steam.inf']);
// Additional local file-picker inputs for a complete host startup.
export const gameInputPattern=/^(?:scripts\/[a-z0-9_]+\.txt|scenes\/scenes\.image|scripts\/vscripts\/(?:transitions\/(?:sp_lightboard_icons|lightboard_startup_sequences)|coop\/coop_lightboard_icons)\.txt)$/;
export const soundCache='portal2_dlc2/maps/soundcache/_master.cache';
// Opening map entity scripts and direct DoIncludeScript dependencies.
// The transition list already has separate base and update fixtures.
export const secondMapScript='scripts/vscripts/debug_scripts/noclip_door_open_sensor.nut';
export const introScripts=Object.freeze(['animations/stacked_container_control',
  'videos/video_splitter','transitions/sp_elevator_motifs','choreo/glados','choreo/dlc2_vo',
  ...['','_manual','_manual_act3','_manual_cave','_manual_act4'].map(s=>'choreo/glados_scenetable_include'+s)
].map(name=>'scripts/vscripts/'+name+'.nut'));
// Additional entity scripts referenced by the remaining single-player BSPs.
export const laterScripts=Object.freeze([
  'choreo/glados_camera','choreo/sphere_choreo_include',
  ...['elevator','factory','flashlight_tour','jailbreak'].map(id=>'choreo/sphere_'+id+'_choreo'),
  'choreo/turret_factory_working','choreo/turret_grinder_dialog',
  'choreo/turret_scanner_screens','choreo/turret_vo_manager',
  'door_close_sensor/puzzle_completion_door_logic','laser_target/musical_laser_catcher',
  'panels/ceiling_seal_in','sabotage_glados/maintenance_pit'
].map(name=>'scripts/vscripts/'+name+'.nut'));
export const surfaceFiles=Object.freeze(['surfaceproperties.txt','surfaceproperties_portal.txt','surfaceproperties_portal2.txt']);
export const names=Object.freeze(Object.keys(modules));
