// Native single player front end. Keep all screen setup and input handling
// inside CFlashMenuObject. Only browser-level pause and navigation are external.
#include "Menus/FlashMenuScreen.h"

// The menu's loadMovie("img://<slot>.thumbnail") resolves through the same
// handler as the PC game. Its ISaveGameEnumerator looks up the slot on the
// current profile. Keep one scratch image until JS copies it from Wasm.
extern "C" EMSCRIPTEN_KEEPALIVE const unsigned char *ce_menu_thumbnail(const char *name) {
    auto menu=CFlashMenuObject::GetFlashMenuObject();
    if(!menu || !name || strpbrk(name,"/\\:") || strstr(name,".."))return nullptr;
    constexpr const char ext[]=".CRYSISJMSF";
    const size_t len=strlen(name);
    if(len<sizeof(ext) || len>220 || stricmp(name+len-(sizeof(ext)-1),ext))return nullptr;
    string path=name;
    path+=".thumbnail";
    IFlashLoadMovieImage *image=menu->LoadMovie(path.c_str());
    if(!image)return nullptr;
    static std::vector<unsigned char> rgb;
    const unsigned char *result=nullptr;
    const int w=image->GetWidth(),h=image->GetHeight(),pitch=image->GetPitch();
    const int depth=image->GetFormat()==IFlashLoadMovieImage::eFmt_RGB_888?3:
                    image->GetFormat()==IFlashLoadMovieImage::eFmt_ARGB_8888?4:0;
    if(depth && w>0 && w<=512 && h>0 && h<=288 && pitch==w*depth && image->GetPtr()){
        // The game has already converted BGR(A) and oriented the image.
        // Emit two little-endian dimensions followed by opaque RGB pixels.
        rgb.resize(4+3*w*h);
        rgb[0]=w;rgb[1]=w>>8;rgb[2]=h;rgb[3]=h>>8;
        auto src=static_cast<const unsigned char*>(image->GetPtr());
        for(int i=0;i<w*h;i++)memcpy(rgb.data()+4+3*i,src+depth*i,3);
        result=rgb.data();
    }
    image->Release();
    return result;
}

extern "C" EMSCRIPTEN_KEEPALIVE const char *ce_movie_label(const char *key) {
    if(!key || key[0]!='@' || !gEnv || !gEnv->pSystem)return nullptr;
    auto localization=gEnv->pSystem->GetLocalizationManager();
    wstring text;
    if(!localization || !localization->LocalizeLabel(key,text) || text.empty())return nullptr;
    static char buffer[8192];
    const size_t n=wcstombs(buffer,text.c_str(),sizeof(buffer)-1);
    if(n==size_t(-1))return nullptr;
    buffer[n]=0;
    return buffer;
}

extern "C" EMSCRIPTEN_KEEPALIVE void ce_menu_pointer(int x,int y,int event) {
    auto menu=CFlashMenuObject::GetFlashMenuObject();
    if(!menu || event<0 || event>3)return;
    menu->OnHardwareMouseEvent(x,y,static_cast<EHARDWAREMOUSEEVENT>(event));
}

// These actions can replace the world or unload the caller's Flash timeline.
// Only run them on a worker message between engine frames, after the original
// confirmation dialog has dispatched its command and returned to the player.
extern "C" EMSCRIPTEN_KEEPALIVE int ce_menu_navigate(int restart) {
    auto menu=CFlashMenuObject::GetFlashMenuObject();
    auto fw=g_pGame?g_pGame->GetIGameFramework():nullptr;
    if(!fw || !menu || gEnv->bMultiplayer || !fw->GetClientActor())return 0;
    auto screen=menu->GetMenuScreen(CFlashMenuObject::MENUSCREEN_FRONTENDINGAME);
    if(!screen || !screen->IsLoaded())return 0;
    if(restart){
        // CGame verifies the profile's level-start save and sets m_bReload.
        // CheckReloadLevel consumes that request at the END of the next update.
        // Keep the current world and menu if that save does not exist.
        string file=g_pGame->InitMapReloading();
        if(file.empty())return 0;
        *menu->GetLastInGameSave()=file;
        menu->DestroyIngameMenu();
    }else{
        menu->HandleFSCommand("Return","");
    }
    fw->PauseGame(false,true);
    return 1;
}

// Also follow transitions initiated by the engine, e.g. the campaign ending
// and OnLoadingError. A missing actor alone is normal during a map change.
extern "C" EMSCRIPTEN_KEEPALIVE int ce_front_status() {
    auto menu=CFlashMenuObject::GetFlashMenuObject();
    if(!menu || !menu->IsOnScreen(CFlashMenuObject::MENUSCREEN_FRONTENDSTART))return 0;
    auto screen=menu->GetMenuScreen(CFlashMenuObject::MENUSCREEN_FRONTENDSTART);
    return screen && screen->IsLoaded()?1:-1;
}

extern "C" EMSCRIPTEN_KEEPALIVE int ce_menu_key(int inGame,int key) {
    auto menu=CFlashMenuObject::GetFlashMenuObject();
    if(!menu)return 0;
    auto screen=menu->GetMenuScreen(inGame?CFlashMenuObject::MENUSCREEN_FRONTENDINGAME:
                                         CFlashMenuObject::MENUSCREEN_FRONTENDSTART);
    if(!screen || !screen->IsLoaded())return 0;
    const char *method=key==27?"onBack":key==9?"onTab":key==13?"onOk":nullptr;
    return method && screen->IsAvailable(method) && screen->Invoke(method);
}

extern "C" EMSCRIPTEN_KEEPALIVE int ce_menu_subtitles() {
    auto c=gEnv && gEnv->pConsole?gEnv->pConsole->GetCVar("hud_subtitles"):nullptr;
    return c?int(c->GetIVal()!=0):-1;
}

extern "C" EMSCRIPTEN_KEEPALIVE int ce_menu_screen(int op,float seconds) {
    auto menu=CFlashMenuObject::GetFlashMenuObject();
    if(!menu)return 0;
    using M=CFlashMenuObject;
    // Pause the simulation via the framework while ticking the retail menu
    // separately. This keeps the mission clock and save countdown frozen.
    if(op==1)menu->InitIngameMenu();
    if(op==2){menu->DestroyIngameMenu();return 1;}
    if(op==3){menu->StopVideo();return 1;}
    if(op==4){
        if(!menu->IsOnScreen(M::MENUSCREEN_FRONTENDSTART))return 0;
        menu->HandleFSCommand("StartSingleplayerGame","Normal");
        return 1;
    }
    if(op==5){
        auto framework=g_pGame?g_pGame->GetIGameFramework():nullptr;
        return framework && framework->GetClientActor()?1:0;
    }
    if(op==6)return menu->WaitingForStart();
    if(op==8){
        // The serializer has already torn down the old game context. Only
        // return here between updates, never from a serialization callback.
        menu->ShowMainMenu();
        return 1;
    }
    if(op==7){
        if(!menu->WaitingForStart())return 0;
        // Consume the user's release in the menu. It must not also become a
        // movement or mouse action on the first playable frame.
        SInputEvent release;
        release.deviceId=eDI_Keyboard;
        release.keyId=eKI_Enter;
        release.keyName="enter";
        release.state=eIS_Released;
        release.value=0.f;
        menu->OnInputEvent(release);
        return !menu->WaitingForStart();
    }
    auto screen=menu->GetMenuScreen(M::MENUSCREEN_FRONTENDINGAME);
    if(!screen || !screen->IsLoaded())return 0;
    if(op==1)screen->CheckedInvoke("setServerConnected",g_pGame->GetGameRules()!=nullptr);
    if(op==0){
        auto player=screen->GetFlashPlayer();
        player->Advance(seconds);
        player->Render();
    }
    return 1;
}
