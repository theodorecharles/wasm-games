#include "Precomp.h"
#include "openut_runtime.h"
#include "openut_controls.h"
#include "Engine.h"
#include "Package/PackageManager.h"
#include "Packages/Core/UClass.h"
#include "Packages/Engine/UViewport.h"
#include "Packages/Engine/UConsole.h"
#include "Packages/Engine/Actors/Pawn/UPlayerPawn.h"
#include "Packages/Engine/Actors/Info/ULevelInfo.h"
#include "Packages/Engine/Actors/Info/UGameInfo.h"
#include "Packages/Engine/Actors/Info/UGameReplicationInfo.h"
#include "Packages/Engine/Actors/Info/UPlayerReplicationInfo.h"
#include "Packages/Engine/Resources/Level/ULevel.h"
#include "Utils/JsonValue.h"
#include <emscripten.h>
#include <emscripten/html5.h>
#include <SDL.h>
#include <iostream>
#include <fstream>
#include <cmath>

extern "C" int Openut_RuntimeState();
namespace {
bool running=false, failed=false, suspended=false, captured=false;
double lastSave=0;
unsigned int frames=0;
bool wasGameEnded=false;
std::string lastCompletedMatch;
int lastPublishedState=-1;
OpenutFrameClock frameClock;
double sampleStart=0, frameCost=0;
unsigned sampleCount=0;
void ResetSample() {
    sampleStart=0; frameCost=0; sampleCount=0;
}
void PublishState() {
    int state=Openut_RuntimeState();
    if(state!=lastPublishedState) {
        lastPublishedState=state;
        EM_ASM({ Module.onOpenutState?.($0); },state);
    }
}
JsonValue PawnState(UPawn* pawn) {
    auto value=JsonValue::object();
    value.add("class",JsonValue::string(pawn->Class->Name.ToString()));
    value.add("health",JsonValue::number(pawn->Health()));
    auto pos=pawn->Location(); auto rot=pawn->Rotation();
    value.add("position",JsonValue::array(Array<float>{pos.x,pos.y,pos.z}));
    value.add("rotation",JsonValue::array(Array<int>{rot.Pitch,rot.Yaw,rot.Roll}));
    if(auto* info=pawn->PlayerReplicationInfo()) {
        value.add("name",JsonValue::string(info->PlayerName()));
        value.add("score",JsonValue::number(info->Score()));
        value.add("deaths",JsonValue::number(info->Deaths()));
    }
    return value;
}
bool Menu() {
    return engine && engine->viewport && (engine->viewport->bShowWindowsMouse() ||
        (engine->viewport->Actor() && engine->viewport->Actor()->bShowMenu()) ||
        (engine->console && engine->console->bTyping()));
}
bool Intro(const std::string& map) {
    return map=="CityIntro.unr" || map=="CityIntro";
}
bool Travelling() {
    const auto& url=engine->ClientTravelInfo.URL;
    return !url.Map.empty() || url.HasOption("restart") || url.HasOption("load");
}
template<class F> void Guard(F fn) {
    if(!running || failed || !engine) return;
    try { fn(); } catch(const std::exception& e) { Openut_Fail(e.what()); }
}
void Key(EInputKey key,bool down) {
    if(down) engine->OnWindowKeyDown(key); else engine->OnWindowKeyUp(key);
}
void ControllerAxis(EInputKey key, const char* name, float value) {
    const int amount=OpenutAxis(value);
    if(amount && !Menu() && !engine->IsGamePaused()) {
        engine->InputCommand(std::string("Axis ")+name+" Speed=1",key,amount);
    } else {
        // A menu can consume KeyUp. Clear only the axis still owned by
        // this stick so unplugging a pad never cancels a keyboard hold.
        auto it=engine->activeInputAxes.find(name);
        if(it!=engine->activeInputAxes.end() && it->second.Key==key) {
            if(auto actor=engine->viewport->Actor()) actor->SetFloat(name,0.0f);
            engine->activeInputAxes.erase(it);
        }
    }
}
void ClearHeldKey(EInputKey key) {
    auto actor=engine->viewport->Actor();
    for(auto it=engine->activeInputAxes.begin();it!=engine->activeInputAxes.end();) {
        if(it->second.Key!=key) { ++it; continue; }
        if(actor) actor->SetFloat(it->first,0.0f);
        it=engine->activeInputAxes.erase(it);
    }
    for(auto it=engine->activeInputButtons.begin();it!=engine->activeInputButtons.end();) {
        if(it->second!=key) { ++it; continue; }
        if(actor) actor->SetBool(it->first,false);
        it=engine->activeInputButtons.erase(it);
    }
}
void BrowserFrame() {
    Guard([] {
        if(engine->quit) {
            engine->FinishRun(); running=false; emscripten_cancel_main_loop(); return;
        }
        if(suspended) { engine->CalcTimeElapsed(); ResetSample(); return; }
        const double start=emscripten_get_now();
        if(!frameClock.Due(start)) return;
        engine->TickFrame();
        ++frames;
        bool ended=engine->GameInfo->bGameEnded();
        if(ended && !wasGameEnded && engine->GameInfo->IsA("DeathMatchPlus")) {
            auto match=JsonValue::object();
            match.add("map",JsonValue::string(engine->LevelInfo->URL.Map));
            match.add("levelTime",JsonValue::number(engine->LevelInfo->TimeSeconds()));
            auto players=JsonValue::array();
            for(auto* actor:engine->Level->Actors)
                if(auto* pawn=UObject::TryCast<UPawn>(actor); pawn && !pawn->bDeleteMe() && pawn->PlayerReplicationInfo())
                    players.items().push_back(PawnState(pawn));
            match.add("players",players);
            lastCompletedMatch=match.to_json();
            std::cout << "OpenUT match ended: " << lastCompletedMatch << std::endl;
        }
        wasGameEnded=ended;
        double now=emscripten_get_now();
        if(Openut_RuntimeState()!=3) ResetSample();
        else {
            if(!sampleStart) sampleStart=start;
            ++sampleCount;
            frameCost+=now-start;
            if(now-sampleStart>=1500) {
                if(sampleCount>=10 && now-sampleStart<2500) {
                    EM_ASM({ Module.onOpenutPerformance?.($0); },frameCost/sampleCount);
                }
                ResetSample();
            }
        }
        if(now-lastSave>5000) { engine->packages->SaveAllIniFiles(); lastSave=now; }
    });
    PublishState();
}
}
void Openut_Fail(const char* message) {
    failed=true; running=false;
    const auto& log=Logger::Get()->GetLog();
    size_t skip=log.size()>40?log.size()-40:0;
    for(const auto& line:log) {
        if(skip) { --skip; continue; }
        std::cerr << "OpenUT log: " << line.Source << ": " << line.Text << std::endl;
    }
    std::cerr << "OpenUT fatal: " << message << std::endl;
    EM_ASM({ Module.openutError=UTF8ToString($0); },message);
    emscripten_cancel_main_loop();
    PublishState();
}
void Openut_PrepareLaunch(const char* player) {
    auto& packages=*engine->packages;
    // A saved SE-UnrealTournament.ini may override the owner installation.
    // Check the actual selected packages before creating a renderer.
    for(const auto* key : {"EntryMap","LocalMap"}) {
        const std::string fallback=std::string(key)=="EntryMap" ? "Entry" : "CityIntro";
        auto configured=packages.GetIniValue("system","URL",key);
        auto map=OpenutLaunchMap(configured.empty()?fallback:configured,packages.GetMaps());
        auto file=map.substr(0,map.find('#'));
        std::ifstream input(packages.GetRootFolderPath()/"Maps"/file,std::ios::binary);
        unsigned char magic[4]={};
        if(!input.read(reinterpret_cast<char*>(magic),4) ||
           magic[0]!=0xc1 || magic[1]!=0x83 || magic[2]!=0x2a || magic[3]!=0x9e)
            throw std::runtime_error("Invalid Unreal startup package: Maps/"+file);
        if(configured!=map && !(configured.empty() && fallback=="Entry" && map=="Entry.unr"))
            packages.SetIniValue("system","URL",key,map);
    }
    if(player && *player)
        packages.SetIniValue("user","DefaultPlayer","Name",OpenutPlayerName(player));
}
void Openut_StartLoop() {
    if(!engine || !engine->viewport->Actor()) throw std::runtime_error("OpenUT has no logged-in player");
    for(const auto& [key,value] : OpenutMovementDefaults(engine->keybindings)) {
        engine->keybindings[key]=value;
        engine->packages->SetIniValue("user","Engine.Input",key,value);
    }
    running=true; lastSave=emscripten_get_now();
    emscripten_set_main_loop(BrowserFrame,0,false);
}
extern "C" {
EMSCRIPTEN_KEEPALIVE const char* Openut_DebugState() {
    static std::string result;
    auto state=JsonValue::object();
    state.add("frames",JsonValue::number(frames));
    state.add("targetFps",JsonValue::number(frameClock.target));
    state.add("running",JsonValue::boolean(running));
    state.add("failed",JsonValue::boolean(failed));
    state.add("lastCompletedMatch",JsonValue::string(lastCompletedMatch));
    if(running && engine && engine->LevelInfo) {
        state.add("map",JsonValue::string(engine->LevelInfo->URL.Map));
        state.add("width",JsonValue::number(engine->window->GetPixelWidth()));
        state.add("height",JsonValue::number(engine->window->GetPixelHeight()));
        state.add("menu",JsonValue::boolean(Menu()));
        state.add("ended",JsonValue::boolean(engine->GameInfo->bGameEnded()));
        state.add("paused",JsonValue::boolean(suspended || engine->IsGamePaused()));
        state.add("levelTime",JsonValue::number(engine->LevelInfo->TimeSeconds()));
        if(auto* info=engine->GameInfo->GameReplicationInfo())
            state.add("remainingTime",JsonValue::number(info->RemainingTime()));
        state.add("mouseX",JsonValue::number(engine->viewport->WindowsMouseX()));
        state.add("mouseY",JsonValue::number(engine->viewport->WindowsMouseY()));
        state.add("absoluteMouseAvailable",JsonValue::boolean(engine->viewport->bWindowsMouseAvailable()));
        if(engine->viewport->Actor()) state.add("player",PawnState(engine->viewport->Actor()));
        auto bots=JsonValue::array();
        for(auto* actor:engine->Level->Actors) if(actor && actor->IsA("Bot") && !actor->bDeleteMe())
            bots.items().push_back(PawnState(UObject::Cast<UPawn>(actor)));
        state.add("bots",bots);
    }
    result=state.to_json(); return result.c_str();
}
EMSCRIPTEN_KEEPALIVE int Openut_RuntimeState() {
    if(failed) return 6;
    if(!running) return 0;
    if(suspended) return 4;
    // UT's native practice dialog queues ClientTravel synchronously, before
    // the next tick actually replaces the intro with the selected map.
    if(Travelling() || !engine->LevelInfo || !engine->viewport->Actor()) return 1;
    if(engine->GameInfo && engine->GameInfo->bGameEnded()) return 5;
    if(Intro(engine->LevelInfo->URL.Map)) return 2;
    if(engine->IsGamePaused()) return 4;
    if(Menu()) return 2;
    return 3;
}
EMSCRIPTEN_KEEPALIVE int Openut_CaptureIntent() {
    int state=Openut_RuntimeState();
    if(state==1) return Travelling() && !Intro(engine->ClientTravelInfo.URL.Map);
    return state==3 && !captured;
}
EMSCRIPTEN_KEEPALIVE void Openut_OpenMenu() {
    Guard([] { if(!Menu()) { Key(IK_Escape,true); Key(IK_Escape,false); } engine->packages->SaveAllIniFiles(); });
}
EMSCRIPTEN_KEEPALIVE void Openut_FlushSettings() {
    Guard([] { engine->packages->SaveAllIniFiles(); });
}
EMSCRIPTEN_KEEPALIVE void Openut_Resume() {
    suspended=false;
    Guard([] { if(Menu()) { Key(IK_Escape,true); Key(IK_Escape,false); } engine->CalcTimeElapsed(); });
}
EMSCRIPTEN_KEEPALIVE void Openut_SetPaused(int paused) { suspended=paused!=0; }
EMSCRIPTEN_KEEPALIVE void Openut_SetFrameRate(int fps) {
    frameClock.SetTarget(fps);
    ResetSample();
}
EMSCRIPTEN_KEEPALIVE void Openut_SetResolution(int w,int h) {
    if(w<1 || h<1 || w>8192 || h>8192) return;
    int oldW=0,oldH=0;
    emscripten_get_canvas_element_size("#canvas",&oldW,&oldH);
    if(w==oldW && h==oldH) return;
    if(auto* window=SDL_GL_GetCurrentWindow()) SDL_SetWindowSize(window,w,h);
    else emscripten_set_canvas_element_size("#canvas",w,h);
}
EMSCRIPTEN_KEEPALIVE void Openut_PointerMove(int x,int y,int relative) {
    Guard([=] { if(relative) engine->OnWindowRawMouseMove(x,y); else engine->OnWindowMouseMove(Point(x,y)); });
}
EMSCRIPTEN_KEEPALIVE void Openut_PointerButton(int button,int pressed,int x,int y) {
    Guard([=] {
        EInputKey key=button==0?IK_LeftMouse:button==1?IK_MiddleMouse:IK_RightMouse;
        if(!captured) engine->OnWindowMouseMove(Point(x,y));
        if(pressed) engine->OnWindowMouseDown(Point(x,y),key); else engine->OnWindowMouseUp(Point(x,y),key);
    });
}
EMSCRIPTEN_KEEPALIVE void Openut_SetInputCaptured(int value) {
    if(captured==(value!=0)) return;
    captured=value!=0;
    if(!captured) Guard([] {
        // A newly opened console can consume the release events. Always
        // clear the held state, including keyboard and mouse bindings.
        for(int key=1;key<256;++key) {
            if(engine->viewport->Actor()) engine->InputEvent(EInputKey(key),IST_Release);
            ClearHeldKey(EInputKey(key));
        }
    });
}
EMSCRIPTEN_KEEPALIVE void Openut_ControllerMove(float side,float forward) {
    Guard([=] {
        ControllerAxis(IK_JoyX,"aStrafe",side);
        ControllerAxis(IK_JoyY,"aBaseY",forward);
    });
}
EMSCRIPTEN_KEEPALIVE void Openut_ControllerLook(float x,float y) {
    Guard([=] { engine->OnWindowRawMouseMove(std::lround(x),std::lround(y)); });
}
EMSCRIPTEN_KEEPALIVE void Openut_ControllerButton(int key,int down) {
    // JOY1..4 use the installed native Fire, Jump, AltFire, Duck bindings.
    // Remaining actions use UT's shortcuts for cycling, scores and inventory.
    static const EInputKey buttons[]={IK_None,IK_Up,IK_Down,IK_Left,IK_Right,IK_Enter,IK_Escape,
        IK_Joy1,IK_Joy2,IK_Joy3,IK_Joy4,IK_MouseWheelUp,IK_MouseWheelDown,
        IK_F1,IK_Shift,IK_1,IK_Joy12,IK_Joy5};
    if(key>0 && key<int(std::size(buttons))) Guard([=] {
        Key(buttons[key],down!=0);
        if(!down && key>=7) ClearHeldKey(buttons[key]);
    });
}
EMSCRIPTEN_KEEPALIVE void Openut_SetPlayerName(const char* name) {
    const auto clean=OpenutPlayerName(name?name:"Player");
    Guard([&] {
        engine->packages->SetIniValue("user","DefaultPlayer","Name",clean);
        engine->ExecCommand({"name",clean});
    });
}
}
