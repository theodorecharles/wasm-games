#pragma once
#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <memory>
#include <string>
#include <unordered_map>
#include <vector>
#include <GLES3/gl3.h>
#include <emscripten/html5.h>
#include <CryModuleDefs.h>
#define eCryModule eCryM_Render
#include <platform.h>
#include <d3d9.h>
#include <d3dx9.h>
#include <dxerr9.h>
#undef interface
#define MOJOSHADER_NO_VERSION_INCLUDE
#include <mojoshader.h>
#include "shader-tokens.hpp"

namespace ce2 {
inline HRESULT unsupported(const char *name) {
    static thread_local std::unordered_map<std::string,unsigned> calls;
    if(!calls[name]++)fprintf(stderr,"Unsupported DX9 operation: %s\n",name);
    return D3DERR_NOTAVAILABLE;
}
inline unsigned pixelStride(D3DFORMAT f) {
    switch(f) {
    case D3DFMT_A8:case D3DFMT_L8:case D3DFMT_P8:return 1;
    case D3DFMT_A8L8:case D3DFMT_R5G6B5:case D3DFMT_L16:case D3DFMT_R16F:
    case D3DFMT_A4R4G4B4:case D3DFMT_A1R5G5B5:case D3DFMT_V8U8:return 2;
    case D3DFMT_R8G8B8:return 3;
    case D3DFMT_A8R8G8B8:case D3DFMT_X8R8G8B8:case D3DFMT_A8B8G8R8:case D3DFMT_X8B8G8R8:
    case D3DFMT_R32F:case D3DFMT_G16R16F:case D3DFMT_G16R16:case D3DFMT_A2R10G10B10:
    case D3DFMT_Q8W8V8U8:case D3DFMT_V16U16:return 4;
    case D3DFMT_A16B16G16R16F:case D3DFMT_G32R32F:case D3DFMT_A16B16G16R16:return 8;
    case D3DFMT_A32B32G32R32F:return 16;
    default:return 0;
    }
}
inline unsigned blockBytes(D3DFORMAT f) {
    if(f==D3DFMT_DXT1)return 8;
    return f==D3DFMT_DXT3 || f==D3DFMT_DXT5 ? 16 : 0;
}
inline unsigned pitch(D3DFORMAT f,UINT w) {
    return blockBytes(f) ? ((w+3)/4)*blockBytes(f):pixelStride(f)*w;
}
inline size_t bytes(D3DFORMAT f,UINT w,UINT h) {
    return size_t(pitch(f,w))*(blockBytes(f)?(h+3)/4:h);
}
inline bool validRect(const RECT &r,UINT width,UINT height) {
    return r.left>=0 && r.top>=0 && r.right>r.left && r.bottom>r.top &&
           UINT(r.right)<=width && UINT(r.bottom)<=height;
}
inline RECT rect(UINT w,UINT h) {return {0,0,LONG(w),LONG(h)};}
}

#include <emscripten/heap.h>
namespace ce2 {
// Several D3D9 calls receive a self-delimiting SM2/3 token stream.
inline size_t shaderSize(const DWORD *words) {
    size_t pos=reinterpret_cast<uintptr_t>(words), end=emscripten_get_heap_size();
    if(!pos || pos>end || end-pos<8)return 0;
    size_t limit=std::min<size_t>(end-pos,1024*1024);
    const auto *p=reinterpret_cast<const unsigned char*>(words);
    auto v=token(p);
    if((v>>16)!=0xfffe && (v>>16)!=0xffff)return 0;
    if(((v>>8)&255)<2 || ((v>>8)&255)>3)return 0;
    for(size_t off=4;off+4<=limit;) {
        auto ins=token(p+off);
        if(ins==0xffff)return off+4;
        auto n=(ins&65535)==65534 ? ((ins>>16)&32767) : ((ins>>24)&15);
        off+=4+4*n;
    }
    return 0;
}
}
