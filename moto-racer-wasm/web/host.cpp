#include <SDL3/SDL.h>
#include <emscripten.h>
#include <algorithm>
#include <array>
#include <map>
#include "host/host_audio.h"
#include "host/host_gpu.h"
#include "dx/d3d_gpu.h"

// The original game runs synchronously on a worker. Events enter through
// its existing Windows message pump, without polling the DOM from C++.
EM_JS(int, browser_event, (), {
    return Module['nextEvent'] ? Module['nextEvent']() : 0;
});
EM_JS(void, browser_pixels, (const uint32_t *data, int width, int height), {
    Module['onPixels'](HEAPU8, data, width, height);
});
EM_JS(void, browser_samples, (const int16_t *data, int count), {
    if (Module['onSamples']) Module['onSamples'](HEAP16, data >> 1, count);
});

namespace host {
namespace {
using Pull = std::function<int(uint8_t*, int)>;
std::map<SDL_AudioStream*, Pull> sources;
float master = 1, sfx = 1, music = 1;
uint64_t last_mix = 0;
constexpr int frames = 512;
constexpr uint64_t period = 1000000000ull * frames / 44100;
}
bool audio_init() { return true; }
uint32_t audio_device_rate() { return 44100; }
void set_master_gain(float value) { master = value; }
void set_sfx_gain(float value) { sfx = value; }
void set_music_gain(float value) { music = value; }
float music_gain() { return music; }
float sfx_gain() { return sfx; }
std::unique_ptr<TrackDecoder> open_mp3_track(const std::string&) { return nullptr; }
SDL_AudioStream *audio_open_source(const SDL_AudioSpec &spec, Pull pull) {
    if (spec.freq != 44100 || spec.channels != 2 || spec.format != SDL_AUDIO_S16LE)
        return nullptr;
    auto *stream = SDL_CreateAudioStream(&spec, &spec);
    if (stream) sources.emplace(stream, std::move(pull));
    return stream;
}
void audio_close_source(SDL_AudioStream *stream) {
    if (sources.erase(stream)) SDL_DestroyAudioStream(stream);
}
void mix() {
    if (sources.empty()) return;
    const uint64_t now = SDL_GetTicksNS();
    if (now - last_mix > 6 * period) last_mix = now - period;
    while (now - last_mix >= period) {
        last_mix += period;
        std::array<int,frames*2> mix{};
        std::array<int16_t,frames*2> data{};
        for (auto &source : sources) {
            int bytes = source.second(reinterpret_cast<uint8_t*>(data.data()), sizeof(data));
            for (int i = 0; i < std::min(frames * 2, bytes / 2); ++i) mix[i] += data[i];
        }
        for (int i = 0; i < frames * 2; ++i)
            data[i] = int16_t(std::clamp(int(mix[i] * master), -32768, 32767));
        browser_samples(data.data(), data.size());
    }
}
}

void browser_tick() {
    host::mix();
    for (int i = 0; i < 64; ++i) {
        const int event = browser_event();
        if (!event) break;
        SDL_Event e{};
        int type = (event >> 24) & 15;
        if (type == 1 || type == 2) {
            e.type = type == 1 ? SDL_EVENT_KEY_DOWN : SDL_EVENT_KEY_UP;
            e.key.scancode = static_cast<SDL_Scancode>(event & 511);
            e.key.down = type == 1;
            e.key.key = SDL_GetKeyFromScancode(e.key.scancode, SDL_KMOD_NONE, false);
        } else if (type == 3) {
            e.type = SDL_EVENT_MOUSE_MOTION;
            e.motion.x = (event >> 12) & 4095;
            e.motion.y = event & 4095;
        } else if (type == 4 || type == 5) {
            e.type = type == 4 ? SDL_EVENT_MOUSE_BUTTON_DOWN : SDL_EVENT_MOUSE_BUTTON_UP;
            e.button.x = (event >> 12) & 4095;
            e.button.y = event & 4095;
            e.button.button = SDL_BUTTON_LEFT;
            e.button.down = type == 4;
        } else if (type == 6) {
            e.type = SDL_EVENT_WINDOW_FOCUS_LOST;
        } else continue;
        SDL_PushEvent(&e);
    }
}

namespace host::gpu {
static uint32_t width = 640, height = 480;
void apply_vsync() {}
void set_game_size(uint32_t w, uint32_t h) { width = w; height = h; }
Crop widescreen_vote(bool, uint32_t w, uint32_t h) { return {0,0,w,h}; }
void present_rgba(const uint32_t *px, uint32_t w, uint32_t h, const Crop &) {
    set_game_size(w,h);
    browser_tick();
    browser_pixels(px,w,h);
}
bool window_to_game(float x, float y, int *gx, int *gy) {
    *gx = static_cast<int>(x);
    *gy = static_cast<int>(y);
    return x >= 0 && x < width && y >= 0 && y < height;
}
uint32_t render_scale(uint32_t, uint32_t) { return 1; }
}
