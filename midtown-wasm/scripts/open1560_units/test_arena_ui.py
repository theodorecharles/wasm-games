"""Isolated Open1560 arena UI and roster tests. No audio device, network or game."""

from hashlib import sha256
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import arena_ui, dialogs, input as events, interface, launcher, widgets
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import arena_ui, dialogs, input as events, interface, launcher, widgets
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class ArenaUITests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            arena_ui.generate("")
        for _, transform in arena_ui.PORTS.values():
            with self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires owner checkout and C++")
    def test_owner_declarations(self):
        source = arena_ui.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            ports = {**arena_ui.PORTS, **widgets.PORTS, **dialogs.PORTS, **launcher.PORTS}
            ports["eventq7/event.h"] = events.PORTS["eventq7/event.h"]
            # Match stage_engine.py's platform declarations. These are imports only.
            ports["mmnetwork/network.h"] = (
                "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e",
                lambda s: s.replace("#include <dplobby.h>", '#include "platform_types.h"')
                .replace("    bool InSession() const", "    DPID LocalPlayerID() const { return player_id_; }\n"
                         "    bool InSession() const")
                .replace("b32 in_session_;", "i32 in_session_;").replace("b32 in_lobby_;", "i32 in_lobby_;"))
            for name in ("mmwidget/manager.h", "mmwidget/textdrop.h", "mmui/pu_chat.h"):
                ports[name] = interface.PORTS[name]
            for path, (digest, transform) in ports.items():
                data = (CODE / path).read_bytes()
                self.assertEqual(sha256(data).hexdigest(), digest)
                target = stage / path
                private = target.with_suffix(".private")
                with private.open("x") as handle:
                    handle.write(transform(data.decode()))
                private.replace(target)
            compiler = ["c++", "-std=c++17", "-m32", "-Wno-invalid-offsetof",
                        "-ffp-contract=off", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem")]
            options = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=30)
            subprocess.run(compiler + ["-x", "c++", "-c", "-", "-o", "arena_ui.o"], input=source, **options)
            if shutil.which("nm"):
                imports = subprocess.check_output(["nm", "-uC", "arena_ui.o"], cwd=tmp, text=True)
                for method in ("mmInterface::SendReadyReq(", "mmInterface::RequestProverb(",
                               "mmPlayerData::SetNetName(", "DriverMenu::SetNetName(",
                               "PUChat::ClearChat(", "eqEventHandler::SuperQ"):
                    self.assertIn(method, imports)
                self.assertEqual(set(re.findall(r"asNetwork::(\w+)\(", imports)),
                                 {"GetPlayers", "GetNumPlayers", "GetEnumPlayer", "GetEnumPlayerData",
                                  "GetPlayerID", "SetPlayerData"})
            owner = (CODE / arena_ui.SOURCES[0]).read_text()
            subprocess.run(compiler + ["-I" + str(stage / "mmui"), "-x", "c++", "-c", "-", "-o", "setup.o"],
                           input=owner, **options)


    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned owner assembly and C++")
    def test_local_display(self):
        self._local_fixture(False)

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned owner assembly and C++")
    def test_roster_callbacks(self):
        self._local_fixture(True)

    def _local_fixture(self, callbacks):
        source = arena_ui.generate(ASM.read_text())[len(arena_ui.HEADERS):]
        split = source.index("// game.asm 7780-7795")
        source, refresh = source[:split], source[split:]
        self.assertNotIn("$asc_", source)
        self.assertNotIn("NETMGR", source)
        self.assertNotIn("asNetwork", source)
        locale = (CODE / "localize/lang_english.h").read_text()
        ids = set(re.findall(r"MM_IDS_[0-9]+", source))
        labels = dict(re.findall(r'^X\((MM_IDS_[0-9]+), ("[^"]*")\)$', locale, re.M))
        strings = "".join(f"#define {key} {labels[key]}\n" for key in sorted(ids))
        state = (CODE / "mmcityinfo/state.h").read_text()
        enums = "\n".join(re.search(rf"enum class {name} : i32\s*\{{[^}}]*\}};", state).group()
                          for name in ("mmGameMode", "mmWeather", "mmTimeOfDay", "mmSkillLevel", "mmCRGameClass"))
        declarations = []
        for module, path in ((launcher, "mmui/netarena.h"), (arena_ui, "mmwidget/comproster.h")):
            header = module.PORTS[path][1]((CODE / path).read_text())
            declarations.append("\n".join(line for line in header.splitlines() if not line.startswith("#")))
        setup = (CODE / arena_ui.SOURCES[0]).read_text()
        cases = CASES
        if callbacks:
            header = (CODE / "eventq7/keys.h").read_text()
            keys = re.findall(r"^#define EQ_(?:VK_(?:RETURN|ESCAPE)|KEY_RETURN)\s+0x[0-9A-F]+", header, re.M)
            self.assertEqual(len(keys), 3)
            cases = "\n".join([*keys, ROSTER_HOST, refresh, ROSTER_CASES])
        source = "\n".join([HOST.replace("/*STATE*/", enums), strings, *declarations,
                            setup[setup.index("void NetArena::PreSetup"):], source, cases])
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            opts = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=30)
            subprocess.run(["c++", "-std=c++17", "-m32", "-msse2", "-mfpmath=sse", "-ffp-contract=off",
                            "-Wall", "-Wextra", "-Werror", "-x", "c++", "-", "-o", "display"], input=source, **opts)
            subprocess.run(["./display"], **opts)


HOST = r"""
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <functional>
#include <memory>
#include <string>
#include <vector>
#define ARTS_IMPORT
#define ARTS_EXPORT
#define check_size(...)
#define LOC_TEXT(t) (reinterpret_cast<LocString*>(const_cast<char*>(t)))
#define LOC_STRING(t) LOC_TEXT(t)
#define LOC_STR(t) (t)
using i32=int;
using u32=unsigned;
using u8=unsigned char;
using f32=float;
using usize=std::size_t;
struct LocString { char Text[1]; };
constexpr auto operator""_xconst(const char* s,usize){return s;}
/*STATE*/
struct {
    char NetName[80]="Racer", CarName[80]{};
    int CurrentColor=0,NetworkID=0,CRIsRobber=0;
    mmCRGameClass CRGameClass=mmCRGameClass::FreeForAll;
    mmGameMode GameMode=mmGameMode::Cruise;
    mmWeather Weather=mmWeather::Sun;
    mmTimeOfDay TimeOfDay=mmTimeOfDay::Morning;
    mmSkillLevel Difficulty=mmSkillLevel::Amateur;
    int EventId=0, NumLaps=3;
} MMSTATE;
struct string:std::string {
    using std::string::string;
    using std::string::operator=;
    char* get(){return data();}
    LocString* get_loc(){return LOC_TEXT(data());}
    int NumSubStrings()const{return 1+std::count(begin(),end(),'|');}
    string SubString(int index)const{
        if(index<1)return "";
        usize start=0;
        while(--index>0){
            auto separator=find('|',start);
            if(separator==npos)return "";
            start=separator+1;
        }
        return substr(start,find('|',start)-start).c_str();
    }
};
struct ConstString {
    std::unique_ptr<char[]> data;
    ConstString()=default;
    explicit ConstString(usize n):data(new char[n]){}
    void operator=(const char* value){
        data.reset(new char[std::strlen(value)+1]);
        std::strcpy(data.get(),value);
    }
    char* get(){return data.get();}
    char& operator[](usize i){return data[i];}
    void reset(){data.reset();}
    explicit operator bool()const{return data!=nullptr;}
};
struct City {
    char LocalizedName[40]="Local", RaceDir[40]="City 100%";
    string BlitzNames="Sprint|Race 100%",CircuitNames="Track|Loop",CheckpointNames="First|Second";
};
struct List { City city; City* GetCurrentCity(){return &city;} } cities;
List* CityList(){return &cities;}
struct Callback {
    std::function<void()> fn;
    Callback()=default;
    template<class F> Callback(F f):fn(f){}
    void Call(void* =nullptr){if(fn)fn();}
};
struct agiBitmap {
    static inline int count=0;
    agiBitmap(){++count;}
    ~agiBitmap(){--count;}
    int GetWidth(){return 16;}
    int GetHeight(){return 15;}
    void Release(){delete this;}
};
struct Pipeline {
    int blits=0,x=0,y=0;
    int GetWidth(){return 800;}
    int GetHeight(){return 600;}
    std::unique_ptr<agiBitmap> GetBitmap(char* name,int,int,int){
        if(!std::strcmp(name,"ready"))return std::make_unique<agiBitmap>();
        return {};
    }
    void CopyBitmap(int dx,int dy,agiBitmap*,int sx,int sy,int width,int height){
        assert(!sx && !sy && width==16 && height==15);
        ++blits;x=dx;y=dy;
    }
} pipeline;
Pipeline* Pipe(){return &pipeline;}
struct asNode {
    static inline int live=0;
    int resets=0,updates=0;
    asNode(){++live;}
    virtual ~asNode(){--live;}
    virtual void Update(){++updates;}
    virtual void Reset(){++resets;}
    virtual void Cull(){}
};
struct mmTextNode:asNode {
    std::string text[24];
    float x[24]{}, y[24]{};
    int count=0, capacity=24, color=0;
    void Init(float,float,float,float,int n,int){capacity=n;}
    void GetTextDimensions(int,LocString* t,float& w,float& h){w=.01f*std::strlen(t->Text);h=.03f;}
    void SetString(int i, LocString* s){
        assert(i>=0 && i<capacity);
        if(s)text[i]=s->Text;
    }
    void SetTextPosition(int i,float a,float b){x[i]=a;y[i]=b;}
    void AddText(int,LocString* t,int,float a,float b){SetString(count,t);SetTextPosition(count++,a,b);}
    void SetFGColor(int c){color=c;}
};
struct mmCompBase:asNode {
    float left_=0,top_=0,width_=0,height_=0;
    int selected_=0,blt_x_=0,blt_y_=0;
    virtual void SetPosition(mmTextNode*,int,float)=0;
    virtual void SetBltXY(float,float){}
    virtual void SetGeometry(float x,float y,float width,float height){
        left_=x;top_=y;width_=width;height_=height;
    }
};
struct uiWidget:asNode {};
struct UIBMButton:uiWidget {
    std::string image;
    void LoadBitmap(char* s){image=s;}
};
struct UITextField:uiWidget {
    char LastKey=0;
    char* data=nullptr;
    Callback action;
    void SetField(char* value){assert(std::strlen(value)<=60);std::strcpy(data,value);}
};
struct UICompositeScroll:uiWidget {
    float width_=0;
    int clears=0;
    std::vector<mmCompBase*> rows;
    void RemoveAllComponentChildren(){rows.clear();}
    void AddComponent(mmCompBase* row){rows.push_back(row);}
    void Clear(){++clears;}
};
struct UIMenu:asNode {
    float field_60=.25f,field_64=.35f;
    std::string name;
    i32 state_=-1,focus=0;
    std::vector<std::unique_ptr<uiWidget>> widgets;
    explicit UIMenu(i32 id){assert(id==12);}
    virtual void PreSetup(){}
    void AssignName(LocString* s){name=s->Text;}
    void SetBstate(i32 i){state_=i;}
    void SetFocusWidget(i32 i){focus=i;}
    void AddChild(asNode*){}
    template<class T>T* add(){
        auto t=new T;
        widgets.emplace_back(t);
        return t;
    }
    UIBMButton* AddBMButton(int,const char* icon,float,float,int,Callback,int*,int,int){
        auto b=add<UIBMButton>();b->image=icon;return b;
    }
    UITextField* AddTextField(int,LocString*,char* data,float,float,float,float,int limit,int,int,int,int,Callback fn){
        assert(limit==60 && !*data);
        auto field=add<UITextField>();field->action=fn;field->data=data;return field;
    }
    UICompositeScroll* AddCompScroll(int,float,float,float width,float,float,int visible,int*,int,int,Callback){
        assert(visible==8);
        auto scroll=add<UICompositeScroll>();scroll->width_=width;return scroll;
    }
};
struct MenuManager {
    float field_D4=.031f;
    int GetFont(int n){return n;}
    int GetFGColor(int n){return n;}
} manager;
MenuManager* MenuMgr(){return &manager;}
struct CullManager {
    int resets=0;
    asNode* last=nullptr;
    void Reset(){++resets;last=nullptr;}
    void DeclareBitmap(asNode* row,agiBitmap* bmp){assert(bmp);last=row;}
} cullManager;
CullManager* CULLMGR=&cullManager;
"""


CASES = r"""
void host()
{
    NetArena menu(12);
    assert(menu.name=="Network Arena" && menu.widgets.size()==4 && menu.focus==-1);
    assert(menu.measure_->count==24 && menu.settings_->count==6 && menu.chat_->count==6 && menu.player_->count==5);
    assert(!menu.host_ && menu.ready_->image=="aren_ready");
    menu.SetHost(-1);assert(menu.ready_->image=="aren_strt" && menu.host_==1);
    menu.SetHost(0);assert(menu.ready_->image=="aren_ready");
    MMSTATE.GameMode=mmGameMode::Circuit;MMSTATE.EventId=1;
    MMSTATE.Weather=mmWeather::Rain;MMSTATE.Difficulty=mmSkillLevel::Professional;
    MMSTATE.TimeOfDay=mmTimeOfDay::Sunset;
    menu.PostHostSettings();
    auto labels=menu.settings_->text;
    assert(labels[0]=="Locale: Local" && labels[1]=="Loop");
    assert(labels[2]=="Weather: Raining" && labels[3]=="Time: Evening");
    assert(labels[4]=="Difficulty: Pro" && labels[5]=="Laps: 3");
    MMSTATE.GameMode=mmGameMode::Blitz;
    menu.PostHostSettings();
    assert(labels[1]=="Race 100%" && labels[5]=="Checkpoints: 3");
    MMSTATE.GameMode=mmGameMode::Checkpoint;
    menu.PostHostSettings();
    assert(labels[1]=="Second" && labels[5].empty());
    MMSTATE.GameMode=mmGameMode::Cruise;
    menu.PostHostSettings();
    assert(labels[1]=="Open");
    menu.PostPlayerInfo(LOC_TEXT("Guest"),LOC_TEXT("Car"),LOC_TEXT("Green"));
    auto display=menu.player_->text;
    assert(display[0]=="Driver: Guest" && display[1]=="Car: Car" && display[2]=="Color: Green");
}
void roster()
{
    NetArena menu(12);
    char a[]="Example_one",b[]="Example_two",clipped[]="Exampl...",c[]="Alice";
    menu.AddRosterName(LOC_TEXT(a),LOC_TEXT("Coupe"),LOC_TEXT("Blue"),12);
    menu.AddRosterName(LOC_TEXT(b),nullptr,LOC_TEXT("Red"),99);
    menu.AddRosterName(LOC_TEXT(c),LOC_TEXT("Van"),LOC_TEXT("Black"),1);
    assert(menu.row_count_==3 && menu.roster_->rows.size()==3 && agiBitmap::count==3);
    assert(menu.FindRosterName(a)==0 && menu.FindRosterName(b)==1 && menu.FindRosterName(clipped)==0);
    mmTextNode text;
    auto item=menu.rows_[1];
    item->SetPosition(&text,1,.2f);item->SetBltXY(.25f,.5f);
    assert(text.text[1]==clipped && text.text[2]=="----" && text.text[3]=="Red");
    assert(text.color==2 && text.x[1]>.02f && text.x[1]<text.x[2] && text.x[2]<text.x[3]);
    menu.SetReady(987,1);item->Update();assert(!cullManager.last);
    menu.SetReady(99,7);item->Update();assert(cullManager.last==item && item->ready_==1);
    item->Cull();assert(pipeline.blits==1 && pipeline.x==201 && pipeline.y==300);
    menu.RemoveRosterEntry(-1);menu.RemoveRosterEntry(4);
    assert(menu.row_count_==3);
    menu.RemoveRosterEntry(1);
    assert(!cullManager.last && menu.row_count_==2 && menu.roster_->rows.size()==2 && agiBitmap::count==2);
    assert(menu.FindRosterName(c)==1 && menu.FindRosterName(b)==-1);
    menu.SetReady(1,1);menu.SetReady(1,0);menu.rows_[1]->Update();
    assert(!cullManager.last);
    menu.ResetRoster();menu.ResetRoster();
    assert(!menu.row_count_ && !menu.rows_ && !agiBitmap::count);
    menu.AddRosterName(LOC_TEXT(u8"abcdeé1234"),LOC_TEXT("Car"),LOC_TEXT("Blue"),4);
    menu.rows_[0]->SetPosition(&text,0,0);
    assert(text.text[0]=="abcde...");
    char missing[]="missing";
    menu.rows_[0]->LoadBitmap(missing);
    menu.rows_[0]->SetReady(1);menu.rows_[0]->Update();menu.rows_[0]->Cull();
    assert(!cullManager.last && pipeline.blits==1);
}
void history()
{
    NetArena menu(12);
    int actions=0;
    menu.on_chat_=[&]{++actions;};
    char line[61]="local";
    menu.AddGameChatLine(line);
    assert(!menu.chat_count_);
    menu.ResetGameChat();menu.entry_->action.Call();
    assert(!actions && !menu.chat_count_);
    for(int i=0;i<14;++i){
        std::snprintf(line,sizeof(line),"item%d",i);
        menu.AddGameChatLine(line);
    }
    for(int i=0;i<6;++i)assert(menu.chat_->text[i]==" item"+std::to_string(i+8));
    menu.ResetGameChat();
    for(int i=0;i<6;++i)assert(!menu.chat_lines_[i] && menu.chat_->text[i].empty());
    char draft[]="Text 100%";
    menu.entry_->SetField(draft);menu.entry_->action.Call();
    assert(actions==1 && !menu.input_[0] && menu.chat_->text[0]==" Racer> Text 100%");
    assert(menu.RetrieveChatLine(line)==1 && !std::strcmp(line,draft));
    assert(menu.RetrieveChatLine(line)==0);
    menu.entry_->SetField(draft);menu.entry_->action.Call();menu.ResetGameChat();
    assert(actions==2 && !menu.RetrieveChatLine(line));
}
int main()
{
    host();roster();history();
    assert(!asNode::live && !agiBitmap::count);
}
"""


ROSTER_HOST = r"""
struct mmVehInfo {
    char Description[40];
    char Colors[80];
};
struct Vehicles {
    mmVehInfo first{"Compact","Red|Blue|Green"}, second{"Van","100% black|White"};
    mmVehInfo* GetVehicleInfo(const char* vehicle){
        assert(std::strlen(vehicle) < 80);
        if(!std::strcmp(vehicle,"compact"))return &first;
        if(!std::strcmp(vehicle,"van"))return &second;
        return nullptr;
    }
} vehicles;
Vehicles* VehicleListPtr=&vehicles;

struct Record {
    char vehicle[80]="compact";
    int variant=0, slot=0, team=0;
    char city[80]{};
    int ready=0, host=0;
};
struct Fixture {
    Record data[8], saved;
    char names[8][12]={"Driver1","Guest","Van","Guest4","A","B","C","D"};
    int count=0, ignored=-1, unnamed=-1, updates=0, reads=0;
    u32 local=102;
    bool host=false;
    int GetPlayers(void* p){assert(!p);++reads;return count;}
    int GetNumPlayers(){return count;}
    int GetEnumPlayerData(int i,void* to,int n){
        assert(i>=0 && i<8 && i<count && n==sizeof(Record));
        if(i==ignored)return 0;
        std::memcpy(to,&data[i],n);
        return 1;
    }
    char* GetEnumPlayer(int i){return i==unnamed?nullptr:names[i];}
    u32 GetPlayerID(int i){return 101+i;}
    u32 LocalPlayerID()const{return local;}
    bool IsHost()const{return host;}
    void SetPlayerData(u32 id,void* from,int n){
        assert(n==sizeof(Record) && id==local);
        std::memcpy(&saved,from,n);
        ++updates;
    }
} NETMGR;
struct CRSettings {
    struct Row {std::string name, car;int team;};
    std::vector<Row> rows;
    int widget=-1, switches=0;
    void ResetPlayerRecord(){rows.clear();}
    int AddPlayerRecord(char* name,int team,int score,char* car){
        assert(!score && rows.size()<8);
        rows.push_back({name,car,team});
        return static_cast<int>(rows.size())-1;
    }
    void SetTeamWidget(){widget=MMSTATE.CRIsRobber;++switches;}
};
int draws=0;
float frand(){++draws;return .9375f;}
struct NetSelectMenu {char net_name_[40]{};};
struct PlayerName {
    char* value=nullptr;
    void SetNetName(char* name){value=name;}
} MMCURRPLAYER;
struct DriverMenu:PlayerName {
    void SetNetName(char* name){
        assert(name==MMCURRPLAYER.value);
        PlayerName::SetNetName(name);
    }
};
struct mmInterface {
    CRSettings* MenuCRSettings;
    NetArena* MenuNetArena;
    NetSelectMenu* MenuNetSelect=nullptr;
    DriverMenu* MenuDriver=nullptr;
    void NetNameCB();
    u32 PlayerIDs[8]{};
    int LobbyStatus=0, fills=0, requests=0;
    void RefreshCRPlayers();
    void FillCRRoster();
    void RefreshPlayers();
    void ChangePlayerData();
    void RequestProverb(){assert(MenuCRSettings->switches==fills+1);++fills;}
    void SendReadyReq(){assert(!MenuNetArena->row_count_ && NETMGR.reads>0);++requests;}
};
struct eqEventHandler {
    static inline eqEventHandler* SuperQ=nullptr;
    u8 key_states_[256]{};
};
struct PUChat {
    UITextField* field_;
    Callback on_chat_;
    int clears=0;
    void ClearChat(){++clears;}
    void ChatEntry();
};
"""


ROSTER_CASES = r"""
void refresh()
{
    NetArena arena(12);
    CRSettings teams;
    mmInterface menu{&teams,&arena};
    NETMGR.count=3;
    auto& p=NETMGR.data;
    p[0].host=1;
    p[1].variant=2;
    p[1].team=1;
    std::strcpy(p[2].vehicle,"van");
    p[2].ready=1;
    menu.RefreshPlayers();
    auto labels=arena.player_->text;
    assert(menu.requests==1 && arena.row_count_==3 && arena.rows_[0]->ready_==1);
    assert(!arena.rows_[1]->ready_ && !arena.rows_[2]->ready_);
    assert(labels[0]=="Driver: Guest" && labels[1]=="Car: Compact" && labels[2]=="Color: Green");
    assert(!std::strcmp(arena.rows_[1]->color_.get()," "));
    assert(!std::strcmp(arena.rows_[2]->vehicle_.get(),"Van"));
    NETMGR.local=101;
    menu.RefreshPlayers();
    assert(!arena.rows_[0]->ready_ && menu.requests==2 && labels[2]=="Color: Red");
    NETMGR.local=103;
    menu.LobbyStatus=1;
    menu.RefreshPlayers();
    assert(arena.rows_[2]->ready_ && arena.rows_[0]->ready_ && labels[2]=="Color: 100% black");
    p[2].variant=2147483647;
    menu.RefreshPlayers();
    assert(labels[2]=="Color: ");
    MMSTATE.CRIsRobber=7;
    menu.RefreshCRPlayers();
    assert(teams.rows.size()==3 && !teams.switches && !menu.fills && MMSTATE.CRIsRobber==7);
    assert(menu.PlayerIDs[2]==103 && !menu.PlayerIDs[3] && teams.rows[1].team==1);
    assert(teams.rows[2].car=="Van" && teams.rows[1].name=="Guest");
    menu.FillCRRoster();
    assert(menu.fills==1 && teams.widget==1 && MMSTATE.CRIsRobber==1 && !draws);
    p[0].team=1;
    menu.FillCRRoster();
    assert(menu.fills==2 && teams.widget==0 && MMSTATE.CRIsRobber==0 && !draws);
    NETMGR.count=2;
    p[0].team=0;
    menu.FillCRRoster();
    assert(menu.fills==3 && teams.widget==0 && draws==1 && !menu.PlayerIDs[2]);
    NETMGR.count=9;
    menu.RefreshCRPlayers();menu.RefreshPlayers();
    assert(teams.rows.size()==8 && arena.row_count_==8 && menu.PlayerIDs[7]==108);
    NETMGR.ignored=0; NETMGR.unnamed=2;
    std::memset(p[3].vehicle,'x',sizeof(p[3].vehicle));
    menu.RefreshCRPlayers();menu.RefreshPlayers();
    assert(teams.rows.size()==5 && arena.row_count_==5 && !menu.PlayerIDs[5]);
    assert(menu.PlayerIDs[0]==102 && menu.PlayerIDs[1]==105 && teams.rows[1].name=="A");
    NETMGR.count=0;
    menu.RefreshCRPlayers();menu.RefreshPlayers();
    assert(teams.rows.empty() && !arena.row_count_);
    for(auto id:menu.PlayerIDs)assert(!id);
}
void selection()
{
    mmInterface menu{};
    DriverMenu driver;
    NetSelectMenu menuName;
    menu.MenuNetSelect=&menuName;
    menu.MenuDriver=&driver;
    std::strcpy(menuName.net_name_,"Fixture");
    menu.NetNameCB();
    assert(driver.value==menuName.net_name_ && MMCURRPLAYER.value==menuName.net_name_);
    auto& current=NETMGR.saved;
    NETMGR.host=true;
    MMSTATE.CRGameClass=mmCRGameClass::FreeForAll;
    std::strcpy(MMSTATE.CarName,"vpcop");
    MMSTATE.CurrentColor=3;MMSTATE.NetworkID=6;
    menu.ChangePlayerData();
    assert(NETMGR.updates==1 && !current.team && !MMSTATE.CRIsRobber);
    assert(current.host==1 && !current.ready && current.variant==3 && current.slot==6);
    assert(!std::strcmp(current.city,"City 100%") && !std::strcmp(current.vehicle,"vpcop"));
    NETMGR.host=false;
    std::strcpy(MMSTATE.CarName,"vpcop2");
    menu.ChangePlayerData();
    assert(current.team==1 && !current.host);
    MMSTATE.CRGameClass=mmCRGameClass::CopsRobbers;
    std::strcpy(MMSTATE.CarName,"vpcop");
    menu.ChangePlayerData();
    assert(current.team==1 && NETMGR.updates==3);
    std::memset(MMSTATE.CarName,'A',sizeof(MMSTATE.CarName));
    menu.ChangePlayerData();
    assert(std::strlen(current.vehicle)==79 && current.variant==3);
}
void popup()
{
    UITextField input;
    int calls=0;
    eqEventHandler queue;
    eqEventHandler::SuperQ=&queue;
    queue.key_states_[EQ_KEY_RETURN]=queue.key_states_[1]=1;
    PUChat chat{&input,{}};
    chat.on_chat_=[&]{
        assert(!queue.key_states_[EQ_KEY_RETURN] && queue.key_states_[1]);
        assert(chat.clears==(calls==1));
        ++calls;
    };
    input.LastKey='A';chat.ChatEntry();assert(!calls && queue.key_states_[EQ_KEY_RETURN]);
    input.LastKey=EQ_VK_RETURN;chat.ChatEntry();assert(calls==1 && !chat.clears);
    input.LastKey=EQ_VK_ESCAPE;chat.ChatEntry();assert(calls==2 && chat.clears==1);
    chat.clears=0;eqEventHandler::SuperQ=nullptr;
    input.LastKey=EQ_VK_RETURN;chat.ChatEntry();assert(calls==3 && !chat.clears);
}
int main(){
    refresh();selection();popup();
    assert(!asNode::live && !agiBitmap::count);
}
"""


if __name__ == "__main__":
    unittest.main()
