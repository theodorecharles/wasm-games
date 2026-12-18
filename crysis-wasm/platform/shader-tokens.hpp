#pragma once
#include <cstdint>
#include <cstring>
#include <vector>

namespace ce2 {
// Shader Model 2/3 bytecode. The original cache may be unaligned.
inline uint32_t token(const void *data) {
    uint32_t v;
    memcpy(&v,data,4);
    return v;
}
// The WebGL back buffer is single-sample. D3DSPDM_MSAMPCENTROID affects
// multisampled rasterization only. Keep the cache and CTAB comments intact.
inline bool singleSample(const unsigned char *source,size_t size,std::vector<unsigned char>& copy) {
    if(size<8 || (size&3))return false;
    copy.assign(source,source+size);
    auto version=token(source);
    if((version>>16)!=0xffff && (version>>16)!=0xfffe)return false;
    const unsigned major=(version>>8)&255;
    if(major!=2 && major!=3)return false;
    for(size_t i=4;i<size;) {
        uint32_t instruction=token(source+i);
        if(instruction==0xffff)return true;
        unsigned opcode=instruction&0xffff;
        unsigned count=opcode==0xfffe ? ((instruction>>16)&0x7fff) : ((instruction>>24)&15);
        size_t bytes=4+4*count;
        if(bytes>size-i)return false;
        if(opcode==31 && count==2 && (version>>16)==0xffff) {
            auto decl=token(source+i+8)&~(4u<<20);
            memcpy(copy.data()+i+8,&decl,4);
        }
        // TEXKILL reads a register encoded as a destination. Some compilers
        // leave a partial destination mask from the clip() argument.
        if(opcode==0x41 && count==1 && (version>>16)==0xffff) {
            auto arg=token(source+i+4)|0x000f0000u;
            memcpy(copy.data()+i+4,&arg,4);
        }
        i+=bytes;
    }
    return false;
}
}
