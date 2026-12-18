// Supplemental UI state for the browser pause menu, recovery and fallback
// text. The original timeline movies render via the IFlashPlayer adapter.
#include <emscripten.h>
#include <IViewSystem.h>
#include <Cry_Camera.h>
#include "Player.h"
#include "NanoSuit.h"
#include "recovery.hpp"
#include "browser-menu.inl"

namespace {
static_assert(sizeof(wchar_t)==4,"Expected the Emscripten wide-string ABI");
BrowserRecovery recovery;

// Let CHUD distinguish a tap of Back from holding it for objectives. Open
// the same pause screen as Esc once the native input stack has unwound.
EM_JS(void,browser_controller_pause,(),{Module['padPause']?.();});

EM_JS(int, browser_has_movies, (), {return Module['movies']?.hud?1:0;});

// CHUD resolves the active locale and the player's key names before
// passing a message to Flash. Keep that processing and its game-time timer.
EM_JS(void, browser_overlay, (const char *label,const wchar_t *message,int x,int y,float r,float g,float b), {
    let text='';
    if(message)for(let i=0;i<1024;++i){
        const c=HEAPU32[(message>>>2)+i];
        if(!c)break;
        if(c<=0x10ffff)text+=String.fromCodePoint(c);
    }
    Module['hudHint']=text?{id:UTF8ToString(label),text,x,y,r,g,b}:null;
});
EM_JS(void, browser_hud, (int visible,int canSave,int hp,int hpMax,int energy,float submerged,
                          const char *id,const wchar_t *text,int length,float distance,float bearing), {
    let objective='';
    for(let i=0;i<length && i<512;++i){
        const c=HEAPU32[(text>>>2)+i];
        if(c && c<=0x10ffff)objective+=String.fromCodePoint(c);
    }
    Module['hudSnapshot']={visible:!!visible,canSave:!!canSave,hp,hpMax,energy,submerged,
        objectiveId:UTF8ToString(id),objective,distance,bearing,hint:visible?Module['hudHint']||null:null};
});
}

bool BrowserHasHudMovies(){return browser_has_movies()!=0;}

void BrowserHudOverlay(const char *label,const wchar_t *message,int x,int y,float r,float g,float b) {
    browser_overlay(label,message,x,y,r,g,b);
}

extern "C" EMSCRIPTEN_KEEPALIVE void ce_reset_recovery() {
    recovery.reset();
}

extern "C" EMSCRIPTEN_KEEPALIVE int ce_recovery_tick() {
    auto framework=g_pGame?g_pGame->GetIGameFramework():nullptr;
    auto actor=framework?framework->GetClientActor():nullptr;
    if(!actor || !actor->IsPlayer() || gEnv->bMultiplayer ||
       actor->GetMaxHealth()<=0 || (actor->GetHealth()<=0 && actor->IsGod())) {
        recovery.reset();
        return -1;
    }
    return recovery.tick(gEnv->pTimer->GetFrameStartTime().GetSeconds(),actor->GetHealth());
}

// The Linux client has no platform hardware mouse. Deliver browser cursor
// positions through the existing HUD path only when this modal owns input.
extern "C" EMSCRIPTEN_KEEPALIVE int ce_hud_back() {
    auto hud=g_pGame?g_pGame->GetHUD():nullptr;
    return hud && hud->GetModalHUD() && hud->ReturnFromLastModalScreen();
}

extern "C" EMSCRIPTEN_KEEPALIVE int ce_hud_cursor(int x,int y,int event) {
    auto hud=g_pGame?g_pGame->GetHUD():nullptr;
    auto modal=hud?hud->GetModalHUD():nullptr;
    if(!modal || !modal->GetVisible() || event<0 || event>2)return 0;
    auto path=modal->GetFlashPlayer()->GetFilePath();
    if(!path)return 0;
    const bool map=!stricmp(path,"Libs/UI/HUD_PDA_Map.gfx");
    if(!map && stricmp(path,"Libs/UI/HUD_WeaponAccessories.gfx") &&
       stricmp(path,"Libs/UI/HUD_ErrorMessages.gfx"))return 0;
    hud->OnHardwareMouseEvent(x,y,static_cast<EHARDWAREMOUSEEVENT>(event));
    // CHUD also consumes relative movement while dragging the map.
    return map && event==0 ? 2 : 1;
}

extern "C" EMSCRIPTEN_KEEPALIVE int ce_read_hud() {
    CHUD *hud=g_pGame?g_pGame->GetHUD():nullptr;
    auto framework=g_pGame?g_pGame->GetIGameFramework():nullptr;
    auto actor=framework?framework->GetClientActor():nullptr;
    auto view=framework?framework->GetIViewSystem():nullptr;
    const bool control=actor && actor->IsPlayer() && actor->GetHealth()>0 &&
        !(view && view->IsPlayingCutScene()) && !(hud && hud->IsInCinematic());
    if(!hud || !actor || !actor->IsPlayer() || hud->IsInCinematic() ||
       (view && view->IsPlayingCutScene()) || g_pGameCVars->cl_hud<=0) {
        browser_hud(0,actor && framework->CanSave(),0,0,-1,0,"",nullptr,0,0,0);
        return control;
    }
    auto player=static_cast<CPlayer*>(actor);
    auto suit=player->GetNanoSuit();
    const int energy=suit && suit->IsActive() ? int(0.5f+100.f*suit->GetSuitEnergy()/NANOSUIT_ENERGY) : -1;
    auto stats=player->GetActorStats();
    auto &objectives=hud->GetMissionObjectiveSystem();
    const char *primary=hud->GetMainObjective();
    const CHUDMissionObjective *selected=nullptr;
    for(const auto &item:objectives.GetObjectives()) {
        if(!item.IsActivated())continue;
        if(primary && !strcmp(primary,item.GetID())) { selected=&item;break; }
        if(!selected || (selected->IsSecondary() && !item.IsSecondary()))selected=&item;
    }
    wstring label;
    if(selected && gEnv->pSystem->GetLocalizationManager()) {
        gEnv->pSystem->GetLocalizationManager()->LocalizeString(selected->GetShortDescription(),label);
    }
    // Follow only the objective selected by the mission's own radar.
    float distance=0,bearing=0;
    const EntityId marker=selected ? selected->GetTrackedEntity() : 0;
    if(marker) {
        if(const auto *goal=gEnv->pEntitySystem->GetEntity(marker)) {
            const auto &cam=gEnv->pSystem->GetViewCamera();
            const auto delta=goal->GetWorldPos()-cam.GetPosition();
            const auto f=cam.GetViewdir();
            distance=delta.GetLength();
            bearing=atan2f(delta.x*f.y-delta.y*f.x,delta.x*f.x+delta.y*f.y);
        }
    }
    browser_hud(1,framework->CanSave() && player->GetHealth()>0,player->GetHealth(),player->GetMaxHealth(),energy,
        stats?max(0.0f,stats->headUnderWaterTimer):0.f,
        selected?selected->GetID():"",label.c_str(),int(label.length()),distance,bearing);
    return control;
}
