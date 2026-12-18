// Map CE2's case-insensitive PC file conventions onto Emscripten's filesystem.
#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <cctype>
#include <string>
#include <sys/stat.h>
#include <dirent.h>
#include <fcntl.h>
#include <unistd.h>
#include <fnmatch.h>
#include <CryModuleDefs.h>
#define eCryModule eCryM_Launcher
#include <platform.h>

const char *fopenwrapper_basedir="/crysis";
namespace {
std::string normalized(const char *raw) {
    std::string s=raw?raw:"";
    std::replace(s.begin(),s.end(),'\\','/');
    if(s.size()>1 && s[1]==':') s.erase(0,2);
    std::string out;
    if(s.size() && s[0]=='/') out="/";
    for(size_t i=0;i<s.size();) {
        size_t end=s.find('/',i);
        std::string part=s.substr(i,end-i);
        if(!part.empty() && part!=".") {
            if(!out.empty() && out.back()!='/')out+='/';
            out+=part;
        }
        if(end==std::string::npos)break;
        i=end+1;
    }
    if(!out.empty() && s.back()=='/' && out.back()!='/')out+='/';
    return out;
}
std::string lookup(const char *raw) {
    const auto s=normalized(raw);
    if(s.empty() || !access(s.c_str(),F_OK)) return s;
    std::string result=(s[0]=='/')?"/":"";
    for(size_t i=result.size();i<s.size();) {
        const auto j=s.find('/',i);
        auto part=s.substr(i,j-i);
        if(!part.empty() && access((result+part).c_str(),F_OK)) {
            DIR *d=opendir(result.empty()?".":result.c_str());
            if(d) {
                while(auto *f=readdir(d))if(!strcasecmp(f->d_name,part.c_str())) {
                    part=f->d_name;
                    break;
                }
                closedir(d);
            }
        }
        result+=part;
        if(j==std::string::npos)break;
        result+='/';
        i=j+1;
    }
    return result;
}
void put(char *out,const std::string& s,size_t n) {
    if(!out || !n)return;
    if(s.size()>=n) { out[0]=0;errno=ENAMETOOLONG;return; }
    memcpy(out,s.c_str(),s.size()+1);
}
std::string lower(std::string text) {
    for(auto& c:text)c=tolower((unsigned char)c);
    return text;
}
DWORD attributes(const struct stat& st) {
    DWORD result=S_ISDIR(st.st_mode)?_A_SUBDIR:0;
    if(!(st.st_mode&S_IWUSR))result|=FILE_ATTRIBUTE_READONLY;
    return result?result:FILE_ATTRIBUTE_NORMAL;
}
}
const bool GetFilenameNoCase(const char *file,char *out,const bool create) {
    if(!out || !file) return false;
    auto path=lookup(file);
    put(out,path,MAX_PATH);
    return *out && (create || !access(out,F_OK));
}
void replaceDoublePathFilename(char *raw) {
    if(raw)put(raw,normalized(raw),strlen(raw)+1);
}
const int comparePathNames(const char *a,const char *b,unsigned n) {
    auto component=[](unsigned char c){return c=='\\' ? int('/') : tolower(c);};
    for(unsigned i=0;i<n;++i) {
        int v=component(a[i])-component(b[i]);
        if(v || !a[i])return v;
    }
    return 0;
}
void _splitpath(const char *path,char *drv,char *dir,char *file,char *ext) {
    std::string s=path?path:"";
    size_t begin=s.size()>1 && s[1]==':'?2:0;
    size_t split=s.find_last_of("/\\");
    split=split==std::string::npos?begin:split+1;
    size_t dot=s.find_last_of('.');
    if(dot==std::string::npos || dot<=split) dot=s.size();
    put(drv,s.substr(0,begin),_MAX_DRIVE);
    put(dir,s.substr(begin,split-begin),_MAX_DIR);
    put(file,s.substr(split,dot-split),_MAX_FNAME);
    put(ext,s.substr(dot),_MAX_EXT);
}
void _makepath(char *dest,const char *drive,const char *dir,const char *file,const char *ext) {
    std::string s=drive?drive:"";
    if(!s.empty() && s.back()!=':')s+=':';
    if(dir && *dir) {
        s+=dir;
        if(s.back()!='/' && s.back()!='\\')s+='/';
    }
    if(file)s+=file;
    if(ext && *ext) {
        if(*ext!='.')s+='.';
        s+=ext;
    }
    put(dest,s,MAX_PATH);
}
int CryCreateDirectory(const char *path,void *) {
    return mkdir(lookup(path).c_str(),0700)==0;
}
int CryGetCurrentDirectory(unsigned size,char *out) {
    char cwd[4096];
    if(!getcwd(cwd,sizeof(cwd)))return 0;
    size_t len=strlen(cwd);
    if(!out || len>=size)return len+1;
    memcpy(out,cwd,len+1);
    return len;
}
DWORD GetFileAttributes(LPCSTR path) {
    struct stat st{};
    if(stat(lookup(path).c_str(),&st))return INVALID_FILE_ATTRIBUTES;
    return attributes(st);
}
unsigned CryGetFileAttributes(const char *path) { return GetFileAttributes(path); }
BOOL SetFileAttributes(LPCSTR raw,DWORD attr) {
    std::string path=lookup(raw);
    struct stat st{};
    if(stat(path.c_str(),&st))return FALSE;
    auto mode=st.st_mode;
    mode=(attr&FILE_ATTRIBUTE_READONLY) ? mode&~0222u : mode|S_IWUSR;
    return !chmod(path.c_str(),mode);
}
bool CrySetFileAttributes(const char *path,uint32 attr) { return SetFileAttributes(path,attr); }
BOOL RemoveDirectory(LPCSTR path) { return !rmdir(lookup(path).c_str()); }
BOOL DeleteFile(LPCSTR path) { return !unlink(lookup(path).c_str()); }
BOOL MoveFile(LPCSTR from,LPCSTR to) {
    const auto dest=lookup(to);
    if(!access(dest.c_str(),F_OK)){errno=EEXIST;return FALSE;}
    return !rename(lookup(from).c_str(),dest.c_str());
}
const uint64 GetFileModifTime(FILE *f) {
    struct stat st{};
    if(!f || fstat(fileno(f),&st))return 0;
    return (st.st_mtime+11644473600LL)*10000000ULL+st.st_mtim.tv_nsec/100;
}
__finddata64_t::~__finddata64_t() {
    if(m_Dir)closedir(m_Dir);
}
void __finddata64_t::CopyFoundData(const char *file) {
    struct stat st{};
    std::string path=std::string(m_DirectoryName)+"/"+file;
    if(stat(path.c_str(),&st)) { name[0]=0;return; }
    put(name,file,sizeof(name));
    attrib=attributes(st);
    time_create=st.st_ctime;
    time_access=st.st_atime;
    time_write=st.st_mtime;
    size=st.st_size;
}
intptr_t _findfirst64(const char *spec,__finddata64_t *data) {
    if(!spec || !data)return -1;
    std::string s=normalized(spec);
    auto slash=s.rfind('/');
    auto dir=slash==std::string::npos?std::string("."):lookup(s.substr(0,slash+1).c_str());
    auto pattern=lower(s.substr(slash+1));
    if(pattern=="*.*")pattern="*";
    if(dir.size()>=sizeof(data->m_DirectoryName))return -1;
    strncpy(data->m_DirectoryName,dir.c_str(),sizeof(data->m_DirectoryName));
    data->m_LastIndex=-1;
    data->m_Entries.clear();
    auto *d=opendir(dir.c_str());
    if(!d)return -1;
    while(auto *e=readdir(d)) {
        if(!strcmp(e->d_name,".") || !strcmp(e->d_name,".."))continue;
        if(fnmatch(pattern.c_str(),lower(e->d_name).c_str(),0)==0)
            data->m_Entries.emplace_back(e->d_name);
    }
    closedir(d);
    std::sort(data->m_Entries.begin(),data->m_Entries.end());
    // Search results belong to the caller's find data and survive a copy.
    return _findnext64(1,data)==0?1:-1;
}
int _findnext64(intptr_t handle,__finddata64_t *data) {
    if(handle<0 || !data)return -1;
    while(size_t(++data->m_LastIndex)<data->m_Entries.size()) {
        data->CopyFoundData(data->m_Entries[data->m_LastIndex].c_str());
        if(*data->name)return 0;
    }
    errno=ENOENT;
    return -1;
}
int _findclose(intptr_t handle) { return handle<0?-1:0; }
