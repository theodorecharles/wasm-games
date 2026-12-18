// The retail Linux projects reference WinBase.cpp, absent from this SDK.
// Provide the subset reached by the static single-player application.
#include <algorithm>
#include <atomic>
#include <cerrno>
#include <ctime>
#include <cstring>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cwchar>
#include <limits>
#include <memory>
#include <string>
#include <vector>
#include <strings.h>
#include <pthread.h>
#include <emscripten/emscripten.h>
#include <emscripten/threading.h>
#include <CryModuleDefs.h>
#define eCryModule eCryM_Launcher
#include <platform.h>
#include <ISerialize.h>

const uint16 SNetObjectID::InvalidId;
static unsigned char pressed[256];
extern "C" EMSCRIPTEN_KEEPALIVE void ce_key(unsigned vk, int down) {
    if (vk >= sizeof(pressed)) return;
    if (down) pressed[vk] |= 0x81;
    else pressed[vk] &= 1;
}
short CryGetAsyncKeyState(int vk) {
    if (unsigned(vk) >= sizeof(pressed)) return 0;
    const auto state=pressed[vk];
    pressed[vk] &= 0x80;
    return short(((state&0x80)<<8)|(state&1));
}
void CrySleep(unsigned ms) { Sleep(ms); }
int CryMessageBox(const char *text, const char *title, unsigned flags) {
    fprintf(stderr,"%s: %s\n",title?title:"CryEngine",text?text:"");
    // A browser worker cannot display a synchronous modal dialog.
    // Acknowledge informational messages and decline destructive prompts.
    switch(flags & 15) { case 0:return 1; case 4:return 7; default:return 2; }
}
void *CryCreateCriticalSection() {
    auto *lock=new pthread_mutex_t;
    pthread_mutexattr_t attrs;
    pthread_mutexattr_init(&attrs);
    pthread_mutexattr_settype(&attrs,PTHREAD_MUTEX_RECURSIVE);
    int r=pthread_mutex_init(lock,&attrs);
    pthread_mutexattr_destroy(&attrs);
    if (r) { delete lock;return nullptr; }
    return lock;
}
void CryEnterCriticalSection(void *lock) { pthread_mutex_lock((pthread_mutex_t*)lock); }
bool CryTryCriticalSection(void *lock) { return !pthread_mutex_trylock((pthread_mutex_t*)lock); }
void CryLeaveCriticalSection(void *lock) { pthread_mutex_unlock((pthread_mutex_t*)lock); }
void CryDeleteCriticalSection(void *lock) {
    if (lock) { pthread_mutex_destroy((pthread_mutex_t*)lock);delete (pthread_mutex_t*)lock; }
}
long CryInterlockedIncrement(volatile int *p) { return __atomic_add_fetch(p,1,__ATOMIC_SEQ_CST); }
long CryInterlockedDecrement(volatile int *p) { return __atomic_sub_fetch(p,1,__ATOMIC_SEQ_CST); }
long CryInterlockedExchangeAdd(volatile long *p,long v) { return __atomic_fetch_add(p,v,__ATOMIC_SEQ_CST); }
long CryInterlockedCompareExchange(volatile long *p,long next,long expected) {
    __atomic_compare_exchange_n(p,&expected,next,false,__ATOMIC_SEQ_CST,__ATOMIC_SEQ_CST);
    return expected;
}
void *CryInterlockedCompareExchangePointer(void *volatile *p,void *next,void *expected) {
    __atomic_compare_exchange_n(p,&expected,next,false,__ATOMIC_SEQ_CST,__ATOMIC_SEQ_CST);
    return expected;
}
int strcmpi(const char *a,const char *b) { return strcasecmp(a,b); }
int memicmp(const char *a,const char *b,DWORD n) {
    for(DWORD i=0;i<n;i++) {
        int d=tolower((unsigned char)a[i])-tolower((unsigned char)b[i]);
        if(d) return d;
    }
    return 0;
}
char *_ui64toa(unsigned long long value,char *dest,int base) {
    if(!dest || base<2 || base>36) { errno=EINVAL;return nullptr; }
    char *end=dest;
    do { *end++="0123456789abcdefghijklmnopqrstuvwxyz"[value%base]; value/=base; } while(value);
    std::reverse(dest,end);
    *end=0;
    return dest;
}
char *ltoa(long value,char *dest,int base) {
    if(value<0 && base==10 && dest) {
        *dest='-';
        _ui64toa(0ul-static_cast<unsigned long>(value),dest+1,base);
        return dest;
    }
    return _ui64toa(static_cast<unsigned long>(value),dest,base);
}
static char *localStamp(char *out,const char *format) {
    time_t now=time(nullptr);
    tm val{};
    if(!localtime_r(&now,&val) || !strftime(out,9,format,&val))return nullptr;
    return out;
}
char *_strtime(char *out) { return localStamp(out,"%H:%M:%S"); }
char *_strdate(char *out) { return localStamp(out,"%m/%d/%y"); }
BOOL SystemTimeToFileTime(const SYSTEMTIME *s,LPFILETIME ft) {
    if(!s || !ft || s->wYear<1601 || s->wMonth<1 || s->wMonth>12 ||
       s->wDay<1 || s->wDay>31 || s->wHour>23 || s->wMinute>59 ||
       s->wSecond>59 || s->wMilliseconds>999) return FALSE;
    tm time{};
    time.tm_year=s->wYear-1900;
    time.tm_mon=s->wMonth-1;
    time.tm_mday=s->wDay;
    time.tm_hour=s->wHour;
    time.tm_min=s->wMinute;
    time.tm_sec=s->wSecond;
    const auto seconds=timegm(&time);
    if(time.tm_mday!=s->wDay) return FALSE;
    uint64_t ticks=(seconds+11644473600LL)*10000000ULL+s->wMilliseconds*10000ULL;
    ft->dwLowDateTime=DWORD(ticks);
    ft->dwHighDateTime=DWORD(ticks>>32);
    return TRUE;
}
