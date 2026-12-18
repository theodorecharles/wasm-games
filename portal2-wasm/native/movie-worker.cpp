// Exercise the sync proxy used when Source calls the browser from a pthread.
// Keep the document's event loop free while the worker waits for frames.
#include "web-video.h"
#include <atomic>
#include <pthread.h>
#include <emscripten/emscripten.h>
#include <emscripten/threading.h>

namespace {
std::atomic<int> result{0};
constexpr char name[]="media/aperture_logo.bik";

int inspect() {
    if (emscripten_is_main_browser_thread()) return -1;
    WebMovie clip;
    if (!clip.open(name,7)) return -2; // muted, preload, loop
    const double deadline=emscripten_get_now()+6000;
    bool sought=false, delivered=false;
    while(emscripten_get_now()<deadline) {
        const int frame=clip.ready()?clip.update():0;
        if (frame<0) return -3;
        if (frame>0 && clip.rgba[clip.bytes-1]!=255) return -4;
        if (frame>0 && !sought) {
            p2_movie_pause(clip.id,1);
            p2_movie_volume(clip.id,0.25f);
            p2_movie_seek(clip.id,clip.count/2);
            sought=true;
        } else if (sought && frame==clip.count/2+1) {
            delivered=true;
        }
        if (delivered && p2_movie_resident(clip.id)) {
            p2_movie_cache(name,0);
            if (p2_movie_resident(clip.id)) return -5;
            p2_movie_pause(clip.id,0);
            return clip.current;
        }
        emscripten_thread_sleep(8);
    }
    return delivered ? -6 : -7;
}
void *run(void *) {
    const int frame=inspect();
    p2_movie_cache(nullptr,0);
    result.store(frame);
    return nullptr;
}
}
extern "C" {
EMSCRIPTEN_KEEPALIVE int worker_check() {
    int expected=0;
    if (!result.compare_exchange_strong(expected,1)) return 0;
    pthread_t thread;
    if (pthread_create(&thread,nullptr,run,nullptr)) {
        result.store(-8);
        return 0;
    }
    pthread_detach(thread);
    return 1;
}
EMSCRIPTEN_KEEPALIVE int worker_result() {return result.load();}
}
