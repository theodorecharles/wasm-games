#include <assert.h>
#include <string.h>

typedef int qboolean;
typedef struct {
    int vidWidth, vidHeight, windowWidth, windowHeight;
    float windowAspect;
} glconfig_t;
enum { qfalse, qtrue };
enum { KB_FORWARD, KB_BACK, KB_MOVERIGHT, KB_MOVELEFT, KB_UP, KB_DOWN };
enum { KEYCATCH_UI = 1, KEYCATCH_CGAME = 2, UI_MOUSE_EVENT, CG_MOUSE_EVENT };
static glconfig_t glConfig;
static struct { int keyCatchers; glconfig_t glconfig; } cls;
static struct { int active; } kb[6];
static int etjsMoveForward, etjsMoveRight, etjsMoveUp;
static int uivm = 1, cgvm = 2, menu, calls, events[4][4];
qboolean com_fullyInitialized;
#define Com_DPrintf(...) ((void)0)
#define Cvar_Set(...) ((void)0)

static int Cvar_VariableIntegerValue(const char *name) {
    return menu && !strcmp(name, "cl_aimbotmenu");
}

static void VM_Call(int vm, int event, int x, int y) {
    assert(calls < 4);
    int entry[] = {vm, event, x, y};
    memcpy(events[calls++], entry, sizeof(entry));
}

/* ENGINE_FUNCTIONS */

int main(void) {
    ETJS_SetMove(1, -1, 1);
    assert(etjsMoveForward == 1 && etjsMoveRight == -1 && etjsMoveUp == 1);
    assert(kb[KB_FORWARD].active && kb[KB_MOVELEFT].active && kb[KB_UP].active);
    ETJS_SetMove(-1, 1, -1);
    assert(kb[KB_BACK].active && kb[KB_MOVERIGHT].active && kb[KB_DOWN].active);
    assert(!kb[KB_FORWARD].active && !kb[KB_MOVELEFT].active && !kb[KB_UP].active);
    menu = 1;
    ETJS_SetMove(1, -1, 1);
    assert(!etjsMoveForward && !etjsMoveRight && !etjsMoveUp);
    for (int i = 0; i < 6; ++i) assert(!kb[i].active);

    ETJS_SetCursor(300, 100);
    assert(!calls);
    cls.keyCatchers = KEYCATCH_UI;
    ETJS_SetCursor(590, 360);
    cls.keyCatchers = KEYCATCH_CGAME;
    ETJS_SetCursor(80, 40);
    int expected[4][4] = {
        {uivm, UI_MOUSE_EVENT, -10000, -10000}, {uivm, UI_MOUSE_EVENT, 590, 360},
        {cgvm, CG_MOUSE_EVENT, -10000, -10000}, {cgvm, CG_MOUSE_EVENT, 80, 40}
    };
    assert(calls == 4 && !memcmp(expected, events, sizeof(events)));

    ETJS_SetResolution(640, 480);
    assert(!glConfig.vidWidth && !cls.glconfig.vidHeight);
    com_fullyInitialized = 1;
    ETJS_SetResolution(1, 1);
    assert(glConfig.vidWidth == 320 && glConfig.vidHeight == 240);
    ETJS_SetResolution(1920, 1080);
    assert(glConfig.vidWidth == 1920 && glConfig.vidHeight == 1080);
    assert(glConfig.windowWidth == 1920 && glConfig.windowHeight == 1080);
    assert(glConfig.windowAspect == 1920.0f / 1080.0f);
    assert(!memcmp(&glConfig, &cls.glconfig, sizeof(glConfig)));
    return 0;
}
