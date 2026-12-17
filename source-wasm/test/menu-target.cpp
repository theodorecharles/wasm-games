// Use only the tiny VGUI interface required by the production publisher.
#include <cassert>
#include <strings.h>
#include <cstddef>
struct KeyValues {
    const char *name;
    const char *GetString(const char *, const char *) { return name; }
};
namespace vgui {
using VPANEL = unsigned;
struct Panel { virtual ~Panel() = default; };
struct Button : Panel {
    KeyValues command;
    Panel *parent;
    KeyValues *GetCommand() { return &command; }
    Panel *GetParent() { return parent; }
};
struct IInput {
    VPANEL hit = 1, modal = 0;
    VPANEL GetMouseOver() { return hit; }
    VPANEL GetAppModalSurface() { return modal; }
};
struct IPanel {
    bool enabled = true, visible = true, mouse = true, parent = true;
    Panel *hit;
    bool IsEnabled(VPANEL) { return enabled; }
    bool IsFullyVisible(VPANEL) { return visible; }
    bool IsMouseInputEnabled(VPANEL) { return mouse; }
    bool HasParent(VPANEL, VPANEL) { return parent; }
    Panel *GetPanel(VPANEL, const char *) { return hit; }
    void GetClipRect(VPANEL, int &left, int &top, int &right, int &bottom) {
        left = 99; top = 44; right = 210; bottom = 72;
    }
};
IInput *input() { static IInput value; return &value; }
IPanel *ipanel() { static IPanel value; return &value; }
}
struct CNewGameDialog : vgui::Panel {};
struct CLoadGameDialog : vgui::Panel {};
struct CGameMenuItem : vgui::Button {};
double now;
double emscripten_get_now() { return now; }
int count, lastAction;
unsigned lastSerial;
void publish(unsigned serial, int action, int x, int y, int r, int b) {
    ++count;
    if (action) assert(x == 99 && y == 44 && r == 210 && b == 72);
    lastSerial = serial;
    lastAction = action;
}
#define EM_ASM(code, ...) publish(__VA_ARGS__)
#define Q_stricmp strcasecmp
#include "../patches/files/source_wasm_menu_target.h"

int main() {
    vgui::Button item;
    CGameMenuItem menu;
    CNewGameDialog chapter;
    CLoadGameDialog load;
    auto tick = [] { SourceWasmMenuTarget("GameUI"); };
    auto *panels = vgui::ipanel();
    panels->hit = &item;
    item.parent = &chapter;
    item.command.name = "OpenNewGameDialog";
    tick(); assert(count == 0);
    item.command.name = "Play";
    tick(); assert(lastAction == 1 && count == 1 && lastSerial == 1);
    now = 90; tick(); assert(count == 1);
    now = 100; tick(); assert(count == 2 && lastSerial == 1);
    panels->enabled = false; tick(); assert(lastAction == 0 && lastSerial == 2);
    panels->enabled = true; panels->visible = false; tick(); assert(lastAction == 0);
    panels->visible = true; panels->mouse = false; tick(); assert(lastAction == 0);
    panels->mouse = true; item.parent = &load; tick(); assert(lastAction == 0);
    item.command.name = "loadsave";
    vgui::input()->modal = 2; panels->parent = false; tick(); assert(lastAction == 0);
    panels->parent = true; tick(); assert(lastAction == 2);
    item.command.name = "ResumeGame"; tick(); assert(lastAction == 0);
    menu.command.name = "ResumeGame"; panels->hit = &menu; tick(); assert(lastAction == 3);
    menu.command.name = "Disconnect"; tick(); assert(lastAction == 0);
    panels->hit = nullptr; tick(); assert(lastAction == 0);
}
