// Use CE2's sequencer and Ogg pattern decoder. Pull stereo 16-bit samples
// on the engine thread, alongside the game update and CryPak reads.
#include <emscripten.h>
float CMusicSystem::BrowserMix(short *pcm,int frames) {
    if(!m_pChannel || !m_pStream || !m_bPlaying || m_bPause || !m_musicEnable || !m_bDataLoaded || m_fMasterVolume<=0)return -1;
    if(frames<=0 || frames>int(m_nSampleRate*m_fLatency))return -1;
    StreamingCallback(m_pStream,pcm,frames*m_nBytesPerSample);
    return m_fMasterVolume;
}
extern "C" EMSCRIPTEN_KEEPALIVE const void *ce_music() {
    if(!gEnv || !gEnv->pMusicSystem)return nullptr;
    auto music=static_cast<CMusicSystem*>(gEnv->pMusicSystem);
    static struct {float gain;short pcm[2205*2];} chunk;
    memset(chunk.pcm,0,sizeof(chunk.pcm));
    chunk.gain=music->BrowserMix(chunk.pcm,2205);
    return chunk.gain<0?nullptr:&chunk;
}
