#include "dx-program.hpp"
namespace ce2 {
static unsigned presented=0;
static unsigned drawn=0;
extern "C" EMSCRIPTEN_KEEPALIVE unsigned ce_presents(){return presented;}
extern "C" EMSCRIPTEN_KEEPALIVE unsigned ce_draws(){return drawn;}

class Device final:public IDirect3DDevice9Base {
    Ref<Adapter> owner;
    D3DDEVICE_CREATION_PARAMETERS creation;
    D3DPRESENT_PARAMETERS mode{};
    D3DVIEWPORT9 view{};
    bool scene=false;
public:
    Device(Adapter *a,HWND hwnd,DWORD flags):creation{0,D3DDEVTYPE_HAL,hwnd,flags}{owner.reset(a);}
    #include "dx-targets.inl"
    #include "dx-program.inl"
    #include "dx-state.inl"
    #include "dx-draw.inl"
    ~Device() override {
        glDeleteFramebuffers(1,&frame);glDeleteFramebuffers(1,&readFrame);
        glDeleteFramebuffers(1,&writeFrame);glDeleteFramebuffers(1,&depthFrame);
    }
    HRESULT TestCooperativeLevel() override {
        return emscripten_is_webgl_context_lost(owner->context)?D3DERR_DEVICELOST:S_OK;
    }
    // Browsers expose no physical VRAM query. Use the engine texture pool budget.
    UINT GetAvailableTextureMem() override {return 512u<<20;}
    HRESULT GetDirect3D(IDirect3D9 **out) override {
        if(!out)return E_INVALIDARG;owner->AddRef();*out=owner.get();return S_OK;
    }
    HRESULT GetDeviceCaps(D3DCAPS9 *p) override {return owner->GetDeviceCaps(0,D3DDEVTYPE_HAL,p);}
    HRESULT GetDisplayMode(UINT chain,D3DDISPLAYMODE *out) override {return owner->GetAdapterDisplayMode(chain,out);}
    HRESULT GetCreationParameters(D3DDEVICE_CREATION_PARAMETERS *out) override {
        if(!out)return E_INVALIDARG;*out=creation;return S_OK;
    }
    UINT GetNumberOfSwapChains() override {return 1;}
    HRESULT Reset(D3DPRESENT_PARAMETERS *params) override {
        if(!params || !params->Windowed || params->MultiSampleType!=D3DMULTISAMPLE_NONE)return D3DERR_NOTAVAILABLE;
        if(params->BackBufferFormat==D3DFMT_UNKNOWN)params->BackBufferFormat=D3DFMT_X8R8G8B8;
        if(!colorBuffer(params->BackBufferFormat))return D3DERR_NOTAVAILABLE;
        if(!params->BackBufferWidth)params->BackBufferWidth=Width;
        if(!params->BackBufferHeight)params->BackBufferHeight=Height;
        if(emscripten_set_canvas_element_size("#canvas",params->BackBufferWidth,params->BackBufferHeight)!=EMSCRIPTEN_RESULT_SUCCESS)
            return D3DERR_INVALIDCALL;
        mode=*params;
        setupState();
        if(FAILED(resetTargets()))return D3DERR_NOTAVAILABLE;
        D3DVIEWPORT9 vp={0,0,mode.BackBufferWidth,mode.BackBufferHeight,0.f,1.f};
        return SetViewport(&vp);
    }
    HRESULT SetViewport(const D3DVIEWPORT9 *v) override {
        if(!v || !v->Width || !v->Height)return D3DERR_INVALIDCALL;
        view=*v;
        glViewport(v->X,v->Y,v->Width,v->Height);
        glDepthRangef(v->MinZ,v->MaxZ);
        return S_OK;
    }
    HRESULT GetViewport(D3DVIEWPORT9 *out) override {
        if(!out)return E_INVALIDARG;*out=view;return S_OK;
    }
    HRESULT BeginScene() override {if(scene)return D3DERR_INVALIDCALL;scene=true;return S_OK;}
    HRESULT EndScene() override {if(!scene)return D3DERR_INVALIDCALL;scene=false;return S_OK;}
    HRESULT Present(const RECT *src,const RECT *dst,HWND,const RGNDATA *dirty) override {
        if(src || dst || dirty)return unsupported("Present subregion");
        if(FAILED(TestCooperativeLevel()))return D3DERR_DEVICELOST;
        blitBack();glFlush();++presented;return S_OK;
    }
};
HRESULT Adapter::CreateDevice(UINT n,D3DDEVTYPE type,HWND hwnd,DWORD flags,
                              D3DPRESENT_PARAMETERS *params,IDirect3DDevice9 **out) {
    if(!out || !adapter(n,type))return D3DERR_INVALIDCALL;
    *out=nullptr;
    std::unique_ptr<Device> d(new Device(this,hwnd,flags));
    auto hr=d->Reset(params);
    fprintf(stderr,"DX9 device %ux%u windowed %d format %d result %08x\n",params->BackBufferWidth,
        params->BackBufferHeight,int(params->Windowed),int(params->BackBufferFormat),unsigned(hr));
    if(SUCCEEDED(hr)){
        int w=0,h=0;
        if(emscripten_webgl_get_drawing_buffer_size(context,&w,&h)==EMSCRIPTEN_RESULT_SUCCESS)
            fprintf(stderr,"WebGL drawing buffer %dx%d\n",w,h);
        *out=d.release();
    }
    return hr;
}
}
