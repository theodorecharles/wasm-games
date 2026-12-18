#pragma once
// Source-level COM declarations for compiling the bundled DX9 SDK with clang.
// All device implementations and callers must use the same wasm32 ABI.
#include <stdint.h>
#include <string.h>
#define PURE =0
#define THIS
#define THIS_
#define STDMETHODCALLTYPE
#define STDAPICALLTYPE
#define STDAPI extern "C" HRESULT
#define STDAPI_(type) extern "C" type
#define STDMETHOD(method) virtual HRESULT method
#define STDMETHOD_(type,method) virtual type method
#define DECLARE_INTERFACE_(name,parent) struct name : public parent
#define DECLARE_INTERFACE(name) struct name
#define STDMETHODIMP HRESULT
#define STDMETHODIMP_(type) type
#define CONST const
#define EXTERN_C extern "C"
#define DEFINE_GUID(name,a,b,c,...) static constexpr GUID name = {a,b,c,{__VA_ARGS__}}
struct GUID { uint32_t Data1; uint16_t Data2,Data3; uint8_t Data4[8]; };
static_assert(sizeof(GUID)==16,"GUID ABI");
using IID=GUID;
using REFIID=const GUID&;
using REFGUID=const GUID&;
inline bool operator==(REFGUID a,REFGUID b){return !memcmp(&a,&b,sizeof(GUID));}
inline bool operator!=(REFGUID a,REFGUID b){return !(a==b);}
struct IUnknown {
    virtual HRESULT QueryInterface(REFIID,void**)=0;
    virtual ULONG AddRef()=0;
    virtual ULONG Release()=0;
};
using LPUNKNOWN = IUnknown*;
#define FAILED(h) ((HRESULT)(h)<0)
#define SUCCEEDED(h) ((HRESULT)(h)>=0)
#define MAKE_HRESULT(s,f,c) ((HRESULT)(((uint32_t)(s)<<31)|((uint32_t)(f)<<16)|((uint32_t)(c))))
#define MAKE_SCODE(s,f,c) MAKE_HRESULT(s,f,c)
#define S_OK ((HRESULT)0)
#define S_FALSE ((HRESULT)1)
#define E_FAIL ((HRESULT)0x80004005u)
#define E_INVALIDARG ((HRESULT)0x80070057u)
#define E_NOTIMPL ((HRESULT)0x80004001u)
#define E_NOINTERFACE ((HRESULT)0x80004002u)
#define E_OUTOFMEMORY ((HRESULT)0x8007000eu)
