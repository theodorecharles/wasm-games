#pragma once
#include "dx-device.hpp"

namespace ce2 {
template<class T> HRESULT copyRef(T *p,T **out) {
    if(!out)return D3DERR_INVALIDCALL;
    *out=p;if(p)p->AddRef();return S_OK;
}
template<class T> class Ref {
    T *value=nullptr;
public:
    Ref()=default;
    Ref(const Ref &r) {reset(r.value);}
    Ref &operator=(const Ref &r) {reset(r.value);return *this;}
    ~Ref(){if(value)value->Release();}
    void take(T *p=nullptr){if(value)value->Release();value=p;}
    void reset(T *p=nullptr){if(p)p->AddRef();take(p);}
    T *get()const{return value;}
    T *operator->()const{return value;}
    explicit operator bool()const{return value!=nullptr;}
    HRESULT copy(T **out)const{return copyRef(value,out);}
};

template<class Base,D3DRESOURCETYPE Kind> class Resource:public Base {
    DWORD priority=0;
public:
    IDirect3DDevice9 *device;
    explicit Resource(IDirect3DDevice9 *d):device(d){}
    HRESULT GetDevice(IDirect3DDevice9 **d) override {return copyRef(device,d);}
    D3DRESOURCETYPE GetType() override {return Kind;}
    DWORD GetPriority() override {return priority;}
    DWORD SetPriority(DWORD p) override {DWORD old=priority;priority=p;return old;}
    void PreLoad() override {} // allocated on creation
};

template<class Base,D3DRESOURCETYPE Kind> struct Stream:Resource<Base,Kind> {
    GLenum target=Kind==D3DRTYPE_INDEXBUFFER?GL_ELEMENT_ARRAY_BUFFER:GL_ARRAY_BUFFER;
    GLuint id=0;
    std::vector<unsigned char> data;
    DWORD usage;
    D3DPOOL pool;
    UINT start=0,length=0;
    DWORD flags=0;
    Stream(IDirect3DDevice9 *d,UINT n,DWORD u,D3DPOOL p):Resource<Base,Kind>(d),data(n),usage(u),pool(p) {
        glGenBuffers(1,&id);
        glBindBuffer(target,id);
        glBufferData(target,n,nullptr,hint());
    }
    GLenum hint()const{return (usage&D3DUSAGE_DYNAMIC)?GL_STREAM_DRAW:GL_STATIC_DRAW;}
    ~Stream(){glDeleteBuffers(1,&id);}
    HRESULT Lock(UINT off,UINT n,void **p,DWORD options) override {
        if(!p || length || off>=data.size() || n>data.size()-off)return D3DERR_INVALIDCALL;
        start=off;length=n?n:(data.size()-off);flags=options;
        *p=data.data()+off;return S_OK;
    }
    HRESULT Unlock() override {
        if(!length)return D3DERR_INVALIDCALL;
        if(!(flags&D3DLOCK_READONLY)) {
            glBindBuffer(target,id);
            if(!start && length==data.size())glBufferData(target,length,data.data(),hint());
            else {
                if(flags&D3DLOCK_DISCARD)glBufferData(target,data.size(),nullptr,hint());
                glBufferSubData(target,start,length,data.data()+start);
            }
        }
        length=0;return S_OK;
    }
};
struct Vertices final:Stream<IDirect3DVertexBuffer9Base,D3DRTYPE_VERTEXBUFFER> {
    DWORD fvf;
    Vertices(IDirect3DDevice9 *d,UINT n,DWORD u,D3DPOOL p,DWORD f):Stream(d,n,u,p),fvf(f){}
    HRESULT GetDesc(D3DVERTEXBUFFER_DESC *out) override {
        if(!out)return D3DERR_INVALIDCALL;
        *out={D3DFMT_VERTEXDATA,D3DRTYPE_VERTEXBUFFER,usage,pool,UINT(data.size()),fvf};return S_OK;
    }
};
struct Indices final:Stream<IDirect3DIndexBuffer9Base,D3DRTYPE_INDEXBUFFER> {
    D3DFORMAT fmt;
    Indices(IDirect3DDevice9 *d,UINT n,DWORD u,D3DPOOL p,D3DFORMAT f):Stream(d,n,u,p),fmt(f){}
    HRESULT GetDesc(D3DINDEXBUFFER_DESC *out) override {
        if(!out)return D3DERR_INVALIDCALL;
        *out={fmt,D3DRTYPE_INDEXBUFFER,usage,pool,UINT(data.size())};return S_OK;
    }
};

struct PixelLayout {
    GLenum storage=0,format=GL_RGBA,type=GL_UNSIGNED_BYTE;
    bool expand=false;
};
PixelLayout layout(D3DFORMAT fmt);
struct Plane {
    std::vector<unsigned char> host;
    bool locked=false,readOnly=false,gpuDirty=false;
};
struct Image {
    IDirect3DDevice9 *device;
    D3DFORMAT fmt;
    D3DPOOL pool;
    DWORD usage;
    UINT width,height,depth,levels,faces;
    PixelLayout gl;
    GLenum target;
    GLuint id=0;
    std::vector<Plane> planes;
    Image(IDirect3DDevice9 *,D3DFORMAT,D3DPOOL,DWORD,UINT,UINT,UINT,UINT,GLenum);
    ~Image(){if(id)glDeleteTextures(1,&id);}
    UINT w(UINT level)const{return std::max(1u,width>>level);}
    UINT h(UINT level)const{return std::max(1u,height>>level);}
    UINT z(UINT level)const{return std::max(1u,depth>>level);}
    GLenum side(UINT face)const{return faces==6?GL_TEXTURE_CUBE_MAP_POSITIVE_X+face:target;}
    Plane& plane(UINT face,UINT level){return planes[level+levels*face];}
    bool valid(UINT face,UINT level)const{return face<faces && level<levels;}
    HRESULT describe(UINT level,D3DSURFACE_DESC *out) {
        if(!out || level>=levels)return D3DERR_INVALIDCALL;
        *out={fmt,D3DRTYPE_SURFACE,usage,pool,D3DMULTISAMPLE_NONE,0,w(level),h(level)};return S_OK;
    }
    HRESULT describeVolume(UINT level,D3DVOLUME_DESC *out) {
        if(!out || level>=levels)return D3DERR_INVALIDCALL;
        *out={fmt,D3DRTYPE_VOLUME,usage,pool,w(level),h(level),z(level)};return S_OK;
    }
    HRESULT lock(UINT face,UINT level,D3DLOCKED_RECT*,const RECT*,DWORD);
    HRESULT unlock(UINT face,UINT level);
    HRESULT upload(UINT face,UINT level);
    HRESULT readback(UINT face,UINT level);
    void generate(){if(id && levels>1){glBindTexture(target,id);glGenerateMipmap(target);}}
};
using ImageRef=std::shared_ptr<Image>;
struct Surface final:Resource<IDirect3DSurface9Base,D3DRTYPE_SURFACE> {
    ImageRef image;
    UINT face,level;
    Ref<IDirect3DBaseTexture9> container;
    Surface(ImageRef img,UINT f=0,UINT l=0,IDirect3DBaseTexture9 *p=nullptr):
        Resource(img->device),image(img),face(f),level(l){container.reset(p);}
    HRESULT GetContainer(REFIID id,void **out)override {
        return container?container->QueryInterface(id,out):E_NOINTERFACE;
    }
    HRESULT GetDesc(D3DSURFACE_DESC *out)override{return image->describe(level,out);}
    HRESULT LockRect(D3DLOCKED_RECT *out,const RECT *r,DWORD flags)override{return image->lock(face,level,out,r,flags);}
    HRESULT UnlockRect()override{return image->unlock(face,level);}
    void attach(GLenum slot,GLenum fb=GL_FRAMEBUFFER){
        glFramebufferTexture2D(fb,slot,image->side(face),image->id,level);
    }
    void dirty(){image->plane(face,level).gpuDirty=true;}
    UINT width()const{return image->w(level);}
    UINT height()const{return image->h(level);}
};

template<class Base,D3DRESOURCETYPE Kind> class BaseTexture:public Resource<Base,Kind> {
    DWORD lod=0;
    D3DTEXTUREFILTERTYPE filter=D3DTEXF_LINEAR;
public:
    ImageRef image;
    BaseTexture(ImageRef im):Resource<Base,Kind>(im->device),image(im){}
    DWORD GetLOD()override{return lod;}
    DWORD SetLOD(DWORD level)override{
        auto old=lod;lod=std::min<DWORD>(level,image->levels-1);
        if(image->id){glBindTexture(image->target,image->id);glTexParameteri(image->target,GL_TEXTURE_BASE_LEVEL,lod);}
        return old;
    }
    DWORD GetLevelCount()override{return image->levels;}
    HRESULT SetAutoGenFilterType(D3DTEXTUREFILTERTYPE f)override{
        if(f!=D3DTEXF_LINEAR)return D3DERR_NOTAVAILABLE;
        filter=f;return S_OK;
    }
    D3DTEXTUREFILTERTYPE GetAutoGenFilterType()override{return filter;}
    void GenerateMipSubLevels()override{image->generate();}
    HRESULT surface(UINT f,UINT l,IDirect3DSurface9 **out){
        if(!out || !image->valid(f,l))return D3DERR_INVALIDCALL;
        *out=new Surface(image,f,l,this);return S_OK;
    }
};
struct Texture final:BaseTexture<IDirect3DTexture9Base,D3DRTYPE_TEXTURE> {
    using BaseTexture::BaseTexture;
    HRESULT GetLevelDesc(UINT l,D3DSURFACE_DESC *p)override{return image->describe(l,p);}
    HRESULT GetSurfaceLevel(UINT l,IDirect3DSurface9 **out)override{return surface(0,l,out);}
    HRESULT LockRect(UINT l,D3DLOCKED_RECT *out,const RECT *r,DWORD flags)override{return image->lock(0,l,out,r,flags);}
    HRESULT UnlockRect(UINT l)override{return image->unlock(0,l);}
    HRESULT AddDirtyRect(const RECT*)override{return image->upload(0,0);}
};
struct Cube final:BaseTexture<IDirect3DCubeTexture9Base,D3DRTYPE_CUBETEXTURE> {
    using BaseTexture::BaseTexture;
    HRESULT GetLevelDesc(UINT l,D3DSURFACE_DESC *p)override{return image->describe(l,p);}
    HRESULT GetCubeMapSurface(D3DCUBEMAP_FACES f,UINT l,IDirect3DSurface9 **out)override{return surface(f,l,out);}
    HRESULT LockRect(D3DCUBEMAP_FACES f,UINT l,D3DLOCKED_RECT *out,const RECT *r,DWORD flags)override{return image->lock(f,l,out,r,flags);}
    HRESULT UnlockRect(D3DCUBEMAP_FACES f,UINT l)override{return image->unlock(f,l);}
    HRESULT AddDirtyRect(D3DCUBEMAP_FACES f,const RECT*)override{return image->upload(f,0);}
};
}

namespace ce2 {
struct Fence final:IDirect3DQuery9Base {
    IDirect3DDevice9 *d;
    GLsync sync=nullptr;
    bool done=false;
    explicit Fence(IDirect3DDevice9 *device):d(device){}
    ~Fence(){if(sync)glDeleteSync(sync);}
    HRESULT GetDevice(IDirect3DDevice9 **out)override{return copyRef(d,out);}
    D3DQUERYTYPE GetType()override{return D3DQUERYTYPE_EVENT;}
    DWORD GetDataSize()override{return sizeof(BOOL);}
    HRESULT Issue(DWORD flags)override{
        if(flags!=D3DISSUE_END)return D3DERR_INVALIDCALL;
        if(sync)glDeleteSync(sync);
        done=false;
        sync=glFenceSync(GL_SYNC_GPU_COMMANDS_COMPLETE,0);
        return sync?S_OK:E_FAIL;
    }
    HRESULT GetData(void *p,DWORD size,DWORD flags)override{
        if((p && size!=sizeof(BOOL)) || !sync)return D3DERR_INVALIDCALL;
        if(!done) {
            auto r=glClientWaitSync(sync,0,0);
            if(r==GL_WAIT_FAILED)return E_FAIL;
            done=r==GL_ALREADY_SIGNALED || r==GL_CONDITION_SATISFIED;
            if(!done && (flags&D3DGETDATA_FLUSH)) {
                // A D3D caller may spin waiting. Chrome updates sync status
                // on the next event turn, so force completion for that case.
                glFinish();
                done=true;
            }
        }
        if(p)*static_cast<BOOL*>(p)=done;
        return done?S_OK:S_FALSE;
    }
};
}

namespace ce2 {
inline HRESULT lockVolume(Image &img,UINT level,D3DLOCKED_BOX *out,const D3DBOX *box,DWORD flags) {
    if(!out || level>=img.levels || blockBytes(img.fmt))return D3DERR_INVALIDCALL;
    UINT w=img.w(level),h=img.h(level),d=img.z(level);
    if(box && (box->Left>=box->Right || box->Top>=box->Bottom || box->Front>=box->Back ||
               box->Right>w || box->Bottom>h || box->Back>d))return D3DERR_INVALIDCALL;
    RECT r=box?RECT{LONG(box->Left),LONG(box->Top),LONG(box->Right),LONG(box->Bottom)}:rect(w,h);
    D3DLOCKED_RECT lock;
    HRESULT hr=img.lock(0,level,&lock,&r,flags);
    if(FAILED(hr))return hr;
    out->RowPitch=lock.Pitch;
    out->SlicePitch=h*lock.Pitch;
    out->pBits=static_cast<BYTE*>(lock.pBits)+(box?box->Front:0)*out->SlicePitch;
    return S_OK;
}
struct Volume final:IDirect3DVolume9Base {
    ImageRef image;
    Ref<IDirect3DVolumeTexture9> container;
    UINT level;
    Volume(ImageRef i,UINT l,IDirect3DVolumeTexture9 *p):image(i),level(l){container.reset(p);}
    HRESULT GetDevice(IDirect3DDevice9 **out) override{return copyRef(image->device,out);}
    HRESULT GetContainer(REFIID id,void **out)override{return container->QueryInterface(id,out);}
    HRESULT GetDesc(D3DVOLUME_DESC *p)override{return image->describeVolume(level,p);}
    HRESULT LockBox(D3DLOCKED_BOX *out,const D3DBOX *box,DWORD flags)override{return lockVolume(*image,level,out,box,flags);}
    HRESULT UnlockBox()override{return image->unlock(0,level);}
};
struct VolumeTexture final:BaseTexture<IDirect3DVolumeTexture9Base,D3DRTYPE_VOLUMETEXTURE> {
    using BaseTexture::BaseTexture;
    HRESULT GetLevelDesc(UINT l,D3DVOLUME_DESC *p)override{return image->describeVolume(l,p);}
    HRESULT GetVolumeLevel(UINT l,IDirect3DVolume9 **out)override{
        if(!out || l>=image->levels)return D3DERR_INVALIDCALL;
        *out=new Volume(image,l,this);return S_OK;
    }
    HRESULT LockBox(UINT l,D3DLOCKED_BOX *out,const D3DBOX *box,DWORD flags)override{return lockVolume(*image,l,out,box,flags);}
    HRESULT UnlockBox(UINT l)override{return image->unlock(0,l);}
    HRESULT AddDirtyBox(const D3DBOX*)override{return image->upload(0,0);}
};
}
