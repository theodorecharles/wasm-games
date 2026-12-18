#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <cstdint>
#include <cwchar>
#include "locale.hpp"
#include <CryModuleDefs.h>
#define eCryModule eCryM_Launcher
#define _LAUNCHER
#include <platform.h>
#include <ISystem.h>
#include <platform_impl.h>
#include <emscripten.h>
static unsigned completed=0,code=0,nbytes=0;
static void done(DWORD err,DWORD n,LPOVERLAPPED) { ++completed;code=err;nbytes=n; }
#define CHECK(expr) do { if(!(expr)) { fprintf(stderr,"failed line %d: %s (errno %d)\n",__LINE__,#expr,errno); return 1; } } while(false)
int main(int argc,char **argv) {
    CHECK(argc==2);
    CHECK(ce2::enableUtf8Text());
    CHECK(!strcmp(std::localeconv()->decimal_point,"."));
    wchar_t text[64]={};
    const char *dialogue=u8"let’s · won’t · ‘em · “ready” … café";
    const wchar_t *expectedText=L"let’s · won’t · ‘em · “ready” … café";
    CHECK(std::mbstowcs(text,dialogue,strlen(dialogue))==std::wcslen(expectedText));
    CHECK(!std::wcscmp(text,expectedText));
    CHECK(text[3]==0x2019);
    puts("PASS UTF-8 subtitles, punctuation, accents and decimal separator");
    EM_ASM({
        FS.mkdir('/crysis');
        FS.mkdir('/crysis/Game');
        FS.mount(NODEFS,{root:UTF8ToString($0)},'/crysis/Game');
        FS.chdir('/crysis');
    },argv[1]);
    char actual[256]{};
    CHECK(GetFilenameNoCase("game\\sHAdercache.pak",actual,false));
    CHECK(!strcmp(actual,"Game/ShaderCache.pak"));
    __finddata64_t info;
    auto scan=_findfirst64("GAME\\*.PAK",&info);
    CHECK(scan!=-1);
    unsigned count=0;
    do { CHECK(info.size>0);++count; } while(!_findnext64(scan,&info));
    auto expected=EM_ASM_INT({
        return FS.readdir('/crysis/Game').filter(name=>name.toLowerCase().endsWith('.pak')).length;
    });
    CHECK(_findclose(scan)==0 && count>0 && count==expected);
    HANDLE h=CreateFile("game/shadercache.pak",GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,0,HANDLE());
    CHECK(h.Handle()>=0);
    DWORD size=GetFileSize(h,nullptr);
    CHECK(size>100000000 && size<500000000);
    unsigned char header[4]={},tail[4]={};
    DWORD n=0;
    CHECK(ReadFile(h,header,4,&n,nullptr) && n==4 && !memcmp(header,"PK\x03\x04",4));
    OVERLAPPED state{};
    state.Offset=size-22;
    CHECK(ReadFileEx(h,tail,4,&state,done));
    CHECK(!completed);
    CHECK(SleepEx(0,TRUE)==0xc0 && completed==1 && !code && nbytes==4);
    CHECK(!memcmp(tail,"PK\x05\x06",4));
    CHECK(SetFilePointer(h,0,nullptr,FILE_CURRENT)==4);
    CHECK(ReadFileEx(h,tail,4,&state,done));
    CHECK(CancelIo(h) && SleepEx(0,TRUE)==0xc0 && completed==2 && code==995);
    CHECK(CloseHandle(h));
    HANDLE e=CreateEvent(nullptr,FALSE,FALSE,nullptr);
    CHECK(WaitForSingleObject(e,0)==0x102);
    CHECK(SetEvent(e) && WaitForSingleObject(e,0)==0);
    CHECK(WaitForSingleObject(e,0)==0x102);
    CHECK(CloseHandle(e));
    auto lock=CryCreateCriticalSection();
    CHECK(lock);
    CryEnterCriticalSection(lock);
    CHECK(CryTryCriticalSection(lock));
    CryLeaveCriticalSection(lock);
    CryLeaveCriticalSection(lock);
    CryDeleteCriticalSection(lock);
    printf("Read %u root packages, %lu-byte ShaderCache.pak, ZIP header and end record, callbacks and synchronization OK\n",count,size);
}
