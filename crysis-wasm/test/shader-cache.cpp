// Private cache audit, shared with the real render path. No shader content
// goes into a report. Use CryEngine's LZSS decoder from the staged tree.
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <vector>
#include <map>
#include <string>
#define MOJOSHADER_NO_VERSION_INCLUDE
#include <mojoshader.h>
#define _inline inline
#include <LZSS.H>
#include "../platform/shader-tokens.hpp"

static uint32_t word(const uint8_t *p) { uint32_t n;memcpy(&n,p,4);return n; }

int main(int argc,char **argv) {
    if (argc!=2)return 1;
    FILE *input=fopen(argv[1],"rb");
    if (!input)return 1;
    uint32_t files=0,decoded=0,bad=0,aliases=0,skipped=0,translated=0,vs=0,ps=0;
    uint32_t h[3];
    std::vector<uint8_t> bytes,storage;
    std::map<std::string,int> errors;
    while(fread(h,4,3,input)==3) {
        if(h[0]==0) {++files;continue;}
        if(h[0]>10485760 || h[1]>10485760) {fprintf(stderr,"invalid frame %u/%u at %ld\n",h[0],h[1],ftell(input));return 2;}
        bytes.resize(h[0]);
        if(fread(bytes.data(),1,h[0],input)!=h[0])return 3;
        const uint8_t *p=bytes.data();
        if(h[2]==2) {
            storage.resize(h[0]*10+32); // two input bytes encode at most 18 bytes
            Decodem(bytes.data(),storage.data(),bytes.size());
            p=storage.data();
            if(putcmP-p!=h[1]) { ++bad;continue; }
        } else if(h[2] || h[0]!=h[1]) { ++bad;continue; }
        ++decoded;
        const auto *end=p+h[1];
        if(end-p<16) { ++aliases;continue; }
        if(p[1]==255) { ++skipped;continue; }
        int count=p[2];
        p+=16;
        while(count-- && end-p>=9) {
            const uint8_t *z=(const uint8_t*)memchr(p+6,0,end-p-8);
            if(!z) {p=end;break;}
            p=z+3;
        }
        if(end==p) { ++aliases;continue; }
        if(end-p<8 || ((word(p)>>16)!=0xfffe && (word(p)>>16)!=0xffff)) {
            ++bad;
            if(bad<=3)fprintf(stderr,"unrecognized item length %u, payload %d\n",h[1],int(end-p));
            continue;
        }
        if(word(p)>>16==0xfffe)++vs;else ++ps;
        std::vector<uint8_t> adapted;
        if(!ce2::singleSample(p,end-p,adapted)) { ++bad;continue; }
        auto *result=MOJOSHADER_parse(MOJOSHADER_PROFILE_GLSLES3,"main",adapted.data(),adapted.size(),
                                     nullptr,0,nullptr,0,nullptr,nullptr,nullptr);
        if(result->error_count)++errors[result->errors[0].error];
        else if(result->output_len>0) ++translated;
        MOJOSHADER_freeParseData(result);
    }
    printf("containers=%u decoded=%u aliases=%u skipped=%u invalid=%u vertex=%u pixel=%u translated=%u\n",
           files,decoded,aliases,skipped,bad,vs,ps,translated);
    for(auto &e:errors)fprintf(stderr,"%d %.148s\n",e.second,e.first.c_str());
    return !vs || !ps || bad || translated!=vs+ps;
}
