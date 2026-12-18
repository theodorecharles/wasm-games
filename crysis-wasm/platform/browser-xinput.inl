// No Windows connection thread. The selected browser pad and CryInput live
// on the same engine worker. Preserve short taps between engine updates and
// collapse only changes that cannot cross a button or trigger threshold.
#include <emscripten.h>
#include <deque>
namespace {
bool browserConnected=false;
uint32_t packet=0;
std::deque<XINPUT_STATE> pendingPads;
XINPUT_STATE currentPad={};
static bool sameButtons(const XINPUT_GAMEPAD &a,const XINPUT_GAMEPAD &b) {
    const auto trigger=[](uint8_t v){return v>XINPUT_GAMEPAD_TRIGGER_THRESHOLD;};
    const auto direction=[](int16_t v){return (v>25000)-(v< -25000);};
    return a.wButtons==b.wButtons && trigger(a.bLeftTrigger)==trigger(b.bLeftTrigger)
        && trigger(a.bRightTrigger)==trigger(b.bRightTrigger)
        && direction(a.sThumbLX)==direction(b.sThumbLX) && direction(a.sThumbLY)==direction(b.sThumbLY)
        && direction(a.sThumbRX)==direction(b.sThumbRX) && direction(a.sThumbRY)==direction(b.sThumbRY);
}

static int XInputGetState(int,XINPUT_STATE *state) {
    if(!pendingPads.empty()){
        currentPad=pendingPads.front();
        pendingPads.pop_front();
    }
    *state=currentPad;
    return 0;
}
EM_JS(void, browserVibration,(int low,int high,float seconds),{
    Module['padVibration']?.(low/65535, high/65535, seconds);
});
}

// active < 0 detaches, 0 keeps a connected but neutral pad during menus or
// loss of control. Input suppressed by the browser cannot reappear on resume.
extern "C" EMSCRIPTEN_KEEPALIVE void ce_gamepad(int active,int buttons,int lt,int rt,int lx,int ly,int rx,int ry) {
    XINPUT_STATE state={};
    state.dwPacketNumber=++packet;
    if(active>0){
        state.Gamepad={uint16_t(buttons),uint8_t(lt),uint8_t(rt),
                       int16_t(lx),int16_t(ly),int16_t(rx),int16_t(ry)};
    }else{
        pendingPads.clear();
    }
    browserConnected=active>=0;
    if(!pendingPads.empty() && sameButtons(pendingPads.back().Gamepad,state.Gamepad))
        pendingPads.back()=state;
    else{
        // A neutral frame prevents a held button from sticking across a
        // long stall. Discard obsolete taps instead of replaying a backlog.
        if(pendingPads.size()>=12){
            pendingPads.clear();
            pendingPads.push_back({++packet,{}});
            state.dwPacketNumber=++packet;
        }
        pendingPads.push_back(state);
    }
}
