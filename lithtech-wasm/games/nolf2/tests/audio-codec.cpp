#include "../port/engine/sdl_sound_codec.h"
#include <cassert>
#include <fstream>
#include <iostream>
int main(int argc,char** argv) {
    using namespace NolfAudio;
    Room room;
    room.configure(1000,.02f,.3f);
    float dry[122]={},send[122]={};send[0]=.5f;
    room.process(dry,send,61);
    assert(dry[0]==0 && dry[40]==.5f && dry[41]==0);
    assert(dry[80]>0 && dry[80]<.5f && dry[81]>0);
    assert(dry[120]>0 && dry[120]<dry[80]);
    PCM p;p.channels=1;p.rate=4;p.values={0,1,0,-1};
    float out[16]={};double pos=0;
    assert(!Mix(p,pos,1,false,0,4,.5f,1.f,out,8));
    assert(out[2]==.5f && out[3]==1 && out[6]==-.5f && out[7]==-1);
    for(int i=8;i<16;++i)assert(out[i]==0);
    memset(out,0,sizeof(out));pos=2;
    assert(Mix(p,pos,1,true,1,3,1,1,out,4));
    assert(out[0]==0 && out[2]==1 && out[4]==0 && out[6]==1);
    memset(out,0,sizeof(out));pos=0;
    assert(Mix(p,pos,.5,false,0,4,1,1,out,4));assert(out[2]==.5f && out[6]==.5f);
    auto wav=PCM16Wave(p);PCM back;assert(Decode(wav.data(),wav.size(),back));
    assert(back.frames()==4 && back.channels==1 && back.rate==4);
    assert(fabsf(back.values[1]-1)<.0001f && back.values[3]==-1);
    wav[40]=0xff;wav[41]=0xff;wav[42]=0xff;wav[43]=0x7f;
    assert(!Decode(wav.data(),wav.size(),back));
    for(int i=1;i<argc;++i) {
        std::ifstream f(argv[i],std::ios::binary);std::vector<char>b((std::istreambuf_iterator<char>(f)),{});
        PCM decoded;assert(Decode(b.data(),b.size(),decoded));
        double energy=0;for(float v:decoded.values){assert(std::isfinite(v));energy+=v*v;}assert(energy>0.001);
        auto pcmWave=PCM16Wave(decoded);PCM again;assert(Decode(pcmWave.data(),pcmWave.size(),again));
        assert(again.frames()==decoded.frames() && again.rate==decoded.rate && again.channels==decoded.channels);
        std::cout<<argv[i]<<" frames="<<decoded.frames()<<" rate="<<decoded.rate<<" channels="<<decoded.channels<<" energy="<<energy<<"\n";
    }
    std::cout<<"Audio decode, playback completion, looping, pitch and PCM round-trip passed\n";
}
