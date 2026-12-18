#include "graphics.hpp"
HRESULT StringCchCopyA(LPSTR out,size_t size,LPCSTR src) {
    if(!src || !out || !size)return E_INVALIDARG;
    size_t n=strlen(src);
    memmove(out,src,std::min(size-1,n));
    out[std::min(size-1,n)]=0;
    return n<size?S_OK:E_FAIL;
}
HRESULT StringCchCopyW(LPWSTR out,size_t size,LPCWSTR src) {
    if(!src || !out || !size)return E_INVALIDARG;
    size_t n=wcslen(src);
    wmemmove(out,src,std::min(size-1,n));
    out[std::min(size-1,n)]=0;
    return n<size?S_OK:E_FAIL;
}
HRESULT StringCchCatW(LPWSTR out,size_t size,LPCWSTR src) {
    size_t n=out?wcsnlen(out,size):size;
    return n<size ? StringCchCopyW(out+n,size-n,src) : E_INVALIDARG;
}
HRESULT StringCchPrintfW(LPWSTR out,size_t cap,LPCWSTR fmt,...) {
    if(!cap || !out || !fmt)return E_INVALIDARG;
    va_list args;
    va_start(args,fmt);
    int n=vswprintf(out,cap,fmt,args);
    va_end(args);
    out[cap-1]=0;
    return n>=0 && size_t(n)<cap?S_OK:E_FAIL;
}
int MultiByteToWideChar(UINT,DWORD,LPCSTR src,int count,LPWSTR out,int cap) {
    if(!src || count< -1 || !count || cap<0)return 0;
    const size_t length=count<0?strlen(src)+1:size_t(count);
    int used=0;
    mbstate_t state{};
    for(size_t i=0;i<length;) {
        wchar_t wc;
        auto n=mbrtowc(&wc,src+i,length-i,&state);
        if(n==size_t(-1) || n==size_t(-2)) { wc=(unsigned char)src[i];n=1;state={}; }
        if(cap) { if(!out || used==cap)return 0;out[used]=wc; }
        ++used;
        i+=n?n:1;
    }
    return used;
}
extern "C" const char *DXGetErrorString9A(HRESULT h) {
    switch(h) {
    case D3D_OK:return "D3D_OK";
    case D3DERR_NOTAVAILABLE:return "D3DERR_NOTAVAILABLE";
    case D3DERR_INVALIDCALL:return "D3DERR_INVALIDCALL";
    case D3DERR_DEVICELOST:return "D3DERR_DEVICELOST";
    case D3DERR_OUTOFVIDEOMEMORY:return "D3DERR_OUTOFVIDEOMEMORY";
    case E_OUTOFMEMORY:return "E_OUTOFMEMORY";
    default: {
        static thread_local char detail[32];
        snprintf(detail,sizeof(detail),"HRESULT 0x%08x",unsigned(h));
        return detail;
    }
    }
}
extern "C" D3DXFLOAT16* D3DXFloat32To16Array(D3DXFLOAT16 *out,const FLOAT *in,UINT count) {
    if(!out || !in)return nullptr;
    for(UINT i=0;i<count;++i) {
        __fp16 x=in[i];
        memcpy(out+i,&x,2);
    }
    return out;
}
