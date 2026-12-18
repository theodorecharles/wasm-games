// The supplied game exposes Localize_001 without its implementation.
// Read Source language tables from the mounted file system. PC resources
// use UTF-16LE, while WASM wchar_t stores a full Unicode scalar.
#include "localize/ilocalize.h"

namespace {
using Index=LocalizeStringIndex_t;
using std::string;
using std::wstring;

string narrow(const wchar_t *text) {
    if(!text || !*text) return {};
    std::vector<char> out(wcslen(text)*4+1);
    if(V_UnicodeToUTF8(text,out.data(),out.size())<0) return {};
    return out.data();
}
wstring wide(const char *text) {
    if(!text || !*text) return {};
    std::vector<wchar_t> out(strlen(text)+1);
    if(V_UTF8ToUnicode(text,out.data(),out.size()*sizeof(wchar_t))<0) return {};
    return out.data();
}
bool decodeLanguage(const std::vector<unsigned char> &src,string &result) {
    const size_t n=src.size();
    if(n<2) return false;
    if(src[0]!=0xff || src[1]!=0xfe) {
        size_t skip=n>=3 && src[0]==0xef && src[1]==0xbb && src[2]==0xbf?3:0;
        result.assign(reinterpret_cast<const char *>(src.data()+skip),n-skip);
        return true;
    }
    if(n&1) return false;
    wstring decoded;
    decoded.reserve(n/2);
    const auto unit=[&](size_t i){return unsigned(src[i])|(unsigned(src[i+1])<<8);};
    for(size_t i=2;i<n;i+=2) {
        unsigned cp=unit(i);
        if(cp>=0xd800 && cp<=0xdbff) {
            i+=2;
            if(i>=n) return false;
            const unsigned low=unit(i);
            if(low<0xdc00 || low>0xdfff) return false;
            cp=0x10000+((cp-0xd800)<<10)+(low-0xdc00);
        } else if(cp>=0xdc00 && cp<=0xdfff) return false;
        if(!cp && i+2!=n) return false;
        decoded.push_back(wchar_t(cp));
    }
    result=narrow(decoded.c_str());
    return !result.empty();
}

template<class T> void copyText(T *out,int bytes,const std::basic_string<T> &value) {
    if(!out || bytes<int(sizeof(T))) return;
    size_t n=MIN(value.size(),size_t(bytes)/sizeof(T)-1);
    if(sizeof(T)==1 && n<value.size())
        while(n && (unsigned(value[n])&0xc0)==0x80) --n;
    memcpy(out,value.data(),n*sizeof(T));
    out[n]=0;
}
template<class T> void formatArgs(T *out,int bytes,const T *fmt,int count,va_list args) {
    std::vector<const T *> values;
    if(count<0 || count>99) {copyText(out,bytes,{});return;}
    for(int i=0;i<count;i++) values.push_back(va_arg(args,const T *));
    std::basic_string<T> result;
    for(const T *p=fmt;p && *p;p++) {
        if(*p=='%' && p[1]=='%') {result.push_back('%');++p;continue;}
        if(*p=='%' && p[1]=='s' && p[2]>='1' && p[2]<='9') {
            int id=p[2]-'0';
            if(p[3]>='0' && p[3]<='9') id=id*10+(p[3]-'0');
            if(id<=count) {
                if(values[id-1]) result+=values[id-1];
                p+=id>9?3:2;
                continue;
            }
        }
        result.push_back(*p);
    }
    copyText(out,bytes,result);
}
wstring formatKeys(const wchar_t *fmt,KeyValues *vars) {
    wstring result;
    for(const wchar_t *p=fmt;p && *p;p++) {
        if(*p=='%' && p[1]=='%') {result+=L'%';++p;continue;}
        if(*p=='%' && vars) {
            const auto *end=wcschr(p+1,L'%');
            if(end) {
                const auto name=narrow(wstring(p+1,end).c_str());
                if(auto *key=vars->FindKey(name.c_str(),false)) {
                    result+=key->GetWString();
                    p=end;
                    continue;
                }
            }
        }
        result+=*p;
    }
    return result;
}

struct BrowserLocalize final : CBaseAppSystem<ILocalize> {
    struct Token {string name,file,utf8;wstring value;};
    struct Source {string path,id;bool fallback;};
    struct IgnoreCase {
        bool operator()(const string &a,const string &b) const {return V_stricmp(a.c_str(),b.c_str())<0;}
    };
    std::deque<Token> tokens;
    std::map<string,Index,IgnoreCase> indices;
    std::deque<Source> sources;
    std::vector<ILocalizationChangeCallback *> callbacks;
    ILocalizeTextQuery *query=nullptr;
    IFileSystem *fs=nullptr;
    wstring frequent;
    bool Connect(CreateInterfaceFn factory) override {
        fs=static_cast<IFileSystem *>(factory(FILESYSTEM_INTERFACE_VERSION,nullptr));
        return fs!=nullptr && std::setlocale(LC_CTYPE,"C.UTF-8");
    }
    void Disconnect() override {fs=nullptr;}
    void Shutdown() override {callbacks.clear();query=nullptr;RemoveAll();}
    void *QueryInterface(const char *name) override {
        return name && !strcmp(name,LOCALIZE_INTERFACE_VERSION)?static_cast<ILocalize *>(this):nullptr;
    }
    void notify() {
        const auto list=callbacks;
        for(auto *cb:list) if(std::find(callbacks.begin(),callbacks.end(),cb)!=callbacks.end())
            cb->OnLocalizationChanged();
    }
    static const char *key(const char *name) {return name && name[0]=='#'?name+1:name;}
    Index FindIndex(const char *name) override {
        if(!name) return LOCALIZE_INVALID_STRING_INDEX;
        auto it=indices.find(key(name));
        return it==indices.end()?LOCALIZE_INVALID_STRING_INDEX:it->second;
    }
    void set(const char *name,const wchar_t *value,const char *file) {
        name=key(name);
        if(!name || !*name || !value) return;
        auto pair=indices.emplace(name,Index(tokens.size()));
        if(pair.second) tokens.emplace_back();
        auto &row=tokens[pair.first->second];
        row.name=name;
        row.file=file?file:"";
        row.value=value;
        row.utf8=narrow(value);
        frequent.clear();
    }
    bool AddFile(const char *file,const char *id,bool fallback) override {
        if(!fs || !file || !*file) return false;
        string path=file;
        const auto pos=path.find("%language%");
        if(pos!=string::npos) path.replace(pos,10,"english");
        auto handle=fs->Open(path.c_str(),"rb",id);
        if(!handle) return false;
        const unsigned size=fs->Size(handle);
        if(!size || size>16*1024*1024) {fs->Close(handle);return false;}
        std::vector<unsigned char> bytes(size);
        const int got=fs->Read(bytes.data(),size,handle);
        fs->Close(handle);
        string contents;
        if(got!=int(size) || !decodeLanguage(bytes,contents)) return false;
        auto *table=new KeyValues("lang");
        table->UsesEscapeSequences(true);
        auto *items=table->LoadFromBuffer(path.c_str(),contents.c_str())?table->FindKey("Tokens"):nullptr;
        if(!items) {table->deleteThis();return false;}
        for(auto *item=items->GetFirstValue();item;item=item->GetNextValue()) {
            const char *token=item->GetName();
            if(!V_strnicmp(token,"[english]",9)) token+=9;
            set(token,wide(item->GetString()).c_str(),path.c_str());
        }
        table->deleteThis();
        bool found=false;
        for(auto &s:sources) if(!V_stricmp(s.path.c_str(),path.c_str())) found=true;
        if(!found) sources.push_back({path,id?id:"",fallback});
        notify();
        return true;
    }
    void RemoveAll() override {tokens.clear();indices.clear();sources.clear();frequent.clear();}
    wchar_t *Find(const char *token) override {return GetValueByIndex(FindIndex(token));}
    const wchar_t *FindSafe(const char *token) override {
        auto *value=Find(token);
        return value?value:L"";
    }
    const char *FindAsUTF8(const char *name) override {
        Index i=FindIndex(name);
        return i<tokens.size()?tokens[i].utf8.c_str():name;
    }
    int ConvertANSIToUnicode(const char *src,wchar_t *out,int size) override {
        if(!out || size<int(sizeof(wchar_t))) return 0;
        copyText(out,size,wide(src));
        return wcslen(out);
    }
    int ConvertUnicodeToANSI(const wchar_t *src,char *out,int size) override {
        if(!out || size<=0) return 0;
        copyText(out,size,narrow(src));
        return strlen(out);
    }
    const char *GetNameByIndex(Index i) override {return i<tokens.size()?tokens[i].name.c_str():nullptr;}
    wchar_t *GetValueByIndex(Index i) override {return i<tokens.size()?&tokens[i].value[0]:nullptr;}
    Index GetFirstStringIndex() override {return tokens.empty()?LOCALIZE_INVALID_STRING_INDEX:0;}
    Index GetNextStringIndex(Index i) override {return i<tokens.size() && i+1<tokens.size()?i+1:LOCALIZE_INVALID_STRING_INDEX;}
    void AddString(const char *name,wchar_t *text,const char *file) override {set(name,text,file);notify();}
    void SetValueByIndex(Index i,wchar_t *text) override {
        if(i>=tokens.size() || !text) return;
        tokens[i].value=text;
        tokens[i].utf8=narrow(text);
        frequent.clear();
        notify();
    }
    bool SaveToFile(const char *file) override {
        // Keep edits in the browser's ephemeral writable mod directory.
        if(!fs || !file || !*file || file[0]=='/' || strstr(file,"..") || strchr(file,'\\')) return false;
        auto *kv=new KeyValues("lang");
        kv->UsesEscapeSequences(true);
        kv->SetString("Language","English");
        auto *items=kv->FindKey("Tokens",true);
        for(const auto &t:tokens) if(!V_stricmp(t.file.c_str(),file)) items->SetString(t.name.c_str(),t.utf8.c_str());
        bool ok=kv->SaveToFile(fs,file,"MOD");
        kv->deleteThis();
        return ok;
    }
    int GetLocalizationFileCount() override {return sources.size();}
    const char *GetLocalizationFileName(int i) override {
        return i>=0 && size_t(i)<sources.size()?sources[i].path.c_str():nullptr;
    }
    const char *GetFileNameByIndex(Index i) override {return i<tokens.size()?tokens[i].file.c_str():nullptr;}
    void ReloadLocalizationFiles() override {
        auto previous=sources;
        for(const auto &s:previous) AddFile(s.path.c_str(),s.id.empty()?nullptr:s.id.c_str(),s.fallback);
    }
    void SetTextQuery(ILocalizeTextQuery *obj) override {query=obj;}
    void InstallChangeCallback(ILocalizationChangeCallback *cb) override {
        if(cb && std::find(callbacks.begin(),callbacks.end(),cb)==callbacks.end()) callbacks.push_back(cb);
    }
    void RemoveChangeCallback(ILocalizationChangeCallback *cb) override {
        callbacks.erase(std::remove(callbacks.begin(),callbacks.end(),cb),callbacks.end());
    }
    wchar_t *GetAsianFrequencySequence(const char *language) override {
        if(!language || (V_stricmp(language,"japanese") && V_stricmp(language,"schinese") &&
                        V_stricmp(language,"tchinese") && V_stricmp(language,"korean"))) return nullptr;
        if(frequent.empty()) {
            std::map<wchar_t,int> counts;
            for(const auto &t:tokens) for(auto c:t.value) if(c>=0x3000 && c<=0xd7ff) ++counts[c];
            for(auto entry:counts) frequent+=entry.first;
            std::stable_sort(frequent.begin(),frequent.end(),[&](wchar_t x,wchar_t y){return counts[x]>counts[y];});
        }
        return frequent.empty()?nullptr:&frequent[0];
    }
    void ConstructString(wchar_t *out,int bytes,const char *name,KeyValues *vars) override {
        auto *value=Find(name);
        copyText(out,bytes,formatKeys(value?value:wide(name).c_str(),vars));
    }
    void ConstructString(wchar_t *out,int bytes,Index i,KeyValues *vars) override {
        copyText(out,bytes,formatKeys(GetValueByIndex(i),vars));
    }
    void ConstructStringVArgsInternal(char *out,int bytes,const char *fmt,int n,va_list args) override {
        formatArgs(out,bytes,fmt,n,args);
    }
    void ConstructStringVArgsInternal(wchar_t *out,int bytes,const wchar_t *fmt,int n,va_list args) override {
        formatArgs(out,bytes,fmt,n,args);
    }
    void ConstructStringKeyValuesInternal(char *out,int bytes,const char *fmt,KeyValues *vars) override {
        copyText(out,bytes,narrow(formatKeys(wide(fmt).c_str(),vars).c_str()));
    }
    void ConstructStringKeyValuesInternal(wchar_t *out,int bytes,const wchar_t *fmt,KeyValues *vars) override {
        copyText(out,bytes,formatKeys(fmt,vars));
    }
};
BrowserLocalize translations;
// Verify the installed resources through the same interface VGUI receives.
int loadMenuLanguage() {
    ILocalize &loc=translations;
    for(const char *file:{"resource/vgui_%language%.txt","resource/portal2_%language%.txt",
                          "resource/basemodui_%language%.txt"}) {
        if(!loc.AddFile(file,"GAME")) {
            printf("Cannot load language table %s\n",file);
            return -56;
        }
    }
    if(!loc.Find("TextEntry_Cut") || !loc.Find("Portal2_Coloured_Chat_Format") ||
       wcscmp(loc.FindSafe("#PORTAL2_NewGame"),L"NEW GAME") ||
       strcmp(loc.FindAsUTF8("portal2_newgame"),"NEW GAME")) return -57;
    wchar_t text[64];
    char bytes[64];
    const char *probe=u8"caf\u00e9 \u65e5 \U0001f30d";
    if(loc.ConvertANSIToUnicode(probe,text,sizeof(text))!=8 ||
       loc.ConvertUnicodeToANSI(text,bytes,sizeof(bytes))!=int(strlen(probe)) || strcmp(bytes,probe)) return -58;
    loc.ConstructString(text,sizeof(text),L"%s2 / %s1 %%",2,L"one",L"two");
    if(wcscmp(text,L"two / one %")) return -59;
    auto *kv=new KeyValues("variables");
    kv->SetString("chapter","1");
    loc.ConstructString(bytes,sizeof(bytes),"Chapter %chapter%",kv);
    kv->deleteThis();
    if(strcmp(bytes,"Chapter 1")) return -60;
    printf("Localized %d menu tokens across %d files, Unicode and substitutions passed\n",
           int(translations.tokens.size()),loc.GetLocalizationFileCount());
    return 1;
}
}
