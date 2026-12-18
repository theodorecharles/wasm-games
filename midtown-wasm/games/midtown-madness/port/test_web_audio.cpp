// Integrated WASM bridge test. Only the Node test supplies an audio context.
#include "web_audio.h"
#include "web_sound_buffer.h"
#include "web_wave.h"
#include <emscripten.h>

namespace {
IDirectSoundBuffer* primaryVoice {};
IDirectSoundBuffer* duplicateVoice {};
constexpr std::uint8_t wave[] = {
    'R','I','F','F', 52,0,0,0, 'W','A','V','E',
    'f','m','t',' ', 16,0,0,0, 1,0,1,0,
    0x40,0x1f,0,0, 0x40,0x1f,0,0, 1,0,8,0,
    'd','a','t','a', 16,0,0,0,
    0,64,128,192,255,128,128,128,128,128,128,128,128,128,128,128
};
}

extern "C" EMSCRIPTEN_KEEPALIVE int exerciseVoice(int step)
{
    using namespace mm1;
    std::uint32_t state = 0, cursor = 0, write = 0;
    if (step == 0) {
        if (audio::ready() || !audio::open() || !audio::ready()) return 1;
        if (!audio::setStereo(false) || !audio::setStereo(true) ||
            !audio::setMasterVolume(-600) || !audio::setMasterPan(0)) return 2;
        WaveView clip;
        if (!parseWave(wave, sizeof(wave), clip)) return 3;
        primaryVoice = createSoundBuffer(clip.format, clip.samples, clip.bytes, 0xe0);
        if (!primaryVoice) return 4;
        duplicateVoice = duplicateSoundBuffer(primaryVoice);
        if (!duplicateVoice) return 5;
        const auto& methods = *primaryVoice->methods;
        if (methods.SetVolume(primaryVoice, -400) || methods.SetPan(primaryVoice, 200) ||
            methods.SetFrequency(primaryVoice, 16000) || methods.Play(primaryVoice, 0, 0, 1) ||
            methods.GetStatus(primaryVoice, &state) || state != 5) return 6;
        return 0;
    }
    if (!primaryVoice || !duplicateVoice) return 7;
    const auto& methods = *primaryVoice->methods;
    if (step == 1) {
        if (methods.GetCurrentPosition(primaryVoice, &cursor, &write) || cursor != 8 || write != 8) return 8;
        if (methods.GetStatus(duplicateVoice, &state) || state != 0) return 9;
        if (methods.Stop(primaryVoice) || methods.SetCurrentPosition(primaryVoice, 4)) return 10;
        const std::uint8_t replacement[16] = {255, 128};
        if (!fillSoundBuffer(duplicateVoice, replacement, sizeof(replacement))) return 11;
        if (methods.Play(duplicateVoice, 0, 0, 0)) return 12;
        return 0;
    }
    if (step != 2) return 13;
    if (methods.GetStatus(duplicateVoice, &state) || state != 0) return 14;
    if (releaseSoundBuffer(duplicateVoice) || releaseSoundBuffer(primaryVoice)) return 15;
    primaryVoice = duplicateVoice = nullptr;
    const int silent = audio::create(nullptr, 16, 1, 8, 8000);
    if (!silent || !audio::release(silent)) return 16;
    audio::close();
    return audio::ready() ? 17 : 0;
}
