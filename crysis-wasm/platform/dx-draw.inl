    // D3D9 POSITIONT bypasses vertex processing. Translate the supplied
    // window coordinates and reciprocal W back to clip space. Keep the
    // original pixel shader, texture coordinates and diffuse colour.
    Ref<IDirect3DVertexShader9> screenVertex;
    Vertex *pretransformed(){
        if(!screenVertex){
            static const char code[]=R"hlsl(
float4 scale : register(c0);
float4 bias : register(c1);
struct VertexOut {
    float4 pos:POSITION;
    float4 color:COLOR0;
    float4 uv:TEXCOORD0;
    float4 uv2:TEXCOORD1;
};
VertexOut screen(float4 p:POSITION, float4 color:COLOR0, float4 uv:TEXCOORD0, float4 uv2:TEXCOORD1){
    VertexOut o;
    float w = p.w != 0 ? 1.0 / p.w : 1.0;
    o.pos = float4((p.xyz * scale.xyz + bias.xyz) * w, w);
    o.color=color;
    o.uv=uv;
    o.uv2=uv2;
    return o;
}
)hlsl";
            ID3DXBuffer *blob=nullptr,*errors=nullptr;
            HRESULT result=D3DXCompileShader(code,sizeof(code)-1,nullptr,nullptr,"screen","vs_3_0",0,&blob,&errors,nullptr);
            if(errors){
                fprintf(stderr,"Screen vertex: %.150s\n",(char*)errors->GetBufferPointer());
                errors->Release();
            }
            if(FAILED(result) || !blob)return nullptr;
            IDirect3DVertexShader9 *p=nullptr;
            result=CreateVertexShader(static_cast<const DWORD*>(blob->GetBufferPointer()),&p);
            blob->Release();
            if(FAILED(result))return nullptr;
            screenVertex.take(p);
        }
        return static_cast<Vertex*>(screenVertex.get());
    }
    unsigned enabledAttributes=0;
    static GLenum attributeType(MOJOSHADER_attributeType type){
        switch(type){
        case MOJOSHADER_ATTRIBUTE_FLOAT:return GL_FLOAT;
        case MOJOSHADER_ATTRIBUTE_HALF_FLOAT:return GL_HALF_FLOAT;
        case MOJOSHADER_ATTRIBUTE_UBYTE:return GL_UNSIGNED_BYTE;
        case MOJOSHADER_ATTRIBUTE_SHORT:return GL_SHORT;
        case MOJOSHADER_ATTRIBUTE_USHORT:return GL_UNSIGNED_SHORT;
        default:return 0;
        }
    }
    HRESULT rejected(const char *cause) {
        static std::unordered_map<std::string,unsigned> rejected;
        if(!rejected[cause]++)fprintf(stderr,"Draw rejected: %s\n",cause);
        return D3DERR_INVALIDCALL;
    }
    HRESULT draw(D3DPRIMITIVETYPE pt,UINT primitives,INT base,UINT first,bool indexed){
        if(!primitives)return S_OK;
        if(!decl)return rejected("missing layout");
        const auto &elements=static_cast<Declaration*>(decl.get())->list;
        bool screen=elements.front().Usage==D3DDECLUSAGE_POSITIONT;
        Vertex *program=screen?pretransformed():static_cast<Vertex*>(vertex.get());
        if(!program || !pixel)return rejected(!program?"missing vertex program":"missing fragment program");
        if(indexed && !indices)return rejected("missing indices");
        if(FAILED(bindTargets()))return rejected("incomplete target");
        auto vs=program->forLayout(elements);
        if(!vs)return rejected("packed shader");
        auto ps=static_cast<Pixel*>(pixel.get())->handle;
        MOJOSHADER_glBindShaders(vs,ps);
        MOJOSHADER_glShader *v=nullptr,*p=nullptr;
        MOJOSHADER_glGetBoundShaders(&v,&p);
        if(v!=vs || p!=ps){
            static unsigned reports;
            if(reports++<5)fprintf(stderr,"Shader link failed: %s\n",MOJOSHADER_glGetError());
            return rejected("shader link");
        }
        auto frag=MOJOSHADER_glGetShaderParseData(ps);
        for(int i=0;i<frag->sampler_count;++i){
            auto &tex=frag->samplers[i];
            if(unsigned(tex.index)>=stages.size())return rejected("texture stage");
            bindTexture(tex.index,tex.type==MOJOSHADER_SAMPLER_CUBE?GL_TEXTURE_CUBE_MAP:
                tex.type==MOJOSHADER_SAMPLER_VOLUME?GL_TEXTURE_3D:GL_TEXTURE_2D);
        }
        MOJOSHADER_glProgramViewportInfo(view.Width,view.Height,mode.BackBufferWidth,mode.BackBufferHeight,1);
        float saved[8];
        if(screen){
            float x=2.f/view.Width,y=-2.f/view.Height;
            float z=view.MaxZ!=view.MinZ?1.f/(view.MaxZ-view.MinZ):1.f;
            const float viewport[8]={x,y,z,0.f,-1.f-view.X*x,1.f-view.Y*y,-view.MinZ*z,0.f};
            MOJOSHADER_glGetVertexShaderUniformF(0,saved,2);
            MOJOSHADER_glSetVertexShaderUniformF(0,viewport,2);
        }
        MOJOSHADER_glProgramReady();
        if(screen)MOJOSHADER_glSetVertexShaderUniformF(0,saved,2);
        rasterState(view.Width,view.Height,rs[D3DRS_ALPHATESTENABLE]?rs[D3DRS_ALPHAFUNC]:D3DCMP_ALWAYS,
                    rs[D3DRS_ALPHAREF]&255);
        unsigned active=0;
        for(auto &attr:elements) {
            if(attr.Stream==0xff)break;
            if(attr.Stream>=inputs.size() || attr.Usage>D3DDECLUSAGE_SAMPLE || attr.UsageIndex>=16)
                return rejected("vertex element");
            int location=MOJOSHADER_glGetVertexAttribLocation(
                attr.Usage==D3DDECLUSAGE_POSITIONT?MOJOSHADER_USAGE_POSITION:MOJOSHADER_usage(attr.Usage),attr.UsageIndex);
            if(location<0)continue;
            if(location>=16)return rejected("vertex location");
            auto &input=inputs[attr.Stream];
            if(!input.buffer)continue;
            auto buf=static_cast<Vertices*>(input.buffer.get());
            auto fmt=element(attr.Type);
            auto type=attributeType(fmt.type);
            if(!fmt.count || !type)return rejected("packed vertex");
            unsigned divisor=(input.frequency&D3DSTREAMSOURCE_INSTANCEDATA)?(input.frequency&0x3fffffff):0;
            int64_t offset=int64_t(input.offset)+attr.Offset+(divisor?0:int64_t(base)*input.stride);
            if(offset<0 || offset>=buf->data.size())return rejected("vertex offset");
            glBindBuffer(GL_ARRAY_BUFFER,buf->id);
            unsigned mask=1u<<location;
            if(!(enabledAttributes&mask)){
                glEnableVertexAttribArray(location);
                // A later element may reject this draw. Keep the live
                // mask accurate so the next pass disables stale arrays.
                enabledAttributes|=mask;
            }
            glVertexAttribPointer(location,fmt.count,type,fmt.normalized,input.stride,reinterpret_cast<void*>(uintptr_t(offset)));
            glVertexAttribDivisor(location,divisor);
            active|=mask;
        }
        for(unsigned i=0;i<16;++i)if((enabledAttributes & ~active)&(1u<<i))glDisableVertexAttribArray(i);
        enabledAttributes=active;
        if(!active)return rejected("no vertex inputs");
        GLenum primitive;UINT count;
        switch(pt){
        case D3DPT_POINTLIST:primitive=GL_POINTS;count=primitives;break;
        case D3DPT_LINELIST:primitive=GL_LINES;count=2*primitives;break;
        case D3DPT_LINESTRIP:primitive=GL_LINE_STRIP;count=primitives+1;break;
        case D3DPT_TRIANGLELIST:primitive=GL_TRIANGLES;count=3*primitives;break;
        case D3DPT_TRIANGLESTRIP:primitive=GL_TRIANGLE_STRIP;count=primitives+2;break;
        case D3DPT_TRIANGLEFAN:primitive=GL_TRIANGLE_FAN;count=primitives+2;break;
        default:return D3DERR_INVALIDCALL;
        }
        UINT instances=inputs[0].frequency;
        instances=(instances&D3DSTREAMSOURCE_INDEXEDDATA)?(instances&0x3fffffff):1;
        if(indexed) {
            auto ib=static_cast<Indices*>(indices.get());
            bool wide=ib->fmt==D3DFMT_INDEX32;
            unsigned stride=wide?4:2;
            if(uint64_t(first)+count>ib->data.size()/stride)return rejected("index range");
            glBindBuffer(GL_ELEMENT_ARRAY_BUFFER,ib->id);
            GLenum type=wide?GL_UNSIGNED_INT:GL_UNSIGNED_SHORT;
            auto start=reinterpret_cast<void*>(uintptr_t(first*stride));
            if(instances>1)glDrawElementsInstanced(primitive,count,type,start,instances);
            else glDrawElements(primitive,count,type,start);
        } else glDrawArrays(primitive,first,count);
        if(drawn<12) {
            unsigned err=glGetError();
            if(err){fprintf(stderr,"GPU error %04x drawing %u vertices\n",err,count);return E_FAIL;}
        }
        ++drawn;
        for(auto &s:targets)if(s)static_cast<Surface*>(s.get())->dirty();
        return S_OK;
    }
    HRESULT DrawPrimitive(D3DPRIMITIVETYPE pt,UINT first,UINT n)override{return draw(pt,n,0,first,false);}
    HRESULT DrawIndexedPrimitive(D3DPRIMITIVETYPE pt,INT base,UINT,UINT,UINT first,UINT n)override{
        return draw(pt,n,base,first,true);
    }
