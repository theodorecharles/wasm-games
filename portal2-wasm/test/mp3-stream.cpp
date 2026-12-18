// Offline regression check against small, generated test signals.
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <cstring>
#include <vector>
#include "browser-mp3.inc"

struct Reader : IAudioStreamEvent {
    std::vector<unsigned char> input;
    int StreamRequestData(void *out,int bytes,int offset) override {
        assert(offset>=0 && bytes>0 && bytes<=4096);
        if(offset>=(int)input.size()) return 0;
        int count=std::min({bytes,317,int(input.size())-offset});
        memcpy(out,input.data()+offset,count);
        return count;
    }
};
int main(int argc,char **argv) {
    assert(argc==3);
    BrowserVAudio decoder;
    Reader source;
    assert(!decoder.CreateMP3StreamDecoder(nullptr));
    assert(!decoder.CreateMP3StreamDecoder(&source));
    source.input.resize(4100,0);
    assert(!decoder.CreateMP3StreamDecoder(&source));
    source.input.clear();
    for(int c;(c=getchar())!=EOF;) source.input.push_back(c);
    auto *stream=decoder.CreateMP3StreamDecoder(&source);
    assert(stream && stream->GetOutputBits()==16);
    int channels=atoi(argv[1]),rate=atoi(argv[2]);
    assert(stream->GetOutputChannels()==channels && stream->GetOutputRate()==rate);
    std::vector<short> data;
    unsigned int midpoint=0;
    auto read=[&](){
        short block[257]={};
        int count=stream->Decode(block,sizeof(block));
        assert(count>=0 && count<=int(sizeof(block)) && !(count%(2*channels)));
        data.insert(data.end(),block,block+count/2);
        return count;
    };
    while(read()) {
        if(!midpoint && data.size()>unsigned(rate*channels)) midpoint=stream->GetPosition();
        assert(data.size()<3u*rate*channels);
    }
    assert(data.size()>=2u*rate*channels && data.size()<2.2*rate*channels);
    assert(*std::max_element(data.begin(),data.end())>1000);
    assert(*std::min_element(data.begin(),data.end())<-1000);
    const auto original=data;
    data.clear();
    stream->SetPosition(0);
    while(read()) {}
    assert(data==original);
    data.clear();
    stream->SetPosition(midpoint);
    while(read()) {}
    assert(data.size()>unsigned(rate*channels*0.9) && data.size()<unsigned(rate*channels*1.15));
    decoder.DestroyMP3StreamDecoder(stream);
    printf("%d channels at %d Hz, %zu samples, short reads and seek passed\n",channels,rate,original.size());
}
