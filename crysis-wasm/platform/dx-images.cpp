#include "graphics.hpp"

using namespace ce2;

namespace {
BYTE unorm(float v) {return BYTE(std::max(0.f,std::min(255.f,v*255+.5f)));}
bool hasColor(D3DFORMAT fmt) {
    switch(fmt) {
        case D3DFMT_A8R8G8B8:case D3DFMT_X8R8G8B8:case D3DFMT_A8B8G8R8:case D3DFMT_X8B8G8R8:
        case D3DFMT_R8G8B8:case D3DFMT_A8:case D3DFMT_L8:case D3DFMT_A8L8:
        case D3DFMT_A16B16G16R16F:case D3DFMT_G16R16F:case D3DFMT_R16F:
        case D3DFMT_A32B32G32R32F:case D3DFMT_G32R32F:case D3DFMT_R32F:return true;
        default:return false;
    }
}
D3DXVECTOR4 rgba(const BYTE* src,D3DFORMAT fmt) {
    D3DXVECTOR4 v(0,0,0,1);
    switch(fmt) {
        case D3DFMT_A8R8G8B8:v.w=src[3]/255.f;
        case D3DFMT_X8R8G8B8:case D3DFMT_R8G8B8:
            v.x=src[2]/255.f;v.y=src[1]/255.f;v.z=src[0]/255.f;break;
        case D3DFMT_A8B8G8R8:v.w=src[3]/255.f;
        case D3DFMT_X8B8G8R8:v.x=src[0]/255.f;v.y=src[1]/255.f;v.z=src[2]/255.f;break;
        case D3DFMT_A8L8:v.w=src[1]/255.f;
        case D3DFMT_L8:v.x=v.y=v.z=src[0]/255.f;break;
        case D3DFMT_A8:v.w=src[0]/255.f;v.x=v.y=v.z=1;break;
        case D3DFMT_A16B16G16R16F:case D3DFMT_G16R16F:case D3DFMT_R16F:
            for(UINT i=0;i<pixelStride(fmt)/2;i++){__fp16 h;memcpy(&h,src+2*i,2);(&v.x)[i]=h;}
            break;
        default:memcpy(&v.x,src,pixelStride(fmt));break;
    }
    return v;
}
void store(BYTE *dst,D3DFORMAT fmt,const D3DXVECTOR4& v) {
    switch(fmt) {
        case D3DFMT_A8R8G8B8:case D3DFMT_X8R8G8B8:dst[3]=fmt==D3DFMT_A8R8G8B8?unorm(v.w):255;
        case D3DFMT_R8G8B8:dst[0]=unorm(v.z);dst[1]=unorm(v.y);dst[2]=unorm(v.x);break;
        case D3DFMT_A8B8G8R8:case D3DFMT_X8B8G8R8:dst[3]=fmt==D3DFMT_A8B8G8R8?unorm(v.w):255;
            dst[0]=unorm(v.x);dst[1]=unorm(v.y);dst[2]=unorm(v.z);break;
        case D3DFMT_A8L8:dst[1]=unorm(v.w);
        case D3DFMT_L8:dst[0]=unorm(v.x*.299f+v.y*.587f+v.z*.114f);break;
        case D3DFMT_A8:dst[0]=unorm(v.w);break;
        case D3DFMT_A16B16G16R16F:case D3DFMT_G16R16F:case D3DFMT_R16F:
            D3DXFloat32To16Array(reinterpret_cast<D3DXFLOAT16*>(dst),&v.x,pixelStride(fmt)/2);break;
        default:memcpy(dst,&v.x,pixelStride(fmt));break;
    }
}
UINT dimension(UINT v){return v==D3DX_DEFAULT?256:v;}
UINT levels(UINT v){return v==D3DX_DEFAULT?0:v;}
D3DFORMAT format(D3DFORMAT f){return f==D3DFMT_UNKNOWN || DWORD(f)==D3DX_DEFAULT?D3DFMT_A8R8G8B8:f;}
}

extern "C" HRESULT D3DXCreateTexture(IDirect3DDevice9 *d,UINT w,UINT h,UINT count,DWORD usage,
    D3DFORMAT fmt,D3DPOOL pool,IDirect3DTexture9** out) {
    return d?d->CreateTexture(dimension(w),dimension(h),levels(count),usage,format(fmt),pool,out,nullptr):D3DERR_INVALIDCALL;
}
extern "C" HRESULT D3DXCreateCubeTexture(IDirect3DDevice9 *d,UINT size,UINT count,DWORD usage,
    D3DFORMAT fmt,D3DPOOL pool,IDirect3DCubeTexture9** out) {
    return d?d->CreateCubeTexture(dimension(size),levels(count),usage,format(fmt),pool,out,nullptr):D3DERR_INVALIDCALL;
}
extern "C" HRESULT D3DXCreateVolumeTexture(IDirect3DDevice9 *d,UINT w,UINT h,UINT z,UINT count,DWORD usage,
    D3DFORMAT fmt,D3DPOOL pool,IDirect3DVolumeTexture9** out) {
    return d?d->CreateVolumeTexture(dimension(w),dimension(h),dimension(z),levels(count),usage,format(fmt),pool,out,nullptr):D3DERR_INVALIDCALL;
}

extern "C" HRESULT D3DXFillTexture(IDirect3DTexture9 *texture,LPD3DXFILL2D fill,void *data) {
    if(!texture || !fill)return D3DERR_INVALIDCALL;
    for(UINT i=0;i<texture->GetLevelCount();++i) {
        D3DSURFACE_DESC desc;
        D3DLOCKED_RECT lock;
        if(FAILED(texture->GetLevelDesc(i,&desc)) || !hasColor(desc.Format))return D3DERR_NOTAVAILABLE;
        HRESULT hr=texture->LockRect(i,&lock,nullptr,0);
        if(FAILED(hr))return hr;
        D3DXVECTOR2 delta(1.f/desc.Width,1.f/desc.Height);
        for(UINT y=0;y<desc.Height;++y)for(UINT x=0;x<desc.Width;++x) {
            D3DXVECTOR4 color;
            D3DXVECTOR2 uv((x+.5f)*delta.x,(y+.5f)*delta.y);
            fill(&color,&uv,&delta,data);
            store((BYTE*)lock.pBits+y*lock.Pitch+x*pixelStride(desc.Format),desc.Format,color);
        }
        hr=texture->UnlockRect(i);
        if(FAILED(hr))return hr;
    }
    return S_OK;
}
extern "C" HRESULT D3DXLoadSurfaceFromMemory(IDirect3DSurface9 *dst,const PALETTEENTRY*,const RECT *dr,
    const void *src,D3DFORMAT sf,UINT rowBytes,const PALETTEENTRY*,const RECT *sr,DWORD filter,D3DCOLOR key) {
    D3DSURFACE_DESC d;
    if(!dst || !src || !sr || FAILED(dst->GetDesc(&d)))return D3DERR_INVALIDCALL;
    auto region=dr?*dr:rect(d.Width,d.Height);
    if(!validRect(region,d.Width,d.Height) || !validRect(*sr,UINT_MAX,UINT_MAX))return D3DERR_INVALIDCALL;
    const unsigned w=region.right-region.left,h=region.bottom-region.top;
    const unsigned sw=sr->right-sr->left,sh=sr->bottom-sr->top;
    const bool direct=sf==d.Format && !key && w==sw && h==sh;
    const unsigned block=blockBytes(sf);
    if(!rowBytes)rowBytes=pitch(sf,sr->right);
    if(!rowBytes || rowBytes<pitch(sf,sr->right))return D3DERR_INVALIDCALL;
    if(!direct && (!hasColor(sf) || !hasColor(d.Format)))return D3DERR_NOTAVAILABLE;
    if(block && ((sr->top|sr->left)&3))return D3DERR_INVALIDCALL;
    D3DLOCKED_RECT lock;
    HRESULT hr=dst->LockRect(&lock,&region,0);
    if(FAILED(hr))return hr;
    auto base=(const BYTE*)src+(block?sr->top/4:sr->top)*rowBytes+pitch(sf,sr->left);
    if(direct) {
        for(unsigned y=0;y<(block?(h+3)/4:h);++y)
            memcpy((BYTE*)lock.pBits+y*lock.Pitch,base+y*rowBytes,pitch(sf,w));
    } else {
        const auto sample=[&](int x,int y) {
            x=std::max(0,std::min(int(sw)-1,x));y=std::max(0,std::min(int(sh)-1,y));
            return rgba(base+y*rowBytes+x*pixelStride(sf),sf);
        };
        for(unsigned y=0;y<h;++y)for(unsigned x=0;x<w;++x) {
            float u=(x+.5f)*sw/w-.5f,v=(y+.5f)*sh/h-.5f;
            int a=int(floorf(u)),b=int(floorf(v));
            D3DXVECTOR4 c;
            if((filter&0xffff)<=D3DX_FILTER_POINT)c=sample(int(u+.5f),int(v+.5f));
            else {
                u-=a;v-=b;
                c=(sample(a,b)*(1-u)+sample(a+1,b)*u)*(1-v)
                  +(sample(a,b+1)*(1-u)+sample(a+1,b+1)*u)*v;
            }
            if(key && DWORD(D3DCOLOR_ARGB(unorm(c.w),unorm(c.x),unorm(c.y),unorm(c.z)))==key)c.w=0;
            store((BYTE*)lock.pBits+y*lock.Pitch+x*pixelStride(d.Format),d.Format,c);
        }
    }
    return dst->UnlockRect();
}
extern "C" HRESULT D3DXLoadSurfaceFromSurface(IDirect3DSurface9 *dst,const PALETTEENTRY* dp,const RECT *dr,
    IDirect3DSurface9 *src,const PALETTEENTRY *sp,const RECT *sr,DWORD filter,D3DCOLOR key) {
    D3DSURFACE_DESC d;
    if(!src || FAILED(src->GetDesc(&d)) || (sr && !validRect(*sr,d.Width,d.Height)))return D3DERR_INVALIDCALL;
    RECT region=sr?*sr:rect(d.Width,d.Height);
    D3DLOCKED_RECT lock;
    HRESULT hr=src->LockRect(&lock,nullptr,D3DLOCK_READONLY);
    if(FAILED(hr))return hr;
    hr=D3DXLoadSurfaceFromMemory(dst,dp,dr,lock.pBits,d.Format,lock.Pitch,sp,&region,filter,key);
    src->UnlockRect();
    return hr;
}
extern "C" HRESULT D3DXFilterTexture(IDirect3DBaseTexture9 *tex,const PALETTEENTRY *p,UINT start,DWORD filter) {
    if(!tex)return D3DERR_INVALIDCALL;
    if(start==D3DX_DEFAULT)start=0;
    if(start>=tex->GetLevelCount())return D3DERR_INVALIDCALL;
    bool cube=tex->GetType()==D3DRTYPE_CUBETEXTURE;
    if(!cube && tex->GetType()!=D3DRTYPE_TEXTURE)return D3DERR_NOTAVAILABLE;
    for(int f=0;f<(cube?6:1);f++) {
        auto surface=[&](UINT i,IDirect3DSurface9 **dest) {
            return cube?static_cast<IDirect3DCubeTexture9*>(tex)->GetCubeMapSurface(D3DCUBEMAP_FACES(f),i,dest)
                       :static_cast<IDirect3DTexture9*>(tex)->GetSurfaceLevel(i,dest);
        };
        for(UINT i=start+1;i<tex->GetLevelCount();++i) {
            IDirect3DSurface9 *a=nullptr,*b=nullptr;
            auto hr=surface(i-1,&a);
            if(SUCCEEDED(hr))hr=surface(i,&b);
            if(SUCCEEDED(hr))hr=D3DXLoadSurfaceFromSurface(b,p,nullptr,a,p,nullptr,filter,0);
            if(a)a->Release();
            if(b)b->Release();
            if(FAILED(hr))return hr;
        }
    }
    return S_OK;
}

extern "C" HRESULT D3DXSaveSurfaceToFileA(LPCSTR path,D3DXIMAGE_FILEFORMAT format,IDirect3DSurface9 *surf,
    const PALETTEENTRY*,const RECT *region) {
    D3DSURFACE_DESC d;
    if(!path || !surf || FAILED(surf->GetDesc(&d)))return E_INVALIDARG;
    const auto r=region?*region:rect(d.Width,d.Height);
    if(!validRect(r,d.Width,d.Height))return D3DERR_INVALIDCALL;
    const bool tga=format==D3DXIFF_TGA,dds=format==D3DXIFF_DDS;
    if(!hasColor(d.Format) || (!tga && !dds && format!=D3DXIFF_BMP))return D3DERR_NOTAVAILABLE;
    D3DLOCKED_RECT lock;
    auto hr=surf->LockRect(&lock,&r,D3DLOCK_READONLY);
    if(FAILED(hr))return hr;
    const uint32_t w=r.right-r.left,h=r.bottom-r.top,sz=w*h*4;
    std::vector<BYTE> dest(dds?128:tga?18:54);
    auto field=[&](int i,uint32_t a,int n=4){memcpy(&dest[i],&a,n);};
    if(dds) {
        field(0,0x20534444);field(4,124);field(8,0x100f);
        field(12,h);field(16,w);field(20,w*4);
        field(76,32);field(80,0x41);field(88,32);field(92,0xff0000);
        field(96,0xff00);field(100,0xff);field(104,0xff000000);field(108,0x1000);
    } else if(tga) {
        field(2,2,1);field(12,w,2);field(14,h,2);field(16,32,1);field(17,0x28,1);
    } else {
        field(0,0x4d42,2);field(2,54+sz);field(10,54);field(14,40);
        field(18,w);field(22,0u-h);field(26,1,2);field(28,32,2);field(34,sz);
    }
    const size_t header=dest.size();
    dest.resize(header+sz);
    for(UINT y=0;y<h;y++)for(UINT x=0;x<w;x++)
        store(dest.data()+header+4*(y*w+x),D3DFMT_A8R8G8B8,
            rgba((const BYTE*)lock.pBits+lock.Pitch*y+x*pixelStride(d.Format),d.Format));
    surf->UnlockRect();
    FILE *file=fopen(path,"wb");
    if(!file)return E_FAIL;
    bool good=fwrite(dest.data(),dest.size(),1,file)==1;
    return !fclose(file) && good ? S_OK:E_FAIL;
}
extern "C" HRESULT D3DXSaveTextureToFileA(LPCSTR path,D3DXIMAGE_FILEFORMAT format,
    IDirect3DBaseTexture9 *tex,const PALETTEENTRY *palette) {
    if(!tex || tex->GetType()!=D3DRTYPE_TEXTURE)return D3DERR_NOTAVAILABLE;
    IDirect3DSurface9 *source=nullptr;
    auto hr=static_cast<IDirect3DTexture9*>(tex)->GetSurfaceLevel(0,&source);
    if(FAILED(hr))return hr;
    hr=D3DXSaveSurfaceToFileA(path,format,source,palette,nullptr);
    source->Release();
    return hr;
}
