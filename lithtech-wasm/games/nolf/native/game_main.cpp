#include "lith_host.h"

#include <cstdint>
#include <emscripten.h>

static uint32_t g_frame[640 * 480];
static uint32_t g_half[320 * 240];
static bool g_fast = false;

extern "C" {

EMSCRIPTEN_KEEPALIVE int lith_start(const char *dir) { return lith_host_init(dir); }

EMSCRIPTEN_KEEPALIVE void lith_set_detail(int fast) { g_fast = fast != 0; }

EMSCRIPTEN_KEEPALIVE void lith_present(void) {
  // Preserve menu hit coordinates and canvas dimensions across both modes.
  if (g_fast && lith_host_state() == 3) {
    lith_host_render(g_half, 320, 240);
    for (int y=0; y<480; ++y)
      for (int x=0; x<640; ++x) g_frame[y*640+x] = g_half[(y/2)*320+x/2];
    return;
  }
  lith_host_render(g_frame, lith_host_frame_width(), lith_host_frame_height());
}

EMSCRIPTEN_KEEPALIVE uint32_t *lith_frame(void) { return g_frame; }

}
