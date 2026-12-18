// Included by engine/sys_dll2.cpp after the engine and mod definitions.
#include "browser-host.h"
#include "host.h"
#include "SDL.h"
#include "view_shared.h"
#include "host_saverestore.h"
#include "demo.h"
extern ConVar save_disable;
extern ConVar map_wants_save_disable;
#include "scenefilecache/iscenefilecache.h"

extern void BrowserFocusEvent(bool active);
extern int BrowserAudioRead(unsigned char *output,int frames);

class BrowserHost final : public IBrowserHost {
    bool running=false;
    // Playback is confined to the file staged by the local test harness.
    bool replay=false;
    bool replayActive=false;
    int replayLast=-1;
    int firstFrame=0;
    int held=0;
    char lastMap[MAX_PATH]={};
    int centerX=320,centerY=180;
    struct Key {ButtonCode_t code; const char *binding; SDL_Scancode scan; int mouse;};
    // Browser actions are closed over this list. No page-supplied commands.
    static const Key *Bindings() {
        static const Key keys[]={
            {KEY_W,"+forward",SDL_SCANCODE_W,0}, {KEY_S,"+back",SDL_SCANCODE_S,0},
            {KEY_A,"+moveleft",SDL_SCANCODE_A,0}, {KEY_D,"+moveright",SDL_SCANCODE_D,0},
            {KEY_SPACE,"+jump",SDL_SCANCODE_SPACE,0}, {KEY_LCONTROL,"+duck",SDL_SCANCODE_LCTRL,0},
            {KEY_E,"+use",SDL_SCANCODE_E,0}, {MOUSE_LEFT,"+attack",SDL_SCANCODE_UNKNOWN,SDL_BUTTON_LEFT},
            {MOUSE_RIGHT,"+attack2",SDL_SCANCODE_UNKNOWN,SDL_BUTTON_RIGHT},
            {MOUSE_MIDDLE,"+zoom",SDL_SCANCODE_UNKNOWN,SDL_BUTTON_MIDDLE}
        };
        return keys;
    }
    static const int keyCount=10;
public:
    bool CheckServices() override {
        if(!browserMod || !g_pIfaceMatchFramework ||
           !g_pIfaceMatchFramework->GetMatchTitle() || !g_pIfaceMatchFramework->GetEventsSubscription()) return false;
        auto *sounds=static_cast<ISoundEmitterSystemBase *>(g_AppSystemFactory(SOUNDEMITTERSYSTEM_INTERFACE_VERSION,nullptr));
        auto *scenes=static_cast<ISceneFileCache *>(g_AppSystemFactory(SCENE_FILE_CACHE_INTERFACE_VERSION,nullptr));
        if(!sounds || !scenes) return false;

        // Check the actual script referenced by a choreographed scene in the
        // opening map, including the link from scene data to a sound name.
        const char *path="scenes/npc/sphere03/openingnavigate04.vcd";
        SceneCachedData_t data={};
        if(!scenes->GetSceneCachedData(path,&data) || data.numSounds<1 || data.msecs<1) return false;
        const char *cue=scenes->GetSceneString(scenes->GetSceneCachedSound(data.sceneId,0));
        if(!cue) return false;
        int index=sounds->GetSoundIndex(cue);
        Msg("Game audio catalog %d sounds, scene %u ms, cue %s, index %d\n",
            sounds->GetSoundCount(),data.msecs,cue,index);
        return !Q_stricmp(cue,"sphere03.OpeningNavigate04") && sounds->IsValidIndex(index)
            && !Q_stricmp(sounds->GetSoundName(index),cue);
    }

    bool Load() override {
        if(running || !browserMod) return false;
        eng->SetQuitting(IEngine::QUIT_NOTQUITTING);
        Msg("Starting browser game host\n");
        if(!eng->Load(false,host_parms.basedir)) return false;
        toolframework->ServerInit(g_ServerFactory);
        running=true;
        firstFrame=host_framecount;
        int w=0,h=0;
        materials->GetBackBufferDimensions(w,h);
        centerX=w/2;
        centerY=h/2;
        lastMap[0]=0;
        held=0;
        for(int i=0;i<keyCount;i++) {
            const Key &key=Bindings()[i];
            if(!Key_BindingForKey(key.code) || !*Key_BindingForKey(key.code)) Key_SetBinding(key.code,key.binding);
        }
        BrowserFocusEvent(true);
        printf("Game host loaded\n");
        return true;
    }
    int Frame() override {
        if(!running || eng->GetQuitting()!=IEngine::QUIT_NOTQUITTING) return -1;
        s_EngineAPI.PumpMessages();
        eng->Frame();
        return host_framecount-firstFrame;
    }
    bool Begin(int mode) override {
        if(!running || !game->IsActiveApp()) return false;
        replay=false;
        replayActive=false;
        replayLast=-1;
        if(mode==3) {
            if(!g_pFileSystem || !g_pFileSystem->FileExists("browser_replay.dem","GAME")) return false;
            replay=true;
            Cbuf_AddText(Cbuf_GetCurrentPlayer(),"playdemo browser_replay.dem");
        } else if(mode==2) {
            if(!saverestore || !saverestore->SaveFileExists("browser")) return false;
            Cbuf_AddText(Cbuf_GetCurrentPlayer(),"load browser");
        } else if(mode==0 || mode==1) {
            const char *name=mode==0?"sp_a1_intro1":"sp_a1_intro2";
            printf("Starting map %s\n",name);
            s_EngineAPI.SetMap(name);
        } else return false;
        return true;
    }
    int Save() override {
        if(!running || replay || !saverestore || !GetBaseLocalClient().IsActive()) return -1;
        if(map_wants_save_disable.GetBool() || save_disable.GetBool()) return 0;
        if(saverestore->IsSaveInProgress() || !saverestore->IsValidSave()) return -2;
        char output[MAX_PATH]={},comment[128]={};
        if(!saverestore->SaveGame("browser",false,output,sizeof(output),comment,sizeof(comment))) return -3;
        saverestore->FinishAsyncSave();
        printf("Native game saved %s\n",output);
        return saverestore->SaveFileExists("browser") ? 1 : -4;
    }
    int IntroTick() override {
        if(!running) return -1;
        if(replay && (!demoplayer || !demoplayer->IsPlayingBack())) {
            if(!replayActive) return -1;
            printf("Campaign replay stopped at %d\n",replayLast);
            return -2;
        }
        if(!GetBaseLocalClient().IsActive()) return -1;
        const char *level=GetBaseLocalClient().m_szLevelNameShort;
        if(!level || Q_strnicmp(level,"sp_",3)) return -1;
        if(Q_stricmp(lastMap,level)) {
            Q_strncpy(lastMap,level,sizeof(lastMap));
            printf("Campaign active map %s\n",lastMap);
        }
        if(replay) {
            replayActive=true;
            replayLast=demoplayer->GetPlaybackTick();
            return replayLast;
        }
        return GetBaseLocalClient().GetClientTickCount();
    }
    int ReadAudio(unsigned char *output,int frames) override {
        return running ? BrowserAudioRead(output,frames) : -1;
    }
    bool Controls(int buttons,int dx,int dy) override {
        if(!running || buttons<0 || buttons>=(1<<keyCount) ||
            dx < -4096 || dx > 4096 || dy < -4096 || dy > 4096) return false;
        for(int i=0;i<keyCount;i++) {
            const int mask=1<<i;
            if(!((buttons^held)&mask)) continue;
            const bool down=(buttons&mask)!=0;
            const Key &key=Bindings()[i];
            SDL_Event e={};
            if(key.mouse) {
                e.type=down?SDL_MOUSEBUTTONDOWN:SDL_MOUSEBUTTONUP;
                e.button.button=key.mouse;
                e.button.state=down?SDL_PRESSED:SDL_RELEASED;
                e.button.x=centerX;
                e.button.y=centerY;
            } else {
                e.type=down?SDL_KEYDOWN:SDL_KEYUP;
                e.key.state=down?SDL_PRESSED:SDL_RELEASED;
                e.key.keysym.scancode=key.scan;
                e.key.keysym.sym=SDL_GetKeyFromScancode(key.scan);
            }
            if(SDL_PushEvent(&e)!=1) return false;
            held^=mask;
        }
        if(dx || dy) {
            SDL_Event e={};
            e.type=SDL_MOUSEMOTION;
            e.motion.x=centerX+1;
            e.motion.y=centerY+1;
            e.motion.xrel=dx;
            e.motion.yrel=dy;
            if(SDL_PushEvent(&e)!=1) return false;
        }
        return true;
    }
    bool View(float *pose) override {
        if(!running || !g_ClientDLL || !GetBaseLocalClient().IsActive()) return false;
        CViewSetup view;
        if(!g_ClientDLL->GetPlayerView(view)) return false;
        for(int i=0;i<3;i++) {
            pose[i]=view.origin[i];
            pose[3+i]=view.angles[i];
        }
        return true;
    }
    void Unload() override {
        if(!running) return;
        eng->Unload();
        toolframework->ServerShutdown();
        SV_ShutdownGameDLL();
        running=false;
        printf("Game host unloaded\n");
    }
};
EXPOSE_SINGLE_INTERFACE(BrowserHost, IBrowserHost, BROWSER_HOST_VERSION);
