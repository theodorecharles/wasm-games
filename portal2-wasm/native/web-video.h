#pragma once
#include <stdint.h>
#include <stdlib.h>

// Only the browser main thread touches the DOM. Engine workers exchange
// handles and tightly packed RGBA pixels over Emscripten's shared heap.
extern "C" {
int p2_movie_open(const char *name, int flags, int *info);
int p2_movie_ready(int id);
int p2_movie_read(int id, uint8_t *dest, int bytes);
void p2_movie_pause(int id, int paused);
void p2_movie_seek(int id, float frame);
void p2_movie_volume(int id, float volume);
void p2_movie_close(int id);
int p2_movie_cache(const char *name, int load);
int p2_movie_resident(int id);
}

struct WebMovie {
    int id = 0, width = 0, height = 0, count = 0, rate = 0, current = 0;
    int bytes = 0;
    uint8_t *rgba = nullptr;

    WebMovie() = default;
    WebMovie(const WebMovie&) = delete;
    WebMovie& operator=(const WebMovie&) = delete;
    ~WebMovie() { close(); }
    void close() {
        if (id) p2_movie_close(id);
        id = 0;
        free(rgba);
        rgba = nullptr;
        current = 0;
    }
    bool open(const char *name, int flags) {
        close();
        if (!name) return false;
        int info[4] = {};
        id = p2_movie_open(name, flags, info);
        if (!id) return false;
        width = info[0]; height = info[1]; count = info[2]; rate = info[3];
        if (width < 1 || height < 1 || width > 4096 || height > 4096 || count < 1 || rate < 1) {
            close();
            return false;
        }
        bytes = width * height * 4;
        rgba = static_cast<uint8_t*>(calloc(bytes, 1));
        if (!rgba) close();
        return id != 0;
    }
    // Positive frame numbers are one-based. Zero means no new pixels yet.
    bool ready() const {return id && p2_movie_ready(id);}
    int update() {
        if (!id) return -1;
        const int frame = p2_movie_read(id, rgba, bytes);
        if (frame > 0) current = frame;
        return frame;
    }
};
