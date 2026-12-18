// IFlashPlayer backend for the browser. Read only the supported timeline
// movies through the game's own CryPak search path, including retail patches.
#include <emscripten.h>
#include <ICryPak.h>
#include <vector>
#include <stdint.h>

namespace {
EM_JS(int, ce_ui_enabled, (int menu), {
    if(menu===1)return Module['menuMode']?1:0;
    if(menu===2)return Module['movies']?.pauseScreen?1:0;
    return Module['movies']?.hud?1:0;
});
EM_JS(int, ce_ui_load, (int id, const char *name, const void *bytes, unsigned size, int *dimensions), {
    const ui=Module['movies'];
    if(!ui)return 0;
    const entry=ui.load(id,UTF8ToString(name),HEAPU8.subarray(bytes,bytes+size));
    if(!entry)return 0;
    if(dimensions){
        HEAP32[dimensions>>>2]=entry.width;
        HEAP32[(dimensions>>>2)+1]=entry.height;
    }
    return 1;
});
EM_JS(void, ce_ui_missing, (const char *name), {
    Module['movies']?.missing(UTF8ToString(name));
});
EM_JS(void, ce_ui_release, (int id), { Module['movies']?.release(id); });
EM_JS(void, ce_ui_frame, (int id,int action,double value), {
    Module['movies']?.frame(id,action,value);
});
EM_JS(void, ce_ui_viewport, (int id,int x,int y,int w,int h), {
    Module['movies']?.viewport(id,x,y,w,h);
});
EM_JS(void, ce_ui_cursor, (int id,int state,double x,double y), {
    Module['movies']?.cursor(id,state,x,y);
});
EM_JS(int, ce_ui_command, (int id,char *command,char *argument), {
    const pair=Module['movies']?.command(id);
    if(!pair)return 0;
    stringToUTF8(pair[0],command,65);
    stringToUTF8(pair[1],argument,256);
    return 1;
});

// Don't rely on padding or union layout in the game's SFlashVarValue.
struct BrowserFlashArg {
    int type;
    const void *str;
    double number;
    BrowserFlashArg() :type(0),str(nullptr),number(0) {}
    explicit BrowserFlashArg(const SFlashVarValue &arg):BrowserFlashArg() {
        switch(arg.GetType()) {
            case SFlashVarValue::eBool:type=1;number=arg.GetBool();break;
            case SFlashVarValue::eInt:type=2;number=arg.GetInt();break;
            case SFlashVarValue::eUInt:type=2;number=static_cast<unsigned>(arg.GetUInt());break;
            case SFlashVarValue::eDouble:type=2;number=arg.GetDouble();break;
            case SFlashVarValue::eFloat:type=2;number=arg.GetFloat();break;
            case SFlashVarValue::eConstStrPtr:type=3;str=arg.GetConstStrPtr();break;
            case SFlashVarValue::eConstWstrPtr:type=4;str=arg.GetConstWstrPtr();break;
            default:break;
        }
    }
};
static_assert(sizeof(BrowserFlashArg)==16 && offsetof(BrowserFlashArg,number)==8,"Browser UI ABI");

EM_JS(int, ce_ui_action, (int id,int kind,const char *path,const BrowserFlashArg *args,unsigned count,
                           double *numeric,char *text), {
    const ui=Module['movies'];
    if(!ui)return 0;
    const values=[];
    for(let i=0;i<count;i++){
        const p=(args>>>2)+4*i,t=HEAP32[p],s=HEAPU32[p+1];
        const n=HEAPF64[(p>>>1)+1];
        if(t===4){
            let text='';
            if(s)for(let j=s>>>2,end=j+4096;j<end && HEAPU32[j];++j){
                const cp=HEAPU32[j];
                text+=String.fromCodePoint(cp<=0x10ffff?cp:0xfffd);
            }
            values.push(text);
        }else values.push(t===1?!!n:t===2?n:t===3?(s?UTF8ToString(s):''):undefined);
    }
    const result=ui.action(id,kind,UTF8ToString(path),values);
    if(result===undefined || (kind===3 && !result))return 0;
    if(!numeric || result===null)return 1;
    if(typeof result==='string'){stringToUTF8(result,text,2048);return 4;}
    HEAPF64[numeric>>>3]=Number(result);
    return typeof result==='boolean'?2:3;
});

class BrowserFlashPlayer final : public IFlashPlayer {
    int id() const { return static_cast<int>(reinterpret_cast<uintptr_t>(this)); }
    int size[2]={0,0};
    struct Rect { int x=0,y=0,w=0,h=0; };
    Rect viewport,scissor;
    float aspect=1;
    bool visible=true;
    IFSCommandHandler *handler=nullptr;
    string file;
    mutable char resultBuffer[2048];

    bool read(const char *path,const char *name,int *dimensions) {
        auto pak=gEnv->pCryPak;
        FILE *input=pak->FOpen(path,"rb");
        if(!input)return false;
        size_t length=pak->FGetSize(input);
        if(length<12 || length>2097152){pak->FClose(input);return false;}
        std::vector<unsigned char> data(length);
        size_t got=pak->FReadRaw(data.data(),1,length,input);
        pak->FClose(input);
        return got==length && ce_ui_load(id(),name,data.data(),length,dimensions);
    }

    void dispatch() {
        // Exit the AVM call before re-entering the original CHUD handler.
        // A handler can itself invoke another movie or unload this instance.
        IFSCommandHandler *receiver=handler;
        if(!receiver)return;
        int key=id();
        char cmd[65],args[256];
        for(int i=0;i<32 && ce_ui_command(key,cmd,args);++i)
            receiver->HandleFSCommand(cmd,args);
    }
    bool action(int kind,const char *path,const BrowserFlashArg *args,unsigned count,SFlashVarValue *result) const {
        if(!path)return false;
        double number=0;
        int type=ce_ui_action(id(),kind,path,args,count,result?&number:nullptr,resultBuffer);
        if(result) {
            switch(type) {
                case 2:*result=SFlashVarValue(bool(number));break;
                case 3:*result=SFlashVarValue(number);break;
                case 4:*result=SFlashVarValue(resultBuffer);break;
                default:*result=SFlashVarValue::CreateUndefined();break;
            }
        }
        return type!=0;
    }
public:
    void Release() override { if(size[0])ce_ui_release(id());delete this; }
    bool Load(const char *path,unsigned options) override {
        static const char *const supported[]={
            "Menus_StartMenu","Menus_IngameMenu","Menus_Loading_MP",
            "HUD_Crosshair","HUD_FriendlyCross","HUD_QuickMenu","HUD_WeaponSelection",
            "HUD_AmmoHealthEnergySuit","HUD_InterActiveIcons","HUD_WeaponAccessories",
            "HUD_Corner_Left","HUD_Corner_Right","HUD_MissionObjective_Icon",
            "HUD_RadarCompassStealth","HUD_AmmoPickup","HUD_PDA_Map","HUD_MissionObjectives",
            "HUD_Messages","HUD_OverlayMessage","HUD_OverlayMessageFading",
            "HUD_Initialize","HUD_Reboot","HUD_Lost","HUD_SP_HexIcons","HUD_CineBar",
            "HUD_ProgressBar","HUD_DownloadEntities","HUD_Area_Warning","HUD_GamePad_Stats",
            "HUD_NightVision","HUD_Binoculars","HUD_Binoculars_EnemyIndicator","HUD_ScopeSniper",
            "HUD_GrenadeDetect","HUD_GrenadeDetect_Friendly","HUD_VehicleHUD","HUD_VehicleStats",
            "HUD_Subtitle","HUD_Recording","HUD_AirStrikeLocking_Text","HUD_TAC_Lock",
            "HUD_TAC_Locking","HUD_KillEvents","HUD_Tutorial","HUD_ErrorMessages"
        };
        if(!path || !gEnv || !gEnv->pCryPak)return false;
        for(const char *name:supported) {
            string stem="Libs/UI/";
            stem+=name;
            if(stricmp(path,(stem+".gfx").c_str()) && stricmp(path,(stem+".swf").c_str()))continue;
            const bool menu=strncmp(name,"Menus_",6)==0;
            const bool loading=!strcmp(name,"Menus_Loading_MP");
            if(!ce_ui_enabled(!menu ? 0 : !strcmp(name,"Menus_IngameMenu") ? 2 : 1))return false;
            static bool fontLoaded=false;
            if(!fontLoaded)fontLoaded=read("Languages/HUD_Font_LocFont.swf","Font_Body",nullptr);
            if(menu && !loading) {
                static const char *const children[]={"Profile","SinglePlayer","Options","Mod","MultiPlayer","CreditsDemo","SaveGame"};
                // Child movies live in the display library for this worker.
                // Do not reread and decompress them on every Esc press.
                static bool registered=false;
                if(!registered)for(const char *child:children) {
                    string key="FrontEnd/";
                    key+=child;
                    const string src=string("Libs/UI/")+key+".swf";
                    bool available=read(src.c_str(),key.c_str(),nullptr);
                    if(!available && !strcmp(child,"SinglePlayer"))return false;
                }
                if(!registered)read("Libs/UI/Menus_Credits.swf","Menus_Credits",nullptr);
                registered=true;
            }
            file=path;
            if(!read((stem+".swf").c_str(),name,size)){
                if(!menu)ce_ui_missing(name);
                return false;
            }
            viewport={0,0,size[0],size[1]};
            return true;
        }
        return false;
    }
    void SetBackgroundColor(unsigned char,unsigned char,unsigned char,unsigned char) override {}
    void SetBackgroundAlpha(float) override {} // Always transparent for the HUD pass.
    void SetViewport(int x,int y,int w,int h,float ratio) override {
        if(w<=0 || h<=0 || w>8192 || h>8192)return;
        viewport={x,y,w,h};
        aspect=ratio;
        ce_ui_viewport(id(),x,y,w,h);
    }
    void GetViewport(int &x,int &y,int &w,int &h,float &ratio) override {
        x=viewport.x;y=viewport.y;w=viewport.w;h=viewport.h;ratio=aspect;
    }
    void SetScissorRect(int x,int y,int w,int h) override { scissor={x,y,w,h}; }
    void GetScissorRect(int &x,int &y,int &w,int &h) override {
        x=scissor.x;y=scissor.y;w=scissor.w;h=scissor.h;
    }
    void Advance(float delta) override { ce_ui_frame(id(),0,delta);dispatch(); }
    void Render() override { if(visible)ce_ui_frame(id(),1,0); }
    void SetCompositingDepth(float) override {}
    void SetFSCommandHandler(IFSCommandHandler *target) override { handler=target; }
    void SetExternalInterfaceHandler(IExternalInterfaceHandler *) override {}
    void SendCursorEvent(const SFlashCursorEvent &e) override {
        if(!visible)return;
        ce_ui_cursor(id(),e.m_state,e.m_cursorX,e.m_cursorY);
        dispatch();
    }
    void SendKeyEvent(const SFlashKeyEvent &) override {}
    bool GetVisible() const override { return visible; }
    void SetVisible(bool value) override { visible=value; }
    bool SetVariable(const char *path,const SFlashVarValue &value) override {
        BrowserFlashArg arg(value);
        return action(1,path,&arg,1,nullptr);
    }
    bool GetVariable(const char *path,SFlashVarValue *result) const override { return action(2,path,nullptr,0,result); }
    bool IsAvailable(const char *path) const override { return action(3,path,nullptr,0,nullptr); }
    bool SetVariableArray(EFlashVariableArrayType type,const char *path,unsigned start,const void *data,unsigned count) const override {
        if(!data || count>65536 || start>65536)return false;
        std::vector<BrowserFlashArg> args;
        args.reserve(count+1);
        args.emplace_back(SFlashVarValue(start));
        for(unsigned i=0;i<count;i++) {
            switch(type) {
                case FVAT_Int:args.emplace_back(SFlashVarValue(static_cast<const int*>(data)[i]));break;
                case FVAT_Double:args.emplace_back(SFlashVarValue(static_cast<const double*>(data)[i]));break;
                case FVAT_Float:args.emplace_back(SFlashVarValue(static_cast<const float*>(data)[i]));break;
                case FVAT_ConstStrPtr:args.emplace_back(SFlashVarValue(static_cast<const char *const*>(data)[i]));break;
                case FVAT_ConstWstrPtr:args.emplace_back(SFlashVarValue(static_cast<const wchar_t *const*>(data)[i]));break;
                default:return false;
            }
        }
        return action(4,path,args.data(),args.size(),nullptr);
    }
    unsigned GetVariableArraySize(const char *) const override { return 0; }
    bool GetVariableArray(EFlashVariableArrayType,const char *,unsigned,void *,unsigned) override { return false; }
    bool Invoke(const char *path,const SFlashVarValue *args,unsigned count,SFlashVarValue *result) override {
        if(count>1024 || (count && !args))return false;
        BrowserFlashArg small[8];
        std::vector<BrowserFlashArg> large;
        if(count>8)large.resize(count);
        BrowserFlashArg *input=count>8?large.data():small;
        for(unsigned i=0;i<count;i++)input[i]=BrowserFlashArg(args[i]);
        bool ok=action(0,path,input,count,result);
        dispatch();
        return ok;
    }
    int GetWidth() const override { return size[0]; }
    int GetHeight() const override { return size[1]; }
    size_t GetMetadata(char *,unsigned) const override { return 0; }
    const char *GetFilePath() const override { return file.c_str(); }
    void ScreenToClient(int &x,int &y) const override {
        x-=viewport.x;y-=viewport.y;
    }
    void ClientToScreen(int &x,int &y) const override {
        x+=viewport.x;y+=viewport.y;
    }
};
}
