// Members of Device. Keep D3D's top-left origin in offscreen textures.
    Ref<IDirect3DSurface9> back,depth,defaultDepth;
    // bindTargets can substitute a surface for a differently sized pass.
    // Only consult this after the framebuffer has passed validation.
    const Image *boundDepth=nullptr;
    std::array<Ref<IDirect3DSurface9>,4> targets;
    GLuint frame=0,readFrame=0,writeFrame=0,depthFrame=0;
    std::unordered_map<uint64_t,Ref<IDirect3DSurface9>> zBuffers;
    bool changed=true;
    Surface *target(UINT i=0) {return static_cast<Surface*>(targets[i].get());}
    HRESULT surface(UINT w,UINT h,D3DFORMAT fmt,DWORD usage,D3DPOOL pool,IDirect3DSurface9 **out) {
        if(!out || !w || !h)return D3DERR_INVALIDCALL;
        *out=nullptr;
        auto image=std::make_shared<Image>(this,fmt,pool,usage,w,h,1,1,GL_TEXTURE_2D);
        if(image->planes.empty())return D3DERR_NOTAVAILABLE;
        *out=new Surface(image);return S_OK;
    }
    HRESULT resetTargets() {
        if(!frame)glGenFramebuffers(1,&frame);
        if(!readFrame)glGenFramebuffers(1,&readFrame);
        if(!writeFrame)glGenFramebuffers(1,&writeFrame);
        if(!depthFrame)glGenFramebuffers(1,&depthFrame);
        const UINT w=mode.BackBufferWidth,h=mode.BackBufferHeight;
        IDirect3DSurface9 *p=nullptr;
        HRESULT hr=surface(w,h,mode.BackBufferFormat,D3DUSAGE_RENDERTARGET,D3DPOOL_DEFAULT,&p);
        if(FAILED(hr))return hr;
        back.take(p);
        for(auto &s:targets)s.reset();
        targets[0]=back;
        defaultDepth.reset();
        if(mode.EnableAutoDepthStencil) {
            hr=surface(w,h,mode.AutoDepthStencilFormat,D3DUSAGE_DEPTHSTENCIL,D3DPOOL_DEFAULT,&p);
            if(FAILED(hr))return hr;
            defaultDepth.take(p);
        }
        depth=defaultDepth;
        changed=true;
        return bindTargets();
    }
    HRESULT bindTargets() {
        if(!changed)return S_OK;
        glBindFramebuffer(GL_FRAMEBUFFER,frame);
        GLenum slots[4];
        auto ds=static_cast<Surface*>(depth.get());
        // A 1x1 colour placeholder can accompany a full-sized depth pass.
        // The HDR pipeline also binds genuine 1x1 *float* luminance maps
        // with the main depth buffer. These need a colour attachment.
        bool depthOnly=ds && target() && colorBuffer(target()->image->fmt) &&
            target()->width()==1 && target()->height()==1 && ds->width()>1;
        for(unsigned i=0;i<4;++i) {
            auto slot=GL_COLOR_ATTACHMENT0+i;
            const bool writeEnabled=!i || rs[D3DRS_COLORWRITEENABLE1+i-1]!=0;
            if(!depthOnly && target(i)) {
                target(i)->attach(slot);
                slots[i]=writeEnabled?slot:GL_NONE;
            } else {
                glFramebufferTexture2D(GL_FRAMEBUFFER,slot,GL_TEXTURE_2D,0,0);
                slots[i]=GL_NONE;
            }
        }
        glDrawBuffers(4,slots);
        glReadBuffer(slots[0]);
        glFramebufferTexture2D(GL_FRAMEBUFFER,GL_DEPTH_STENCIL_ATTACHMENT,GL_TEXTURE_2D,0,0);
        if(ds){
            auto fmt=ds->image->fmt;
            if(!depthOnly && target() && (ds->width()!=target()->width() || ds->height()!=target()->height())) {
                auto w=target()->width(),h=target()->height();
                auto &match=zBuffers[(uint64_t(fmt)<<32)|(w<<16)|h];
                if(!match) {
                    IDirect3DSurface9 *z=nullptr;
                    if(FAILED(surface(w,h,fmt,D3DUSAGE_DEPTHSTENCIL,D3DPOOL_DEFAULT,&z)))return D3DERR_NOTAVAILABLE;
                    match.take(z);
                }
                ds=static_cast<Surface*>(match.get());
            }
            ds->attach(fmt==D3DFMT_D24S8?GL_DEPTH_STENCIL_ATTACHMENT:GL_DEPTH_ATTACHMENT);
        }
        GLenum status=glCheckFramebufferStatus(GL_FRAMEBUFFER);
        if(status!=GL_FRAMEBUFFER_COMPLETE){
            static int messages;
            if(messages++<4){
                auto z=static_cast<Surface*>(depth.get());
                fprintf(stderr,"Target incomplete %04x color=%u %ux%u depth=%u %ux%u\n",
                    status,target()?target()->image->fmt:0,target()?target()->width():0,target()?target()->height():0,
                    z?z->image->fmt:0,z?z->width():0,z?z->height():0);
            }
            return D3DERR_INVALIDCALL;
        }
        boundDepth=ds?ds->image.get():nullptr;
        changed=false;return S_OK;
    }
    HRESULT GetBackBuffer(UINT chain,UINT i,D3DBACKBUFFER_TYPE kind,IDirect3DSurface9 **out) override {
        if(chain || i || kind!=D3DBACKBUFFER_TYPE_MONO)return D3DERR_INVALIDCALL;
        return back.copy(out);
    }
    HRESULT GetRenderTarget(DWORD i,IDirect3DSurface9 **out) override {
        if(i>=targets.size())return D3DERR_INVALIDCALL;
        auto hr=targets[i].copy(out);return targets[i]?hr:D3DERR_NOTFOUND;
    }
    HRESULT SetRenderTarget(DWORD i,IDirect3DSurface9 *p) override {
        if(i>=targets.size() || (!i && !p))return D3DERR_INVALIDCALL;
        targets[i].reset(p);changed=true;
        if(!i) {
            D3DVIEWPORT9 v{0,0,target()->width(),target()->height(),0.f,1.f};
            return SetViewport(&v);
        }
        return S_OK;
    }
    HRESULT GetDepthStencilSurface(IDirect3DSurface9 **out) override {
        auto hr=depth.copy(out);return depth?hr:D3DERR_NOTFOUND;
    }
    HRESULT SetDepthStencilSurface(IDirect3DSurface9 *p) override {
        depth.reset(p);changed=true;return S_OK;
    }
    HRESULT CreateDepthStencilSurface(UINT w,UINT h,D3DFORMAT f,D3DMULTISAMPLE_TYPE ms,DWORD,BOOL,
                                      IDirect3DSurface9 **out,HANDLE*) override {
        if(ms || !depthFormat(f))return D3DERR_NOTAVAILABLE;
        return surface(w,h,f,D3DUSAGE_DEPTHSTENCIL,D3DPOOL_DEFAULT,out);
    }
    HRESULT CreateRenderTarget(UINT w,UINT h,D3DFORMAT f,D3DMULTISAMPLE_TYPE ms,DWORD,BOOL,
                               IDirect3DSurface9 **out,HANDLE*) override {
        if(ms || depthFormat(f))return D3DERR_NOTAVAILABLE;
        return surface(w,h,f,D3DUSAGE_RENDERTARGET,D3DPOOL_DEFAULT,out);
    }
    HRESULT CreateOffscreenPlainSurface(UINT w,UINT h,D3DFORMAT f,D3DPOOL pool,IDirect3DSurface9 **out,HANDLE*) override {
        return surface(w,h,f,0,pool,out);
    }
    HRESULT CreateTexture(UINT w,UINT h,UINT n,DWORD usage,D3DFORMAT f,D3DPOOL p,IDirect3DTexture9 **out,HANDLE*)override{
        if(!out)return D3DERR_INVALIDCALL;
        *out=nullptr;
        auto img=std::make_shared<Image>(this,f,p,usage,w,h,1,n,GL_TEXTURE_2D);
        if(img->planes.empty()){fprintf(stderr,"Unsupported texture %u %ux%u levels=%u\n",unsigned(f),w,h,n);return D3DERR_NOTAVAILABLE;}
        *out=new Texture(img);return S_OK;
    }
    HRESULT CreateCubeTexture(UINT size,UINT n,DWORD usage,D3DFORMAT f,D3DPOOL p,IDirect3DCubeTexture9 **out,HANDLE*)override{
        if(!out)return D3DERR_INVALIDCALL;
        *out=nullptr;
        auto img=std::make_shared<Image>(this,f,p,usage,size,size,1,n,GL_TEXTURE_CUBE_MAP);
        if(img->planes.empty())return D3DERR_NOTAVAILABLE;
        *out=new Cube(img);return S_OK;
    }
    HRESULT CreateVertexBuffer(UINT n,DWORD usage,DWORD fvf,D3DPOOL pool,IDirect3DVertexBuffer9 **out,HANDLE*)override{
        if(!out || !n)return D3DERR_INVALIDCALL;
        *out=new Vertices(this,n,usage,pool,fvf);return S_OK;
    }
    HRESULT CreateIndexBuffer(UINT n,DWORD usage,D3DFORMAT fmt,D3DPOOL pool,IDirect3DIndexBuffer9 **out,HANDLE*)override{
        if(!out || !n || (fmt!=D3DFMT_INDEX16 && fmt!=D3DFMT_INDEX32))return D3DERR_INVALIDCALL;
        *out=new Indices(this,n,usage,pool,fmt);return S_OK;
    }
    HRESULT Clear(DWORD n,const D3DRECT *r,DWORD mask,D3DCOLOR color,float z,DWORD stencil)override{
        if((n && !r) || FAILED(bindTargets()))return D3DERR_INVALIDCALL;
        GLbitfield flags=0;
        if(mask&D3DCLEAR_TARGET){
            flags|=GL_COLOR_BUFFER_BIT;glColorMask(true,true,true,true);
            glClearColor(((color>>16)&255)/255.f,((color>>8)&255)/255.f,(color&255)/255.f,(color>>24)/255.f);
            for(auto &s:targets)if(s)static_cast<Surface*>(s.get())->dirty();
        }
        if(mask&D3DCLEAR_ZBUFFER){flags|=GL_DEPTH_BUFFER_BIT;glDepthMask(true);glClearDepthf(z);}
        if(mask&D3DCLEAR_STENCIL){flags|=GL_STENCIL_BUFFER_BIT;glStencilMask(0xff);glClearStencil(stencil);}
        glEnable(GL_SCISSOR_TEST);
        if(!n){glScissor(view.X,view.Y,view.Width,view.Height);glClear(flags);}
        for(UINT i=0;i<n;++i){glScissor(r[i].x1,r[i].y1,r[i].x2-r[i].x1,r[i].y2-r[i].y1);glClear(flags);}
        glScissor(scissor.left,scissor.top,scissor.right-scissor.left,scissor.bottom-scissor.top);
        if(!rs[D3DRS_SCISSORTESTENABLE])glDisable(GL_SCISSOR_TEST);
        const DWORD cm=rs[D3DRS_COLORWRITEENABLE];
        glColorMask((cm&1)!=0,(cm&2)!=0,(cm&4)!=0,(cm&8)!=0);
        glDepthMask(rs[D3DRS_ZWRITEENABLE]!=0);
        glStencilMask(rs[D3DRS_STENCILWRITEMASK]);
        return S_OK;
    }
    void blitBack() {
        auto p=static_cast<Surface*>(back.get());
        glDisable(GL_SCISSOR_TEST);
        glBindFramebuffer(GL_READ_FRAMEBUFFER,readFrame);
        p->attach(GL_COLOR_ATTACHMENT0,GL_READ_FRAMEBUFFER);
        if(presented%180==0){
            const GLenum error=glGetError();
            if(error!=GL_NO_ERROR)fprintf(stderr,"Present %u, GL %04x\n",presented,error);
        }
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER,0);
        glBlitFramebuffer(0,0,p->width(),p->height(),0,p->height(),p->width(),0,GL_COLOR_BUFFER_BIT,GL_NEAREST);
        glBindFramebuffer(GL_FRAMEBUFFER,frame);
        if(rs[D3DRS_SCISSORTESTENABLE])glEnable(GL_SCISSOR_TEST);
    }
    HRESULT CreateQuery(D3DQUERYTYPE kind,IDirect3DQuery9 **out)override{
        if(out)*out=nullptr;
        if(kind!=D3DQUERYTYPE_EVENT)return D3DERR_NOTAVAILABLE;
        if(out)*out=new Fence(this);
        return S_OK;
    }
    bool validAttachment(const char *operation,GLenum fb,Surface *s){
        const GLenum status=glCheckFramebufferStatus(fb);
        if(status==GL_FRAMEBUFFER_COMPLETE)return true;
        static int reports;
        if(reports++<12)
            fprintf(stderr,"DX9 %s incomplete 0x%x present %u fmt %u id %u size %ux%u usage %u pool %u face %u level %u\n",operation,status,presented,s->image->fmt,s->image->id,s->width(),s->height(),s->image->usage,s->image->pool,s->face,s->level);
        return false;
    }
    HRESULT ColorFill(IDirect3DSurface9 *dest,const RECT *part,D3DCOLOR color)override{
        if(!dest)return D3DERR_INVALIDCALL;
        auto dst=static_cast<Surface*>(dest);
        auto area=part?*part:rect(dst->width(),dst->height());
        if(!validRect(area,dst->width(),dst->height()))return D3DERR_INVALIDCALL;
        if(!dst->image->id)return D3DERR_INVALIDCALL;
        const bool z=depthFormat(dst->image->fmt),stencil=dst->image->fmt==D3DFMT_D24S8;
        // CE2 calls Fill when initializing both color and shadow targets.
        // Depth surfaces require a depth-only FBO. The debug tint used for
        // color surfaces has no meaning here. Initialize far depth, no mask.
        if(z){
            glBindFramebuffer(GL_FRAMEBUFFER,depthFrame);
            const GLenum none=GL_NONE;
            glDrawBuffers(1,&none);
            glReadBuffer(GL_NONE);
            glFramebufferTexture2D(GL_FRAMEBUFFER,GL_DEPTH_STENCIL_ATTACHMENT,GL_TEXTURE_2D,0,0);
            dst->attach(stencil?GL_DEPTH_STENCIL_ATTACHMENT:GL_DEPTH_ATTACHMENT);
        }else{
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER,writeFrame);
            dst->attach(GL_COLOR_ATTACHMENT0,GL_DRAW_FRAMEBUFFER);
        }
        if(!validAttachment("fill",GL_DRAW_FRAMEBUFFER,dst)){
            glBindFramebuffer(GL_FRAMEBUFFER,frame);
            return D3DERR_INVALIDCALL;
        }
        glEnable(GL_SCISSOR_TEST);
        glScissor(area.left,area.top,area.right-area.left,area.bottom-area.top);
        if(z){
            const GLfloat farPlane=1.f;
            glDepthMask(true);
            if(stencil){
                glStencilMask(0xff);
                glClearBufferfi(GL_DEPTH_STENCIL,0,farPlane,0);
                glStencilMask(rs[D3DRS_STENCILWRITEMASK]);
            }else glClearBufferfv(GL_DEPTH,0,&farPlane);
            glDepthMask(rs[D3DRS_ZWRITEENABLE]!=0);
        }else{
            glColorMask(true,true,true,true);
            GLfloat rgba[]={((color>>16)&255)/255.f,((color>>8)&255)/255.f,(color&255)/255.f,((color>>24)&255)/255.f};
            glClearBufferfv(GL_COLOR,0,rgba);
            const DWORD cm=rs[D3DRS_COLORWRITEENABLE];
            glColorMask((cm&1)!=0,(cm&2)!=0,(cm&4)!=0,(cm&8)!=0);
        }
        glBindFramebuffer(GL_FRAMEBUFFER,frame);
        glScissor(scissor.left,scissor.top,scissor.right-scissor.left,scissor.bottom-scissor.top);
        if(!rs[D3DRS_SCISSORTESTENABLE])glDisable(GL_SCISSOR_TEST);
        dst->dirty();return S_OK;
    }
    HRESULT StretchRect(IDirect3DSurface9 *from,const RECT *srcPart,IDirect3DSurface9 *to,const RECT *dstPart,
                        D3DTEXTUREFILTERTYPE filter)override{
        if(!from || !to || from==to)return D3DERR_INVALIDCALL;
        auto src=static_cast<Surface*>(from),dst=static_cast<Surface*>(to);
        auto a=srcPart?*srcPart:rect(src->width(),src->height());
        auto b=dstPart?*dstPart:rect(dst->width(),dst->height());
        if(!validRect(a,src->width(),src->height()) || !validRect(b,dst->width(),dst->height()))return D3DERR_INVALIDCALL;
        if(!src->image->id || !dst->image->id || depthFormat(src->image->fmt) || depthFormat(dst->image->fmt))
            return D3DERR_INVALIDCALL;
        glBindFramebuffer(GL_READ_FRAMEBUFFER,readFrame);
        src->attach(GL_COLOR_ATTACHMENT0,GL_READ_FRAMEBUFFER);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER,writeFrame);
        dst->attach(GL_COLOR_ATTACHMENT0,GL_DRAW_FRAMEBUFFER);
        glDisable(GL_SCISSOR_TEST);
        glBlitFramebuffer(a.left,a.top,a.right,a.bottom,b.left,b.top,b.right,b.bottom,
                          GL_COLOR_BUFFER_BIT,filter==D3DTEXF_LINEAR?GL_LINEAR:GL_NEAREST);
        glBindFramebuffer(GL_FRAMEBUFFER,frame);
        if(rs[D3DRS_SCISSORTESTENABLE])glEnable(GL_SCISSOR_TEST);
        dst->dirty();return S_OK;
    }
    HRESULT CreateVolumeTexture(UINT w,UINT h,UINT z,UINT n,DWORD usage,D3DFORMAT f,D3DPOOL p,
                                IDirect3DVolumeTexture9 **out,HANDLE*)override{
        if(!out)return D3DERR_INVALIDCALL;
        *out=nullptr;
        if(blockBytes(f))return D3DERR_NOTAVAILABLE;
        auto img=std::make_shared<Image>(this,f,p,usage,w,h,z,n,GL_TEXTURE_3D);
        if(img->planes.empty()){fprintf(stderr,"Unknown volume format %u\n",unsigned(f));return D3DERR_NOTAVAILABLE;}
        *out=new VolumeTexture(img);return S_OK;
    }
