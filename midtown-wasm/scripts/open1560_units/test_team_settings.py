"""Isolated Open1560 team settings and player rows tests. No audio device, network or game."""

from hashlib import sha256
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import dialogs, interface, launcher, selection, team_settings, widgets
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import dialogs, interface, launcher, selection, team_settings, widgets
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers

CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"


class TeamSettingsTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            team_settings.generate("")
        for _, transform in team_settings.PORTS.values():
            with self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires owner checkout and C++")
    def test_owner_declarations(self):
        source = team_settings.generate(ASM.read_text())
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            ports = {**team_settings.PORTS, **widgets.PORTS, **dialogs.PORTS, **launcher.PORTS}
            for name in ("mmwidget/manager.h", "mmwidget/textdrop.h"):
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
            subprocess.run(compiler + ["-x", "c++", "-c", "-", "-o", "team_settings.o"], input=source, **options)

    @unittest.skipUnless(ASM.is_file() and shutil.which("c++"), "requires pinned owner assembly and C++")
    def test_local_controls(self):
        asm = ASM.read_text()
        menu = team_settings.generate(asm)[len(team_settings.HEADERS):]
        team = selection.generate(asm)
        methods = team[team.index("void CRSettings::SetTeamWidget()"):team.index("void RaceMenuBase::WidgetOnOff")]
        labels = (CODE / "localize/lang_english.h").read_text()
        ids = set(re.findall(r"MM_IDS_[0-9]+", menu))
        text = dict(re.findall(r'^X\((MM_IDS_[0-9]+), ("[^"]*")\)$', labels, re.M))
        strings = "".join(f"#define {key} {text[key]}\n" for key in sorted(ids))
        enums = (CODE / "mmcityinfo/state.h").read_text()
        modes = "\n".join(re.search(rf"enum class {name} : i32\s*\{{[^}}]*\}};", enums).group()
                          for name in ("mmCRGameClass", "mmCRLimitMode"))
        declarations = []
        for module, path in ((launcher, "mmui/cr_settings.h"), (team_settings, "mmwidget/compcr.h")):
            header = module.PORTS[path][1]((CODE / path).read_text())
            declarations.append("\n".join(line for line in header.splitlines() if not line.startswith("#")))
        self.assertNotIn("$asc_", menu)
        self.assertNotIn("CRSettings::SetTeamWidget", menu)
        source = "\n".join([HOST.replace("/*MODES*/", modes), strings, *declarations, menu, methods, CASES])
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=TEST_ROOT) as tmp:
            options = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=30)
            subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", "-ffp-contract=off", "-m32", "-msse2", "-mfpmath=sse",
                            "-x", "c++", "-", "-o", "menu"], input=source, **options)
            subprocess.run(["./menu"], **options)


HOST = r"""
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <climits>
#include <functional>
#include <memory>
#include <string>
#include <vector>
#define ARTS_IMPORT
#define check_size(...)
#define LOC_TEXT(s) (s)
#define LOC_STR(s) (s)
#define LOC_STRING(s) (s)
using i32=int;
using u32=unsigned;
using u8=unsigned char;
using f32=float;
using usize=std::size_t;
using LocString=const char;
template<class T> using Ptr=std::unique_ptr<T>;
constexpr auto operator""_xconst(const char* s,usize){return s;}
/*MODES*/
struct {
    mmCRGameClass CRGameClass=mmCRGameClass::FreeForAll;
    mmCRLimitMode CRLimitMode=mmCRLimitMode::None;
    int CRGoldMass=0, CRIsRobber=0;
} MMSTATE;
struct string:std::string {
    using std::string::string;
    using std::string::operator=;
    void Init(int n){reserve(n+50);}
};
struct ConstString {
    Ptr<char[]> data;
    ConstString()=default;
    explicit ConstString(usize n):data(new char[n]){}
    void operator=(const char* value){
        data.reset(new char[std::strlen(value)+1]);
        std::strcpy(data.get(),value);
    }
    char* get(){return data.get();}
    explicit operator bool()const{return data!=nullptr;}
};
struct Callback {
    std::function<void()> function;
    Callback()=default;
    template<class F> Callback(F f):function(f){}
    void Call(){if(function)function();}
};
struct agiBitmap {
    int releases=0;
    void Release(){++releases;}
};
struct Pipeline {
    int blits=0, srcY=-1, x=0, y=0;
    int GetWidth(){return 800;}
    int GetHeight(){return 600;}
    void CopyBitmap(int dx,int dy,agiBitmap*,int sx,int sy,int width,int height){
        assert(!sx && width==24 && height==8);
        ++blits;srcY=sy;x=dx;y=dy;
    }
} pipeRecorder;
Pipeline* Pipe(){return &pipeRecorder;}
struct mmTextNode {
    std::string text[20];
    float x[20]{}, y[20]{};
    void SetString(int index,const char* value){text[index]=value;}
    void SetTextPosition(int index,float a,float b){x[index]=a;y[index]=b;}
};
struct asNode {
    static inline int alive=0;
    std::vector<Ptr<asNode>> children;
    bool active=true;
    int updates=0,resets=0;
    asNode(){++alive;}
    virtual ~asNode(){--alive;}
    virtual void Update(){++updates;}
    virtual void Reset(){++resets;}
    virtual void Cull(){}
    void AdoptChild(Ptr<asNode> child){children.push_back(std::move(child));}
    void ActivateNode(){active=true;}
    void DeactivateNode(){active=false;}
};
struct mmCompBase:asNode {
    float left_=0,top_=0,width_=0,height_=0;
    int selected_=0;
    virtual void SetPosition(mmTextNode*,int,float)=0;
    virtual void SetGeometry(float,float,float,float)=0;
};
struct uiWidget:asNode {
    int ReadOnly=0;
    void SetReadOnly(int v){ReadOnly=v;}
    void TurnOn(){active=true;}
    void TurnOff(){active=false;}
};
struct UIBMButton:uiWidget {
    int id,choice;
    float x,y;
    i32* data;
    Callback action;
    std::string image;
    float GetScreenHeight(){return .04f;}
    void GetHitArea(float& w,float& h){w=.12f;h=.04f;}
    void LoadBitmap(char* s){image=s;}
    void select(){if(active && !ReadOnly && data){*data=choice;action.Call();}}
};
struct UIBMLabel:uiWidget {};
struct UIIcon:uiWidget {};
struct UITextDropdown:uiWidget {
    string entries, label;
    i32* data=nullptr;
    void AssignString(const string& values){entries=values;}
    void SetData(i32* value){data=value;}
};
struct UICompositeScroll:uiWidget {
    float width_=0;
    int redraws=0,clears=0;
    std::vector<mmCompBase*> rows;
    void RemoveAllComponentChildren(){rows.clear();}
    void AddComponent(mmCompBase* row){rows.push_back(row);}
    void Clear(){++clears;}
    void Redraw(){++redraws;}
};
struct UIMenu:asNode {
    float UI_LEFT_MARGIN=.02f, UI_LEFT_MARGIN2=.04f, WIDGET_WIDTH=.7f, WIDGET_HEIGHT=.5f;
    float field_60=.25f,field_64=.35f;
    std::string name;
    i32 state=-1;
    std::vector<Ptr<uiWidget>> widgets;
    explicit UIMenu(i32 id){assert(id==13);}
    void AssignName(const char* s){name=s;}
    void SetBstate(i32 i){state=i;}
    template<class T>T* add(){
        auto t=new T;
        widgets.emplace_back(t);
        return t;
    }
    UIBMButton* AddBMButton(int id,const char* icon,float x,float y,int,Callback action,int* data,int choice,int){
        auto b=add<UIBMButton>();
        b->id=id;b->x=x;b->y=y;b->choice=choice;b->data=data;b->action=action;b->image=icon;
        return b;
    }
    UITextDropdown* AddTextDropdown(int,const char* label,int* data,float,float,float,float,
                                    const string& entries,int,int,int,Callback,char*){
        auto dropdown=add<UITextDropdown>();
        dropdown->label=label;dropdown->data=data;dropdown->entries=entries;
        return dropdown;
    }
    UIBMLabel* AddBMLabel(int,char*,string* bitmap,float,float,int*){
        assert(*bitmap=="cr_session");
        return add<UIBMLabel>();
    }
    UICompositeScroll* AddCompScroll(int,float,float,float width,float,float,int visible,int*,int,int,Callback){
        assert(visible==8);
        auto scroll=add<UICompositeScroll>();
        scroll->width_=width;
        return scroll;
    }
};
struct MenuManager {
    float field_D4=.031f;
    int field_C8=16,brackets=0;
    void AddBrackets(UIIcon*,UIIcon*,uiWidget* w,float x,float y){
        assert(w && x==.02f && !y);
        ++brackets;
    }
} manager;
MenuManager* MenuMgr(){return &manager;}
struct CullManager {int resets=0;void Reset(){++resets;}} cullManager;
CullManager* CULLMGR=&cullManager;
"""


CASES = r"""
void controls()
{
    CRSettings menu(13);
    assert(menu.state==0 && menu.name=="Cops & Robbers Settings" && manager.brackets==1);
    assert(menu.widgets.size()==14 && !menu.limit_->active && !menu.red_team_->active);
    assert(menu.mass_->entries=="Weightless|Quarter-Ton|Half-Ton");
    assert(!menu.session_label_->active && menu.mass_->ReadOnly && menu.limit_->ReadOnly);
    assert(menu.blue_team_->x==menu.red_team_->x+.12f);
    assert(menu.continue_button_->id==101 && !menu.continue_button_->ReadOnly);
    int games=0,teams=0;
    menu.on_request_=[&]{++games;};
    menu.on_request2_=[&]{++teams;};
    menu.mode_buttons_[1]->select();
    assert(!games && MMSTATE.CRGameClass==mmCRGameClass::FreeForAll);
    menu.SetHost(9);
    assert(menu.host_==1 && menu.session_label_->active && !menu.mass_->ReadOnly && !menu.limit_->ReadOnly);
    menu.mode_buttons_[1]->select();
    assert(games==1 && menu.red_team_->image=="crt_robber" && menu.blue_team_->image=="crt_cop");
    menu.red_team_->select();
    assert(teams==1 && MMSTATE.CRIsRobber==1);
    menu.mode_buttons_[2]->select();
    assert(games==2 && menu.blue_team_->image=="crt_blue");
    menu.limit_buttons_[1]->select();
    assert(menu.limit_->entries=="5 Minutes|10 Minutes|20 Minutes|30 Minutes" && menu.limit_->active);
    *menu.limit_->data=2;
    menu.limit_buttons_[2]->select();
    assert(menu.limit_->entries=="100 Points|250 Points|500 Points|1,000 Points");
    *menu.limit_->data=3;
    menu.limit_buttons_[1]->select();
    assert(*menu.limit_->data==2 && menu.points_index_==3);
    menu.SetHost(0);
    menu.blue_team_->select();
    assert(teams==2 && !MMSTATE.CRIsRobber);
    menu.limit_buttons_[0]->select();
    assert(menu.limit_->active);
}
void limits()
{
    CRSettings menu(13);
    const int times[]={5,10,20,30}, points[]={100,250,500,1000}, mass[]={0,500,1000,0};
    for(int game=0;game<3;++game)
        for(int weight=0;weight<4;++weight)
            for(int mode=0;mode<3;++mode)
                for(int index=0;index<4;++index){
                    const int word=(game<<6)|(weight<<4)|(mode<<2)|index;
                    menu.DecodeCRData(word);
                    int selected=-1, value=-1;
                    menu.GetLimit(selected,value);
                    assert(selected==mode && value==(mode?index:0));
                    assert(menu.GetGoldMassVal()==mass[weight] && MMSTATE.CRGoldMass==mass[weight]);
                    assert(menu.GetLimitVal(selected)==(mode==1?times[index]:mode==2?points[index]:0));
                    assert(menu.EncodeCRData()==(mode?word:word-index));
                    assert(menu.limit_->active==bool(mode));
                }
    int type=1,value=INT_MIN;
    menu.SetLimit(type,value);
    assert(menu.GetLimitVal(type)==5);
    type=2;value=INT_MAX;
    menu.SetLimit(type,value);
    assert(menu.GetLimitVal(type)==1000);
    type=0;
    menu.SetLimit(type,value);
    assert(!value && !menu.GetLimitVal(type));
    assert(GameType_PenaltyTable[5]==12 && GameType_PenaltyTable[9]==0 && Limit_ValueTable[11]==23);
}
void rows()
{
    CRSettings menu(13);
    int start=asNode::alive;
    char name[]="Record", car[]="Vehicle";
    mmTextNode text;
    MMSTATE.CRGameClass=mmCRGameClass::CopsRobbers;
    assert(menu.AddPlayerRecord(name,0,17,car)==0);
    assert(menu.AddPlayerRecord(name,1,-3,nullptr)==1);
    assert(menu.players_->rows.size()==2 && menu.players_->resets==2);
    name[0]='X';
    menu.records_[0]->SetPosition(&text,2,.25f);
    menu.records_[1]->SetPosition(&text,6,.75f);
    assert(text.text[2]=="Cop" && text.text[3]=="Record" && text.text[4]=="   17" && text.text[5]=="Vehicle");
    assert(text.text[6]=="Robber" && text.text[8]=="   -3" && text.text[9]=="----");
    assert(text.x[2]==.0025f && std::abs(text.x[3]-.0775f)<1.e-6f);
    assert(std::abs(text.x[4]-.2575f)<1.e-6f && std::abs(text.x[5]-.31375f)<1.e-6f);
    assert(text.y[3]==.25f && text.y[9]==.75f);
    menu.SetPlayerScore(-1,1);menu.SetPlayerScore(2,3);
    assert(!menu.players_->redraws);
    menu.SetPlayerScore(1,INT_MIN);
    assert(menu.players_->redraws==1);
    menu.records_[1]->SetPosition(&text,0,0);
    assert(text.text[2]=="-2147483648");
    menu.ResetPlayerRecord();menu.ResetPlayerRecord();
    assert(!menu.records_ && !menu.count_ && menu.players_->rows.empty() && start==asNode::alive);
    MMSTATE.CRGameClass=mmCRGameClass::RobberTeams;
    assert(menu.AddPlayerRecord(name,1,11,car)==0);
    assert(menu.AddPlayerRecord(name,0,8,car)==1);
    menu.records_[0]->SetPosition(&text,0,0);
    menu.records_[1]->SetPosition(&text,4,0);
    assert(text.text[0]=="Red" && text.text[4]=="Blue");
}
void frames()
{
    agiBitmap bitmap;
    {
        mmCompCRPlayer row;
        row.Cull();assert(!pipeRecorder.blits);
        row.icon_=&bitmap;row.image_width_=24;row.image_height_=24;row.frame_height_=8;
        row.SetGeometry(0,.1f,.45f,.05f);
        for(int i=0;i<4;++i){row.frame_=i;row.Cull();}
        assert(pipeRecorder.blits==3 && pipeRecorder.srcY==16 && pipeRecorder.x==2 && pipeRecorder.y==71);
        row.Reset();row.Update();
        assert(row.resets==1 && row.updates==1);
    }
    assert(bitmap.releases==1);
}
int main()
{
    controls();limits();rows();frames();
    assert(!asNode::alive);
}
"""


if __name__ == "__main__":
    unittest.main()
