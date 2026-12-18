// MM1 browser audio driver. No browser state or device access until open().
#include "web_audio.h"

#include <emscripten.h>

namespace {
EM_JS(int, mm1AudioCreate, (const unsigned char* pcm, unsigned bytes, int channels, int bits, int rate), {
    const offset = pcm >>> 0;
    const count = bytes >>> 0;
    if (count > HEAPU8.length - offset) return 0;
    try {
        const input = offset ? HEAPU8.subarray(offset, offset + count) : new Uint8Array(count);
        if (!offset && bits === 8) input.fill(128);
        return MM1WebAudio.create(input, channels, bits, rate) | 0;
    } catch (failure) {
        return 0;
    }
});

EM_JS(int, mm1AudioFill, (int id, const unsigned char* pcm, unsigned bytes), {
    const offset = pcm >>> 0;
    const count = bytes >>> 0;
    if (!offset || !count || count > HEAPU8.length - offset) return 0;
    try {
        return MM1WebAudio.fill(id, HEAPU8.subarray(offset, offset + count)) ? 1 : 0;
    } catch (failure) {
        return 0;
    }
});

// Each result is synchronous. AudioContext.resume() completion stays in
// JavaScript, where the gesture and visibility notifications arrive.
EM_JS(int, mm1AudioCall, (int operation, int id, int value), {
    try {
        switch (operation) {
        case 0: return MM1WebAudio.open() ? 1 : 0;
        case 1: return MM1WebAudio.ready() ? 1 : 0;
        case 2: MM1WebAudio.close(); return 1;
        case 3: return MM1WebAudio.duplicate(id) | 0;
        case 4: return MM1WebAudio.release(id) ? 1 : 0;
        case 5: return MM1WebAudio.play(id, !!value) ? 1 : 0;
        case 6: return MM1WebAudio.stop(id) ? 1 : 0;
        case 7: return MM1WebAudio.seek(id, value >>> 0) ? 1 : 0;
        case 8: return MM1WebAudio.setVolume(id, value) ? 1 : 0;
        case 9: return MM1WebAudio.setPan(id, value) ? 1 : 0;
        case 10: return MM1WebAudio.setFrequency(id, value >>> 0) ? 1 : 0;
        case 11: return MM1WebAudio.setMasterVolume(value) ? 1 : 0;
        case 12: return MM1WebAudio.setMasterPan(value) ? 1 : 0;
        case 13: return MM1WebAudio.cursor(id) | 0;
        case 14: return MM1WebAudio.status(id) | 0;
        case 15: return MM1WebAudio.setStereo(!!value) ? 1 : 0;
        }
    } catch (failure) {
        return operation === 13 || operation === 14 ? -1 : 0;
    }
    return 0;
});
}

namespace mm1::audio {
bool open() { return mm1AudioCall(0, 0, 0); }
bool ready() { return mm1AudioCall(1, 0, 0); }
void close() { mm1AudioCall(2, 0, 0); }
int create(const std::uint8_t* pcm, unsigned bytes, unsigned channels, unsigned bits, unsigned rate)
{
    if ((channels != 1 && channels != 2) || (bits != 8 && bits != 16) ||
        !bytes || bytes > 0x7fffffffU || bytes % (channels * (bits / 8)) ||
        rate < 8000 || rate > 96000)
        return 0;
    return mm1AudioCreate(pcm, bytes, channels, bits, rate);
}
int duplicate(int id) { return mm1AudioCall(3, id, 0); }
bool fill(int id, const std::uint8_t* pcm, unsigned bytes) { return mm1AudioFill(id, pcm, bytes); }
bool release(int id) { return mm1AudioCall(4, id, 0); }
bool play(int id, bool loop) { return mm1AudioCall(5, id, loop); }
bool stop(int id) { return mm1AudioCall(6, id, 0); }
bool seek(int id, unsigned bytes) { return mm1AudioCall(7, id, bytes); }
bool setVolume(int id, int amount) { return mm1AudioCall(8, id, amount); }
bool setPan(int id, int amount) { return mm1AudioCall(9, id, amount); }
bool setFrequency(int id, unsigned rate) { return mm1AudioCall(10, id, rate); }
bool setMasterVolume(int amount) { return mm1AudioCall(11, 0, amount); }
bool setMasterPan(int amount) { return mm1AudioCall(12, 0, amount); }
bool setStereo(bool value) { return mm1AudioCall(15, 0, value); }
int cursor(int id) { return mm1AudioCall(13, id, 0); }
int status(int id) { return mm1AudioCall(14, id, 0); }
} // namespace mm1::audio
