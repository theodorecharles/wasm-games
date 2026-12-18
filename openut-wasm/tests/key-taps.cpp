#include <cassert>
#include <cstdint>
#include <deque>
#include <iostream>
#include <map>
#include <unordered_map>
#include <utility>
using Uint64 = uint64_t;
using Uint32 = uint32_t;
enum { SDL_KEYDOWN = 1, SDL_KEYUP = 2 };
struct SDL_Event {
    int type;
    struct { unsigned windowID; struct { int scancode; } keysym; } key;
};
std::deque<SDL_Event> events;
std::map<std::pair<unsigned,int>, bool> held;
int SDL_PollEvent(SDL_Event* event) {
    if (events.empty()) return 0;
    *event = events.front(); events.pop_front(); return 1;
}
struct SDL2DisplayWindow {
    static void ProcessEvents();
    static void DispatchEvent(const SDL_Event& e) {
        held[{e.key.windowID,e.key.keysym.scancode}] = e.type == SDL_KEYDOWN;
    }
};
// Extracted from the real SDL backend by test-key-taps.py, never reimplemented.
#include "process-events.inc"
void key(int type, int code=38, unsigned window=1) { events.push_back({type,{window,{code}}}); }
bool active(int code=38, unsigned window=1) { return held[{window,code}]; }
void tick() { SDL2DisplayWindow::ProcessEvents(); }
int main() {
    key(SDL_KEYDOWN); key(SDL_KEYUP); tick();
    if (!active()) { std::cerr << "Short tap lost before the gameplay tick\n"; return 2; }
    tick(); assert(!active());
    key(SDL_KEYDOWN); tick(); assert(active());
    tick(); assert(active());
    key(SDL_KEYUP); tick(); assert(!active());
    key(SDL_KEYDOWN); key(SDL_KEYUP); key(SDL_KEYDOWN); tick(); assert(active());
    tick(); assert(active()); // An old deferred release must not cancel the new hold.
    key(SDL_KEYUP); tick(); assert(!active());
    key(SDL_KEYDOWN,38,1); key(SDL_KEYUP,38,1); key(SDL_KEYDOWN,38,2); tick();
    assert(active(38,1) && active(38,2));
    tick(); assert(!active(38,1) && active(38,2));
    key(SDL_KEYUP,38,2); tick(); assert(!active(38,2));
    for (int n=0;n<50;++n) {
        key(SDL_KEYDOWN,38); key(SDL_KEYUP,38); key(SDL_KEYDOWN,40); key(SDL_KEYUP,40);
        tick(); assert(active(38) && active(40));
        tick(); assert(!active(38) && !active(40));
    }
    std::cout << "Production SDL keyboard tap/hold/release regression passed\n";
}
