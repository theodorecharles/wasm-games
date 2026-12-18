#include "dx-resources.hpp"

namespace ce2 {
PixelLayout layout(D3DFORMAT f) {
    switch(f) {
    case D3DFMT_DXT1:return {0x83f1};
    case D3DFMT_DXT3:return {0x83f2};
    case D3DFMT_DXT5:return {0x83f3};
    case D3DFMT_A8B8G8R8:return {GL_RGBA8};
    case D3DFMT_X8B8G8R8:case D3DFMT_X8R8G8B8:case D3DFMT_A8R8G8B8:
    case D3DFMT_A8L8:case D3DFMT_A8:case D3DFMT_L8:case D3DFMT_R8G8B8:
    case D3DFMT_R5G6B5:case D3DFMT_A1R5G5B5:case D3DFMT_A4R4G4B4:
        return {GL_RGBA8,GL_RGBA,GL_UNSIGNED_BYTE,true};
    case D3DFMT_V8U8:return {GL_RG8_SNORM,GL_RG,GL_BYTE};
    case D3DFMT_Q8W8V8U8:return {GL_RGBA8_SNORM,GL_RGBA,GL_BYTE};
    case D3DFMT_R16F:return {GL_R16F,GL_RED,GL_HALF_FLOAT};
    case D3DFMT_G16R16F:return {GL_RG16F,GL_RG,GL_HALF_FLOAT};
    case D3DFMT_A16B16G16R16F:return {GL_RGBA16F,GL_RGBA,GL_HALF_FLOAT};
    case D3DFMT_R32F:return {GL_R32F,GL_RED,GL_FLOAT};
    case D3DFMT_G32R32F:return {GL_RG32F,GL_RG,GL_FLOAT};
    case D3DFMT_A32B32G32R32F:return {GL_RGBA32F,GL_RGBA,GL_FLOAT};
    case D3DFMT_D16:return {GL_DEPTH_COMPONENT16,GL_DEPTH_COMPONENT,GL_UNSIGNED_SHORT};
    case D3DFMT_D24X8:return {GL_DEPTH_COMPONENT24,GL_DEPTH_COMPONENT,GL_UNSIGNED_INT};
    case D3DFMT_D24S8:return {GL_DEPTH24_STENCIL8,GL_DEPTH_STENCIL,GL_UNSIGNED_INT_24_8};
    default:return {};
    }
}
Image::Image(IDirect3DDevice9 *d,D3DFORMAT f,D3DPOOL p,DWORD u,UINT W,UINT H,UINT Z,UINT n,GLenum t):
    device(d),fmt(f),pool(p),usage(u),width(W),height(H),depth(Z),levels(n),
    faces(t==GL_TEXTURE_CUBE_MAP?6:1),gl(layout(f)),target(t) {
    UINT maxLevels=0;
    for(auto size=std::max({W,H,Z});size;size>>=1)++maxLevels;
    if(!n || (usage&D3DUSAGE_AUTOGENMIPMAP))levels=maxLevels;
    if(!W || !H || !Z || !gl.storage || levels>maxLevels)return;
    planes.resize(levels*faces);
    if(pool==D3DPOOL_SYSTEMMEM || pool==D3DPOOL_SCRATCH)return;
    glGenTextures(1,&id);
    glBindTexture(target,id);
    glTexParameteri(target,GL_TEXTURE_MAX_LEVEL,levels-1);
    if(t==GL_TEXTURE_3D)glTexStorage3D(t,levels,gl.storage,W,H,Z);
    else glTexStorage2D(t,levels,gl.storage,W,H);
}
HRESULT Image::lock(UINT f,UINT l,D3DLOCKED_RECT *out,const RECT *area,DWORD flags) {
    if(!out || !valid(f,l) || depthFormat(fmt) || planes.empty())return D3DERR_INVALIDCALL;
    Plane &p=plane(f,l);
    RECT r=area?*area:rect(w(l),h(l));
    if(p.locked || !validRect(r,w(l),h(l)) || (blockBytes(fmt) && ((r.top|r.left)&3)))return D3DERR_INVALIDCALL;
    const auto stride=pitch(fmt,w(l));
    size_t offset=blockBytes(fmt)?(r.top/4)*stride+(r.left/4)*blockBytes(fmt):r.top*stride+r.left*pixelStride(fmt);
    p.host.resize(bytes(fmt,w(l),h(l))*z(l));
    if(p.gpuDirty && !(flags&D3DLOCK_DISCARD)) {
        auto hr=readback(f,l);
        if(FAILED(hr))return hr;
    }
    p.locked=true;p.readOnly=(flags&D3DLOCK_READONLY)!=0;
    out->Pitch=stride;out->pBits=p.host.data()+offset;return S_OK;
}
HRESULT Image::unlock(UINT face,UINT l) {
    if(!valid(face,l) || planes.empty() || !plane(face,l).locked)return D3DERR_INVALIDCALL;
    Plane &p=plane(face,l);
    p.locked=false;
    if(p.readOnly)return S_OK;
    p.gpuDirty=false;
    return upload(face,l);
}
static void expandPixel(D3DFORMAT fmt,const BYTE *s,BYTE *t) {
    t[3]=255;
    switch(fmt) {
    case D3DFMT_A8R8G8B8:t[3]=s[3];
    case D3DFMT_X8R8G8B8:case D3DFMT_R8G8B8:t[0]=s[2];t[1]=s[1];t[2]=s[0];return;
    case D3DFMT_X8B8G8R8:memcpy(t,s,3);return;
    case D3DFMT_A8L8:t[3]=s[1];
    case D3DFMT_L8:t[0]=t[1]=t[2]=*s;return;
    case D3DFMT_A8:t[0]=t[1]=t[2]=255;t[3]=*s;return;
    default:break;
    }
    uint16_t v;memcpy(&v,s,2);
    if(fmt==D3DFMT_A4R4G4B4) {
        t[0]=((v>>8)&15)*17;t[1]=((v>>4)&15)*17;t[2]=(v&15)*17;t[3]=(v>>12)*17;
    } else {
        bool alpha=fmt==D3DFMT_A1R5G5B5;
        t[0]=((v>>(alpha?10:11))&31)*255/31;
        t[1]=alpha?((v>>5)&31)*255/31:((v>>5)&63)*255/63;
        t[2]=(v&31)*255/31;
        if(alpha)t[3]=(v&32768)?255:0;
    }
}
HRESULT Image::upload(UINT face,UINT l) {
    if(!valid(face,l) || planes.empty())return D3DERR_INVALIDCALL;
    Plane &p=plane(face,l);
    if(!id || p.host.empty())return S_OK;
    glBindTexture(target,id);
    glPixelStorei(GL_UNPACK_ALIGNMENT,1);
    if(blockBytes(fmt)) {
        if(target==GL_TEXTURE_3D)return D3DERR_NOTAVAILABLE;
        glCompressedTexSubImage2D(side(face),l,0,0,w(l),h(l),gl.storage,p.host.size(),p.host.data());
    } else {
        std::vector<BYTE> expanded;
        const BYTE *src=p.host.data();
        if(gl.expand) {
            size_t pixels=w(l)*h(l)*z(l);
            expanded.resize(4*pixels);
            auto bpp=pixelStride(fmt);
            for(size_t i=0;i<pixels;++i)expandPixel(fmt,src+i*bpp,expanded.data()+i*4);
            src=expanded.data();
        }
        if(target==GL_TEXTURE_3D)glTexSubImage3D(target,l,0,0,0,w(l),h(l),z(l),gl.format,gl.type,src);
        else glTexSubImage2D(side(face),l,0,0,w(l),h(l),gl.format,gl.type,src);
    }
    if(!l && (usage&D3DUSAGE_AUTOGENMIPMAP))generate();
    return S_OK;
}
HRESULT Image::readback(UINT face,UINT l) {
    if(!id || target==GL_TEXTURE_3D || blockBytes(fmt))return D3DERR_INVALIDCALL;
    auto &p=plane(face,l);
    GLuint old=limit(GL_READ_FRAMEBUFFER_BINDING),frame;
    glGenFramebuffers(1,&frame);
    glBindFramebuffer(GL_READ_FRAMEBUFFER,frame);
    glFramebufferTexture2D(GL_READ_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,side(face),id,l);
    bool valid=glCheckFramebufferStatus(GL_READ_FRAMEBUFFER)==GL_FRAMEBUFFER_COMPLETE;
    if(valid && gl.storage==GL_RGBA8 && pixelStride(fmt)==4) {
        glReadPixels(0,0,w(l),h(l),GL_RGBA,GL_UNSIGNED_BYTE,p.host.data());
        if(colorBuffer(fmt))for(size_t i=0;i<p.host.size();i+=4)std::swap(p.host[i],p.host[i+2]);
    } else if(valid && (gl.type==GL_FLOAT || gl.type==GL_HALF_FLOAT)) {
        std::vector<float> buffer(w(l)*h(l)*4);
        glReadPixels(0,0,w(l),h(l),GL_RGBA,GL_FLOAT,buffer.data());
        UINT channels=gl.format==GL_RED?1:(gl.format==GL_RG?2:4);
        for(UINT i=0;i<w(l)*h(l);++i)for(UINT c=0;c<channels;++c) {
            if(gl.type==GL_FLOAT)memcpy(p.host.data()+(i*channels+c)*4,&buffer[i*4+c],4);
            else {__fp16 v=buffer[i*4+c];memcpy(p.host.data()+(i*channels+c)*2,&v,2);}
        }
    } else valid=false;
    glBindFramebuffer(GL_READ_FRAMEBUFFER,old);
    glDeleteFramebuffers(1,&frame);
    if(!valid)return D3DERR_NOTAVAILABLE;
    p.gpuDirty=false;
    return S_OK;
}
}

// CVideoTextureSource uses a subrectangle of a shared RGBA atlas. Upload
// the video only there. A full render-target clear can wipe adjacent tiles.
#include <emscripten.h>
EM_JS(int,ce_upload_video,(int id,unsigned texture,int x,int y,int w,int h,double clock,float gain),{
    const tex=GL.textures[texture];
    return +(!!tex && !!Module['cinema']?.texture(id,GLctx,tex,x,y,w,h,clock,gain));
});
bool BrowserVideoTexture(void *player,void *native,int x,int y,int w,int h,float clock,float gain) {
    auto base=static_cast<IDirect3DBaseTexture9*>(native);
    if(!base || !player || base->GetType()!=D3DRTYPE_TEXTURE)return false;
    auto &img=static_cast<ce2::Texture*>(base)->image;
    if(!img || !img->id || img->target!=GL_TEXTURE_2D || img->gl.storage!=GL_RGBA8 ||
       x<0 || y<0 || w<=0 || h<=0 || w>1024 || h>1024 ||
       unsigned(x)+unsigned(w)>img->width || unsigned(y)+unsigned(h)>img->height)return false;
    if(!ce_upload_video(int(reinterpret_cast<uintptr_t>(player)),img->id,x,y,w,h,clock,gain))return false;
    img->plane(0,0).gpuDirty=true;
    return true;
}
