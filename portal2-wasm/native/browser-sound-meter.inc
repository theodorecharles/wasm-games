// Local diagnostic only. Measure what individual channels actually contribute
// to the stereo paint buffers. No PCM from this meter is stored or exported.
struct BrowserSoundMeter {
    int guid=0, peak=0, count=0, skipped=0;
};
static BrowserSoundMeter browserSounds[128];
static portable_samplepair_t beforeMix[CPAINTBUFFERS][PAINTBUFFER_SIZE];
static void BrowserChannelState(channel_t *ch, bool paused, bool ready) {
    if(!ch->sfx || !CommandLine()->FindParm("-browser-audio-check")) return;
    static int seen[256]={},state[256]={};
    const int index=unsigned(ch->guid)%256, flags=int(ready)+int(paused)*2;
    if(seen[index]==ch->guid && state[index]==flags) return;
    seen[index]=ch->guid;
    state[index]=flags;
    char name[MAX_PATH]={};
    const char *path=ch->sfx->GetFileName(name,sizeof(name));
    if(!path || !(V_stristr(path,"step") || V_stristr(path,"elevat") ||
        V_stristr(path,"prehub") || V_stristr(path,"testchamber08") || V_stristr(path,"button"))) return;
    printf("Campaign audio state %s ready %d pause %d low %d rate %d\n",name,int(ready),int(paused),
        int(BChannelLowVolume(ch,1)),ch->pMixer->GetSource()->SampleRate());
}
static void BrowserMixChannel(channel_t *ch,int count,int rate,bool skip) {
    bool measure=false;
    char name[MAX_PATH]={};
    if(count>0 && count<=PAINTBUFFER_SIZE && ch->sfx && CommandLine()->FindParm("-browser-audio-check")) {
        const char *path=ch->sfx->GetFileName(name,sizeof(name));
        measure=path && (V_stristr(path,"step") || V_stristr(path,"elevat") || V_stristr(path,"lift") ||
            V_stristr(path,"prehub") || V_stristr(path,"testchamber08") || V_stristr(path,"button"));
    }
    if(measure && !skip) for(int b=0;b<CPAINTBUFFERS;b++)
        memcpy(beforeMix[b],g_paintBuffers[b].pbuf,sizeof(beforeMix[b][0])*count);
    if(skip) ch->pMixer->SkipSamples(ch,count,rate,0);
    else ch->pMixer->MixDataToDevice(g_AudioDevice,ch,count,rate,0);
    if(!measure) return;
    auto &meter=browserSounds[unsigned(ch->guid)%128];
    if(meter.guid!=ch->guid) {
        meter={};
        meter.guid=ch->guid;
    }
    if(skip) meter.skipped+=count;
    else for(int b=0;b<CPAINTBUFFERS;b++) for(int i=0;i<count;i++) {
        const auto &a=beforeMix[b][i], &v=g_paintBuffers[b].pbuf[i];
        const int left=abs(v.left-a.left), right=abs(v.right-a.right);
        if(left>meter.peak) meter.peak=left;
        if(right>meter.peak) meter.peak=right;
    }
    meter.count+=count;
    // A new footstep can replace the previous channel within 300 ms.
    const int interval=V_stristr(name,"footstep")?rate/10:rate/2;
    if(meter.count>=interval || !ch->pMixer->ShouldContinueMixing()) {
        printf("Campaign audio mix %s peak %d skipped %d frames %d channel %d\n",name,meter.peak,meter.skipped,meter.count,ch->guid);
        meter.count=meter.skipped=meter.peak=0;
    }
}
