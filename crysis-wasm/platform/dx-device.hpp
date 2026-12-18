#pragma once
#include "com.hpp"
#include "display.hpp"

namespace ce2 {
void rasterState(unsigned,unsigned,unsigned,unsigned);
inline bool colorBuffer(D3DFORMAT f) {return f==D3DFMT_A8R8G8B8 || f==D3DFMT_X8R8G8B8;}
inline bool depthFormat(D3DFORMAT f) {return f==D3DFMT_D24S8 || f==D3DFMT_D24X8 || f==D3DFMT_D16;}
inline bool adapter(UINT n,D3DDEVTYPE type){return !n && type==D3DDEVTYPE_HAL;}
inline GLint limit(GLenum type) {GLint value=0;glGetIntegerv(type,&value);return value;}
struct Adapter final:IDirect3D9Base {
    EMSCRIPTEN_WEBGL_CONTEXT_HANDLE context=0;
    MOJOSHADER_glContext *translator=nullptr;
    bool s3tc=false,floatRT=false,floatLinear=false;
    bool init();
    ~Adapter() override;
    UINT GetAdapterCount() override {return 1;}
    HRESULT GetAdapterIdentifier(UINT,DWORD,D3DADAPTER_IDENTIFIER9*) override;
    UINT GetAdapterModeCount(UINT n,D3DFORMAT fmt) override {return !n && fmt==D3DFMT_X8R8G8B8;}
    HRESULT EnumAdapterModes(UINT n,D3DFORMAT fmt,UINT i,D3DDISPLAYMODE *m) override {
        if(!m || i>=GetAdapterModeCount(n,fmt))return D3DERR_INVALIDCALL;
        *m={Width,Height,60,fmt};return S_OK;
    }
    HRESULT GetAdapterDisplayMode(UINT n,D3DDISPLAYMODE *m) override {
        return EnumAdapterModes(n,D3DFMT_X8R8G8B8,0,m);
    }
    HRESULT CheckDeviceType(UINT n,D3DDEVTYPE t,D3DFORMAT fmt,D3DFORMAT back,BOOL windowed) override {
        return adapter(n,t) && windowed && colorBuffer(fmt) &&
            (colorBuffer(back) || back==D3DFMT_UNKNOWN)?S_OK:D3DERR_NOTAVAILABLE;
    }
    HRESULT CheckDeviceFormat(UINT,D3DDEVTYPE,D3DFORMAT,DWORD,D3DRESOURCETYPE,D3DFORMAT) override;
    HRESULT CheckDeviceMultiSampleType(UINT n,D3DDEVTYPE t,D3DFORMAT,BOOL,D3DMULTISAMPLE_TYPE ms,DWORD *levels) override {
        if(levels)*levels=ms==D3DMULTISAMPLE_NONE;
        return adapter(n,t) && ms==D3DMULTISAMPLE_NONE?S_OK:D3DERR_NOTAVAILABLE;
    }
    HRESULT CheckDepthStencilMatch(UINT n,D3DDEVTYPE t,D3DFORMAT,D3DFORMAT color,D3DFORMAT depth) override {
        return adapter(n,t) && colorBuffer(color) && depthFormat(depth)?S_OK:D3DERR_NOTAVAILABLE;
    }
    HRESULT CheckDeviceFormatConversion(UINT n,D3DDEVTYPE t,D3DFORMAT a,D3DFORMAT b) override {
        return adapter(n,t) && colorBuffer(a) && colorBuffer(b)?S_OK:D3DERR_NOTAVAILABLE;
    }
    HRESULT GetDeviceCaps(UINT,D3DDEVTYPE,D3DCAPS9*) override;
    HMONITOR GetAdapterMonitor(UINT n) override {return (HMONITOR)(uintptr_t)(n?0:1);}
    HRESULT CreateDevice(UINT,D3DDEVTYPE,HWND,DWORD,D3DPRESENT_PARAMETERS*,IDirect3DDevice9**) override;
};
}
