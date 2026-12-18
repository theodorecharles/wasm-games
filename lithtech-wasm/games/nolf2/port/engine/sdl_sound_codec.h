#ifndef NOLF2_SDL_SOUND_CODEC_H
#define NOLF2_SDL_SOUND_CODEC_H
// Private owner audio remains in the original archives. Decode into bounded PCM
// buffers; no asynchronous decoder is allowed to outlive an engine sound handle.
#include <vector>
#include <stdint.h>
#include <string.h>
#include <algorithm>
#include <cmath>
#define DR_MP3_NO_STDIO
#define DR_MP3_NO_SIMD
#define DR_MP3_IMPLEMENTATION
#include "../third_party/dr_libs/dr_mp3.h"
#define DR_WAV_NO_STDIO
#define DR_WAV_IMPLEMENTATION
#include "../third_party/dr_libs/dr_wav.h"

namespace NolfAudio {
static const size_t MaxFrames = 48000 * 600;
struct PCM {
    std::vector<float> values;
    unsigned rate, channels;
    PCM(): rate(0), channels(0) {}
    size_t frames() const { return channels ? values.size()/channels : 0; }
};
inline uint32_t U32(const unsigned char* p) {
    return uint32_t(p[0]) | uint32_t(p[1])<<8 | uint32_t(p[2])<<16 | uint32_t(p[3])<<24;
}
inline uint16_t U16(const unsigned char* p) { return p[0] | uint16_t(p[1])<<8; }
inline void Put32(std::vector<unsigned char>& b, size_t p, uint32_t v) {
    for(unsigned i=0;i<4;++i) b[p+i]=(unsigned char)(v>>(i*8));
}
inline void Put16(std::vector<unsigned char>& b, size_t p, uint16_t v) {
    b[p]=(unsigned char)v; b[p+1]=(unsigned char)(v>>8);
}
inline bool Decode(const void* bytes, size_t length, PCM& out) {
    out=PCM(); if(!bytes || !length) return false;
    const unsigned char* b=(const unsigned char*)bytes;
    // The retail archive wraps MP3 frames in RIFF/WAVE, including a fact chunk.
    if(length>=12 && !memcmp(b,"RIFF",4) && !memcmp(b+8,"WAVE",4)) {
        size_t limit=std::min(length,size_t(U32(b+4))+8), dataPos=0, dataLen=0;
        unsigned tag=0;
        for(size_t p=12;p+8<=limit;) {
            size_t n=U32(b+p+4); if(n>limit-p-8) return false;
            if(!memcmp(b+p,"fmt ",4) && n>=16) tag=U16(b+p+8);
            if(!memcmp(b+p,"data",4)) { dataPos=p+8; dataLen=n; }
            p+=8+n+(n&1);
        }
        if(tag==85) {
            if(!dataLen) return false;
            b+=dataPos; length=dataLen;
        } else {
            drwav wav;
            if(!drwav_init_memory(&wav,bytes,length,NULL)) return false;
            if(!wav.channels || wav.channels>2 || !wav.sampleRate || wav.totalPCMFrameCount>MaxFrames) {
                drwav_uninit(&wav); return false;
            }
            out.channels=wav.channels; out.rate=wav.sampleRate;
            out.values.resize(size_t(wav.totalPCMFrameCount)*out.channels);
            drwav_uint64 n=drwav_read_pcm_frames_f32(&wav,wav.totalPCMFrameCount,out.values.data());
            drwav_uninit(&wav); out.values.resize(size_t(n)*out.channels);
            return n>0;
        }
    }
    drmp3 mp3;
    if(!drmp3_init_memory(&mp3,b,length,NULL)) return false;
    drmp3_uint64 frames=drmp3_get_pcm_frame_count(&mp3);
    if(!mp3.channels || mp3.channels>2 || !mp3.sampleRate || frames>MaxFrames) { drmp3_uninit(&mp3); return false; }
    out.channels=mp3.channels; out.rate=mp3.sampleRate;
    out.values.resize(size_t(frames)*out.channels);
    drmp3_uint64 n=drmp3_read_pcm_frames_f32(&mp3,frames,out.values.data());
    drmp3_uninit(&mp3); out.values.resize(size_t(n)*out.channels);
    return n>0;
}
inline std::vector<unsigned char> Wave(const void* data,size_t len,unsigned tag,unsigned rate,unsigned channels,unsigned bits,unsigned align) {
    if(!data || !len || len>128*1024*1024 || !channels || channels>2 || !rate || !align) return {};
    const unsigned fmt=tag==17?20:16;
    std::vector<unsigned char> b(28+fmt+len+(len&1),0);
    memcpy(b.data(),"RIFF",4); Put32(b,4,b.size()-8); memcpy(b.data()+8,"WAVEfmt ",8); Put32(b,16,fmt);
    Put16(b,20,tag); Put16(b,22,channels); Put32(b,24,rate); Put32(b,28,rate*align);
    Put16(b,32,align); Put16(b,34,bits);
    if(tag==17) { if(align<4*channels) return {}; Put16(b,36,2); Put16(b,38,1+(align-4*channels)*2/channels); }
    memcpy(b.data()+20+fmt,"data",4); Put32(b,24+fmt,len); memcpy(b.data()+28+fmt,data,len);
    return b;
}
inline std::vector<unsigned char> PCM16Wave(const PCM& pcm) {
    std::vector<int16_t> v(pcm.values.size());
    for(size_t i=0;i<v.size();++i) v[i]=(int16_t)std::max(-32768.f,std::min(32767.f,pcm.values[i]*32768.f));
    return Wave(v.data(),v.size()*2,1,pcm.rate,pcm.channels,16,pcm.channels*2);
}
// Mixer position is measured in source frames, so seeking and pitch do not
// depend on the browser's hardware sample rate.
// All software samples share the active room properties. Reserve the stereo
// reflection delay on the main thread, never inside the SDL audio callback.
struct Room {
    std::vector<float> delay;
    size_t cursor=0;
    float feedback=0;
    void configure(unsigned rate,float reflection,float decay) {
        if (!rate || rate>192000 || !std::isfinite(reflection) || !std::isfinite(decay)) return;
        const size_t frames=std::max(size_t(1),size_t(rate*std::max(.015f,std::min(5.f,reflection))));
        if (delay.size()!=frames*2) { delay.assign(frames*2,0); cursor=0; }
        feedback=std::pow(.001f,float(frames)/(rate*std::max(.1f,std::min(20.f,decay))));
    }
    void process(float* out,const float* send,size_t frames) {
        if (delay.empty()) return;
        for (size_t i=0;i<frames*2;i+=2) {
            const float l=delay[cursor], r=delay[cursor+1];
            out[i]+=l; out[i+1]+=r;
            delay[cursor]=send[i]+(.75f*l+.25f*r)*feedback;
            delay[cursor+1]=send[i+1]+(.75f*r+.25f*l)*feedback;
            cursor+=2;
            if (cursor==delay.size()) cursor=0;
        }
    }
};

inline bool Mix(const PCM& pcm,double& pos,double step,bool loop,size_t loopStart,size_t loopEnd,
                float left,float right,float* out,size_t count,float* send=nullptr,float wet=0) {
    size_t end=pcm.frames(); if(!end || step<=0) return false;
    if(loop) { loopEnd=std::min(loopEnd,end); if(loopStart>=loopEnd) { loopStart=0; loopEnd=end; } end=loopEnd; }
    for(size_t i=0;i<count;++i) {
        if(pos>=end) {
            if(!loop) return false;
            pos=loopStart+fmod(pos-loopStart,double(end-loopStart));
        }
        size_t a=(size_t)pos, b=a+1<end?a+1:(loop?loopStart:a); float frac=float(pos-a);
        float l=pcm.values[a*pcm.channels]*(1-frac)+pcm.values[b*pcm.channels]*frac;
        float r=pcm.channels==2 ? pcm.values[a*2+1]*(1-frac)+pcm.values[b*2+1]*frac:l;
        out[i*2]+=l*left; out[i*2+1]+=r*right; pos+=step;
        if (send && wet>0) { send[i*2]+=l*left*wet; send[i*2+1]+=r*right*wet; }
    }
    return loop || pos<end;
}
}
#endif
