// The PC voice archives include MPEG Layer III frames with .wav names.
// Use the game's stream callback (including its ID3 handling and VPK reads).
// Never expand an entire music track in the browser heap.
#include <stdint.h>
#include <string.h>
#include "vaudio/ivaudio.h"
#define MINIMP3_ONLY_MP3
#define MINIMP3_NO_SIMD
#define MINIMP3_IMPLEMENTATION
#include "minimp3.h"

namespace {
class BrowserMP3 final : public IAudioStream {
    IAudioStreamEvent *input;
    mp3dec_t decoder{};
    uint8_t compressed[8192];
    short pcm[MINIMP3_MAX_SAMPLES_PER_FRAME];
    int cursor=0, available=0, position=0, channels=0, rate=0;
    int start=0, remaining=0;
    bool eof=false;

    bool nextFrame() {
        while (true) {
            if (!eof && available<4096) {
                if (available) memmove(compressed,compressed+cursor,available);
                cursor=0;
                do {
                    const int request=4096;
                    if (position>0x7fffffff-available-request) return false;
                    int n=input->StreamRequestData(compressed+available,request,position+available);
                    if (n<0 || n>request) return false;
                    if (!n) { eof=true; break; }
                    available+=n;
                } while (available<4096);
            }
            if (available<4) return false;
            mp3dec_frame_info_t info{};
            int count=mp3dec_decode_frame(&decoder,compressed+cursor,available,pcm,&info);
            if (info.frame_bytes<=0 || info.frame_bytes>available) return false;
            position+=info.frame_bytes;
            cursor+=info.frame_bytes;
            available-=info.frame_bytes;
            if (!count) continue; // Synchronizing after a seek.
            if ((info.channels!=1 && info.channels!=2) ||
                (info.hz!=11025 && info.hz!=22050 && info.hz!=44100) ||
                (rate && (info.hz!=rate || info.channels!=channels))) return false;
            rate=info.hz;
            channels=info.channels;
            start=0;
            remaining=count*channels*sizeof(short);
            return true;
        }
    }
public:
    explicit BrowserMP3(IAudioStreamEvent *events):input(events) {
        mp3dec_init(&decoder);
        nextFrame(); // Keep the first decoded frame for Decode().
    }
    int GetOutputBits() override { return 16; }
    int GetOutputRate() override { return rate; }
    int GetOutputChannels() override { return channels; }
    unsigned int GetPosition() override { return position; }
    void SetPosition(unsigned int offset) override {
        if (offset>0x7fffffffU) return;
        decoder=mp3dec_t{};
        mp3dec_init(&decoder);
        cursor=available=start=remaining=0;
        eof=false;
        // Rebuild the bit reservoir from earlier frames before returning PCM.
        position=offset>8192 ? int(offset)-8192 : 0;
        while (position<int(offset) && nextFrame()) remaining=0;
    }
    int Decode(void *buffer,unsigned int size) override {
        if (!buffer || !size || !channels || (!remaining && !nextFrame())) return 0;
        unsigned int n=size<unsigned(remaining)?size:unsigned(remaining);
        n-=n%(channels*sizeof(short));
        memcpy(buffer,reinterpret_cast<uint8_t *>(pcm)+start,n);
        start+=n;
        remaining-=n;
        return n;
    }
};
class BrowserVAudio final : public IVAudio {
public:
    IAudioStream *CreateMP3StreamDecoder(IAudioStreamEvent *events) override {
        if (!events) return nullptr;
        auto *stream=new BrowserMP3(events);
        if (stream->GetOutputRate()) return stream;
        delete stream;
        return nullptr;
    }
    void DestroyMP3StreamDecoder(IAudioStream *stream) override { delete stream; }
    void *CreateMilesAudioEngine() override { return nullptr; }
    void DestroyMilesAudioEngine(void *) override {}
};
}
