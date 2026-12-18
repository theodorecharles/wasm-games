#pragma once
#include <objbase.h>
using FLOAT=float;
using INT=int;
using UINT64=unsigned long long;
using HMONITOR=void*;
using HMODULE=void*;
using HINSTANCE=void*;
using HICON=void*;
using LPCVOID=const void*;
using LPCRECT=const RECT*;
using LPRECT=RECT*;
using COLORREF=DWORD;
using WORD_PTR=uintptr_t;
using D3DCOLOR=DWORD;
struct RGNDATA;
struct PALETTEENTRY { BYTE peRed,peGreen,peBlue,peFlags; };
#define HMONITOR_DECLARED 1
#define DECLARE_HANDLE(n) struct n##__ { int unused; }; typedef n##__ *n
#define CopyMemory(d,s,n) memcpy(d,s,n)
#define MoveMemory(d,s,n) memmove(d,s,n)
#define interface struct
using USHORT=unsigned short;
using SHORT=short;
using UINT32=uint32_t;
using LPBYTE=BYTE*;
struct LUID { DWORD LowPart; LONG HighPart; };
#define LF_FACESIZE 32
struct TEXTMETRICA;
struct TEXTMETRICW;
struct IStream;
struct GLYPHMETRICSFLOAT;
using LPGLYPHMETRICSFLOAT=GLYPHMETRICSFLOAT*;
using LPGUID=GUID*;
using PDWORD=DWORD*;
using UCHAR=unsigned char;
using DOUBLE=double;
#define TEXT(s) s
#include <emscripten/html5.h>

#define SEVERITY_ERROR 1
#define FACILITY_ITF 4
#define CP_ACP 0
int MultiByteToWideChar(UINT,DWORD,LPCSTR,int,LPWSTR,int);
int WideCharToMultiByte(UINT,DWORD,LPCWSTR,int,LPSTR,int,LPCSTR,BOOL*);
HRESULT StringCchPrintfW(LPWSTR,size_t,LPCWSTR,...);
HRESULT StringCchCatW(LPWSTR,size_t,LPCWSTR);

#define E_ABORT ((HRESULT)0x80004004u)
#define UNREFERENCED_PARAMETER(x) (void)(x)
struct WINDOWPLACEMENT {
    UINT length, flags, showCmd;
    POINT ptMinPosition,ptMaxPosition;
    RECT rcNormalPosition;
};
struct DEVMODEW { WORD dmSize; DWORD dmPelsWidth,dmPelsHeight; };
using DEVMODE=DEVMODEW;
HRESULT StringCchCopyA(LPSTR,size_t,LPCSTR);

#define MONITOR_DEFAULTTOPRIMARY 1
inline HMONITOR DXUTMonitorFromWindow(HWND, DWORD) {
    return reinterpret_cast<HMONITOR>(1);
}
inline BOOL GetClientRect(HWND, RECT* rect) {
    int w=0,h=0;
    if (!rect || emscripten_get_canvas_element_size("#canvas",&w,&h) != EMSCRIPTEN_RESULT_SUCCESS) return FALSE;
    *rect=RECT{0,0,w,h};
    return TRUE;
}
HRESULT StringCchCopyW(LPWSTR,size_t,LPCWSTR);
