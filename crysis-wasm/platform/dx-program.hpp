#pragma once
#include "dx-resources.hpp"
namespace ce2 {
template<class T> struct Shader final:T {
    IDirect3DDevice9 *device;
    std::vector<BYTE> source,normalized;
    MOJOSHADER_glShader *handle=nullptr;
    Shader(IDirect3DDevice9 *d,const DWORD *words):device(d){
        size_t n=shaderSize(words);
        auto bytes=reinterpret_cast<const BYTE*>(words);
        if(!singleSample(bytes,n,normalized))return;
        source.assign(bytes,bytes+n);
        handle=MOJOSHADER_glCompileShader(normalized.data(),normalized.size(),nullptr,0,nullptr,0);
        if(!handle) {
            static unsigned errors;
            if(errors++<8)fprintf(stderr,"GPU shader failed: %s\n",MOJOSHADER_glGetError());
        }
    }
    std::unordered_map<std::string,MOJOSHADER_glShader*> packed;
    // The D3DCOLOR vertex format is BGRA on little-endian hosts. The same
    // shader can also receive UBYTE4N, which is already in component order.
    MOJOSHADER_glShader *forLayout(const std::vector<D3DVERTEXELEMENT9>& elements) {
        std::string key;
        MOJOSHADER_swizzle masks[MAXD3DDECLLENGTH];
        unsigned count=0;
        for(auto &a:elements)if(a.Type==D3DDECLTYPE_D3DCOLOR && count<MAXD3DDECLLENGTH) {
            key.push_back(char(a.Usage));key.push_back(char(a.UsageIndex));
            masks[count++]={MOJOSHADER_usage(a.Usage),a.UsageIndex,{2,1,0,3}};
        }
        if(!count)return handle;
        auto k=packed.find(key);
        if(k!=packed.end())return k->second;
        auto replacement=MOJOSHADER_glCompileShader(normalized.data(),normalized.size(),masks,count,nullptr,0);
        if(!replacement)fprintf(stderr,"Packed data shader: %s\n",MOJOSHADER_glGetError());
        packed.emplace(std::move(key),replacement);
        return replacement;
    }
    ~Shader(){
        for(auto &s:packed)if(s.second)MOJOSHADER_glDeleteShader(s.second);
        if(handle)MOJOSHADER_glDeleteShader(handle);
    }
    HRESULT GetDevice(IDirect3DDevice9 **out)override{return copyRef(device,out);}
    HRESULT GetFunction(void *p,UINT *n)override{
        if(!n)return D3DERR_INVALIDCALL;
        if(p && *n<source.size())return D3DERR_MOREDATA;
        if(p)memcpy(p,source.data(),source.size());*n=source.size();return S_OK;
    }
};
using Vertex=Shader<IDirect3DVertexShader9Base>;
using Pixel=Shader<IDirect3DPixelShader9Base>;
struct Declaration final:IDirect3DVertexDeclaration9Base {
    IDirect3DDevice9 *device;
    std::vector<D3DVERTEXELEMENT9> list;
    Declaration(IDirect3DDevice9 *d,const D3DVERTEXELEMENT9 *p):device(d){
        for(UINT i=0;i<=MAXD3DDECLLENGTH;++i){
            list.push_back(p[i]);
            if(p[i].Stream==0xff)return;
        }
        list.clear();
    }
    HRESULT GetDevice(IDirect3DDevice9 **out)override{return copyRef(device,out);}
    HRESULT GetDeclaration(D3DVERTEXELEMENT9 *out,UINT *n)override{
        if(!n)return D3DERR_INVALIDCALL;
        if(out && *n<list.size())return D3DERR_MOREDATA;
        if(out)memcpy(out,list.data(),sizeof(*out)*list.size());*n=list.size();return S_OK;
    }
};
struct Input {
    Ref<IDirect3DVertexBuffer9> buffer;
    UINT offset=0,stride=0,frequency=1;
};
struct Element {UINT count;MOJOSHADER_attributeType type;bool normalized;};
inline Element element(BYTE type) {
    switch(type){
    case D3DDECLTYPE_FLOAT1:case D3DDECLTYPE_FLOAT2:case D3DDECLTYPE_FLOAT3:case D3DDECLTYPE_FLOAT4:
        return {unsigned(type)+1,MOJOSHADER_ATTRIBUTE_FLOAT,false};
    case D3DDECLTYPE_D3DCOLOR:case D3DDECLTYPE_UBYTE4N:return {4,MOJOSHADER_ATTRIBUTE_UBYTE,true};
    case D3DDECLTYPE_UBYTE4:return {4,MOJOSHADER_ATTRIBUTE_UBYTE,false};
    case D3DDECLTYPE_SHORT2:case D3DDECLTYPE_SHORT2N:return {2,MOJOSHADER_ATTRIBUTE_SHORT,type==D3DDECLTYPE_SHORT2N};
    case D3DDECLTYPE_SHORT4:case D3DDECLTYPE_SHORT4N:return {4,MOJOSHADER_ATTRIBUTE_SHORT,type==D3DDECLTYPE_SHORT4N};
    case D3DDECLTYPE_USHORT2N:return {2,MOJOSHADER_ATTRIBUTE_USHORT,true};
    case D3DDECLTYPE_USHORT4N:return {4,MOJOSHADER_ATTRIBUTE_USHORT,true};
    case D3DDECLTYPE_FLOAT16_2:return {2,MOJOSHADER_ATTRIBUTE_HALF_FLOAT,false};
    case D3DDECLTYPE_FLOAT16_4:return {4,MOJOSHADER_ATTRIBUTE_HALF_FLOAT,false};
    default:return {};
    }
}
}
