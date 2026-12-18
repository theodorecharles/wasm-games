// Static CE2 launcher. The browser owns the event loop and the original
// Crysis game DLL owns initialization, frame updates and shutdown.
#include <CryModuleDefs.h>
#define eCryModule eCryM_Launcher
#define _LAUNCHER
#include <platform.h>
#include <ISystem.h>
#include <IConsole.h>
#include <Cry_Camera.h>
#include <IGameStartup.h>
#include <IGame.h>
#include <IGameFramework.h>
#include <IPlayerProfiles.h>
#include <ILevelSystem.h>
#include <I3DEngine.h>
#include <IActorSystem.h>
#include <platform_impl.h>
#include <emscripten.h>
#include "display.hpp"
#include "locale.hpp"

extern "C" IGameStartup *CreateGameStartup();
static IGameStartup *game;
static SSystemInitParams params;

// The browser remains attached as CryAction changes campaign maps. The
// listener only publishes lifecycle events. Never perform a load or another
// engine call on the stack of an ILevelSystem callback.
static bool worldViewReady=false;
static string recoveryFile;
EM_JS(void, ce_level_event,(int event,const char *name),{
    Module['onLevel']?.(event,name?UTF8ToString(name):'');
});
static struct BrowserLevels final : ILevelSystemListener {
    void OnLevelNotFound(const char *name) override {ce_level_event(-1,name);}
    void OnLoadingStart(ILevelInfo *info) override {
        worldViewReady=false;
        recoveryFile.clear();
        ce_level_event(0,info?info->GetName():nullptr);
    }
    void OnLoadingComplete(ILevel *) override {ce_level_event(1,nullptr);}
    void OnLoadingError(ILevelInfo *info,const char *) override {
        ce_level_event(-2,info?info->GetName():nullptr);
    }
    void OnLoadingProgress(ILevelInfo *,int) override {}
} browserLevels;
static ILevelSystem *levels=nullptr;

// The installed Game folder can change between launches. CryAction must
// check the destination before resetting entities or dispatching EndLevel.
EM_JS(int, ce_check_level, (const char *name,int registered), {
    return Module['canLoadLevel'](name?UTF8ToString(name):'',!!registered)?1:0;
});
bool BrowserCanLoadLevel(const char *name) {
    const bool registered=name && *name && levels && levels->GetLevelInfo(name);
    return ce_check_level(name,registered)!=0;
}
EM_JS(void, ce_load_failed, (int lostWorld), {
    Module['onLoadFailed'](!!lostWorld);
});
void BrowserLoadFailed(bool lostWorld) { ce_load_failed(lostWorld); }

extern "C" EMSCRIPTEN_KEEPALIVE void ce_shutdown() {
    if (!game) return;
    if(levels)levels->RemoveListener(&browserLevels);
    levels=nullptr;
    IGameStartup *active=game;
    game=nullptr;
    active->Shutdown();
}
extern "C" EMSCRIPTEN_KEEPALIVE int ce_initialize() {
    if (game) return 0;
    if (!ce2::enableUtf8Text()) {
        fprintf(stderr,"Unable to enable UTF-8 text for CryEngine\n");
        return -5;
    }
    // Startup CVars are read long before +commands are dispatched. Canvas
    // dimensions and browser fullscreen are controlled separately.
    if(FILE *cfg=fopen("system.cfg","wb")) {
        fprintf(cfg,"r_Driver = DX9\nr_Fullscreen = 0\nr_Width = %u\nr_Height = %u\nr_HDRRendering = 2\nr_MotionBlur = 0\ns_MPEGCompression = 2\nr_DisplayInfo = 0\nr_PostProcessEffects = 1\nr_UseHWSkinning = 1\n",ce2::Width,ce2::Height);
        fclose(cfg);
    } else return -4;
    params.sLogFileName="Game.log";
    params.bDedicatedServer=false;
    params.bEditor=false;
    params.bPreview=false;
    params.bTestMode=false;
    params.bIsUIApplication=false;
    snprintf(params.szSystemCmdLine,sizeof(params.szSystemCmdLine),
             "Crysis -DX9 +r_Driver DX9 +r_Width %u +r_Height %u +r_Fullscreen 0",ce2::Width,ce2::Height);
    game=CreateGameStartup();
    if (!game) return -1;
    if (!static_cast<IGame*>(game->Init(params))) {
        ce_shutdown();
        return -2;
    }
    if (!params.pSystem || !params.pSystem->GetIRenderer()) {
        ce_shutdown();
        return -3;
    }
    auto client=params.pSystem->GetIGame();
    auto fw=client?client->GetIGameFramework():nullptr;
    levels=fw?fw->GetILevelSystem():nullptr;
    if(levels)levels->AddListener(&browserLevels);
    // Cover the original main menu, campaign, and direct save restores.
    if(auto console=params.pSystem->GetIConsole()){
        // WebGL has no vendor profile in AutoDetectSpec. Load the installed
        // High shader group before the level prepares its materials.
        if(auto c=console->GetCVar("sys_spec_Quality"))c->Set(3);
        if(auto c=console->GetCVar("q_ShaderWater"))c->Set(2);
        if(auto c=console->GetCVar("e_Clouds"))c->Set(1);
        if(auto c=console->GetCVar("r_DynTexMaxSize"))c->Set(96);
    }
    return 1;
}
static bool villageTest=false;
extern "C" EMSCRIPTEN_KEEPALIVE int ce_start_level(int village) {
    if(!game || !params.pSystem || !params.pSystem->GetIConsole())return 0;
    auto console=params.pSystem->GetIConsole();
    const char *vars[]={"r_UseHWSkinning","ca_SphericalSkinning","r_PostProcessEffects","r_HDRRendering","r_MotionBlur","r_displayInfo"};
    for(auto name:vars)if(auto c=console->GetCVar(name))fprintf(stderr,"Renderer %s=%d\n",name,c->GetIVal());
    villageTest=village!=0;
    if(villageTest){
        if(auto c=console->GetCVar("ai_IgnorePlayer"))c->ForceSet("1");
    }
    console->ExecuteString(villageTest?"map village":"map island");
    return 1;
}
// Optional local scene tests use the actual level, time-of-day splines
// and player. No changes are written to the player's campaign profile.
extern "C" EMSCRIPTEN_KEEPALIVE float ce_village_hour(float hour,int refresh) {
    if(!villageTest || !params.pSystem || !params.pSystem->GetI3DEngine())return -1.f;
    auto sky=params.pSystem->GetI3DEngine()->GetTimeOfDay();
    if(!sky)return -1.f;
    if(hour>=0.f && hour<24.f){
        // The default sky rate needs hundreds of frames to finish one
        // dome. During accelerated time complete one every four frames.
        static float normalRate=-1.f;
        auto console=params.pSystem->GetIConsole();
        if(auto rate=console->GetCVar("e_sky_update_rate")){
            if(refresh==2 && normalRate<0.f){
                normalRate=rate->GetFVal();
                rate->Set(25.f);
                fprintf(stderr,"Village sky rate %g -> %g\n",normalRate,rate->GetFVal());
            }else if(refresh!=2 && normalRate>=0.f){
                rate->Set(normalRate);
                normalRate=-1.f;
            }
        }
        sky->SetPaused(true);
        sky->SetTime(hour,refresh==1);
        if(refresh==1){
            auto engine=params.pSystem->GetI3DEngine();
            fprintf(stderr,"Village clouds %u, view distance %.0f m\n",engine->GetObjectsByType(eERType_Cloud),engine->GetMaxViewDistance());
            const char *names[]={"e_clouds","e_sky_type","e_sky_quality","e_sky_update_rate","e_shadows","e_shadows_max_texture_size","r_DynTexMaxSize","r_sunshafts","q_ShaderSky","q_ShaderVegetation","q_ShaderWater","q_ShaderGeneral","e_gsm_cache"};
            for(auto name:names)if(auto c=console->GetCVar(name))fprintf(stderr,"Village %s=%g\n",name,c->GetFVal());
        }
    }
    return sky->GetTime();
}
extern "C" EMSCRIPTEN_KEEPALIVE int ce_village_position(float x,float y,float z) {
    if(!villageTest || !game || !params.pSystem || !params.pSystem->GetIGame())return 0;
    auto framework=params.pSystem->GetIGame()->GetIGameFramework();
    auto actor=framework?framework->GetClientActor():nullptr;
    if(!actor || !actor->GetEntity() || actor->GetHealth()<=0)return 0;
    if(auto c=params.pSystem->GetIConsole()->GetCVar("ai_IgnorePlayer")){
        c->ForceSet("1");
        fprintf(stderr,"Village scenery mode: ignore player %d\n",c->GetIVal());
    }
    actor->GetEntity()->SetPos(Vec3(x,y,z));
    return 1;
}
// Preserve the actual last successful save or restore for this playthrough.
// Filenames in LoadGame may have a profile prefix. SaveGame receives the
// short name. Compare both forms against the profile's own descriptions.
static const char manualPrefix[]="MenuSave-";
enum class BrowserSlot { Manual, Named, Checkpoint, Recovery };

EM_JS(void, ce_auto_save_event, (int success), {
    Module['checkpointWritten']?.(!!success);
});
void BrowserSlotFinished(const char *path,int reason,bool success) {
    if(success && path){
        const char *leaf=path;
        for(const char *it=path;*it;++it)if(*it=='/' || *it=='\\')leaf=it+1;
        recoveryFile=leaf;
    }
    if(!villageTest && (reason==eSGR_LevelStart || reason==eSGR_FlowGraph))
        ce_auto_save_event(success);
}

static IGameFramework *activeFramework(){
    if(!game || !params.pSystem || !params.pSystem->GetIGame())return nullptr;
    return params.pSystem->GetIGame()->GetIGameFramework();
}
static IPlayerProfile *activeProfile(IGameFramework *framework) {
    auto profiles=framework?framework->GetIPlayerProfileManager():nullptr;
    auto user=profiles?profiles->GetCurrentUser():nullptr;
    return user?profiles->GetCurrentProfile(user):nullptr;
}
static bool validSlot(const char *name) {
    return name && *name && strlen(name)<=220 && !strpbrk(name,"/\\:") && !strstr(name,"..");
}

static int profileSlot(BrowserSlot choice,bool load,const char *requested=nullptr) {
    auto fw=activeFramework();
    auto profile=activeProfile(fw);
    if(!profile)return 0;
    const char *current=fw->GetLevelName();
    const bool playing=current && *current && fw->GetClientActor();
    string file;
    bool sameLevel=false;
    time_t newest=0;
    {
        ISaveGameEnumeratorPtr saves=profile->CreateSaveGameEnumerator();
        if(!saves)return 0;
        ISaveGameEnumerator::SGameDescription desc;
        for(int i=0;i<saves->GetCount();++i){
            if(!saves->GetDescription(i,desc) || !validSlot(desc.name) || !desc.humanName ||
               !desc.metaData.levelName || !*desc.metaData.levelName)continue;
            const bool same=playing && !stricmp(current,desc.metaData.levelName);
            const bool manual=!stricmp(desc.humanName,"Browser") || !stricmp(desc.name,"Browser.CRYSISJMSF");
            const bool named=!strnicmp(desc.humanName,manualPrefix,sizeof(manualPrefix)-1);
            bool exact=false;
            switch(choice){
                case BrowserSlot::Manual:
                    if(!manual)continue;
                    exact=true;
                    break;
                case BrowserSlot::Named:
                    if(!requested || strcmp(desc.name,requested))continue;
                    exact=true;
                    break;
                case BrowserSlot::Checkpoint:
                    if(manual || named)continue;
                    break;
                case BrowserSlot::Recovery:
                    // A death must never send a player to another mission.
                    if(!same)continue;
                    exact=!stricmp(desc.name,recoveryFile.c_str()) ||
                        !stricmp((string(desc.humanName)+".CRYSISJMSF").c_str(),recoveryFile.c_str());
                    break;
            }
            if(!load)return 1;
            if(!exact && !file.empty() && desc.metaData.saveTime<=newest)continue;
            file=desc.name;
            sameLevel=same;
            newest=desc.metaData.saveTime;
            if(exact)break;
        }
    }
    // Leave the enumerator's scope before the serializer can change maps.
    // A true second argument requires a quick load and rejects a different
    // level. A full load lets CryAction create the saved level's context.
    if(file.empty())return 0;
    fprintf(stderr,"Restoring %s %s at %lld\n",choice==BrowserSlot::Checkpoint?"checkpoint":"save",file.c_str(),(long long)newest);
    return fw->LoadGame(file.c_str(),sameLevel,true);
}
extern "C" EMSCRIPTEN_KEEPALIVE int ce_manual_slot(int load) {
    if(load)return profileSlot(BrowserSlot::Manual,true);
    auto fw=activeFramework();
    return fw && fw->CanSave() && fw->SaveGame("Browser.CRYSISJMSF",true,true);
}
extern "C" EMSCRIPTEN_KEEPALIVE int ce_menu_slot(const char *value,int load) {
    if(villageTest || !validSlot(value))return 0;
    auto fw=activeFramework();
    auto profile=activeProfile(fw);
    if(!profile || !fw->GetClientActor())return 0;
    if(load)return profileSlot(BrowserSlot::Named,true,value);
    if(!fw->CanSave() || strlen(value)>48)return 0;
    for(auto p=value;*p;++p){
        if(!((*p>='a'&&*p<='z') || (*p>='A'&&*p<='Z') || (*p>='0'&&*p<='9') ||
             *p=='_' || *p=='-'))return 0;
    }
    string selected=manualPrefix;
    selected+=value;
    {
        ISaveGameEnumeratorPtr saves=profile->CreateSaveGameEnumerator();
        if(!saves)return 0;
        ISaveGameEnumerator::SGameDescription desc;
        for(int i=0;i<saves->GetCount();++i){
            if(saves->GetDescription(i,desc) && desc.humanName && !stricmp(desc.humanName,selected.c_str())){
                selected=desc.humanName; // Preserve the original case on IDBFS.
                break;
            }
        }
    }
    selected+=".CRYSISJMSF";
    return fw->SaveGame(selected.c_str(),true,true,eSGR_QuickSave,true);
}
extern "C" EMSCRIPTEN_KEEPALIVE int ce_checkpoint(int load){return profileSlot(BrowserSlot::Checkpoint,load!=0);}
extern "C" EMSCRIPTEN_KEEPALIVE int ce_latest_save(){return profileSlot(BrowserSlot::Recovery,true);}
extern "C" EMSCRIPTEN_KEEPALIVE int ce_pause(int pause){
    if(!game || !params.pSystem || !params.pSystem->GetIGame())return -1;
    auto framework=params.pSystem->GetIGame()->GetIGameFramework();
    if(!framework)return -1;
    framework->PauseGame(pause!=0,true);
    return framework->IsGamePaused()?1:0;
}
extern "C" EMSCRIPTEN_KEEPALIVE void ce_subtitles(int enabled,int diagnostics){
    if(!game || !params.pSystem || !params.pSystem->GetIConsole())return;
    auto console=params.pSystem->GetIConsole();
    // CHUD chooses the original subtitle timeline whenever the movie player
    // is available. Retain the engine's wrapped text layout as its fallback.
    if(auto c=console->GetCVar("hud_subtitlesHeight"))c->Set(15);
    if(auto c=console->GetCVar("hud_subtitles"))c->Set(enabled?1:0);
    if(auto c=console->GetCVar("hud_subtitlesDebug"))c->Set(diagnostics?1:0);
}
extern "C" EMSCRIPTEN_KEEPALIVE void ce_display(int enabled){
    if(!game || !params.pSystem || !params.pSystem->GetIConsole())return;
    if(auto c=params.pSystem->GetIConsole()->GetCVar("r_displayInfo"))c->Set(enabled?1:0);
}
// A load can finish before CViewSystem has attached the new camera.
void BrowserWorldViewUpdated() { worldViewReady=true; }
extern "C" EMSCRIPTEN_KEEPALIVE void ce_wait_for_view(){worldViewReady=false;}
extern "C" EMSCRIPTEN_KEEPALIVE const float *ce_camera(){
    static float values[6];
    if(!worldViewReady || !game || !params.pSystem)return nullptr;
    const auto &cam=params.pSystem->GetViewCamera();
    const auto p=cam.GetPosition(),d=cam.GetViewdir();
    values[0]=p.x;values[1]=p.y;values[2]=p.z;values[3]=d.x;values[4]=d.y;values[5]=d.z;
    return values;
}
extern "C" EMSCRIPTEN_KEEPALIVE int ce_update(int focused) {
    if(!game)return 0;
    auto rc=game->Update(focused!=0,0);
    return rc;
}
