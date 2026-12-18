// CrySoundSystem device adapter. The game remains responsible for dispatch,
// lifecycle and channel selection. Only the actual mixer lives on the UI thread.
#include <emscripten.h>
#include <Cry_Camera.h>
#include <IReverbManager.h>

namespace {
EM_JS(int, audio_info, (const char *path,const char *event,const char *preset,float *out), {
    if (!Module['stageAudio'])return 0;
    const a=Module['stageAudio'].resolve(UTF8ToString(path),UTF8ToString(event),UTF8ToString(preset));
    if (!a)return 0;
    HEAPF32.set(a.fields,out>>>2);
    return a.id;
});
EM_JS(void, audio_play, (int id,int index,float offset,int loop,int paused,float volume,float speed,float pan,const void *owner,int spatial,float direct,float wet), {
    Module['stageAudio'].start(id,index,offset,loop,paused,volume,speed,pan,owner,!!spatial,direct,wet);
});
EM_JS(void, audio_obstruction, (int id,float direct,float wet), {
    Module['stageAudio']?.set(id,9,[direct,wet]);
});
EM_JS(void, audio_room, (int room,int hf,float decay,float hfRatio,int early,float earlyDelay,int late,float lateDelay,float reference,float diffusion,int underwater), {
    Module['stageAudio']?.environment({room,hf,decay,hfRatio,early,earlyDelay,late,lateDelay,reference,diffusion,underwater:!!underwater});
});
EM_JS(int, audio_param,(const void *owner,int id,int ref,const char *name,int index,int write,float value,float *out),{
    const a=Module['stageAudio'];
    if(!a)return -1;
    const k=name?UTF8ToString(name):'';
    const n=a.parameter(owner,id,ref,k,index,write?value:undefined);
    if(write || !ref || !out)return n;
    if(n===-1)return -1;
    HEAPF32[out>>>2]=n[1];
    return n[0];
});
EM_JS(void, audio_set, (int id,int op,float value), {
    if (Module['stageAudio'])Module['stageAudio'].set(id,op,value);
});
EM_JS(int, audio_status, (int id), {
    return Module['stageAudio']?Module['stageAudio'].status(id):0;
});
EM_JS(int, audio_time, (int id), {
    return Module['stageAudio']?Module['stageAudio'].time(id):0;
});

struct BrowserBuffer final : CSoundBuffer {
    explicit BrowserBuffer(const SSoundBufferProps &props):CSoundBuffer(props){}
    uint32 GetMemoryUsage(ICrySizer*) override {return sizeof(*this);}
    tAssetHandle lookup(){
        float a[9]={};
        if(!audio_info(GetName(),"","",a))return nullptr;
        m_Info.nLengthInSamples=(uint32)a[0];
        m_Info.nBaseFreq=(int)a[1];
        m_Info.nChannels=(int)a[2];
        m_Info.nLengthInBytes=(uint32)a[3];
        m_Info.nBitsPerSample=16;
        m_Info.nLengthInMs=(uint32)(1000.0*a[0]/a[1]);
        m_Info.bLoadFailure=false;
        return this;
    }
    // Event group buffers can represent many different clips.
    tAssetHandle LoadAsEvent(const char*) override {return this;}
    tAssetHandle LoadAsSample(const char*,int) override {return lookup();}
    tAssetHandle LoadAsStream(const char*,int) override {return lookup();}
    void StreamOnComplete(IReadStream*,unsigned error) override {
        m_pReadStream=nullptr;
        if(error || !lookup()){m_Info.bLoadFailure=true;LoadFailed();return;}
        SetAssetHandle(this,btSAMPLE);
        SoundBufferLoaded();
    }
    bool UnloadData(eUnloadDataOptions) override {
        SetAssetHandle(nullptr,m_Props.eBufferType);
        return true;
    }
    bool GetParam(enumAssetParamSemantics k,ptParam *p) const override {
        switch(k){
        case apASSETFREQUENCY:return p->SetValue((int32)m_Info.nBaseFreq);
        case apLENGTHINBYTES:return p->SetValue((int32)m_Info.nLengthInBytes);
        case apLENGTHINMS:return p->SetValue((int32)m_Info.nLengthInMs);
        case apLENGTHINSAMPLES:return p->SetValue((int32)m_Info.nLengthInSamples);
        default:return false;
        }
    }
    bool SetParam(enumAssetParamSemantics,ptParam*) override {return false;}
};

struct BrowserVoice final : IPlatformSound {
    int32 refs=0;
    string event;
    int id=0,index=0;
    int32 rate=44100,frequency=44100,ms=0,bytes=0,priority=128;
    float volume=1,pan=0,offset=0,minRadius=1,maxRadius=100;
    bool spatial=false,loop=false,paused=false;
    float blockedDirect=0,blockedWet=0;
    Vec3 position=Vec3(0,0,0);
    enumPlatformSoundStates state=pssNONE;

    explicit BrowserVoice(const char* name):event(name?name:""){}
    ~BrowserVoice(){StopSound();audio_param(this,0,0,nullptr,0,0,0,nullptr);}
    void SetSoundPtr(CSound*) override {}
    int32 AddRef() override {return ++refs;}
    int32 Release() override {
        int count=--refs;
        if(count<=0)delete this;
        return count;
    }
    void Reset(CSound*,const char* name) override {
        FreeSoundHandle();
        event=name?name:"";
        pan=blockedDirect=blockedWet=0;
        spatial=loop=paused=false;
        audio_param(this,0,0,nullptr,0,0,0,nullptr);
    }
    bool CreateSound(tAssetHandle handle,SSoundSettings s) override {
        auto buffer=static_cast<BrowserBuffer*>(handle);
        if(!buffer)return false;
        float a[9]={};
        bool group=buffer->GetProps()->eBufferType==btEVENT;
        int found=audio_info(buffer->GetName(),group?event.c_str():"",group?"":event.c_str(),a);
        if(!found && !s.bLoadData && group && !strnicmp(buffer->GetName(),"sounds/dialog:",14)){
            // A voice processing preset has no PCM of its own. Its sample
            // arrives on the second call with bLoadData enabled.
            state=pssINFOONLY;
            return true;
        }
        if(!found)return false;
        if(id)StopSound();
        index=found;
        rate=frequency=(int32)a[1];
        ms=(int32)(a[0]*1000.0/rate);
        bytes=(int32)a[3];
        // The event describes a preset. For a sample, CrySoundSystem has
        // already resolved the movie track's explicit 2D/3D placement.
        spatial=group?a[4]!=0:s.is3D;
        minRadius=a[5];maxRadius=a[6];priority=(int32)a[8];
        if(group)loop=a[7]!=0;
        if(spatial && s.SoundSettings3D)position=s.SoundSettings3D->vPosition;
        state=s.bLoadData?pssREADY:pssINFOONLY;
        return true;
    }
    bool PlaySound(bool startPaused) override {
        if(!index)return false;
        if(id)StopSound();
        static unsigned next=0;
        id=++next;
        paused=startPaused;
        state=paused?pssPAUSED:pssPLAYING;
        audio_play(id,index,offset,loop,paused,volume,float(frequency)/rate,pan,this,spatial,
                   blockedDirect,blockedWet);
        return true;
    }
    bool StopSound() override {
        if(id)audio_set(id,0,0);
        id=0;
        state=pssSTOPPED;
        offset=0;
        return true;
    }
    bool FreeSoundHandle() override {StopSound();index=0;state=pssNONE;return true;}
    bool Set3DPosition(Vec3* pos,Vec3*,Vec3*) override {
        if(!pos)return false;
        position=*pos;
        if(spatial && gEnv && gEnv->pSystem) {
            const CCamera &cam=gEnv->pSystem->GetViewCamera();
            const Vec3 dir=cam.GetViewdir(),delta=position-cam.GetPosition();
            float next=delta.GetNormalizedSafe(Vec3(0,0,0)).Dot(Vec3(dir.y,-dir.x,0));
            if(fabs(next-pan)>0.015f){pan=next;if(id)audio_set(id,4,pan);}
        }
        return true;
    }
    void SetObstruction(const SObstruction *o) override {
        // The sound owns the obstruction structure. Retain just the values,
        // including updates between CreateSound and PlaySound.
        const float direct=o?o->GetDirect():0.f;
        const float wet=o?o->GetReverb():0.f;
        if(fabsf(direct-blockedDirect)<.001f && fabsf(wet-blockedWet)<.001f)return;
        blockedDirect=direct;
        blockedWet=wet;
        if(id && spatial)audio_obstruction(id,direct,wet);
    }
    void SetPlatformSoundName(const char* name) override {event=name?name:"";}
    enumPlatformSoundStates GetState() override {
        if(id && !audio_status(id)){id=0;state=pssSTOPPED;}
        return state;
    }
    enumPlatformSoundClass GetClass() const override {return event.empty()?pscSOUND:pscEVENT;}
    tSoundHandle GetSoundHandle() const override {
        return (state==pssREADY || state==pssPLAYING || state==pssPAUSED)?(tSoundHandle)this:nullptr;
    }
    bool GetParamByType(enumPlatformSoundParamSemantics k,ptParam *p) override {
        switch(k){
        case pspIS3D:return p->SetValue(spatial);
        case pspISPLAYING:return p->SetValue(GetState()==pssPLAYING || state==pssPAUSED);
        case pspLOOPMODE:return p->SetValue(loop);
        case pspPAUSEMODE:return p->SetValue(paused);
        case pspSPEAKERPAN:return p->SetValue(pan);
        case pspPRIORITY:return p->SetValue(priority);
        case pspLENGTHINMS:return p->SetValue(int32(loop?0:ms));
        case pspLENGTHINBYTES:return p->SetValue(bytes);
        case pspTIMEPOSITION:return p->SetValue((int32)audio_time(id));
        case pspSAMPLEPOSITION:return p->SetValue((int32)(audio_time(id)*.001*rate));
        case pspMINRADIUS:return p->SetValue(minRadius);
        case pspMAXRADIUS:return p->SetValue(maxRadius);
        case psp3DPOSITION:return p->SetValue(position);
        case psp3DDOPPLERSCALE:return p->SetValue(1.f);
        case pspEVENTNAME:return p->SetValue(event);
        case pspFREQUENCY:return p->SetValue(frequency);
        case pspVOLUME:return p->SetValue(volume);
        case pspCHANNELSUSED:case pspSPAWNEDINSTANCES:return p->SetValue(int32(id!=0));
        default:return false;
        }
    }
    bool SetParamByType(enumPlatformSoundParamSemantics k,ptParam* p) override {
        switch(k){
        case pspPRIORITY:return p->GetValue(priority);
        case pspMINRADIUS:return p->GetValue(minRadius);
        case pspMAXRADIUS:return p->GetValue(maxRadius);
        case pspDISTANCE:case pspSPREAD:{
            float v;
            if(!p->GetValue(v))return false;
            return SetParamByName(k==pspDISTANCE?"distance":"spread",v,false)>=0;
        }
        case psp3DPOSITION:{Vec3 v;return p->GetValue(v) && Set3DPosition(&v,nullptr,nullptr);}
        case pspVOLUME:{
            float v;
            if(!p->GetValue(v))return false;
            if(fabs(v-volume)>.001f){volume=v;if(id)audio_set(id,1,v);}
            return true;}
        case pspPAUSEMODE:
            if(!p->GetValue(paused))return false;
            if(id){state=paused?pssPAUSED:pssPLAYING;audio_set(id,2,paused);}
            return true;
        case pspFREQUENCY:{
            int32 hz;
            if(!p->GetValue(hz) || hz<=0)return false;
            if(hz!=frequency){frequency=hz;if(id)audio_set(id,3,float(hz)/rate);}
            return true;}
        case pspSPEAKERPAN:
            if(!p->GetValue(pan))return false;
            if(id)audio_set(id,4,pan);return true;
        case pspLOOPMODE:
            if(!p->GetValue(loop))return false;
            if(id)audio_set(id,5,loop);return true;
        case pspSAMPLEPOSITION:{
            int32 n;
            if(!p->GetValue(n))return false;
            offset=float(n)/rate;
            if(id)audio_set(id,6,offset);return true;}
        case pspTIMEPOSITION:{
            float n;
            if(!p->GetValue(n))return false;
            offset=n/1000.f;
            if(id)audio_set(id,6,offset);return true;}
        default:return false;
        }
    }
    int GetParamByName(const char* name,float *v,bool) override {return audio_param(this,id,index,name,-1,0,0,v);}
    int SetParamByName(const char* name,float v,bool) override {return audio_param(this,id,index,name,-1,1,v,nullptr);}
    bool GetParamByIndex(int n,float *v,bool) override {return audio_param(this,id,index,nullptr,n,0,0,v)>=0;}
    bool SetParamByIndex(int n,float v,bool) override {return audio_param(this,id,index,nullptr,n,1,v,nullptr)>=0;}
    bool IsInCategory(const char*) override {return false;}
    void GetMemoryUsage(ICrySizer*) override {}
};

struct BrowserDevice final : IAudioDevice {
    AudioDeviceSettings settings={64,0,0,32,0,32};
    int32 rate=44100;
    float master=1;
    bool muted=false,paused=false;
    bool InitDevice(CSoundSystem*) override {return true;}
    bool ShutDownDevice() override {return ResetAudio();}
    void* GetSoundLibrary() override {return nullptr;}
    void* GetEventSystem() override {return nullptr;}
    void GetOutputHandle(void **out,EOutputHandle*) override {if(out)*out=nullptr;}
    void GetInitSettings(AudioDeviceSettings *s) override {*s=settings;}
    void SetInitSettings(AudioDeviceSettings *s) override {settings=*s;}
    bool ResetAudio() override {audio_set(0,0,0);return true;}
    bool UpdateListeners() override {return true;}
    bool Update() override {return true;}
    int GetMemoryStats() override {return 0;}
    float GetCpuUsage() override {return 0;}
    bool SetFrequency(int f) override {rate=f;return true;}
    int GetNumberSoundsPlaying() override {return audio_status(0);}
    int GetMemoryUsage(ICrySizer*) override {return 0;}
    IWavebank* GetWavebank(int) override {return nullptr;}
    IWavebank* GetWavebank(const char*) override {return nullptr;}
    int GetWavebankCount() override {return 0;}
    CSoundBuffer* CreateSoundBuffer(const SSoundBufferProps &props) override {return new BrowserBuffer(props);}
    IPlatformSound* CreatePlatformSound(CSound*,const char *name) override {return new BrowserVoice(name);}
    bool GetRecordDeviceInfo(int,char*,int) override {return false;}
    bool GetParam(enumAudioDeviceParamSemantics k,ptParam* p) override {
        switch(k){
        case adpSYSTEM_FREQUENCY:return p->SetValue(rate);
        case adpMASTER_VOLUME:return p->SetValue(master);
        case adpMUTE_STATUS:return p->SetValue(muted);
        case adpMASTER_PAUSE:case adpPAUSED_STATUS:return p->SetValue(paused);
        case adpCHANNELS_PLAYING:return p->SetValue((int32)GetNumberSoundsPlaying());
        case adpTOTALCHANNELS:return p->SetValue((int32)settings.nSoftwareChannels);
        case adpHARDWARECHANNELS:return p->SetValue((int32)0);
        default:return false;
        }
    }
    bool SetParam(enumAudioDeviceParamSemantics k,ptParam* p) override {
        if(k==adpSTOPALL_CHANNELS)return ResetAudio();
        if(!p)return false;
        switch(k){
        case adpSYSTEM_FREQUENCY:return p->GetValue(rate);
        case adpMASTER_VOLUME:if(!p->GetValue(master))return false;break;
        case adpMUTE_STATUS:if(!p->GetValue(muted))return false;break;
        case adpMASTER_PAUSE:if(!p->GetValue(paused))return false;audio_set(0,2,paused);return true;
        default:return false;
        }
        audio_set(0,1,muted?0:master);
        return true;
    }
    void DrawInformation(IRenderer*,float,float,int) override {}
};
} // namespace

// Only pass the mixed listener properties. Area selection, interpolation
// and the underwater transition belong to CrySoundSystem.
void BrowserSendReverb(const CRYSOUND_REVERB_PROPERTIES &p,bool underwater){
    audio_room(p.Room,p.RoomHF,p.DecayTime,p.DecayHFRatio,p.Reflections,p.ReflectionsDelay,
               p.Reverb,p.ReverbDelay,p.HFReference,p.EnvDiffusion,underwater);
}
