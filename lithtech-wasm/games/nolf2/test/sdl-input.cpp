// Exercise the actual SDL input manager independently of graphics and owner assets.
#include "../port/engine/sdl_input.cpp"
#include "../port/engine/browser_display.h"
#undef NDEBUG
#include <cassert>
int main() {
    assert(browserModeIndex(640,480)==0);
    assert(browserModeIndex(800,600)==1);
    assert(browserModeIndex(1024,768)==2);
    assert(browserModeIndex(1280,720)==3);
    assert(browserModeIndex(1920,1080)==4);
    assert(browserModeIndex(640,768)==0);
    assert(browserUIWidth(1080)==1440 && browserUIOffset(1920,1080)==240);
    assert(browserUIOffset(1280,720)==160);
    assert(browserUIOffset(1024,768)==0);
    assert(browserWorldScale(1024,768)==1.0f);
    assert(browserWorldScale(1920,1080)==4.0f/3.0f);
    BrowserPacer clock;
    for (int target=30; target<=120; target*=2) {
        clock.set(target);
        int frames=0;
        for (int i=0; i<288; ++i)
            if (clock.due(i*1000.0/144)) ++frames;
        assert(frames==target*2);
        assert(clock.due(50000));
        assert(!clock.due(50001));
    }
    clock.set(500);
    assert(clock.fps==60);
    assert(SDL_Init(SDL_INIT_EVENTS)==0);
    DeviceInput events[2];
    uint32 count=2;
    sdl_input_OnKey(SDLK_RETURN,1);
    assert(inp_StartDeviceTrack(NULL,DEVICETYPE_KEYBOARD|DEVICETYPE_MOUSE,2));
    sdl_input_OnKey(SDLK_RETURN,1);
    sdl_input_OnKey(SDLK_RETURN,0);
    assert(inp_TrackDevice(events,&count) && !count);
    count=2;
    sdl_input_OnKey(SDLK_e,1);
    sdl_input_OnKey(SDLK_e,0);
    assert(inp_TrackDevice(events,&count) && count==1);
    assert(events[0].m_nObjectId==SDL_SCANCODE_E);
    assert(!strcmp(events[0].m_ControlName,"E"));
    assert(!events[0].m_ControlCode);
    assert(inp_TrackDevice(events,&count) && count==0);
    sdl_input_OnKey(SDLK_ESCAPE,1);
    count=2;
    assert(inp_TrackDevice(events,&count) && count==1);
    assert(events[0].m_ControlCode==DIK_ESCAPE);
    inp_EndDeviceTrack();
    assert(inp_StartDeviceTrack(NULL,DEVICETYPE_MOUSE,2));
    sdl_input_OnKey(SDLK_SPACE,1);
    sdl_input_OnMouseButton(SDL_BUTTON_MIDDLE,1);
    count=2;
    assert(inp_TrackDevice(events,&count) && count==1);
    assert(events[0].m_nObjectId==514);
    assert(!strcmp(events[0].m_ControlName,"Button 2"));
    assert(inp_EndDeviceTrack());
    inp_AddAction(NULL,"Reload",COMMAND_ID_RELOAD);
    assert(inp_AddBinding(NULL,"Mouse","Button 2","Reload",0,0));
    unsigned char active[MAX_CLIENT_COMMANDS]; float axes[3];
    // Two polls and a neutral sample between 30 FPS simulation ticks.
    nolf2_browser_controller((1u<<0)|(1u<<7)|(1u<<14),6.25f,-3.0f);
    nolf2_browser_controller(1u<<0,1.0f,1.0f);
    nolf2_browser_controller(0,0,0);
    inp_ReadInput(NULL,active,axes);
    assert(active[COMMAND_ID_FORWARD] && active[COMMAND_ID_FLASHLIGHT]);
    assert(active[COMMAND_ID_ACTIVATE] && active[COMMAND_ID_RELOAD]);
    assert(axes[0]==7.25 && axes[1]==-2.0);
    inp_ReadInput(NULL,active,axes);
    assert(!active[COMMAND_ID_FORWARD] && active[COMMAND_ID_RELOAD]);
    assert(!active[COMMAND_ID_ACTIVATE] && !active[COMMAND_ID_FLASHLIGHT]);
    assert(!axes[0] && !axes[1]);
    nolf2_browser_controller(1,0,0);
    inp_ReadInput(NULL,active,axes);
    assert(active[COMMAND_ID_FORWARD]);
    inp_ReadInput(NULL,active,axes);
    assert(active[COMMAND_ID_FORWARD]);
    nolf2_browser_controller(0,0,0);
    inp_ReadInput(NULL,active,axes);
    assert(!active[COMMAND_ID_FORWARD]);
    // Disconnect before consumption must discard both edges and deltas,
    // while leaving the mouse binding above held.
    nolf2_browser_controller(1u<<4,2.5f,3.0f);
    nolf2_browser_controller_reset();
    inp_ReadInput(NULL,active,axes);
    assert(!active[COMMAND_ID_JUMP] && active[COMMAND_ID_RELOAD]);
    assert(!axes[0] && !axes[1]);
    nolf2_browser_controller(1u<<4,-1.0f,4.0f);
    inp_Flush(NULL);
    inp_ReadInput(NULL,active,axes);
    assert(!active[COMMAND_ID_RELOAD] && !active[COMMAND_ID_JUMP]);
    assert(!axes[0] && !axes[1]);
    // F-keys travel via the VK queue. The unassigned command is also
    // the sentinel for the System menu's Escape hotkey. Never publish it.
    g_MainInputMgr.AddBinding=inp_AddBinding;
    InstallDefaultMap();
    inp_Flush(NULL);
    int collisions=0;
    for (int key=SDLK_F1;key<=SDLK_F12;key++) {
        assert(sdl_input_MapSDLKey(key)==unsigned(VK_F1+key-SDLK_F1));
        sdl_input_OnKey(key,1);
        inp_ReadInput(NULL,active,axes);
        collisions += active[COMMAND_ID_UNASSIGNED] != 0;
        sdl_input_OnKey(key,0);
        inp_ReadInput(NULL,active,axes);
        assert(!active[COMMAND_ID_UNASSIGNED]);
    }
    int aliases=0;
    for(int key=SDLK_a;key<=SDLK_z;key++) {
        unsigned vk=sdl_input_MapSDLKey(key);
        aliases+=vk>=VK_F1 && vk<=VK_F12;
    }
    printf("Function key sentinel collisions: %d/12. Letter aliases of function keys: %d/26.\n",collisions,aliases);
    assert(!collisions && !aliases);
    assert(sdl_input_MapSDLKey(SDLK_u)=='U' && sdl_input_MapSDLKey(SDLK_x)=='X');
    assert(sdl_input_MapSDLKey(SDLK_ESCAPE)==VK_ESCAPE);
    sdl_input_OnKey(SDLK_ESCAPE,1);
    sdl_input_OnKey(SDLK_ESCAPE,0);
    inp_ReadInput(NULL,active,axes);
    assert(!active[COMMAND_ID_UNASSIGNED]);
    // A deliberate custom action on the same key still works.
    inp_AddAction(NULL,"Forward",COMMAND_ID_FORWARD);
    assert(inp_AddBinding(NULL,"Keyboard","F6","Forward",0,0));
    sdl_input_OnKey(SDLK_F6,1);
    sdl_input_OnKey(SDLK_F6,0);
    inp_ReadInput(NULL,active,axes);
    assert(active[COMMAND_ID_FORWARD] && !active[COMMAND_ID_UNASSIGNED]);
    SDL_Quit();
    puts("NOLF2 native input checks passed");
}
