#!/usr/bin/env node
// Compile only native menu decisions against deterministic UI and file fixtures.
// No engine, browser, data file, or game service is started.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const dsda = process.env.DSDA_SOURCE_DIR || path.join(repo, 'references/dsda-doom');
const zan = process.env.ZANDRONUM_SOURCE_DIR || path.join(repo, '.work/zandronum');
function excerpt(root, file, first, after) {
  const source = fs.readFileSync(path.join(root, file), 'utf8');
  const start = source.indexOf(first);
  const end = source.indexOf(after, start + first.length);
  assert.ok(start >= 0 && end > start, first);
  return source.slice(start, end);
}
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'idtech1-menu-'));
function check(lang, source) {
  const test = path.join(temp, lang);
  execFileSync(lang === 'c' ? 'cc' : 'c++',
    ['-Wall', '-Werror', '-x', lang, '-', '-o', test], { input: source });
  execFileSync(test, [], { timeout: 3000 });
}
try {
  const query = excerpt(dsda, 'prboom2/src/m_menu.c', 'EMSCRIPTEN_KEEPALIVE int I_BrowserMenuActive', '#endif');
  const mouse = excerpt(dsda, 'prboom2/src/SDL/i_video.c', 'Uint32 buttons = SDL_GetMouseState', '#else');
  const dsdaSave = excerpt(dsda, 'prboom2/src/m_misc.c', 'EMSCRIPTEN_KEEPALIVE int I_BrowserSaveDefaults', '#endif');
  check('c', `
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#define EMSCRIPTEN_KEEPALIVE
typedef int dboolean;
typedef int setup_menu_t;
typedef struct { int flags; } skill_info_t;
typedef struct { int status; void (*routine)(int); } menuitem_t;
typedef struct { menuitem_t menuitems[2]; } menu_t;
static int mnact_inactive, menuactive = 1, messageToPrint, messageNeedsInput;
static int setup_active, saveStringEnter, delete_verify, current_page = 1;
static int g_menu_save_page_size = 8, num_skills = 2;
enum { SI_MUST_CONFIRM = 1 };
static skill_info_t skills[] = {{0},{SI_MUST_CONFIRM}};
skill_info_t *skill_infos = skills;
static menu_t SkillDef, LoadDef, MainDef, *currentMenu;
static int menu_mouse_x = 11, menu_mouse_y = 18, menu_mouse_in_viewport;
static void M_VerifySkill(int a) {}
static void M_ChooseSkill(int a) {}
static void M_LoadSelect(int a) {}
static void (*messageRoutine)(int);
static int enabled = 1, can_load = 1, success;
static int I_BrowserMenuMouseEnabled(void) { return enabled; }
static int dsda_AllowMenuLoad(int slot) { assert(slot == 8); return can_load; }
static void M_MouseReadWindowPosition(int x, int y) {
  menu_mouse_x = x; menu_mouse_y = y; menu_mouse_in_viewport = x >= 0 && y >= 0;
}
static const char **M_MouseCurrentTabs(int *count, int *y, setup_menu_t ***pages) {
  *count = 0; *y = 0; return NULL;
}
static int M_MouseTabAtPointer(const char **pages, int count, int y, int *page) { return menu_mouse_y == 40; }
static int M_MouseMainItemAtPointer(int *index) {
  *index = menu_mouse_x; return currentMenu == &SkillDef && *index < 2;
}
static int M_MouseSaveItemAtPointer(int *index) { *index = 0; return menu_mouse_x == 0 && currentMenu == &LoadDef; }
static int M_WriteDefaults(void) { return success; }
${dsdaSave}
${query}
typedef uint32_t Uint32;
typedef uint16_t Uint16;
enum { SDL_MOUSEBUTTONDOWN = 1 };
#define SDL_BUTTON(b) (1u << ((b) - 1))
static Uint32 last_state;
static Uint32 SDL_GetMouseState(void *x, void *y) { return last_state; }
static Uint32 I_SDLtoDoomMouseState(Uint32 buttons) { return buttons; }
static int event_button(int type) {
  struct input { int type; struct { int button, x, y; } button; } press = { type, {1, 287, 109} }, *Event = &press;
  struct { struct { int i; } data1, data2; } event;
  ${mouse}
  assert(event.data2.i == (287 | 109 << 16));
  return event.data1.i;
}
int main(void) {
  SkillDef.menuitems[0] = SkillDef.menuitems[1] = (menuitem_t){1, M_ChooseSkill};
  currentMenu = &MainDef;
  assert(I_BrowserMenuActive() && !I_BrowserMenuCaptureTarget(0, 30));
  currentMenu = &SkillDef;
  assert(I_BrowserMenuCaptureTarget(0, 30) == 2);
  assert(menu_mouse_x == 11 && menu_mouse_y == 18 && !menu_mouse_in_viewport);
  assert(!I_BrowserMenuCaptureTarget(1, 30));
  assert(!I_BrowserMenuCaptureTarget(3, 30));
  assert(!I_BrowserMenuCaptureTarget(-1, 30));
  messageToPrint = messageNeedsInput = 1;
  assert(!I_BrowserMenuCaptureTarget(0, 30));
  messageRoutine = M_VerifySkill;
  assert(I_BrowserMenuCaptureTarget(0, 30) == 1);
  messageToPrint = 0;
  currentMenu = &LoadDef;
  LoadDef.menuitems[0].routine = M_LoadSelect;
  assert(!I_BrowserMenuCaptureTarget(0, 30));
  LoadDef.menuitems[0].status = 1;
  assert(I_BrowserMenuCaptureTarget(0, 30) == 0x10008);
  assert(!I_BrowserMenuCaptureTarget(0, 40));
  delete_verify = 1;
  assert(!I_BrowserMenuCaptureTarget(0, 30));
  delete_verify = 0; can_load = 0;
  assert(!I_BrowserMenuCaptureTarget(0, 30));
  can_load = 1; enabled = 0;
  assert(!I_BrowserMenuCaptureTarget(0, 30));
  assert(!I_BrowserSaveDefaults());
  success = 1;
  assert(I_BrowserSaveDefaults());
  last_state = 2;
  assert(event_button(1) == 3 && event_button(0) == 2);
  last_state = 3;
  assert(event_button(0) == 2 && event_button(1) == 3);
}
`);
  const back = excerpt(zan, 'src/menu/menu.cpp', 'static const int BROWSER_TEST_BACK_TARGET', '//====')
    .replace('#endif', '');
  const save = excerpt(zan, 'src/m_misc.cpp', 'extern "C" EMSCRIPTEN_KEEPALIVE int I_BrowserSaveDefaults', '#endif');
  check('c++', `
#include <cassert>
#include <cstddef>
#define EMSCRIPTEN_KEEPALIVE
#define __EMSCRIPTEN__ 1
#define RUNTIME_CLASS(c) 1
enum { MENU_Off, MENU_On, c_down, c_falling, GS_LEVEL, NETSTATE_CLIENT, CTS_ACTIVE };
int menuactive = MENU_On, m_use_mouse = 1, BackbuttonAlpha = 1, ConsoleState, paused;
int gamestate = GS_LEVEL, consoleplayer, m_show_backbutton, CleanXfac = 2, CleanYfac = 2;
int connected = CTS_ACTIVE, success, configuration, calls;
int *GameConfig;
int M_SaveDefaults(void *path) { ++calls; assert(!path); return success; }
int CHAT_GetChatMode() { return 0; }
int NETWORK_GetState() { return NETSTATE_CLIENT; }
int CLIENT_GetConnectionState() { return connected; }
struct { int mo; } players[] = {{1}};
struct { int mBackButton; } gameinfo;
struct FTexture { int GetScaledWidth(){return 20;} int GetScaledHeight(){return 10;} } texture;
FTexture *TexMan(int index) { return &texture; }
struct Screen { int GetWidth(){return 800;} int GetHeight(){return 600;} } canvas, *screen = &canvas;
struct DMenu {
  static DMenu *CurrentMenu;
  DMenu *mParentMenu = nullptr;
  bool mBackbuttonSelected = false;
  bool regular = true;
  bool IsKindOf(int c) { return regular; }
  bool MouseEventBack(int type, int x, int y);
  void MenuEvent(int key, bool controller) { ++calls; }
  enum { MOUSE_Release = 2, MKEY_Back };
} menu;
DMenu *DMenu::CurrentMenu = &menu;
${back}
${save}
int main() {
  assert(I_BrowserMenuActive() && I_BrowserMenuCaptureTarget(10, 3));
  assert(!menu.mBackbuttonSelected && !calls);
  assert(!I_BrowserMenuCaptureTarget(40, 3));
  m_show_backbutton = 3;
  assert(!I_BrowserMenuCaptureTarget(10, 3) && I_BrowserMenuCaptureTarget(799, 599));
  menu.mParentMenu = &menu;
  assert(!I_BrowserMenuCaptureTarget(799, 599));
  menu.mParentMenu = nullptr;
  menu.regular = false;
  assert(!I_BrowserMenuCaptureTarget(799, 599));
  menu.regular = true;
  connected = 0;
  assert(!I_BrowserMenuCaptureTarget(799, 599));
  connected = CTS_ACTIVE; BackbuttonAlpha = 0;
  assert(!I_BrowserMenuCaptureTarget(799, 599));
  assert(!I_BrowserSaveDefaults() && !calls);
  GameConfig = &configuration;
  assert(!I_BrowserSaveDefaults() && calls == 1);
  success = 1;
  assert(I_BrowserSaveDefaults() && calls == 2 && GameConfig == &configuration);
}
`);
  console.log('PASS DSDA and Zandronum native menu targets, button edge preservation and preference results');
} finally {
  fs.rmSync(temp, { recursive: true, force: true });
}
