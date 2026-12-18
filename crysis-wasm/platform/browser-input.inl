// Consume browser events on the game worker. Keep CryInput's original
// symbol mapping, state transitions and event dispatch.
#include <emscripten.h>
#include <deque>
static std::deque<SDL_Event> ce_events;
static SDLKey ce_symbol(int vk) {
    if(vk>=65 && vk<=90)return SDLKey(SDLK_a+vk-65);
    if(vk>=112 && vk<=123)return SDLKey(SDLK_F1+vk-112);
    if(vk>=48 && vk<=57)return SDLKey(vk);
    switch(vk){
    case 8:return SDLK_BACKSPACE;case 9:return SDLK_TAB;case 13:return SDLK_RETURN;
    case 16:return SDLK_LSHIFT;case 17:return SDLK_LCTRL;case 18:return SDLK_LALT;
    case 19:return SDLK_PAUSE;case 20:return SDLK_CAPSLOCK;case 27:return SDLK_ESCAPE;
    case 32:return SDLK_SPACE;case 33:return SDLK_PAGEUP;case 34:return SDLK_PAGEDOWN;
    case 35:return SDLK_END;case 36:return SDLK_HOME;case 37:return SDLK_LEFT;
    case 38:return SDLK_UP;case 39:return SDLK_RIGHT;case 40:return SDLK_DOWN;
    case 45:return SDLK_INSERT;case 46:return SDLK_DELETE;case 186:return SDLK_SEMICOLON;
    case 187:return SDLK_EQUALS;case 188:return SDLK_COMMA;case 189:return SDLK_MINUS;
    case 190:return SDLK_PERIOD;case 191:return SDLK_SLASH;case 192:return SDLK_BACKQUOTE;
    case 219:return SDLK_LEFTBRACKET;case 220:return SDLK_BACKSLASH;case 221:return SDLK_RIGHTBRACKET;
    case 222:return SDLK_QUOTE;
    default:return SDLK_UNKNOWN;
    }
}
// Reuse the live SDL-to-CryInput table when the original Controls dialog asks
// for a new binding. No gameplay key press is queued while capturing it.
static char ce_binding_names[261][32]={};
template<typename Lookup>
static void ce_index_bindings(Lookup lookup,int mouseBase) {
    for(int code=-5;code<256;code++){
        int symbol=code<0?mouseBase-code:int(ce_symbol(code));
        auto input=symbol?lookup(symbol):nullptr;
        if(input)snprintf(ce_binding_names[code+5],32,"%s",input->name.c_str());
    }
}
extern "C" EMSCRIPTEN_KEEPALIVE const char *ce_binding_name(int code) {
    if(code < -5 || code>=256)return nullptr;
    return ce_binding_names[code+5];
}

extern "C" EMSCRIPTEN_KEEPALIVE void ce_event(int kind,int code,int a,int b,int c,int d) {
    SDL_Event e={};
    if(kind==0) {
        if(!ce_symbol(code))return;
        e.type=a?SDL_KEYDOWN:SDL_KEYUP;
        e.key.state=a?SDL_PRESSED:SDL_RELEASED;
        e.key.keysym.sym=ce_symbol(code);
        e.key.keysym.mod=SDLMod((b&1?KMOD_LSHIFT:0)|(b&2?KMOD_LCTRL:0)|(b&4?KMOD_LALT:0));
        e.key.keysym.unicode=c;
    } else if(kind==1) {
        e.type=a?SDL_MOUSEBUTTONDOWN:SDL_MOUSEBUTTONUP;
        e.button.button=code;e.button.state=a?SDL_PRESSED:SDL_RELEASED;
    } else if(kind==2) {
        e.type=SDL_MOUSEMOTION;e.motion.x=a;e.motion.y=b;e.motion.xrel=c;e.motion.yrel=d;
        if(!ce_events.empty() && ce_events.back().type==SDL_MOUSEMOTION) {
            e.motion.xrel+=ce_events.back().motion.xrel;e.motion.yrel+=ce_events.back().motion.yrel;
            ce_events.pop_back();
        }
    } else return;
    ce_events.push_back(e);
}
static int ce_peep(SDL_Event *events,int maximum) {
    int i=0;
    while(i<maximum && !ce_events.empty()){events[i++]=ce_events.front();ce_events.pop_front();}
    return i;
}
