    Ref<IDirect3DVertexShader9> vertex;
    Ref<IDirect3DPixelShader9> pixel;
    Ref<IDirect3DVertexDeclaration9> decl;
    Ref<IDirect3DIndexBuffer9> indices;
    std::array<Input,16> inputs;
    UINT compiled=0;
    template<class Concrete,class Interface> HRESULT compile(const DWORD *words,Interface **out){
        if(!out || !words)return D3DERR_INVALIDCALL;
        *out=nullptr;
        std::unique_ptr<Concrete> shader(new Concrete(this,words));
        if(!shader->handle)return E_FAIL;
        *out=shader.release();
        ++compiled;
        if((compiled & (compiled-1))==0)fprintf(stderr,"GPU shader count %u\n",compiled);
        return S_OK;
    }
    HRESULT CreateVertexShader(const DWORD *p,IDirect3DVertexShader9 **out)override{return compile<Vertex>(p,out);}
    HRESULT CreatePixelShader(const DWORD *p,IDirect3DPixelShader9 **out)override{return compile<Pixel>(p,out);}
    HRESULT SetVertexShader(IDirect3DVertexShader9 *p)override{vertex.reset(p);return S_OK;}
    HRESULT SetPixelShader(IDirect3DPixelShader9 *p)override{pixel.reset(p);return S_OK;}
    HRESULT GetVertexShader(IDirect3DVertexShader9 **p)override{return vertex.copy(p);}
    HRESULT GetPixelShader(IDirect3DPixelShader9 **p)override{return pixel.copy(p);}
#define CONSTANTS(STAGE,SUFFIX,T,MAX) \
    HRESULT Set##STAGE##ShaderConstant##SUFFIX(UINT i,const T *p,UINT n)override{ \
        if(!p || i>MAX || n>MAX-i)return D3DERR_INVALIDCALL; \
        MOJOSHADER_glSet##STAGE##ShaderUniform##SUFFIX(i,p,n);return S_OK; \
    } \
    HRESULT Get##STAGE##ShaderConstant##SUFFIX(UINT i,T *p,UINT n)override{ \
        if(!p || i>MAX || n>MAX-i)return D3DERR_INVALIDCALL; \
        MOJOSHADER_glGet##STAGE##ShaderUniform##SUFFIX(i,p,n);return S_OK; \
    }
    CONSTANTS(Vertex,F,float,256)
    CONSTANTS(Pixel,F,float,224)
    CONSTANTS(Vertex,I,int,16)
    CONSTANTS(Pixel,I,int,16)
    CONSTANTS(Vertex,B,BOOL,16)
    CONSTANTS(Pixel,B,BOOL,16)
#undef CONSTANTS
    HRESULT CreateVertexDeclaration(const D3DVERTEXELEMENT9 *p,IDirect3DVertexDeclaration9 **out)override{
        if(!p || !out)return D3DERR_INVALIDCALL;
        *out=nullptr;
        std::unique_ptr<Declaration> d(new Declaration(this,p));
        if(d->list.empty())return D3DERR_INVALIDCALL;
        *out=d.release();return S_OK;
    }
    HRESULT SetVertexDeclaration(IDirect3DVertexDeclaration9 *p)override{decl.reset(p);return S_OK;}
    HRESULT GetVertexDeclaration(IDirect3DVertexDeclaration9 **p)override{return decl.copy(p);}
    HRESULT SetIndices(IDirect3DIndexBuffer9 *p)override{indices.reset(p);return S_OK;}
    HRESULT GetIndices(IDirect3DIndexBuffer9 **p)override{return indices.copy(p);}
    HRESULT SetStreamSource(UINT i,IDirect3DVertexBuffer9 *p,UINT off,UINT stride)override{
        if(i>=inputs.size() || stride>255)return D3DERR_INVALIDCALL;
        inputs[i].buffer.reset(p);inputs[i].offset=off;inputs[i].stride=stride;return S_OK;
    }
    HRESULT GetStreamSource(UINT i,IDirect3DVertexBuffer9 **out,UINT *off,UINT *stride)override{
        if(i>=inputs.size() || !off || !stride)return D3DERR_INVALIDCALL;
        *off=inputs[i].offset;*stride=inputs[i].stride;return inputs[i].buffer.copy(out);
    }
    HRESULT SetStreamSourceFreq(UINT i,UINT f)override{
        if(i>=inputs.size())return D3DERR_INVALIDCALL;inputs[i].frequency=f;return S_OK;
    }
    HRESULT GetStreamSourceFreq(UINT i,UINT *f)override{
        if(i>=inputs.size() || !f)return D3DERR_INVALIDCALL;*f=inputs[i].frequency;return S_OK;
    }
