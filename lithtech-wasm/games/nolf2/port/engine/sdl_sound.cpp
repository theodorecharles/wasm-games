#include "bdefs.h"
#include "iltsound.h"
#include "mmsystem.h"
#include <SDL.h>
#include <stdio.h>
#include "sdl_sound_codec.h"
#include "sdl_music.h"
#ifndef USE_ABSTRACT_SOUND_INTERFACES
#error sdl_sound.cpp requires USE_ABSTRACT_SOUND_INTERFACES
#endif

struct SSample {
    float wet=0;
    bool used, playing, paused, spatial, loop;
    int volume, pan;
    sint32 user[8];
    NolfAudio::PCM pcm;
    double position;
    unsigned playbackRate, sourceLength;
    size_t loopStart, loopEnd;
    float pos[3], velocity[3], outer, inner, obstruction, occlusion;
    SSample():used(false),playing(false),paused(false),spatial(false),loop(false),volume(127),pan(64),position(0),playbackRate(0),sourceLength(0),loopStart(0),loopEnd(0),outer(1000),inner(1),obstruction(0),occlusion(0) {
        memset(user,0,sizeof(user)); memset(pos,0,sizeof(pos)); memset(velocity,0,sizeof(velocity));
    }
};
static const int MAX_SAMPLES=128;
static const uintptr_t LISTENER_HANDLE=MAX_SAMPLES+1;
class CSDLSoundSys : public ILTSoundSys {
public:
    CSDLSoundSys():m_device(0),m_rate(44100),m_master(127),m_lockDepth(0) {
        memset(m_listener,0,sizeof(m_listener)); memset(m_velocity,0,sizeof(m_velocity));
        memset(m_orientation,0,sizeof(m_orientation)); m_orientation[2]=m_orientation[4]=1;
        memset(m_listenerUser,0,sizeof(m_listenerUser));
    }
    virtual bool Init() { return true; }
    virtual void Term() { WaveOutClose(NULL); }
    virtual void* GetDDInterface(uint) { return NULL; }
    virtual void Lock() { if(m_lockDepth++==0 && m_device) SDL_LockAudioDevice(m_device); }
    virtual void Unlock() { if(m_lockDepth && --m_lockDepth==0 && m_device) SDL_UnlockAudioDevice(m_device); }
    virtual sint32 Startup() { return LS_OK; }
    virtual void Shutdown() { Term(); }
    virtual uint32 MsCount() { return SDL_GetTicks(); }
    virtual sint32 SetPreference(uint32,sint32) { return 0; }
    virtual sint32 GetPreference(uint32) { return 0; }
    virtual void MemFreeLock(void* p) { delete[] (char*)p; }
    virtual void* MemAllocLock(uint32 n) { return new char[n]; }
    virtual char* LastError() { return (char*)SDL_GetError(); }
    virtual sint32 WaveOutOpen(LHDIGDRIVER* driver,PHWAVEOUT*,sint32,WAVEFORMAT*) {
        if(!m_device) {
            SDL_AudioSpec want={},got={}; want.freq=44100; want.channels=2; want.format=AUDIO_F32SYS;
            want.samples=1024; want.callback=AudioCallback; want.userdata=this;
            m_device=SDL_OpenAudioDevice(NULL,0,&want,&got,SDL_AUDIO_ALLOW_FREQUENCY_CHANGE);
            if(!m_device) { dsi_PrintToConsole("SDL audio open failed: %s",SDL_GetError()); return -1; }
            m_rate=got.freq; SDL_PauseAudioDevice(m_device,0);
            dsi_PrintToConsole("SDL audio playback: %d Hz stereo",m_rate);
        }
        if(driver) *driver=(LHDIGDRIVER)(uintptr_t)m_device;
        return LS_OK;
    }
    virtual void WaveOutClose(LHDIGDRIVER) {
        if(m_device) { SDL_CloseAudioDevice(m_device); m_device=0; }
        m_room=NolfAudio::Room();
        for(int i=0;i<MAX_SAMPLES;++i) m_samples[i]=SSample();
    }
    virtual void SetDigitalMasterVolume(LHDIGDRIVER,sint32 v) { m_master=Clamp(v,0,127); }
    virtual sint32 GetDigitalMasterVolume(LHDIGDRIVER) { return m_master; }
    virtual sint32 DigitalHandleRelease(LHDIGDRIVER) { if(m_device) SDL_PauseAudioDevice(m_device,1); return 1; }
    virtual sint32 DigitalHandleReacquire(LHDIGDRIVER) { if(m_device) SDL_PauseAudioDevice(m_device,0); return 1; }
    virtual void Set3DProviderMinBuffers(uint32) {}
    virtual sint32 Open3DProvider(LHPROVIDER) { return LS_OK; }
    virtual void Close3DProvider(LHPROVIDER) {}
    virtual void Set3DProviderPreference(LHPROVIDER,char*,void*) {}
    virtual void Get3DProviderAttribute(LHPROVIDER,char* name,void* value) { if(name && value && strstr(name,"Max")) *(sint32*)value=32; }
    virtual sint32 Enumerate3DProviders(LHPROENUM* next,LHPROVIDER* dest,char** name) {
        if(!next || *next!=LS_PROENUM_FIRST) return 0;
        *next=1; if(dest) *dest=1; if(name) *name=(char*)"SDL stereo positional audio"; return 1;
    }
    virtual LH3DPOBJECT Open3DListener(LHPROVIDER) { return (LH3DPOBJECT)LISTENER_HANDLE; }
    virtual void Close3DListener(LH3DPOBJECT) {}
    virtual void SetListenerDoppler(LH3DPOBJECT,float) {}
    virtual void CommitDeferred() {}
    virtual void Set3DPosition(LH3DPOBJECT h,float x,float y,float z) { SetVector(h,false,x,y,z); }
    virtual void Set3DVelocityVector(LH3DPOBJECT h,float x,float y,float z) { SetVector(h,true,x,y,z); }
    virtual void Set3DOrientation(LH3DPOBJECT h,float x,float y,float z,float ux,float uy,float uz) {
        if((uintptr_t)h==LISTENER_HANDLE) { m_orientation[0]=x;m_orientation[1]=y;m_orientation[2]=z;m_orientation[3]=ux;m_orientation[4]=uy;m_orientation[5]=uz; }
    }
    virtual void Set3DUserData(LH3DPOBJECT h,uint32 i,sint32 v) { if(i<8 && (uintptr_t)h==LISTENER_HANDLE) m_listenerUser[i]=v; else SetSampleUserData(h,i,v); }
    virtual sint32 Get3DUserData(LH3DPOBJECT h,uint32 i) { return i<8 && (uintptr_t)h==LISTENER_HANDLE?m_listenerUser[i]:GetSampleUserData(h,i); }
    virtual void Get3DPosition(LH3DPOBJECT h,float* x,float* y,float* z) { GetVector(h,false,x,y,z); }
    virtual void Get3DVelocity(LH3DPOBJECT h,float* x,float* y,float* z) { GetVector(h,true,x,y,z); }
    virtual void Get3DOrientation(LH3DPOBJECT,float* x,float* y,float* z,float* ux,float* uy,float* uz) {
        if(x)*x=m_orientation[0];if(y)*y=m_orientation[1];if(z)*z=m_orientation[2];if(ux)*ux=m_orientation[3];if(uy)*uy=m_orientation[4];if(uz)*uz=m_orientation[5];
    }
    virtual LH3DSAMPLE Allocate3DSampleHandle(LHPROVIDER) { return AllocSample(true); }
    virtual void Release3DSampleHandle(LH3DSAMPLE h) { FreeSample(h); }
    virtual void Stop3DSample(LH3DSAMPLE h) { StopSample(h); }
    virtual void Start3DSample(LH3DSAMPLE h) { StartSample(h); }
    virtual void Resume3DSample(LH3DSAMPLE h) { ResumeSample(h); }
    virtual void End3DSample(LH3DSAMPLE h) { EndSample(h); }
    virtual sint32 Init3DSampleFromAddress(LH3DSAMPLE h,void* p,uint32 n,WAVEFORMATEX* w,sint32 r,LTSOUNDFILTERDATA* f) { return InitSampleFromAddress(h,p,n,w,r,f); }
    virtual sint32 Init3DSampleFromFile(LH3DSAMPLE h,void* p,sint32 b,sint32 r,LTSOUNDFILTERDATA* f) { return InitSampleFromFile(h,p,b,r,f); }
    virtual sint32 Get3DSampleVolume(LH3DSAMPLE h) { return GetSampleVolume(h); }
    virtual void Set3DSampleVolume(LH3DSAMPLE h,sint32 v) { SetSampleVolume(h,v); }
    virtual uint32 Get3DSampleStatus(LH3DSAMPLE h) { return GetSampleStatus(h); }
    virtual void Set3DSampleMsPosition(LHSAMPLE h,sint32 ms) { SetSampleMsPosition(h,ms); }
    virtual sint32 Set3DSampleInfo(LH3DSAMPLE h,LTSOUNDINFO* i) {
        if(!i) return 0;
        auto b=NolfAudio::Wave(i->data_ptr,i->data_len,i->format,i->rate,i->channels,i->bits,i->block_size);
        return Load(h,b.data(),b.size(),i->rate);
    }
    virtual void Set3DSampleDistances(LH3DSAMPLE h,float outer,float inner) { SSample* s=Samp(h);if(s){s->inner=std::max(0.f,inner);s->outer=std::max(s->inner+0.001f,outer);} }
    virtual void Set3DSamplePreference(LH3DSAMPLE,char*,void*) {}
    virtual void Set3DSampleLoopBlock(LH3DSAMPLE h,sint32 a,sint32 b,bool enable) { SetSampleLoopBlock(h,a,b,enable); }
    virtual void Set3DSampleLoop(LH3DSAMPLE h,bool v) { SetSampleLoop(h,v); }
    virtual void Set3DSampleObstruction(LH3DSAMPLE h,float v) { SSample* s=Samp(h);if(s)s->obstruction=v; }
    virtual float Get3DSampleObstruction(LH3DSAMPLE h) { SSample* s=Samp(h);return s?s->obstruction:0; }
    virtual void Set3DSampleOcclusion(LH3DSAMPLE h,float v) { SSample* s=Samp(h);if(s)s->occlusion=v; }
    virtual float Get3DSampleOcclusion(LH3DSAMPLE h) { SSample* s=Samp(h);return s?s->occlusion:0; }
    virtual LHSAMPLE AllocateSampleHandle(LHDIGDRIVER) { return AllocSample(false); }
    virtual void ReleaseSampleHandle(LHSAMPLE h) { FreeSample(h); }
    virtual void InitSample(LHSAMPLE h) { SSample* s=Samp(h);if(s){Lock();bool spatial=s->spatial;*s=SSample();s->used=true;s->spatial=spatial;Unlock();} }
    virtual void StopSample(LHSAMPLE h) { SSample* s=Samp(h);if(s){s->playing=false;s->paused=true;} }
    virtual void StartSample(LHSAMPLE h) { SSample* s=Samp(h);if(s && s->pcm.frames()){s->playing=true;s->paused=false;} }
    virtual void ResumeSample(LHSAMPLE h) { StartSample(h); }
    virtual void EndSample(LHSAMPLE h) { SSample* s=Samp(h);if(s){s->playing=false;s->paused=false;s->position=s->pcm.frames();} }
    virtual void SetSampleVolume(LHSAMPLE h,sint32 v) { SSample* s=Samp(h);if(s)s->volume=Clamp(v,0,127); }
    virtual void SetSamplePan(LHSAMPLE h,sint32 v) { SSample* s=Samp(h);if(s)s->pan=Clamp(v,0,127); }
    virtual sint32 GetSampleVolume(LHSAMPLE h) { SSample* s=Samp(h);return s?s->volume:0; }
    virtual sint32 GetSamplePan(LHSAMPLE h) { SSample* s=Samp(h);return s?s->pan:64; }
    virtual void SetSampleUserData(LHSAMPLE h,uint32 i,sint32 v) { SSample* s=Samp(h);if(s && i<8)s->user[i]=v; }
    virtual sint32 GetSampleUserData(LHSAMPLE h,uint32 i) { SSample* s=Samp(h);return s && i<8?s->user[i]:0; }
    virtual void GetDirectSoundInfo(LHSAMPLE,PTDIRECTSOUND* ds,PTDIRECTSOUNDBUFFER* b) { if(ds)*ds=NULL;if(b)*b=NULL; }
    virtual void SetSampleReverb(LHSAMPLE h,float volume,float reflection,float decay) {
        SSample* s=Samp(h); if(!s)return;
        Lock();
        s->wet=std::isfinite(volume)?std::max(0.f,std::min(volume,1.f)):0;
        if(s->wet>0)m_room.configure(m_rate,reflection,decay);
        Unlock();
    }
    virtual sint32 InitSampleFromAddress(LHSAMPLE h,void* p,uint32 n,WAVEFORMATEX* w,sint32 r,LTSOUNDFILTERDATA*) {
        if(!w)return 0;
        auto b=NolfAudio::Wave(p,n,w->wFormatTag,w->nSamplesPerSec,w->nChannels,w->wBitsPerSample,w->nBlockAlign);
        return Load(h,b.data(),b.size(),r,n);
    }
    virtual sint32 InitSampleFromFile(LHSAMPLE h,void* p,sint32,sint32 r,LTSOUNDFILTERDATA*) {
        if(!p || memcmp(p,"RIFF",4)) return 0;
        size_t n=NolfAudio::U32((unsigned char*)p+4); if(n>128*1024*1024)return 0;
        return Load(h,p,n+8,r);
    }
    virtual void SetSampleLoopBlock(LHSAMPLE h,sint32 a,sint32 b,bool enable) {
        SSample* s=Samp(h);if(!s)return;
        s->loopStart=enable && a>0 && s->sourceLength ? size_t(double(a)*s->pcm.frames()/s->sourceLength):0;
        s->loopEnd=enable && b>=0 && s->sourceLength ? std::min(s->pcm.frames(),size_t(double(b)*s->pcm.frames()/s->sourceLength)):s->pcm.frames();
    }
    virtual void SetSampleLoop(LHSAMPLE h,bool loop) { SSample* s=Samp(h);if(s)s->loop=loop; }
    virtual void SetSampleMsPosition(LHSAMPLE h,sint32 ms) { SSample* s=Samp(h);if(s)s->position=std::min(double(s->pcm.frames()),std::max(0.,double(ms)*s->pcm.rate/1000)); }
    virtual uint32 GetSampleStatus(LHSAMPLE h) { SSample* s=Samp(h);return s && s->playing?LS_PLAYING:s && s->paused?LS_STOPPED:LS_DONE; }
    virtual LHSTREAM OpenStream(char* name,uint32 offset,LHDIGDRIVER,char*,sint32) {
        if(!name)return NULL; FILE* f=fopen(name,"rb");if(!f)return NULL;
        unsigned char head[12]; bool ok=!fseek(f,offset,SEEK_SET) && fread(head,1,12,f)==12 && !memcmp(head,"RIFF",4);
        uint32 n=ok?NolfAudio::U32(head+4)+8:0;
        if(n<12 || n>128*1024*1024){fclose(f);return NULL;}
        std::vector<unsigned char>b(n);memcpy(b.data(),head,12);ok=fread(b.data()+12,1,n-12,f)==n-12;fclose(f);
        if(!ok)return NULL;LHSAMPLE h=AllocSample(false);if(!Load(h,b.data(),n,0)){FreeSample(h);return NULL;}return h;
    }
    virtual void SetStreamLoop(LHSTREAM h,bool v) { SetSampleLoop(h,v); }
    virtual void SetStreamPlaybackRate(LHSTREAM h,sint32 r) { SSample* s=Samp(h);if(s && r>0)s->playbackRate=r; }
    virtual void SetStreamMsPosition(LHSTREAM h,sint32 ms) { SetSampleMsPosition(h,ms); }
    virtual void SetStreamUserData(LHSTREAM h,uint32 i,sint32 v) { SetSampleUserData(h,i,v); }
    virtual sint32 GetStreamUserData(LHSTREAM h,uint32 i) { return GetSampleUserData(h,i); }
    virtual void CloseStream(LHSTREAM h) { FreeSample(h); }
    virtual void StartStream(LHSTREAM h) { StartSample(h); }
    virtual void PauseStream(LHSTREAM h,sint32 v) { if(v)StopSample(h);else ResumeSample(h); }
    virtual void ResetStream(LHSTREAM h) { StopSample(h);SetSampleMsPosition(h,0); }
    virtual void SetStreamVolume(LHSTREAM h,sint32 v) { SetSampleVolume(h,v); }
    virtual void SetStreamPan(LHSTREAM h,sint32 v) { SetSamplePan(h,v); }
    virtual sint32 GetStreamVolume(LHSTREAM h) { return GetSampleVolume(h); }
    virtual sint32 GetStreamPan(LHSTREAM h) { return GetSamplePan(h); }
    virtual uint32 GetStreamStatus(LHSTREAM h) { return GetSampleStatus(h); }
    virtual sint32 GetStreamBufferParam(LHSTREAM,uint32) { return 0; }
    virtual void ClearStreamBuffer(LHSTREAM h,bool pause) { if(pause)StopSample(h); }
    virtual sint32 DecompressADPCM(LTSOUNDINFO* i,void** out,uint32* size) {
        if(!i)return 0;
        auto b=NolfAudio::Wave(i->data_ptr,i->data_len,i->format,i->rate,i->channels,i->bits,i->block_size);
        return Decompress(b.data(),b.size(),out,size);
    }
    virtual sint32 DecompressASI(void* p,uint32 n,char*,void** out,uint32* size,LTLENGTHYCB) {
        if(p && n>=12 && !memcmp(p,"RIFF",4)) { uint32 riff=NolfAudio::U32((unsigned char*)p+4);if(riff>128*1024*1024)return 0;n=riff+8; }
        return Decompress(p,n,out,size);
    }
    virtual uint32 GetThreadedSoundTicks() { return 0; }
    virtual bool HasOnBoardMemory() { return false; }
    static CSDLSoundSys m_sys;
private:
    NolfAudio::Room m_room;
    SSample m_samples[MAX_SAMPLES]; SDL_AudioDeviceID m_device; int m_rate,m_master,m_lockDepth;
    float m_listener[3],m_velocity[3],m_orientation[6]; sint32 m_listenerUser[8];
    static int Clamp(int v,int a,int b){return std::max(a,std::min(b,v));}
    SSample* Samp(LHSAMPLE h) { uintptr_t i=(uintptr_t)h;return i && i<=MAX_SAMPLES && m_samples[i-1].used?&m_samples[i-1]:NULL; }
    LHSAMPLE AllocSample(bool spatial) { Lock();for(int i=0;i<MAX_SAMPLES;++i)if(!m_samples[i].used){m_samples[i]=SSample();m_samples[i].used=true;m_samples[i].spatial=spatial;Unlock();return (LHSAMPLE)(uintptr_t)(i+1);}Unlock();return NULL; }
    void FreeSample(LHSAMPLE h) { Lock();SSample* s=Samp(h);if(s)*s=SSample();Unlock(); }
    void SetVector(LH3DPOBJECT h,bool velocity,float x,float y,float z) {
        SSample* s=Samp(h);float* p=(uintptr_t)h==LISTENER_HANDLE?(velocity?m_velocity:m_listener):s?(velocity?s->velocity:s->pos):NULL;
        if(p){p[0]=x;p[1]=y;p[2]=z;}
    }
    void GetVector(LH3DPOBJECT h,bool velocity,float* x,float* y,float* z) {
        SSample* s=Samp(h);float* p=(uintptr_t)h==LISTENER_HANDLE?(velocity?m_velocity:m_listener):s?(velocity?s->velocity:s->pos):NULL;
        if(x)*x=p?p[0]:0;if(y)*y=p?p[1]:0;if(z)*z=p?p[2]:0;
    }
    int Load(LHSAMPLE h,const void* b,size_t n,int rate,unsigned sourceLength=0) {
        SSample* s=Samp(h);if(!s)return 0;NolfAudio::PCM pcm;
        if(!NolfAudio::Decode(b,n,pcm)){dsi_PrintToConsole("SDL audio decode failed (%u bytes)",(unsigned)n);return 0;}
        Lock();s->playing=false;s->paused=false;s->position=0;s->pcm=std::move(pcm);
        s->playbackRate=rate>0?rate:s->pcm.rate;s->sourceLength=sourceLength?sourceLength:n;
        s->loopStart=0;s->loopEnd=s->pcm.frames();s->loop=false;Unlock();return 1;
    }
    int Decompress(const void* b,size_t n,void** out,uint32* size) {
        if(!out || !size)return 0;*out=NULL;*size=0;NolfAudio::PCM pcm;if(!NolfAudio::Decode(b,n,pcm))return 0;
        auto wav=NolfAudio::PCM16Wave(pcm);if(wav.empty())return 0;
        char* p=new char[wav.size()];memcpy(p,wav.data(),wav.size());*out=p;*size=wav.size();return 1;
    }
    static void AudioCallback(void* self,Uint8* stream,int length) { ((CSDLSoundSys*)self)->Mix((float*)stream,length/8); }
    void Mix(float* out,size_t frames) {
        // Bound callback scratch space even if the backend enlarges a buffer.
        if(frames>1024) {
            while(frames) {
                const size_t n=std::min(frames,size_t(1024));
                Mix(out,n); out+=n*2; frames-=n;
            }
            return;
        }
        float send[2048]={};
        memset(out,0,frames*2*sizeof(float));
        for(int i=0;i<MAX_SAMPLES;++i) {
            SSample& s=m_samples[i];if(!s.used || !s.playing)continue;
            float gain=float(s.volume*m_master)/(127.f*127.f),pan=float(s.pan-64)/64.f;
            if(s.spatial) {
                float x=s.pos[0]-m_listener[0],y=s.pos[1]-m_listener[1],z=s.pos[2]-m_listener[2];
                float dist=sqrtf(x*x+y*y+z*z);
                gain*=1.f-std::max(0.f,std::min(1.f,(dist-s.inner)/(s.outer-s.inner)));
                // Native coordinates: right = up cross forward.
                float rx=m_orientation[4]*m_orientation[2]-m_orientation[5]*m_orientation[1];
                float ry=m_orientation[5]*m_orientation[0]-m_orientation[3]*m_orientation[2];
                float rz=m_orientation[3]*m_orientation[1]-m_orientation[4]*m_orientation[0];
                pan=dist>0.001f?(x*rx+y*ry+z*rz)/dist:0;
                gain*=1.f-std::max(0.f,std::min(1.f,s.obstruction+s.occlusion));
            }
            pan=std::max(-1.f,std::min(1.f,pan));
            s.playing=NolfAudio::Mix(s.pcm,s.position,double(s.playbackRate)/m_rate,s.loop,s.loopStart,s.loopEnd,
                gain*(pan>0?1-pan:1),gain*(pan<0?1+pan:1),out,frames,send,s.wet);
        }
        m_room.process(out,send,frames);
        NolfAudio::music.mix(out,frames,m_rate);
        for(size_t i=0;i<frames*2;++i)out[i]=std::max(-1.f,std::min(1.f,out[i]));
        static bool reported=false;
        if(!reported)for(size_t i=0;i<frames*2;++i)if(fabsf(out[i])>0.001f){reported=true;dsi_PrintToConsole("SDL audio mixer produced nonzero output");break;}
    }
};
CSDLSoundSys CSDLSoundSys::m_sys;
#include "sdl_directmusic.inc"

class CSDLSoundFactory : public ILTSoundFactory
{
public:
	CSDLSoundFactory() { m_pSoundFactory = this; }
	virtual bool FillSoundSystems(char *pcSoundSysNames, uint uiMaxStringLen)
	{
		if (!pcSoundSysNames || uiMaxStringLen < 16)
			return false;
		strcpy(pcSoundSysNames, "sdl");
		pcSoundSysNames += 4;
		strcpy(pcSoundSysNames, "SDL audio");
		pcSoundSysNames += 10;
		pcSoundSysNames[0] = 0;
		return true;
	}
	virtual ILTSoundSys* MakeSoundSystem(const char*)
	{
		return &CSDLSoundSys::m_sys;
	}
};

static CSDLSoundFactory g_SDLSoundFactory;
