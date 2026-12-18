#include "lith_host.h"

#include <cmath>
#include <cstdio>
#include <cstring>
#include <set>
#include <string>
#include <vector>

static int fail(const char *msg) {
  std::fprintf(stderr, "FAIL %s\n", msg);
  return 1;
}

int main(int argc, char **argv) {
  if (argc < 3) {
    std::fprintf(stderr, "usage: lith_cli <data-dir> <scenario>\n");
    return 2;
  }
  const char *dir = argv[1];
  const char *scenario = argv[2];
  if (!lith_host_init(dir)) return fail("init");
  if (lith_host_state() != 1) return fail("menu");

  if (std::strcmp(scenario, "render") == 0) {
    std::vector<uint32_t> pixels(640 * 480);
    lith_host_render(pixels.data(), 640, 480);
    int painted = 0, minx = 640, miny = 480, maxx = 0, maxy = 0;
    for (int y = 0; y < 480; ++y) {
      for (int x = 0; x < 640; ++x) {
        const uint32_t p = pixels[y * 640 + x];
        const int r = int(p & 255), g = int((p >> 8) & 255), b = int((p >> 16) & 255);
        if (r + g + b > 12) {
          painted++;
          if (x < minx) minx = x;
          if (y < miny) miny = y;
          if (x > maxx) maxx = x;
          if (y > maxy) maxy = y;
        }
      }
    }
    if (painted < 640 * 480 / 2) return fail("render-empty");
    if (maxx - minx < 400 || maxy - miny < 300) return fail("render-bbox");
    std::printf("render ok painted=%d bbox=%d,%d-%d,%d art=%s\n", painted, minx, miny,
                maxx, maxy, lith_host_menu_art());
    return 0;
  }

  if (std::strcmp(scenario, "menu") == 0) {
    std::printf("state=menu art=%s weapon=%s gadget=%s level=%s damage=%g objectives=%d\n",
                lith_host_menu_art(), lith_host_weapon_name(), lith_host_gadget_name(),
                lith_host_mission_level(), lith_host_weapon_damage(),
                lith_host_objectives_total());
    return 0;
  }

  if (std::strcmp(scenario, "main") == 0) {
    if (!lith_host_confirm()) return fail("confirm-splash");
    if (std::strcmp(lith_host_menu_art(), "main") != 0) return fail("art-main");
    if (lith_host_state() != 1) return fail("still-menu");
    std::printf("main ok art=%s\n", lith_host_menu_art());
    return 0;
  }

  if (std::strcmp(scenario, "single") == 0) {
    lith_host_confirm();
    if (!lith_host_confirm()) return fail("confirm-single");
    if (std::strcmp(lith_host_menu_art(), "single") != 0) return fail("art-single");
    if (lith_host_state() != 1) return fail("still-menu");
    std::printf("single ok art=%s\n", lith_host_menu_art());
    return 0;
  }

  if (std::strcmp(scenario, "play") == 0) {
    lith_host_confirm();
    lith_host_confirm();
    if (!lith_host_confirm()) return fail("start-mission");
    if (lith_host_state() != 3) return fail("gameplay");
    if (std::strcmp(lith_host_menu_art(), "world") != 0) return fail("art-world");
    const float x0 = lith_host_player_x();
    const float z0 = lith_host_player_z();
    lith_host_look(0.25f, 0);
    lith_host_set_controls(1);
    lith_host_tick(0.25f);
    lith_host_set_controls(0);
    if (lith_host_player_x() == x0 && lith_host_player_z() == z0) return fail("move");
    std::printf("play ok art=%s x=%g z=%g yaw=%g\n", lith_host_menu_art(),
                lith_host_player_x(), lith_host_player_z(), lith_host_player_yaw());
    return 0;
  }

  if (std::strcmp(scenario, "worlds") == 0) {
    const int total = lith_host_level_count();
    if (!total) return fail("empty-world-list");
    lith_host_confirm(); // splash
    std::set<std::string> opened;
    std::vector<uint32_t> pixels(320*240);
    int visible = 0, movable = 0;
    for (int i=0; i<total; ++i) {
      lith_host_confirm(); // main
      lith_host_menu_move(1);
      lith_host_confirm(); // choose level
      if (std::strcmp(lith_host_menu_art(),"levels")) return fail("level-list");
      if (i && i%7 == 0) {
        lith_host_menu_move(7);
        lith_host_confirm();
      }
      lith_host_menu_move(i%7);
      lith_host_confirm();
      if (lith_host_state() != 3 || !lith_host_texture_count()) return fail("world-load");
      if (!opened.insert(lith_host_mission_level()).second) return fail("world-duplicate");
      lith_host_render(pixels.data(),320,240);
      bool colored = false;
      for (auto pixel : pixels) if (pixel != pixels[0]) { colored = true; break; }
      if (colored) ++visible;
      else std::fprintf(stderr,"Uniform start view in %s color %08x\n",lith_host_mission_level(),pixels[0]);
      const float x = lith_host_player_x(), z = lith_host_player_z();
      for (int direction=1; direction<=8; direction*=2) {
        lith_host_set_controls(direction);
        lith_host_tick(.1f);
        if (std::abs(lith_host_player_x()-x)+std::abs(lith_host_player_z()-z)>1) {
          ++movable;
          break;
        }
      }
      if (movable < i+1 && x == lith_host_player_x() && z == lith_host_player_z())
        std::fprintf(stderr,"Blocked start in %s y=%g\n",lith_host_mission_level(),lith_host_player_y());
      lith_host_back();
      lith_host_menu_move(3);
      lith_host_confirm(); // main menu
    }
    std::printf("worlds loaded=%zu nonuniform=%d movable=%d\n",opened.size(),visible,movable);
    if (movable != total) return fail("blocked-world");
    return visible == total ? 0 : fail("uniform-world");
  }

  if (std::strcmp(scenario, "traverse") == 0) {
    if (argc != 4) return fail("missing temporary bookmark path");
    const char *save = argv[3];
    for (int i=0; i<3; ++i)
      if (!lith_host_confirm()) return fail("enter-world");
    if (lith_host_state() != 3) return fail("no-world");
    if (lith_host_texture_count() < 90) return fail("missing-textures");
    std::vector<uint32_t> initial(640*480), moved(initial), restored(initial);
    lith_host_render(initial.data(),640,480);
    const float x0 = lith_host_player_x();
    // M01S01's hall runs along the Z axis. Face its solid northern section,
    // walk into the stone wall, then slide along it at running speed.
    lith_host_look(4.712389f-lith_host_player_yaw(),0);
    lith_host_set_controls(8|512);
    for (int i=0; i<6; ++i) lith_host_tick(.1f);
    lith_host_set_controls(1|512);
    for (int i=0; i<20; ++i) lith_host_tick(.1f);
    const float wall = lith_host_player_x();
    if (wall >= x0-30 || wall < 1152+14) return fail("wall-collision");
    const float z0 = lith_host_player_z();
    lith_host_set_controls(1|8|512);
    for (int i=0; i<6; ++i) lith_host_tick(.1f);
    if (std::fabs(wall-lith_host_player_x()) > 6 || lith_host_player_z() >= z0-30)
      return fail("wall-slide");
    lith_host_set_controls(0);
    lith_host_look(1.25f,-.09f);
    lith_host_render(moved.data(),640,480);
    if (initial == moved) return fail("static-render");
    lith_host_set_save_path(save);
    lith_host_back();
    if (lith_host_state() != 4) return fail("pause");
    lith_host_menu_move(1);
    if (!lith_host_confirm() || lith_host_save_serial() != 1 || lith_host_state() != 3)
      return fail("save");
    lith_host_shutdown();
    if (!lith_host_init(dir) || !lith_host_load(save) || lith_host_state() != 3)
      return fail("reopen");
    lith_host_render(restored.data(),640,480);
    if (moved != restored) return fail("restore-render");
    FILE *file = std::fopen(save,"r+b");
    if (!file || std::fseek(file,14,SEEK_SET)) return fail("open-bookmark");
    const int byte = std::fgetc(file);
    if (byte == EOF || std::fseek(file,14,SEEK_SET) || std::fputc(byte^1,file) == EOF ||
        std::fclose(file)) return fail("mutate-bookmark");
    if (lith_host_load(save)) return fail("bad-crc");
    lith_host_render(restored.data(),640,480);
    if (moved != restored) return fail("changed-on-rejected-load");
    std::printf("traverse ok wall=%g textures=%d bookmark verified\n",wall,lith_host_texture_count());
    return 0;
  }

  return fail("unknown-scenario");
}
