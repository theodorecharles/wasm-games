#include <cassert>
#include <initializer_list>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "web/menu_pointer.h"

#define EMSCRIPTEN_KEEPALIVE
constexpr int BASEMOVE = 35, RUNMOVE = 70, ANGLES = 360, ANGLESCALE = 20;
constexpr int MOVESCALE = 150, BACKMOVESCALE = 100;
struct objtype { int x, y, angle; } testPlayer;
objtype *player = &testPlayer;
struct { bool victoryflag; } gamestate;
int anglefrac, thrustspeed, controlx, controly, thrustAngle, thrustCount;
unsigned tics = 2;
void Thrust(int angle, int speed) { ++thrustCount; thrustAngle = angle; thrustspeed = speed; }
bool startgame, loadedgame, ingame;
extern std::atomic<int> WolfWasmRuntimeState;
#include "browser-functions.h"

void Sample(int strafe, int move, int turn, int buttons)
{
    controlx = controly = thrustCount = anglefrac = 0;
    std::memset(buttonstate, 0, sizeof(buttonstate));
    WolfWasm_BrowserControllerFrame(strafe, move, turn, buttons);
    PollBrowserController();
}

int main()
{
    for (int fps : {30,35,60,70}) {
        assert(WolfWasm_BrowserFrameRate(fps) == fps);
        assert(WolfWasm_BrowserFrameRate(1000) == fps);
        const uint32_t start = UINT32_MAX - 5000;
        assert(WolfWebPresentDue(start, false));
        assert(WolfWebPresentDue(start, true));
        int presents = 0;
        for (int i = 1; i <= 700; ++i)
            if (WolfWebPresentDue(start + i * 1000 / 70, true)) ++presents;
        assert(presents == fps * 10);
        assert(WolfWebPresentDue(start + 10001, false));
    }
    for (int state = 0; state <= 9; ++state) {
        WolfWasmRuntimeState = state;
        assert(WolfWasm_BrowserContinue() == (state == 8 || state == 9));
        assert(WolfWasmRuntimeState == (state >= 8 ? 5 : state));
        assert(!WolfWasm_BrowserContinue());
    }
    WolfWasm_BrowserControllerFrame(0, 0, 0, 1);
    Sample(0, 0, 0, 0);
    assert(buttonstate[bt_attack]);
    Sample(0, 0, 0, 0);
    assert(!buttonstate[bt_attack]);
    WolfWasm_BrowserControllerFrame(0, 0, 0, 1);
    Sample(0, 0, 0, -1);
    assert(!buttonstate[bt_attack]);
    PollBrowserController();
    assert(!controlx && !controly && !WolfWebStrafe);
    Sample(-100, -100, -100, 0);
    assert(controlx == -70 && controly == -70 && WolfWebStrafe == -70);
    Sample(50, 0, 0, 0);
    ControlMovement(player);
    assert(thrustCount == 1 && thrustAngle == 270 && thrustspeed == 35 * MOVESCALE);
    Sample(-50, 0, 0, 4);
    ControlMovement(player);
    assert(thrustCount == 1 && thrustAngle == 90 && thrustspeed == 70 * MOVESCALE);
    Sample(100, 0, 0, 0);
    buttonstate[bt_strafeleft] = true;
    ControlMovement(player);
    assert(thrustCount == 1 && thrustAngle == 90);
    Sample(200, -200, 200, 4);
    assert(controlx == 140 && controly == -140 && WolfWebStrafe == 140);
    Sample(0, 50, -50, 0);
    ControlMovement(player);
    assert(thrustCount == 1 && thrustspeed == 35 * BACKMOVESCALE && player->angle == 1);
    const int mapping[] = {bt_attack, bt_use, bt_run, bt_prevweapon, bt_nextweapon,
                            bt_readyknife, bt_esc, bt_strafe};
    for (int i = 0; i < 8; ++i) {
        Sample(0, 0, 0, 1 << i);
        for (int j = 0; j < NUMBUTTONS; ++j) assert(buttonstate[j] == (j == mapping[i]));
    }
    Sample(0, 0, 0, 0);
    assert(!controlx && !controly && !WolfWebStrafe);
    for (const bool value : buttonstate) assert(!value);
    // A disabled or unplugged pad cannot release a key held in the engine.
    buttonstate[bt_attack] = true;
    PollBrowserController();
    assert(buttonstate[bt_attack]);

    struct Info { int x, y, amount; } info{76, 55, 4};
    struct Item { int active; } items[] = {{1}, {1}, {1}, {1}};
    WolfWasmRuntimeState = 4;
    WebMenuPointer.Begin(info.x, info.y, 254, 1 << 2);
    auto send = [](int y, int button, int down) { WolfWasm_BrowserMenuPointer(120, y, button, down); };
    auto poll = [&]() { return WebMenuPointer.Poll(&info, items, 254); };
    send(73, 0, 1); send(73, 0, 0);
    assert(!WolfWasm_BrowserCaptureIntent() && poll().activate == 1);
    send(73, 0, 1); send(86, 0, 0);
    assert(!WolfWasm_BrowserCaptureIntent() && poll().activate == -1);
    send(86, 2, 1); send(86, 2, 0);
    assert(!WolfWasm_BrowserCaptureIntent() && poll().back);
    send(86, 0, 1);
    assert(!WolfWasm_BrowserCaptureIntent());
    send(86, 0, 0);
    assert(WolfWasm_BrowserCaptureIntent() && WolfWasm_BrowserRuntimeState() == 5);
    send(0, -2, 0);
    assert(!WolfWasm_BrowserCaptureIntent() && poll().activate == -1);
    send(86, 0, 1); send(86, 0, 0);
    assert(WolfWasm_BrowserCaptureIntent() && poll().activate == 2);
    WebMenuPointer.End(2);
    assert(WolfWasm_BrowserCaptureIntent());
    ingame = true;
    { WolfWebPanelScope backToGame; }
    assert(WolfWasm_BrowserRuntimeState() == 2 && !WolfWasm_BrowserCaptureIntent());
    // A direct function-key dialog takes an early return from US_ControlPanel.
    auto quick = []() {
        WolfWebPanelScope panel;
        WolfWasmRuntimeState = 4;
        return;
    };
    quick();
    assert(WolfWasm_BrowserRuntimeState() == 2);
    loadedgame = true;
    quick();
    assert(WolfWasm_BrowserRuntimeState() == 5);
    loadedgame = false;
    startgame = true;
    quick();
    assert(WolfWasm_BrowserRuntimeState() == 5);
    std::puts("controller, movement, menu capture, pause, debrief, FPS and control-panel return cases passed");
}
