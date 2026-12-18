    std::array<DWORD,256> rs{};
    RECT scissor{};
    struct Stage {
        Ref<IDirect3DBaseTexture9> texture;
        GLuint sampler=0;
        DWORD values[16]={0,D3DTADDRESS_WRAP,D3DTADDRESS_WRAP,D3DTADDRESS_WRAP,0,
                          D3DTEXF_POINT,D3DTEXF_POINT,D3DTEXF_NONE,0,0,1};
        bool changed=true,pointOnly=false;
        ~Stage(){if(sampler)glDeleteSamplers(1,&sampler);}
    };
    std::array<Stage,16> stages;
    static void flag(GLenum cap,bool on){if(on)glEnable(cap);else glDisable(cap);}
    static GLenum compare(DWORD v){return v>=1 && v<=8?GL_NEVER+v-1:GL_ALWAYS;}
    static GLenum blend(DWORD v){
        static const GLenum map[]={GL_ZERO,GL_ZERO,GL_ONE,GL_SRC_COLOR,GL_ONE_MINUS_SRC_COLOR,
            GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA,GL_DST_ALPHA,GL_ONE_MINUS_DST_ALPHA,GL_DST_COLOR,
            GL_ONE_MINUS_DST_COLOR,GL_SRC_ALPHA_SATURATE,GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA,
            GL_CONSTANT_COLOR,GL_ONE_MINUS_CONSTANT_COLOR};
        return v<sizeof(map)/sizeof(*map)?map[v]:GL_ONE;
    }
    static GLenum equation(DWORD v){
        switch(v){case 2:return GL_FUNC_SUBTRACT;case 3:return GL_FUNC_REVERSE_SUBTRACT;
        case 4:return GL_MIN;case 5:return GL_MAX;default:return GL_FUNC_ADD;}
    }
    static GLenum stencilOp(DWORD v){
        static const GLenum map[]={GL_KEEP,GL_KEEP,GL_ZERO,GL_REPLACE,GL_INCR,GL_DECR,GL_INVERT,GL_INCR_WRAP,GL_DECR_WRAP};
        return v<=8?map[v]:GL_KEEP;
    }
    void setupState(){
        rs[D3DRS_ZENABLE]=1;rs[D3DRS_ZWRITEENABLE]=1;rs[D3DRS_ZFUNC]=D3DCMP_LESSEQUAL;
        rs[D3DRS_CULLMODE]=D3DCULL_CCW;rs[D3DRS_FILLMODE]=D3DFILL_SOLID;
        rs[D3DRS_COLORWRITEENABLE]=rs[D3DRS_COLORWRITEENABLE1]=
            rs[D3DRS_COLORWRITEENABLE2]=rs[D3DRS_COLORWRITEENABLE3]=15;
        rs[D3DRS_SCISSORTESTENABLE]=0;
        rs[D3DRS_SRCBLEND]=rs[D3DRS_SRCBLENDALPHA]=D3DBLEND_ONE;
        rs[D3DRS_DESTBLEND]=rs[D3DRS_DESTBLENDALPHA]=D3DBLEND_ZERO;
        rs[D3DRS_BLENDOP]=rs[D3DRS_BLENDOPALPHA]=D3DBLENDOP_ADD;
        rs[D3DRS_STENCILMASK]=rs[D3DRS_STENCILWRITEMASK]=~0u;
        rs[D3DRS_STENCILFUNC]=rs[D3DRS_CCW_STENCILFUNC]=rs[D3DRS_ALPHAFUNC]=D3DCMP_ALWAYS;
        glColorMask(true,true,true,true);glDepthMask(true);glStencilMask(~0u);
        glDisable(GL_SCISSOR_TEST);
        glEnable(GL_DEPTH_TEST);glDepthFunc(GL_LEQUAL);
        // Flipping the clip-space Y axis for D3D render targets reverses
        // winding. Clockwise D3D front faces become GL counterclockwise.
        glEnable(GL_CULL_FACE);glFrontFace(GL_CCW);glCullFace(GL_BACK);
        scissor=rect(mode.BackBufferWidth,mode.BackBufferHeight);
    }
    HRESULT SetScissorRect(const RECT *r) override{
        if(!r || r->right<r->left || r->bottom<r->top)return D3DERR_INVALIDCALL;
        scissor=*r;glScissor(r->left,r->top,r->right-r->left,r->bottom-r->top);return S_OK;
    }
    HRESULT GetScissorRect(RECT *r) override{if(!r)return E_INVALIDARG;*r=scissor;return S_OK;}
    HRESULT GetRenderState(D3DRENDERSTATETYPE key,DWORD *out)override{
        if(unsigned(key)>=rs.size() || !out)return E_INVALIDARG;*out=rs[key];return S_OK;
    }
    HRESULT SetRenderState(D3DRENDERSTATETYPE key,DWORD value)override{
        if(unsigned(key)>=rs.size())return E_INVALIDARG;
        const DWORD prev=rs[key];
        rs[key]=value;
        switch(key) {
        case D3DRS_ZENABLE:flag(GL_DEPTH_TEST,value);break;
        case D3DRS_ZWRITEENABLE:glDepthMask(value!=0);break;
        case D3DRS_ZFUNC:glDepthFunc(compare(value));break;
        case D3DRS_CULLMODE:
            flag(GL_CULL_FACE,value!=D3DCULL_NONE);
            glCullFace(value==D3DCULL_CW?GL_FRONT:GL_BACK);break;
        case D3DRS_SCISSORTESTENABLE:flag(GL_SCISSOR_TEST,value);break;
        case D3DRS_ALPHABLENDENABLE:flag(GL_BLEND,value);break;
        case D3DRS_COLORWRITEENABLE:glColorMask((value&1)!=0,(value&2)!=0,(value&4)!=0,(value&8)!=0);break;
        case D3DRS_COLORWRITEENABLE1:case D3DRS_COLORWRITEENABLE2:case D3DRS_COLORWRITEENABLE3:
            if((prev==0)!=(value==0))changed=true;
            break;
        case D3DRS_BLENDFACTOR:
            glBlendColor(((value>>16)&255)/255.f,((value>>8)&255)/255.f,(value&255)/255.f,(value>>24)/255.f);
            break;
        case D3DRS_SEPARATEALPHABLENDENABLE:case D3DRS_SRCBLEND:case D3DRS_SRCBLENDALPHA:
        case D3DRS_DESTBLEND:case D3DRS_DESTBLENDALPHA:case D3DRS_BLENDOP:case D3DRS_BLENDOPALPHA:{
            bool separate=rs[D3DRS_SEPARATEALPHABLENDENABLE];
            glBlendFuncSeparate(blend(rs[D3DRS_SRCBLEND]),blend(rs[D3DRS_DESTBLEND]),
                blend(rs[separate?D3DRS_SRCBLENDALPHA:D3DRS_SRCBLEND]),
                blend(rs[separate?D3DRS_DESTBLENDALPHA:D3DRS_DESTBLEND]));
            glBlendEquationSeparate(equation(rs[D3DRS_BLENDOP]),equation(rs[separate?D3DRS_BLENDOPALPHA:D3DRS_BLENDOP]));
            break;
        }
        case D3DRS_STENCILENABLE:flag(GL_STENCIL_TEST,value);break;
        case D3DRS_STENCILWRITEMASK:glStencilMask(value);break;
        case D3DRS_STENCILREF:case D3DRS_STENCILMASK:case D3DRS_STENCILFUNC:case D3DRS_CCW_STENCILFUNC:
        case D3DRS_STENCILPASS:case D3DRS_STENCILFAIL:case D3DRS_STENCILZFAIL:
        case D3DRS_CCW_STENCILPASS:case D3DRS_CCW_STENCILFAIL:case D3DRS_CCW_STENCILZFAIL:
        case D3DRS_TWOSIDEDSTENCILMODE:
            glStencilFunc(compare(rs[D3DRS_STENCILFUNC]),rs[D3DRS_STENCILREF],rs[D3DRS_STENCILMASK]);
            glStencilOp(stencilOp(rs[D3DRS_STENCILFAIL]),stencilOp(rs[D3DRS_STENCILZFAIL]),stencilOp(rs[D3DRS_STENCILPASS]));
            if(rs[D3DRS_TWOSIDEDSTENCILMODE]){
                glStencilFuncSeparate(GL_BACK,compare(rs[D3DRS_CCW_STENCILFUNC]),rs[D3DRS_STENCILREF],rs[D3DRS_STENCILMASK]);
                glStencilOpSeparate(GL_BACK,stencilOp(rs[D3DRS_CCW_STENCILFAIL]),stencilOp(rs[D3DRS_CCW_STENCILZFAIL]),stencilOp(rs[D3DRS_CCW_STENCILPASS]));
            }
            break;
        case D3DRS_DEPTHBIAS:case D3DRS_SLOPESCALEDEPTHBIAS:{
            float bias,slope;memcpy(&bias,&rs[D3DRS_DEPTHBIAS],4);memcpy(&slope,&rs[D3DRS_SLOPESCALEDEPTHBIAS],4);
            flag(GL_POLYGON_OFFSET_FILL,bias || slope);glPolygonOffset(slope,bias*16777215.f);break;
        }
        case D3DRS_FILLMODE:if(value!=D3DFILL_SOLID)return D3DERR_NOTAVAILABLE;break;
        case D3DRS_ALPHATESTENABLE:case D3DRS_ALPHAREF:case D3DRS_ALPHAFUNC:
        case D3DRS_MULTISAMPLEANTIALIAS:case D3DRS_MULTISAMPLEMASK:break;
        default:if(value)return D3DERR_NOTAVAILABLE;
        }
        return S_OK;
    }
    HRESULT SetTexture(DWORD slot,IDirect3DBaseTexture9 *tex)override{
        if(slot>=stages.size())return D3DERR_INVALIDCALL;
        stages[slot].texture.reset(tex);return S_OK;
    }
    HRESULT GetTexture(DWORD slot,IDirect3DBaseTexture9 **out)override{
        return slot<stages.size()?stages[slot].texture.copy(out):D3DERR_INVALIDCALL;
    }
    HRESULT SetSamplerState(DWORD i,D3DSAMPLERSTATETYPE k,DWORD v)override{
        if(i>=stages.size() || unsigned(k)>=16)return D3DERR_INVALIDCALL;
        auto &s=stages[i];
        if(s.values[k]!=v){s.values[k]=v;s.changed=true;}
        return S_OK;
    }
    HRESULT GetSamplerState(DWORD i,D3DSAMPLERSTATETYPE k,DWORD *v)override{
        if(i>=stages.size() || unsigned(k)>=16 || !v)return D3DERR_INVALIDCALL;
        *v=stages[i].values[k];return S_OK;
    }
    static GLenum address(DWORD v){
        return v==D3DTADDRESS_WRAP?GL_REPEAT:v==D3DTADDRESS_MIRROR?GL_MIRRORED_REPEAT:GL_CLAMP_TO_EDGE;
    }
    static Image *imageOf(IDirect3DBaseTexture9 *tex){
        if(!tex)return nullptr;
        switch(tex->GetType()){
        case D3DRTYPE_TEXTURE:return static_cast<Texture*>(tex)->image.get();
        case D3DRTYPE_CUBETEXTURE:return static_cast<Cube*>(tex)->image.get();
        case D3DRTYPE_VOLUMETEXTURE:return static_cast<VolumeTexture*>(tex)->image.get();
        default:return nullptr;
        }
    }
    void bindTexture(unsigned i,GLenum type){
        auto &s=stages[i];
        auto img=imageOf(s.texture.get());
        if(!s.sampler)glGenSamplers(1,&s.sampler);
        if(img && (img==boundDepth || img->target!=type))img=nullptr;
        for(unsigned j=0;img && j<4;++j)if(target(j) && target(j)->image.get()==img)img=nullptr;
        // Raw depth and non-filterable float32 textures need nearest
        // sampling, even when D3D reuses the preceding colour sampler.
        const bool pointOnly=img && (depthFormat(img->fmt) ||
            (!owner->floatLinear && (img->fmt==D3DFMT_R32F || img->fmt==D3DFMT_G32R32F || img->fmt==D3DFMT_A32B32G32R32F)));
        if(s.changed || s.pointOnly!=pointOnly){
            s.pointOnly=pointOnly;
            auto v=s.values;
            bool linear=!pointOnly && v[D3DSAMP_MINFILTER]!=D3DTEXF_POINT;
            GLenum min=linear?GL_LINEAR:GL_NEAREST;
            if(pointOnly && v[D3DSAMP_MIPFILTER]!=D3DTEXF_NONE)min=GL_NEAREST_MIPMAP_NEAREST;
            else if(v[D3DSAMP_MIPFILTER]==D3DTEXF_LINEAR)min=linear?GL_LINEAR_MIPMAP_LINEAR:GL_NEAREST_MIPMAP_LINEAR;
            if(v[D3DSAMP_MIPFILTER]==D3DTEXF_POINT)min=linear?GL_LINEAR_MIPMAP_NEAREST:GL_NEAREST_MIPMAP_NEAREST;
            glSamplerParameteri(s.sampler,GL_TEXTURE_MIN_FILTER,min);
            glSamplerParameteri(s.sampler,GL_TEXTURE_MIN_LOD,std::min<DWORD>(31,v[D3DSAMP_MAXMIPLEVEL]));
            glSamplerParameteri(s.sampler,GL_TEXTURE_MAG_FILTER,pointOnly || v[D3DSAMP_MAGFILTER]==D3DTEXF_POINT?GL_NEAREST:GL_LINEAR);
            glSamplerParameteri(s.sampler,GL_TEXTURE_WRAP_S,address(v[D3DSAMP_ADDRESSU]));
            glSamplerParameteri(s.sampler,GL_TEXTURE_WRAP_T,address(v[D3DSAMP_ADDRESSV]));
            glSamplerParameteri(s.sampler,GL_TEXTURE_WRAP_R,address(v[D3DSAMP_ADDRESSW]));
            s.changed=false;
        }
        glActiveTexture(GL_TEXTURE0+i);
        glBindSampler(i,s.sampler);
        glBindTexture(type,img?img->id:0);
    }
