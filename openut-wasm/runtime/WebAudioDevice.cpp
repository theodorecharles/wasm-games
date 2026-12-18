#include "Precomp.h"
#include "WebAudioDevice.h"
#include "Engine.h"
#include "Packages/Engine/Actors/UActor.h"
#include "Packages/Engine/Resources/USound.h"
#include <AL/al.h>
#include <AL/alc.h>
#include <emscripten.h>
#include <algorithm>
#include <map>
#include <stdexcept>

// Emscripten's OpenAL backend uses Web Audio. Stream music on engine ticks;
// no native music thread or pthread emulation is required.
class WebAudioDevice final : public AudioDevice {
    struct Voice { ALuint id=0; USound* sound=nullptr; float volume=0; };
    ALCdevice* device=nullptr;
    ALCcontext* context=nullptr;
    ALuint musicVoice=0,musicBuffers[4]={};
    std::vector<Voice> voices;
    std::map<USound*,ALuint> sounds;
    std::unique_ptr<AudioSource> music;
    std::vector<float> samples;
    std::vector<int16_t> pcm;
    float soundVolume=1, musicVolume=1;
    static int16_t PCM(float sample) { return int16_t(std::clamp(sample,-1.0f,1.0f)*32767.0f); }
    void MusicBuffer(ALuint buffer) {
        int channels=music->GetChannels();
        samples.assign(4096*channels,0.0f);
        size_t count=music->ReadSamples(samples.data(),samples.size());
        pcm.resize(samples.size());
        for(size_t i=0;i<samples.size();++i) pcm[i]=PCM(i<count?samples[i]:0);
        alBufferData(buffer,channels==1?AL_FORMAT_MONO16:AL_FORMAT_STEREO16,pcm.data(),pcm.size()*sizeof(int16_t),music->GetFrequency());
        alSourceQueueBuffers(musicVoice,1,&buffer);
    }
public:
    WebAudioDevice(int frequency,int count) {
        device=alcOpenDevice(nullptr);
        if(!device) throw std::runtime_error("Could not open browser audio device");
        ALCint attributes[]={ALC_FREQUENCY,frequency,0};
        context=alcCreateContext(device,attributes);
        if(!context || !alcMakeContextCurrent(context)) throw std::runtime_error("Could not create browser audio context");
        EM_ASM({ Module.openutAudio = ({ context: AL.currentCtx.audioCtx, gain: AL.currentCtx.gain }); });
        alDistanceModel(AL_LINEAR_DISTANCE_CLAMPED);
        voices.resize(std::clamp(count,16,64));
        for(auto& voice:voices) alGenSources(1,&voice.id);
        alGenSources(1,&musicVoice); alGenBuffers(4,musicBuffers);
        alSourcei(musicVoice,AL_SOURCE_RELATIVE,AL_TRUE);
        alSourcef(musicVoice,AL_ROLLOFF_FACTOR,0);
    }
    ~WebAudioDevice() override {
        for(auto& voice:voices) alDeleteSources(1,&voice.id);
        alDeleteSources(1,&musicVoice); alDeleteBuffers(4,musicBuffers);
        for(auto& item:sounds) alDeleteBuffers(1,&item.second);
        alcMakeContextCurrent(nullptr); alcDestroyContext(context); alcCloseDevice(device);
    }
    int GetTotalChannels() override { return voices.size(); }
    void AddSound(USound* sound) override {
        if(sounds.count(sound)) return;
        ALuint buffer; alGenBuffers(1,&buffer);
        pcm.resize(sound->samples.size());
        std::transform(sound->samples.begin(),sound->samples.end(),pcm.begin(),PCM);
        alBufferData(buffer,sound->channels==1?AL_FORMAT_MONO16:AL_FORMAT_STEREO16,pcm.data(),pcm.size()*sizeof(int16_t),sound->frequency);
        if(alGetError()!=AL_NO_ERROR) throw std::runtime_error("Could not upload sound "+sound->Name.ToString());
        sounds[sound]=buffer;
    }
    void RemoveSound(USound* sound) override {
        for(auto& voice:voices) if(voice.sound==sound) { alSourceStop(voice.id); alSourcei(voice.id,AL_BUFFER,0); voice.sound=nullptr; }
        auto it=sounds.find(sound);
        if(it!=sounds.end()) { alDeleteBuffers(1,&it->second); sounds.erase(it); }
    }
    bool IsPlaying(int channel) override {
        ALint state=0; alGetSourcei(voices.at(channel).id,AL_SOURCE_STATE,&state); return state==AL_PLAYING;
    }
    void PlaySound(int channel,USound* sound,vec3& location,float volume,float radius,float pitch) override {
        AddSound(sound); auto& voice=voices.at(channel);
        alSourceStop(voice.id); voice.sound=sound;
        alSourcei(voice.id,AL_BUFFER,sounds.at(sound));
        alSourcei(voice.id,AL_LOOPING,sound->loopInfo.Looped?AL_TRUE:AL_FALSE);
        UpdateSound(channel,sound,location,volume,radius,pitch); alSourcePlay(voice.id);
    }
    void UpdateSound(int channel,USound* sound,vec3& location,float volume,float radius,float pitch) override {
        auto& voice=voices.at(channel); voice.volume=volume;
        alSource3f(voice.id,AL_POSITION,location.x,location.y,-location.z);
        alSourcef(voice.id,AL_GAIN,std::max(0.0f,volume*soundVolume));
        alSourcef(voice.id,AL_PITCH,std::max(0.01f,pitch));
        alSourcef(voice.id,AL_REFERENCE_DISTANCE,std::max(0.01f,radius*0.1f));
        alSourcef(voice.id,AL_MAX_DISTANCE,std::max(0.01f,radius));
        if(sound->loopInfo.Looped && sound->loopInfo.LoopEnd>sound->loopInfo.LoopStart) {
            ALint offset=0; alGetSourcei(voice.id,AL_SAMPLE_OFFSET,&offset);
            if(offset>=sound->loopInfo.LoopEnd) alSourcei(voice.id,AL_SAMPLE_OFFSET,sound->loopInfo.LoopStart);
        }
    }
    void StopSound(int channel) override { alSourceStop(voices.at(channel).id); }
    void PlayMusic(std::unique_ptr<AudioSource> source) override {
        alSourceStop(musicVoice);
        ALint queued=0; alGetSourcei(musicVoice,AL_BUFFERS_QUEUED,&queued);
        while(queued-->0) { ALuint buffer; alSourceUnqueueBuffers(musicVoice,1,&buffer); }
        music=std::move(source);
        if(music) { for(auto buffer:musicBuffers) MusicBuffer(buffer); alSourcef(musicVoice,AL_GAIN,musicVolume); alSourcePlay(musicVoice); }
    }
    void SetMusicVolume(float volume) override { musicVolume=volume; alSourcef(musicVoice,AL_GAIN,volume); }
    void SetSoundVolume(float volume) override {
        soundVolume=volume;
        for(auto& voice:voices) alSourcef(voice.id,AL_GAIN,std::max(0.0f,voice.volume*volume));
    }
    void Update() override {
        if(engine->CameraActor) {
            auto* listener=engine->CameraActor;
            auto pos=listener->Location(); auto velocity=listener->Velocity();
            vec3 at,left,up; Coords::Rotation(listener->Rotation()).GetAxes(at,left,up);
            ALfloat orientation[]={up.x,up.y,-up.z,-at.x,-at.y,at.z};
            alListener3f(AL_POSITION,pos.x,pos.y,-pos.z); alListener3f(AL_VELOCITY,velocity.x,velocity.y,-velocity.z);
            alListenerfv(AL_ORIENTATION,orientation);
        }
        if(music) {
            ALint count=0; alGetSourcei(musicVoice,AL_BUFFERS_PROCESSED,&count);
            while(count-->0) { ALuint buffer; alSourceUnqueueBuffers(musicVoice,1,&buffer); MusicBuffer(buffer); }
            ALint state=0; alGetSourcei(musicVoice,AL_SOURCE_STATE,&state);
            if(state!=AL_PLAYING) alSourcePlay(musicVoice);
        }
    }
};
std::unique_ptr<AudioDevice> CreateWebAudioDevice(int frequency,int voices) { return std::make_unique<WebAudioDevice>(frequency,voices); }
