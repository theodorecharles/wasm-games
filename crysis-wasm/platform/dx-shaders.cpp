#include "com.hpp"

extern "C" int ce_compile(const char *,size_t,const char *,const char *,void **,size_t *,char **);

namespace ce2 {
class Buffer final : public ID3DXBufferBase {
    std::vector<unsigned char> data;
public:
    Buffer(const void *source,size_t size):data(size) {memcpy(data.data(),source,size);}
    LPVOID GetBufferPointer() override {return data.data();}
    DWORD GetBufferSize() override {return data.size();}
};

using Parsed=std::unique_ptr<const MOJOSHADER_parseData,decltype(&MOJOSHADER_freeParseData)>;
static Parsed parse(const DWORD *source) {
    Parsed parsed(nullptr,MOJOSHADER_freeParseData);
    std::vector<unsigned char> bytes;
    if(!singleSample(reinterpret_cast<const unsigned char*>(source),shaderSize(source),bytes))return parsed;
    parsed.reset(MOJOSHADER_parse(MOJOSHADER_PROFILE_D3D,"main",bytes.data(),bytes.size(),
                 nullptr,0,nullptr,0,nullptr,nullptr,nullptr));
    if(parsed && parsed->error_count) {
        fprintf(stderr,"Shader decoding: %s\n",parsed->errors[0].error);
        parsed.reset();
    }
    return parsed;
}
class Constants final : public ID3DXConstantTableBase {
    Parsed parsed;
    std::vector<unsigned char> table;
    std::vector<D3DXCONSTANT_DESC> desc;
    DWORD version;
    const char *creator=nullptr;
    D3DXCONSTANT_DESC *lookup(D3DXHANDLE h) {
        for(auto &c:desc)if(h==reinterpret_cast<D3DXHANDLE>(&c))return &c;
        return nullptr;
    }
public:
    Constants(Parsed &&p,const DWORD *src):parsed(std::move(p)),version(token(src)) {
        auto bytes=reinterpret_cast<const unsigned char*>(src);
        size_t size=shaderSize(src);
        for(size_t pos=4;pos+4<size;) {
            uint32_t inst=token(bytes+pos);
            bool comment=(inst&65535)==65534;
            unsigned len=4*(comment?((inst>>16)&32767):((inst>>24)&15));
            if(comment && len>=32 && !memcmp(bytes+pos+4,"CTAB",4)) {
                table.assign(bytes+pos+8,bytes+pos+4+len);
                size_t offset=token(table.data()+4);
                if(offset<table.size() && memchr(table.data()+offset,0,table.size()-offset))
                    creator=reinterpret_cast<const char*>(table.data()+offset);
                break;
            }
            pos+=4+len;
        }
        for(int i=0;i<parsed->symbol_count;++i) {
            auto &s=parsed->symbols[i];
            auto &t=s.info;
            unsigned count=std::max(1u,t.elements);
            desc.push_back({s.name,D3DXREGISTER_SET(s.register_set),s.register_index,s.register_count,
                D3DXPARAMETER_CLASS(t.parameter_class),D3DXPARAMETER_TYPE(t.parameter_type),
                t.rows,t.columns,count,t.member_count,4*t.rows*t.columns*count,nullptr});
        }
    }
    LPVOID GetBufferPointer() override {return table.data();}
    DWORD GetBufferSize() override {return table.size();}
    HRESULT GetDesc(D3DXCONSTANTTABLE_DESC *out) override {
        if(!out)return E_INVALIDARG;
        *out={creator,version,UINT(desc.size())};return S_OK;
    }
    HRESULT GetConstantDesc(D3DXHANDLE h,D3DXCONSTANT_DESC *out,UINT *n) override {
        auto c=lookup(h);if(!c)return E_INVALIDARG;
        if(out && (!n || *n))*out=*c;
        if(n)*n=1;
        return S_OK;
    }
    UINT GetSamplerIndex(D3DXHANDLE h) override {
        auto c=lookup(h);return c && c->RegisterSet==D3DXRS_SAMPLER?c->RegisterIndex:UINT(-1);
    }
    D3DXHANDLE GetConstant(D3DXHANDLE parent,UINT i) override {
        return !parent && i<desc.size()?reinterpret_cast<D3DXHANDLE>(&desc[i]):D3DXHANDLE();
    }
    D3DXHANDLE GetConstantByName(D3DXHANDLE parent,LPCSTR name) override {
        if(!parent && name)for(auto &c:desc)if(!strcmp(name,c.Name))return reinterpret_cast<D3DXHANDLE>(&c);
        return {};
    }
};
}

HRESULT WINAPI D3DXGetShaderConstantTable(const DWORD *src,LPD3DXCONSTANTTABLE *out) {
    if(!out)return E_INVALIDARG;
    *out=nullptr;
    auto p=ce2::parse(src);
    if(!p)return D3DERR_INVALIDCALL;
    *out=new ce2::Constants(std::move(p),src);
    return S_OK;
}
HRESULT WINAPI D3DXGetShaderInputSemantics(const DWORD *src,D3DXSEMANTIC *out,UINT *count) {
    if(!count)return E_INVALIDARG;
    auto p=ce2::parse(src);
    if(!p || p->attribute_count>MAXD3DDECLLENGTH)return D3DERR_INVALIDCALL;
    *count=p->attribute_count;
    if(out)for(unsigned i=0;i<*count;i++)
        out[i]={UINT(p->attributes[i].usage),UINT(p->attributes[i].index)};
    return S_OK;
}
HRESULT WINAPI D3DXDisassembleShader(const DWORD *src,BOOL,LPCSTR note,LPD3DXBUFFER *out) {
    if(!out)return E_INVALIDARG;
    *out=nullptr;
    auto p=ce2::parse(src);
    if(!p)return D3DERR_INVALIDCALL;
    std::string s;
    if(note)s=std::string("// ")+note+"\n";
    s.append(p->output,p->output_len);
    *out=new ce2::Buffer(s.c_str(),s.size()+1);
    return S_OK;
}
HRESULT WINAPI D3DXCompileShader(LPCSTR src,UINT len,const D3DXMACRO *defines,LPD3DXINCLUDE include,
        LPCSTR entry,LPCSTR profile,DWORD flags,LPD3DXBUFFER *out,LPD3DXBUFFER *log,LPD3DXCONSTANTTABLE *ct) {
    if(log)*log=nullptr;
    if(ct)*ct=nullptr;
    if(!out)return E_INVALIDARG;
    *out=nullptr;
    if(!src || !len || !entry || !profile)return E_INVALIDARG;
    if(include)return ce2::unsupported("DX9 shader include callback");
    std::string code;
    if(defines)for(auto m=defines;m->Name;++m)
        code+=std::string("#define ")+m->Name+" "+(m->Definition?m->Definition:"")+"\n";
    if(flags&D3DXSHADER_PACKMATRIX_ROWMAJOR)code+="#pragma pack_matrix(row_major)\n";
    code.append(src,len);
    void *data=nullptr;
    size_t bytes=0;
    char *messages=nullptr;
    // Some SM2 compilers emit arbitrary TEXLD coordinate swizzles, which
    // require SM3. This device exposes SM3 and can compile the original HLSL.
    const char *target=!strncmp(profile,"ps_2_",5)?"ps_3_0":profile;
    auto rc=ce_compile(code.data(),code.size(),entry,target,&data,&bytes,&messages);
    if(messages && log)*log=new ce2::Buffer(messages,strlen(messages)+1);
    free(messages);
    if(rc!=0) {
        static unsigned reports;
        if(reports++<2)fprintf(stderr,"HLSL %s %s first tokens: %.160s\n",entry,profile,code.c_str());
        return E_FAIL;
    }
    HRESULT hr=ct?D3DXGetShaderConstantTable(static_cast<const DWORD*>(data),ct):S_OK;
    if(SUCCEEDED(hr))*out=new ce2::Buffer(data,bytes);
    free(data);
    return hr;
}
