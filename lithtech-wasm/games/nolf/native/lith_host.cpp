#define _CLIENTBUILD 1
#include "lith_host.h"

typedef int LTBOOL;
#define LTTRUE 1
#define LTFALSE 0
#include "lith_image.h"
#include "lith_rez.h"
#include "rez_probe.h"
#include "world_v66.h"
#include "world_render.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

static constexpr int kWidth = 640;
static constexpr int kHeight = 480;
static constexpr uint32_t kInk = 0xff441c15u;
static constexpr uint32_t kInkSel = 0xff40ffffu;

enum HostState {
  kLauncher = 0,
  kMenu = 1,
  kLoading = 2,
  kGameplay = 3,
  kPaused = 4,
  kDebrief = 5,
  kCrashed = 6
};

enum Screen { kSplash = 0, kMain = 1, kSingle = 2, kNotice = 3, kPause = 4, kLevels = 5 };
static constexpr int kPageSize = 7;

struct MissionInfo {
  std::string tag;
  std::string objectives;
  std::string weapons;
  std::string gadgets;
  std::string level0;
};

struct Host {
  int state = kLauncher;
  Screen screen = kSplash;
  int cursor = 0;
  Screen back_screen = kMain;
  std::string data_dir;
  std::string save_path;
  int save_serial = 0;
  int save_errors = 0;
  std::string missions_text;
  std::string weapons_text;
  MissionInfo mission;
  float weapon_damage = 20;
  std::string weapon_name = "P38";
  std::string gadget_name = "Coin";
  int objectives_total = 0;
  uint32_t last_crc = 0;
  LithImage splash;
  LithImage mainmenu;
  LithImage logo;
  LithImage operative;
  LithImage henchmen;
  LithImage mission_photo;
  LithFont font;
  std::vector<LithImage> textures;
  std::string menu_art = "none";
  std::string notice;
  LithRez rez;
  WorldV66 world;
  std::vector<std::string> levels;
  std::string current_level;
  int level_page = 0;
  bool free_camera = false;
  float spawn_x = 0, spawn_eye = 0, spawn_z = 0;
  float px = 0, py = 64, pz = 0;
  float yaw = 0, pitch = 0;
  uint32_t controls = 0;
};

static Host g;

static std::string field_in_tag(const std::string &text, const std::string &tag,
                               const char *key) {
  const std::string header = "[" + tag + "]";
  auto start = text.find(header);
  if (start == std::string::npos) return {};
  auto stop = text.find("\n[", start + header.size());
  if (stop == std::string::npos) stop = text.size();
  const std::string block = text.substr(start, stop - start);
  auto line = block.find(key);
  while (line != std::string::npos) {
    const bool bound = line == 0 || block[line - 1] == '\n' || block[line - 1] == '\r';
    if (bound) break;
    line = block.find(key, line + 1);
  }
  if (line == std::string::npos) return {};
  auto eq = block.find('=', line);
  if (eq == std::string::npos || eq > line + 64) return {};
  eq += 1;
  while (eq < block.size() && (block[eq] == ' ' || block[eq] == '\t')) ++eq;
  if (eq < block.size() && block[eq] == '"') {
    const auto endq = block.find('"', eq + 1);
    if (endq == std::string::npos) return {};
    return block.substr(eq + 1, endq - eq - 1);
  }
  auto end = block.find_first_of("\n\r", eq);
  if (end == std::string::npos) end = block.size();
  std::string v = block.substr(eq, end - eq);
  while (!v.empty() && (v.back() == ' ' || v.back() == '\t')) v.pop_back();
  return v;
}

static int count_csv(const std::string &s) {
  if (s.empty()) return 0;
  int n = 1;
  for (char c : s) {
    if (c == ',') ++n;
  }
  return n;
}

static float parse_ammo_damage(const std::string &text, const char *ammo) {
  const std::string needle = std::string("Name= \"") + ammo + "\"";
  auto pos = text.find(needle);
  if (pos == std::string::npos) return 20.0f;
  const auto inst = text.find("InstDamage", pos);
  if (inst == std::string::npos || inst > pos + 800) return 20.0f;
  const auto eq = text.find('=', inst);
  if (eq == std::string::npos) return 20.0f;
  return std::strtof(text.c_str() + eq + 1, nullptr);
}

static MissionInfo parse_mission(const std::string &text, const char *tag) {
  MissionInfo m;
  m.tag = tag;
  m.objectives = field_in_tag(text, tag, "ObjectiveIds");
  m.weapons = field_in_tag(text, tag, "DefaultWeapons");
  m.gadgets = field_in_tag(text, tag, "DefaultGadgets");
  m.level0 = field_in_tag(text, tag, "Level0");
  return m;
}

static const char *art_name() {
  switch (g.screen) {
    case kSplash: return "splash";
    case kMain: return "main";
    case kSingle: return "single";
    case kNotice: return "notice";
    case kPause: return "pause";
    case kLevels: return "levels";
  }
  return "none";
}

static void show(Screen s, int cursor = 0) {
  g.screen = s;
  g.cursor = cursor;
  g.menu_art = art_name();
}

static void show_notice(const char *text, Screen back) {
  g.notice = text ? text : "";
  g.back_screen = back;
  show(kNotice, 0);
}

static bool load_menu_art(const LithRez &rez) {
  std::string bytes;
  if (rez.read_path("MENU/ART/SPLASH", "PCX", &bytes) &&
      lith_decode_pcx(bytes, &g.splash) && g.splash.w >= 320) {
    g.menu_art = "splash";
  }
  bytes.clear();
  if (rez.read_path("MENU/SPRTEX/BRIEFINGBACKGROUND", "DTX", &bytes)) {
    lith_decode_dtx32(bytes, &g.mainmenu);
  }
  bytes.clear();
  if (rez.read_path("MENU/SPRTEX/NOLF", "DTX", &bytes)) {
    lith_decode_dtx32(bytes, &g.logo);
  }
  bytes.clear();
  if (rez.read_path("MENU/SPRTEX/OPERATIVE", "DTX", &bytes)) {
    lith_decode_dtx32(bytes, &g.operative);
  }
  bytes.clear();
  if (rez.read_path("MENU/SPRTEX/HENCHMEN","DTX",&bytes))
    lith_decode_dtx32(bytes,&g.henchmen);
  return g.menu_art == "splash" && !g.mainmenu.rgba.empty() &&
         rez.read_path("INTERFACE/FONTS/FONT_TITLE","PCX",&bytes) &&
         lith_decode_font(bytes,&g.font);
}

extern "C" int lith_host_init(const char *data_dir) {
  Host next;
  next.data_dir = data_dir ? data_dir : ".";
  if (!next.rez.open_dir(next.data_dir.c_str())) {
    g.state = kCrashed;
    return 0;
  }
  g = std::move(next);
  if (const auto *probe = g.rez.find("MENU/ART/SPLASH", "PCX")) {
    g.last_crc = nolf_crc32(reinterpret_cast<const uint8_t *>(probe->archive.c_str()),
                            probe->archive.size());
  }
  g.rez.read_path("ATTRIBUTES/MISSIONS", "TXT", &g.missions_text);
  g.rez.read_path("ATTRIBUTES/WEAPONS", "TXT", &g.weapons_text);
  if (g.missions_text.empty()) {
    g.state = kCrashed;
    return 0;
  }
  if (!load_menu_art(g.rez)) { g.state = kCrashed; return 0; }

  const auto mission1 = parse_mission(g.missions_text, "Mission1");
  const auto mission0 = parse_mission(g.missions_text, "Mission0");
  g.mission = !mission1.weapons.empty() ? mission1 : mission0;
  const auto *first = g.rez.find(g.mission.level0.c_str(),"DAT");
  if (!first) { g.state = kCrashed; return 0; }
  g.mission.level0 = first->path;
  for (const auto &entry : g.rez.items())
    if (entry.type == LithRez::type_from_str("DAT") && entry.path.find("WORLDS/")==0)
      g.levels.push_back(entry.path);
  // Keep the main and training levels together before the bonus and
  // multiplayer maps. Use the archive paths, never guessed filenames.
  std::sort(g.levels.begin(),g.levels.end(),[](const auto &a,const auto &b) {
    const auto depthA = std::count(a.begin(),a.end(),'/');
    const auto depthB = std::count(b.begin(),b.end(),'/');
    return depthA == depthB ? a < b : depthA < depthB;
  });
  if (g.levels.empty()) { g.state = kCrashed; return 0; }
  if (!g.mission.weapons.empty()) {
    const auto comma = g.mission.weapons.find(',');
    g.weapon_name = g.mission.weapons.substr(0, comma);
  }
  if (!g.mission.gadgets.empty()) {
    const auto comma = g.mission.gadgets.find(',');
    g.gadget_name = g.mission.gadgets.substr(0, comma);
  }
  g.weapon_damage = parse_ammo_damage(g.weapons_text, "9mm fmj");
  if (g.weapon_damage <= 0) g.weapon_damage = 20;
  g.objectives_total = count_csv(g.mission.objectives);
  if (g.objectives_total <= 0) g.objectives_total = 1;

  std::string photo = field_in_tag(g.missions_text, g.mission.tag, "Photo");
  if (!photo.empty()) {
    std::string bytes;
    if (g.rez.read_path(photo.c_str(), "PCX", &bytes)) {
      lith_decode_pcx(bytes, &g.mission_photo);
    }
  }

  g.state = kMenu;
  show(kSplash);
  return 1;
}

extern "C" void lith_host_shutdown(void) { g = Host{}; }

extern "C" int lith_host_state(void) { return g.state; }

extern "C" int lith_host_texture_count(void) {
  return std::count_if(g.textures.begin(), g.textures.end(),
                       [](const auto &image){ return !image.rgba.empty(); });
}

extern "C" void lith_host_set_save_path(const char *path) {
  g.save_path = path ? path : "";
}

extern "C" int lith_host_save_serial(void) { return g.save_serial; }
extern "C" int lith_host_save_errors(void) { return g.save_errors; }

static void resume() {
  g.state = kGameplay;
  g.controls = 0;
  g.menu_art = "world";
}

static bool load_world(const std::string &level, const float *camera = nullptr) {
  const auto fits = [camera](const WorldV66 &w) {
    return !camera || (camera[0] >= w.minx && camera[0] <= w.maxx &&
                       camera[1] >= w.miny && camera[1] <= w.maxy &&
                       camera[2] >= w.minz && camera[2] <= w.maxz);
  };
  if (g.world.ok && g.current_level == level) return fits(g.world);
  std::string dat;
  WorldV66 world;
  if (!g.rez.read_path(level.c_str(), "DAT", &dat) ||
      !world_v66_load(dat,&world) || !fits(world)) return false;
  g.world = std::move(world);
  g.current_level = level;
  g.spawn_x = g.world.start_x;
  g.spawn_eye = g.world.start_y+41; // PlayerShared.h, non-scuba offset
  g.spawn_z = g.world.start_z;
  // The static viewer has no moving platforms. A start with no supporting
  // floor uses a free camera at the authored coordinates.
  g.free_camera = !world_v66_place(g.world,g.spawn_x,g.spawn_eye,g.spawn_z);
  g.textures.clear();
  g.textures.resize(g.world.textures.size());
  for (size_t i=0; i<g.world.textures.size(); ++i) {
    std::string dtx;
    if (g.rez.read_path(g.world.textures[i].c_str(), "DTX", &dtx))
      lith_decode_dtx32(dtx, &g.textures[i]);
  }
  return true;
}

static float opening_yaw() {
  // Some starts face a scripted scene or the sky. When the authored view
  // shows too little static geometry, turn toward the surrounding map.
  constexpr int w=80, h=60;
  uint32_t sample[w*h];
  const auto coverage = [&](float yaw) {
    render_v66(g.world,g.textures,g.px,g.py,g.pz,yaw,0,sample,w,h);
    int lit=0, detail=0;
    int previous=0;
    for (auto pixel : sample) {
      const int brightness = (pixel&255)+((pixel>>8)&255)+((pixel>>16)&255);
      if (pixel != 0xff76665cu && brightness>12) {
        ++lit;
        if (std::abs(brightness-previous)>8) ++detail;
      }
      previous=brightness;
    }
    return lit+detail;
  };
  float result = g.world.start_yaw;
  int best = coverage(result);
  if (best >= w*h/3) return result;
  for (int i=1; i<8; ++i) {
    const float yaw=g.world.start_yaw+i*.78539816f;
    const int score=coverage(yaw);
    if (score>best) { best=score; result=yaw; }
  }
  return result;
}

static void explore(const std::string &level) {
  if (!load_world(level)) {
    show_notice("Cannot open level.",g.screen);
    return;
  }
  g.px = g.spawn_x;
  g.py = g.spawn_eye;
  g.pz = g.spawn_z;
  g.yaw = opening_yaw();
  g.pitch = 0;
  resume();
}

static int pages() { return (int(g.levels.size()) + kPageSize - 1)/kPageSize; }
static int page_count() { return std::min(kPageSize,int(g.levels.size())-g.level_page*kPageSize); }

static int confirm() {
  if (g.state != kMenu && g.state != kPaused) return 0;
  if (g.screen == kPause) {
    if (g.cursor == 0) resume();
    else if (g.cursor == 1) {
      if (lith_host_save(g.save_path.c_str())) resume();
      else show_notice("Cannot save view.", kPause);
    } else if (g.cursor == 2) {
      if (!lith_host_load(g.save_path.c_str())) show_notice("No saved view.", kPause);
    } else {
      g.state = kMenu;
      show(kMain);
    }
    return 1;
  }
  if (g.screen == kSplash) {
    show(kMain, 0);
    return 1;
  }
  if (g.screen == kMain) {
    if (g.cursor == 0) {
      show(kSingle, 0);
      return 1;
    }
    if (g.cursor == 1) {
      if (!lith_host_load(g.save_path.c_str())) show_notice("No saved view.", kMain);
      return 1;
    }
    if (g.cursor == 2) {
      show_notice("WASD WALK\nSHIFT RUN\nF6 SAVE VIEW\nF9 RESTORE VIEW\nESC PAUSE", kMain);
      return 1;
    }
    show(kSplash);
    return 1;
  }
  if (g.screen == kSingle) {
    if (g.cursor == 0) explore(g.mission.level0);
    else if (g.cursor == 1) show(kLevels);
    else if (g.cursor == 2) {
      if (!lith_host_load(g.save_path.c_str())) show_notice("No saved view.", kSingle);
    } else show(kMain, 0);
    return 1;
  }
  if (g.screen == kLevels) {
    const int count = page_count();
    if (g.cursor < count) explore(g.levels[g.level_page*kPageSize+g.cursor]);
    else if (g.cursor == count+2) show(kSingle,1);
    else {
      g.level_page = (g.level_page+pages()+(g.cursor == count ? 1 : -1))%pages();
      show(kLevels);
    }
    return 1;
  }
  if (g.screen == kNotice) {
    show(g.back_screen, 0);
    return 1;
  }
  return 0;
}

extern "C" int lith_host_confirm(void) { return confirm(); }

extern "C" int lith_host_new_game(void) { return confirm(); }

static int menu_rows() {
  if (g.state != kMenu && g.state != kPaused) return 0;
  if (g.screen == kMain) return 4;
  if (g.screen == kSingle) return 4;
  if (g.screen == kLevels) return page_count()+3;
  if (g.screen == kPause) return 4;
  return 0;
}

extern "C" int lith_host_menu_point(int x, int y) {
  if (g.state != kMenu && g.state != kPaused) return 0;
  if (g.screen == kSplash || g.screen == kNotice) return 1;
  if (x < 46 || x >= (g.screen == kLevels ? 510 : 300) ||
      y < 142 || y >= 142 + menu_rows()*32) return 0;
  g.cursor = (y-142)/32;
  return 1;
}

extern "C" void lith_host_menu_move(int delta) {
  const int n = menu_rows();
  if (!n || delta == 0) return;
  g.cursor = (g.cursor + delta) % n;
  if (g.cursor < 0) g.cursor += n;
}

extern "C" void lith_host_back(void) {
  if (g.state == kGameplay) {
    g.controls = 0;
    g.state = kPaused;
    show(kPause);
    return;
  }
  if (g.state == kPaused && g.screen == kPause) { resume(); return; }
  if (g.state != kMenu && g.state != kPaused) return;
  if (g.screen == kNotice) show(g.back_screen, 0);
  else if (g.screen == kLevels) show(kSingle,1);
  else if (g.screen == kSingle) show(kMain, 0);
  else if (g.screen == kMain) show(kSplash);
}

extern "C" void lith_host_tick(float dt) {
  if (g.state != kGameplay) return;
  if (dt < 0) dt = 0;
  if (dt > 0.1f) dt = 0.1f;
  const int run = (g.controls & (1u << 9)) != 0;
  float speed = run ? 160.0f : 90.0f;
  float fx = std::sin(g.yaw), fz = std::cos(g.yaw);
  float rx = std::cos(g.yaw), rz = -std::sin(g.yaw);
  float mx = 0, mz = 0;
  if (g.controls & 1) { mx += fx; mz += fz; }
  if (g.controls & 2) { mx -= fx; mz -= fz; }
  if (g.controls & 4) { mx += rx; mz += rz; }
  if (g.controls & 8) { mx -= rx; mz -= rz; }
  const float mag = std::sqrt(mx * mx + mz * mz);
  if (!(mag > 0 && dt > 0)) return;
  const float distance = speed*dt/mag;
  if (g.free_camera) {
    const float forward = (mx*fx+mz*fz);
    const float flat = forward*(std::cos(g.pitch)-1);
    g.px = std::clamp(g.px+(mx+flat*fx)*distance,g.world.minx,g.world.maxx);
    g.py = std::clamp(g.py+forward*std::sin(g.pitch)*distance,g.world.miny,g.world.maxy);
    g.pz = std::clamp(g.pz+(mz+flat*fz)*distance,g.world.minz,g.world.maxz);
  } else {
    world_v66_walk(g.world,g.px,g.py,g.pz,mx*distance,mz*distance);
  }
}

extern "C" void lith_host_look(float yaw_delta, float pitch_delta) {
  if (g.state != kGameplay) return;
  g.yaw += yaw_delta;
  g.pitch += pitch_delta;
  if (g.pitch < -1.2f) g.pitch = -1.2f;
  if (g.pitch > 1.2f) g.pitch = 1.2f;
}

extern "C" void lith_host_set_controls(uint32_t flags) { g.controls = flags; }

extern "C" float lith_host_player_x(void) { return g.px; }
extern "C" float lith_host_player_y(void) { return g.py; }
extern "C" float lith_host_player_z(void) { return g.pz; }
extern "C" float lith_host_player_yaw(void) { return g.yaw; }
extern "C" float lith_host_player_pitch(void) { return g.pitch; }
extern "C" int lith_host_objectives_total(void) { return g.objectives_total; }
extern "C" float lith_host_weapon_damage(void) { return g.weapon_damage; }
extern "C" const char *lith_host_weapon_name(void) { return g.weapon_name.c_str(); }
extern "C" const char *lith_host_gadget_name(void) { return g.gadget_name.c_str(); }
extern "C" const char *lith_host_mission_level(void) {
  return g.current_level.empty() ? g.mission.level0.c_str() : g.current_level.c_str();
}
extern "C" int lith_host_level_count(void) { return int(g.levels.size()); }
extern "C" uint32_t lith_host_last_crc(void) { return g.last_crc; }
extern "C" int lith_host_frame_width(void) { return kWidth; }
extern "C" int lith_host_frame_height(void) { return kHeight; }
extern "C" const char *lith_host_menu_art(void) { return g.menu_art.c_str(); }

// This is a DAT viewer bookmark. It deliberately uses its own format and
// filename so it cannot be mistaken for, or replace, a retail campaign save.
struct View {
  char magic[8];
  uint32_t level;
  float x, y, z, yaw, pitch;
  uint32_t checksum;
};
static uint32_t level_id(const std::string &level) {
  return nolf_crc32(reinterpret_cast<const uint8_t *>(level.data()),level.size());
}
extern "C" int lith_host_save(const char *path) {
  if ((g.state != kGameplay && g.state != kPaused) || !path || !*path) return 0;
  View view = {"LT66V1", level_id(g.current_level), g.px, g.py, g.pz, g.yaw, g.pitch, 0};
  view.checksum = nolf_crc32(reinterpret_cast<const uint8_t *>(&view), offsetof(View, checksum));
  const std::string tmp = std::string(path) + ".tmp";
  FILE *f = std::fopen(tmp.c_str(), "wb");
  if (!f) { ++g.save_errors; return 0; }
  const bool written = std::fwrite(&view, sizeof(view), 1, f) == 1;
  if (std::fclose(f) != 0 || !written || std::rename(tmp.c_str(),path) != 0) {
    std::remove(tmp.c_str());
    ++g.save_errors;
    return 0;
  }
  ++g.save_serial;
  return 1;
}

extern "C" int lith_host_load(const char *path) {
  if (!path || !*path || g.mission.level0.empty()) return 0;
  FILE *f = std::fopen(path, "rb");
  if (!f) return 0;
  View view = {};
  const bool read = std::fread(&view, sizeof(view), 1, f) == 1 && std::fgetc(f) == EOF;
  std::fclose(f);
  if (!read || std::memcmp(view.magic,"LT66V1",7) ||
      nolf_crc32(reinterpret_cast<const uint8_t *>(&view), offsetof(View,checksum)) != view.checksum ||
      !std::isfinite(view.yaw) || !std::isfinite(view.pitch) || std::fabs(view.pitch) > 1.2f)
    return 0;
  const auto level = std::find_if(g.levels.begin(),g.levels.end(),
                                 [&view](const auto &path){ return level_id(path) == view.level; });
  const float point[] = {view.x,view.y,view.z};
  if (level == g.levels.end() || !load_world(*level,point)) return 0;
  g.px = view.x; g.py = view.y; g.pz = view.z;
  g.yaw = view.yaw; g.pitch = view.pitch;
  resume();
  return 1;
}

static uint32_t pack(int r, int gch, int b) {
  return uint32_t(r) | (uint32_t(gch) << 8) | (uint32_t(b) << 16) | 0xff000000u;
}

static void draw_chrome(uint32_t *pixels, int width, int height) {
  lith_scale_blit(pixels, width, height, g.mainmenu);
  if (g.screen == kLevels) return;
  if (g.logo.w > 0) {
    lith_blit(pixels, width, height, g.logo, width - g.logo.w - 36, -12, true);
  }
  if (g.operative.w > 0) {
    lith_blit(pixels, width, height, g.operative, width - g.operative.w - 36, -16, false);
  }
  lith_blit(pixels,width,height,g.henchmen,width-g.henchmen.w-36,205,false);
}

static void item(uint32_t *pixels, int width, int height, const char *label, int x, int y,
                 int index) {
  const uint32_t color = index == g.cursor ? kInkSel : kInk;
  if (index == g.cursor) {
    lith_fill(pixels, width, height, x - 8, y - 6, g.screen == kLevels ? 464 : 250, 32, kInk);
  }
  lith_draw_text(pixels, width, height, g.font, label, x, y-6, color);
}

static void draw_notice(uint32_t *pixels, int width, int height) {
  draw_chrome(pixels, width, height);
  lith_fill(pixels, width, height, 40, 130, 310, 180, pack(255,235,170));
  if (g.mission_photo.w > 0) {
    lith_blit(pixels, width, height, g.mission_photo, 400, 140, false);
  }
  int y = 146;
  std::string line;
  for (size_t i = 0; i <= g.notice.size(); ++i) {
    if (i == g.notice.size() || g.notice[i] == '\n') {
      lith_draw_text(pixels, width, height, g.font, line.c_str(), 52, y, kInk);
      y += 30;
      line.clear();
    } else {
      line.push_back(g.notice[i]);
    }
  }
}

extern "C" void lith_host_render(uint32_t *pixels, int width, int height) {
  if (!pixels || width < 2 || height < 2) return;
  if (g.state == kGameplay) {
    render_v66(g.world, g.textures, g.px, g.py, g.pz, g.yaw, g.pitch, pixels, width, height);
    return;
  }
  if (g.screen == kSplash && g.splash.w > 0) {
    if (g.splash.w == width && g.splash.h == height) {
      std::memcpy(pixels, g.splash.rgba.data(),
                  size_t(width) * size_t(height) * sizeof(uint32_t));
    } else {
      lith_scale_blit(pixels, width, height, g.splash);
    }
    return;
  }
  if (g.screen == kNotice) {
    draw_notice(pixels, width, height);
    return;
  }
  draw_chrome(pixels, width, height);
  if (g.screen == kMain) {
    // Official FolderMain positions from Attributes/Layout.txt.
    item(pixels, width, height, "Single player", 54, 148, 0);
    item(pixels, width, height, "Continue", 54, 180, 1);
    item(pixels, width, height, "Controls", 54, 212, 2);
    item(pixels, width, height, "Back", 54, 244, 3);
    return;
  }
  if (g.screen == kSingle) {
    lith_draw_text(pixels, width, height, g.font, "SINGLE PLAYER", 52, 18, kInk);
    item(pixels, width, height, "Explore level", 54, 148, 0);
    item(pixels, width, height, "Choose level", 54, 180, 1);
    item(pixels, width, height, "Restore view", 54, 212, 2);
    item(pixels, width, height, "Back", 54, 244, 3);
  }
  if (g.screen == kLevels) {
    const std::string title = "LEVELS " + std::to_string(g.level_page+1) + "/" + std::to_string(pages());
    lith_draw_text(pixels,width,height,g.font,title.c_str(),52,18,kInk);
    const int count = page_count();
    lith_fill(pixels,width,height,38,136,480,(count+3)*32+12,pack(255,235,170));
    for (int i=0; i<count; ++i) {
      const auto &path = g.levels[g.level_page*kPageSize+i];
      std::string name = path.substr(path.find_last_of('/')+1,25);
      std::replace(name.begin(),name.end(),'_',' ');
      item(pixels,width,height,name.c_str(),54,148+i*32,i);
    }
    item(pixels,width,height,"Next page",54,148+count*32,count);
    item(pixels,width,height,"Previous page",54,180+count*32,count+1);
    item(pixels,width,height,"Back",54,212+count*32,count+2);
  }
  if (g.screen == kPause) {
    lith_draw_text(pixels,width,height,g.font,g.free_camera ? "FREE CAMERA" : "WALK",52,18,kInk);
    item(pixels, width, height, "Resume", 54, 148, 0);
    item(pixels, width, height, "Save view", 54, 180, 1);
    item(pixels, width, height, "Restore view", 54, 212, 2);
    item(pixels, width, height, "Main menu", 54, 244, 3);
  }
}
