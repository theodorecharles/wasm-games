// Runs on the sound worker. dr_mp3 handles MPEG layers I, II and III.
#define DR_MP3_IMPLEMENTATION
#define DR_MP3_NO_STDIO
#define DR_MP3_NO_SIMD
#include "../../lithtech-wasm/games/nolf2/port/third_party/dr_libs/dr_mp3.h"
#include <stdint.h>
#include <string.h>

static int clip(int v,int low,int high){ return v<low?low:v>high?high:v; }
static const int step[89]={
  7,8,9,10,11,12,13,14,16,17,19,21,23,25,28,31,
  34,37,41,45,50,55,60,66,73,80,88,97,107,118,130,143,
  157,173,190,209,230,253,279,307,337,371,408,449,494,544,598,658,
  724,796,876,963,1060,1166,1282,1411,1552,1707,1878,2066,2272,2499,2749,3024,
  3327,3660,4026,4428,4871,5358,5894,6484,7132,7845,8630,9493,10442,11487,12635,13899,
  15289,16818,18500,20350,22385,24623,27086,29794,32767
};
static const int adjust[8]={-1,-1,-1,-1,2,4,6,8};

int decode_audio(int format,const uint8_t *data,int size,int16_t *out,int frames,int channels,int rate) {
    if (!data || !out || frames<=0 || frames>12000000 || size<1 || channels<1 || channels>4)return 0;
    if(format==2){
        int count=size/(2*channels);
        if(count>frames)count=frames;
        memcpy(out,data,count*2*channels);
        return count;
    }
    if(channels>2)return 0;
    int written=0;
    if(format==1){
        // Xbox IMA. 64 samples per block, four bytes per channel per group.
        for(;size>=36*channels && written<frames;size-=36*channels,data+=36*channels){
            int count=frames-written<64?frames-written:64;
            for(int ch=0;ch<channels;ch++){
                const uint8_t *h=data+4*ch;
                int value=(int16_t)(h[0]|(h[1]<<8)), index=clip(h[2],0,88);
                for(int j=0;j<count;j++){
                    out[(written+j)*channels+ch]=value;
                    int byte=h[4*channels*(1+j/8)+((j/2)&3)];
                    int nibble=(byte>>((j&1)*4))&15;
                    int delta=step[index]*(2*(nibble&7)+1)/8;
                    value=clip(value+((nibble&8)?-delta:delta),-32768,32767);
                    index=clip(index+adjust[nibble&7],0,88);
                }
            }
            written+=count;
        }
    }else if(format==0){
        // The bank aligns each sample to 16 bytes. Exclude trailing pad bytes
        // so the MPEG decoder accepts the last complete frame.
        int used=0;
        while(size-used>=4 && drmp3_hdr_valid(data+used)){
            int bytes=drmp3_hdr_frame_bytes(data+used,0)+drmp3_hdr_padding(data+used);
            if(bytes<4 || bytes>size-used)break;
            used+=bytes;
        }
        if(used && size-used<16)size=used;
        drmp3dec decoder;
        drmp3dec_init(&decoder);
        int16_t pcm[1152*2];
        while(size>0 && written<frames){
            drmp3dec_frame_info info={0};
            int count=drmp3dec_decode_frame(&decoder,data,size,pcm,&info);
            if(info.frame_bytes<=0 || info.frame_bytes>size)break;
            data+=info.frame_bytes;
            size-=info.frame_bytes;
            if(count<=0)continue;
            if(info.channels!=channels || info.sample_rate!=rate || count>1152)return 0;
            if(count>frames-written)count=frames-written;
            memcpy(out+written*channels,pcm,count*channels*sizeof(*pcm));
            written+=count;
        }
    }
    return written;
}
