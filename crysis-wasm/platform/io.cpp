// File requests complete against the browser filesystem in the requesting
// worker. Deliver the completion on that same thread at an alertable wait.
#include <deque>
#include <map>
#include <memory>
#include <mutex>
#include <chrono>
#include <condition_variable>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <emscripten/threading.h>
#include <CryModuleDefs.h>
#define eCryModule eCryM_Launcher
#include <platform.h>

namespace {
struct Event {
    std::mutex mutex;
    std::condition_variable signal;
    bool manual,set;
    Event(bool persistent,bool ready):manual(persistent),set(ready){}
};
std::mutex eventMutex;
std::map<int,std::shared_ptr<Event>> events;
int nextEvent=-2;
std::shared_ptr<Event> event(HANDLE handle) {
    std::lock_guard<std::mutex> lock(eventMutex);
    auto i=events.find(handle.Handle());
    return i==events.end()?nullptr:i->second;
}
struct Completion {
    int fd;
    LPOVERLAPPED state;
    DWORD code,count;
    LPOVERLAPPED_COMPLETION_ROUTINE fn;
};
thread_local std::deque<Completion> pending;
bool dispatch() {
    if(pending.empty()) return false;
    const auto task=pending.front();
    pending.pop_front();
    task.state->dwNumberOfBytesTransfered=task.count;
    task.state->lpCompletionRoutine=nullptr;
    task.fn(task.code,task.count,task.state);
    return true;
}
constexpr DWORD complete=0xc0,timeout=0x102,failed=0xffffffff;
}
HANDLE CreateEvent(LPSECURITY_ATTRIBUTES,BOOL manual,BOOL ready,LPCSTR) {
    std::lock_guard<std::mutex> lock(eventMutex);
    int key=nextEvent--;
    events.emplace(key,std::make_shared<Event>(manual,ready));
    return HANDLE(key);
}
BOOL SetEvent(HANDLE handle) {
    auto e=event(handle);
    if(!e)return FALSE;
    { std::lock_guard<std::mutex> guard(e->mutex);e->set=true; }
    if(e->manual)e->signal.notify_all();
    else e->signal.notify_one();
    return TRUE;
}
BOOL ResetEvent(HANDLE handle) {
    auto e=event(handle);
    if(!e)return FALSE;
    std::lock_guard<std::mutex> guard(e->mutex);
    e->set=false;
    return TRUE;
}
DWORD WaitForSingleObjectEx(HANDLE handle,DWORD ms,BOOL alertable) {
    if(alertable && dispatch())return complete;
    auto e=event(handle);
    if(!e)return failed;
    std::unique_lock<std::mutex> lock(e->mutex);
    auto ready=[&]{return e->set;};
    if(ms==INFINITE)e->signal.wait(lock,ready);
    else if(!e->signal.wait_for(lock,std::chrono::milliseconds(ms),ready))return timeout;
    if(!e->manual)e->set=false;
    return 0;
}
DWORD WaitForSingleObject(HANDLE handle,DWORD ms) {
    return WaitForSingleObjectEx(handle,ms,FALSE);
}
DWORD SleepEx(DWORD ms,BOOL alertable) {
    if(alertable && dispatch())return complete;
    return Sleep(ms);
}
BOOL CloseHandle(HANDLE handle) {
    if(handle.Handle()>=0)return close(handle.Handle())==0;
    std::lock_guard<std::mutex> lock(eventMutex);
    return events.erase(handle.Handle())!=0;
}
HANDLE CreateFile(const char *raw,DWORD access,DWORD,void*,DWORD creation,DWORD,HANDLE) {
    char path[MAX_PATH]{};
    if(!GetFilenameNoCase(raw,path,creation!=OPEN_EXISTING))return HANDLE(-1);
    int flags=(access&GENERIC_WRITE)?((access&GENERIC_READ)?O_RDWR:O_WRONLY):O_RDONLY;
    switch(creation) {
        case CREATE_NEW: flags|=O_EXCL|O_CREAT;break;
        case CREATE_ALWAYS: flags|=O_CREAT|O_TRUNC;break;
        case OPEN_EXISTING:break;
        case OPEN_ALWAYS: flags|=O_CREAT;break;
        case TRUNCATE_EXISTING: flags|=O_TRUNC;break;
        default:errno=EINVAL;return HANDLE(-1);
    }
    return HANDLE(open(path,flags,0600));
}
DWORD GetFileSize(HANDLE handle,DWORD *hi) {
    struct stat info{};
    if(fstat(handle.Handle(),&info))return INVALID_FILE_SIZE;
    if(hi)*hi=DWORD(uint64_t(info.st_size)>>32);
    return DWORD(info.st_size);
}
DWORD SetFilePointer(HANDLE file,LONG lo,PLONG hi,DWORD method) {
    int64_t offset=hi?int64_t(uint64_t(uint32_t(*hi))<<32 | uint32_t(lo)):int64_t(lo);
    off_t result=lseek(file.Handle(),offset,method);
    if(result<0)return 0xffffffff;
    if(hi)*hi=LONG(uint64_t(result)>>32);
    return DWORD(result);
}
BOOL ReadFile(HANDLE handle,LPVOID out,DWORD bytes,LPDWORD readCount,LPOVERLAPPED state) {
    ssize_t result=-1;
    do {
        if(state) {
            const uint64_t offset=(uint64_t(state->OffsetHigh)<<32)|state->Offset;
            result=pread(handle.Handle(),out,bytes,offset);
        } else result=read(handle.Handle(),out,bytes);
    } while(result<0 && errno==EINTR);
    DWORD count=result<0?0:DWORD(result);
    if(readCount)*readCount=count;
    if(state)state->dwNumberOfBytesTransfered=count;
    return result>=0;
}
BOOL ReadFileEx(HANDLE file,LPVOID out,DWORD bytes,LPOVERLAPPED state,LPOVERLAPPED_COMPLETION_ROUTINE fn) {
    if(!state || !fn){errno=EINVAL;return FALSE;}
    DWORD n=0;
    if(!ReadFile(file,out,bytes,&n,state))return FALSE;
    state->lpCompletionRoutine=fn;
    pending.push_back({file.Handle(),state,0,n,fn});
    return TRUE;
}
HRESULT GetOverlappedResult(HANDLE file,void *raw,LPDWORD count,BOOL block) {
    if(!raw || !count){errno=EINVAL;return FALSE;}
    auto state=static_cast<LPOVERLAPPED>(raw);
    for(auto it=pending.begin();it!=pending.end();++it) {
        if(it->state!=state || it->fd!=file.Handle())continue;
        if(!block){errno=EAGAIN;return FALSE;}
        const auto task=*it;
        pending.erase(it);
        *count=task.count;
        state->lpCompletionRoutine=nullptr;
        task.fn(task.code,task.count,state);
        return !task.code;
    }
    if(state->lpCompletionRoutine) {errno=EAGAIN;return FALSE;}
    *count=state->dwNumberOfBytesTransfered;
    return TRUE;
}
BOOL CancelIo(HANDLE file) {
    for(auto& task:pending) if(task.fd==file.Handle()) {
        task.code=995;
        task.count=0;
    }
    return TRUE;
}
