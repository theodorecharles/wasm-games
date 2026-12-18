// Standalone player exercising the same C++ frame buffer and WASM imports
// used by the engine's procedural material, without a material system.
#include "web-video.h"
#include <emscripten/emscripten.h>

static WebMovie probe;
extern "C" {
EMSCRIPTEN_KEEPALIVE int start_movie(const char *name,int flags) {
    return probe.open(name,flags) ? probe.id : 0;
}
EMSCRIPTEN_KEEPALIVE int tick_movie() { return probe.update(); }
EMSCRIPTEN_KEEPALIVE int ready_movie() { return probe.ready(); }
EMSCRIPTEN_KEEPALIVE uint8_t *pixels() { return probe.rgba; }
EMSCRIPTEN_KEEPALIVE void pause_movie(int paused) { if (probe.id) p2_movie_pause(probe.id,paused); }
EMSCRIPTEN_KEEPALIVE void seek_movie(float frame) { if (probe.id) p2_movie_seek(probe.id,frame); }
EMSCRIPTEN_KEEPALIVE void volume_movie(float gain) { if (probe.id) p2_movie_volume(probe.id,gain); }
EMSCRIPTEN_KEEPALIVE void end_movie() { probe.close(); }
EMSCRIPTEN_KEEPALIVE int resident() { return probe.id && p2_movie_resident(probe.id); }
EMSCRIPTEN_KEEPALIVE int cache_movie(const char *name,int load) { return p2_movie_cache(name,load); }
}
