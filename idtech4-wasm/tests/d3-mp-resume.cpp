#include <cassert>
#include <cstring>
#include <initializer_list>

// Feed the unchanged browser status and key functions a tiny native session.
// Leave the game's DispatchCommand implementation to full browser tests.
struct Gui {
    bool gameDraw;
    Gui &State() { return *this; }
    bool GetBool(const char *key) { return gameDraw && !std::strcmp(key, "gameDraw"); }
};
struct Session {
    bool mapSpawned = true, multiplayer = true, chat = false;
    int closed = 0, skipped = 0;
    Gui *guiActive = nullptr, *guiMainMenu = nullptr, *guiIntro = nullptr;
    bool IsMultiplayer() { return multiplayer; }
    void DispatchCommand(Gui *gui, const char *command, bool doIngame) {
        if (gui == guiIntro) {
            assert(!std::strcmp(command, "startGame") && !doIngame);
            guiActive = nullptr;
            skipped++;
            return;
        }
        assert(gui && gui == guiActive && gui->gameDraw && !doIngame);
        assert(!std::strcmp(command, "close"));
        closed++;
        chat = false;
        guiActive = nullptr;
    }
    void ExitMenu() { assert(guiActive == guiMainMenu); guiActive = nullptr; }
} sessLocal;
struct Console { bool active = false; bool Active() { return active; } } consoleStub;
Console *console = &consoleStub;
bool playingMovie = false;
bool ID4WASM_InCinematic() { return playingMovie; }
void D3WASM_BrowserOpenMenu() { assert(playingMovie); playingMovie = false; }
int d3wasmLastBrowserState = -1, d3wasmLastResumeAvailable = -1;
#define EM_ASM(...) ((void)0)
#define EMSCRIPTEN_KEEPALIVE
using SDL_Keycode = int;
using SDL_Scancode = int;
enum { SDL_KEYUP, SDL_KEYDOWN, SDL_PRESSED, SDL_RELEASED, SDL_SCANCODE_ESCAPE = 41 };
struct SDL_Event {
    int type;
    struct { int state, repeat; struct { int scancode, sym; } keysym; } key;
};
int queued = 0;
void SDL_PushEvent(SDL_Event *) { queued++; }
int SDL_GetKeyFromScancode(int scan) { return scan; }

#include "browser-menu.h"

int main() {
    Gui mainMenu{false}, intro{false}, network{true}, chat{true}, other{false};
    sessLocal.guiMainMenu = &mainMenu;
    sessLocal.guiIntro = &intro;
    sessLocal.guiActive = &network;
    D3WASM_ReportBrowserState();
    D3WASM_BrowserKey(41, 0, 1, 0);
    // Distinguish the exact pre-fix failure from a generic process error.
    if (sessLocal.guiActive) return 17;
    assert(d3wasmLastBrowserState == 1 && sessLocal.closed == 1 && queued == 0);
    for (auto *gui : {&network, &chat}) {
        sessLocal.guiActive = gui;
        sessLocal.chat = true;
        D3WASM_ReportBrowserState();
        assert(d3wasmLastBrowserState == 2 && d3wasmLastResumeAvailable);
        D3WASM_BrowserKey(41, 0, 1, 1);
        assert(sessLocal.guiActive == gui);
        D3WASM_BrowserKey(41, 0, 1, 0);
        assert(!sessLocal.guiActive && !sessLocal.chat && d3wasmLastBrowserState == 1);
    }
    sessLocal.guiActive = &other;
    D3WASM_BrowserKey(41, 0, 1, 0);
    assert(sessLocal.guiActive == &other && queued == 1);
    sessLocal.guiActive = &chat;
    console->active = true;
    D3WASM_BrowserKey(41, 0, 1, 0);
    assert(sessLocal.guiActive == &chat && queued == 2);
    console->active = false;
    sessLocal.guiActive = nullptr;
    sessLocal.mapSpawned = false;
    assert(D3WASM_CurrentBrowserState() == 6);
    sessLocal.multiplayer = false;
    assert(D3WASM_CurrentBrowserState() == 0);
    sessLocal.mapSpawned = true;
    sessLocal.guiActive = &intro;
    assert(D3WASM_CurrentBrowserState() == 7);
    D3WASM_BrowserKey(41, 0, 1, 0);
    assert(sessLocal.skipped == 1 && !sessLocal.guiActive);
    playingMovie = true;
    assert(D3WASM_CurrentBrowserState() == 5);
    D3WASM_BrowserKey(41, 0, 1, 0);
    assert(!playingMovie && !sessLocal.guiActive);
    sessLocal.guiActive = &mainMenu;
    D3WASM_BrowserKey(41, 0, 1, 0);
    assert(sessLocal.guiActive == nullptr && sessLocal.closed == 3);
}
