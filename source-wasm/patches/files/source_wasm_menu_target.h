// Included by GameUI/BasePanel.cpp on the game pthread. The panel returned
// by VGUI already accounts for overlap and z order. Do not send command
// strings, save paths, panel pointers or text to the browser.
static void SourceWasmMenuTarget(const char *moduleName)
{
    vgui::IInput *input = vgui::input();
    vgui::IPanel *panels = vgui::ipanel();
    const vgui::VPANEL hit = input ? input->GetMouseOver() : 0;
    const vgui::VPANEL modal = input ? input->GetAppModalSurface() : 0;
    int action = 0, left = 0, top = 0, right = 0, bottom = 0;
    if (hit && panels && panels->IsFullyVisible(hit) && panels->IsEnabled(hit) &&
        panels->IsMouseInputEnabled(hit) && (!modal || hit == modal || panels->HasParent(hit, modal))) {
        vgui::Button *button = dynamic_cast<vgui::Button *>(panels->GetPanel(hit, moduleName));
        KeyValues *command = button ? button->GetCommand() : NULL;
        if (command) {
            const char *name = command->GetString("command", "");
            if (!Q_stricmp(name, "Play") && dynamic_cast<CNewGameDialog *>(button->GetParent()))
                action = 1;
            else if (!Q_stricmp(name, "loadsave") && dynamic_cast<CLoadGameDialog *>(button->GetParent()))
                action = 2;
            else if (!Q_stricmp(name, "ResumeGame") && dynamic_cast<CGameMenuItem *>(button))
                action = 3;
            if (action) panels->GetClipRect(hit, left, top, right, bottom);
        }
    }
    // The browser expires even a positive report if the game thread stalls.
    // Renew an unchanged target at 10Hz. Send invalidations immediately.
    static unsigned generation = 0;
    static vgui::VPANEL previous = 0;
    static int prior = 0, x0 = 0, y0 = 0, x1 = 0, y1 = 0;
    static double published = 0;
    const double now = emscripten_get_now();
    const vgui::VPANEL target = action ? hit : 0;
    if (target != previous || action != prior || x0 != left || y0 != top || x1 != right || y1 != bottom) {
        previous = target;
        prior = action;
        x0 = left; y0 = top; x1 = right; y1 = bottom;
        ++generation;
    } else if (!action || now - published < 100) {
        return;
    }
    published = now;
    EM_ASM({
        postMessage({cmd: 'callHandler', handler: 'sourceWasmMenuTarget',
            args: [$0 >>> 0, $1, $2, $3, $4, $5, Date.now()]});
    }, generation, action, left, top, right, bottom);
}
