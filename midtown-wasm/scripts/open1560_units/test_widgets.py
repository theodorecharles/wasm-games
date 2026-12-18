"""Offline host checks for Open1560 widget procedures and typed header patches."""

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

if __package__:
    from . import widgets
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import widgets
    from test_paths import ENGINE_ROOT, TEST_ROOT


SOURCE = ENGINE_ROOT / "code/midtown"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")


class AssemblyGuard(unittest.TestCase):
    def test_wrong_revision(self):
        with self.assertRaises(ValueError):
            widgets.generate("")


@unittest.skipUnless((SOURCE / "game.asm").is_file(), "requires the supplied standalone checkout")
class WidgetChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpp = widgets.generate((SOURCE / "game.asm").read_text())

    def test_guards(self):
        self.assertNotIn("$asc_", self.cpp)
        for path, (expected, transform) in widgets.PORTS.items():
            source = (SOURCE / path).read_text()
            self.assertEqual(hashlib.sha256(source.encode()).hexdigest(), expected)
            self.assertNotEqual(source, transform(source))
            with self.assertRaises(ValueError):
                transform("")
        for excluded in ("sfPointer::~sfPointer()", "uiWidget::uiWidget()", "uiWidget::GetScreenHeight()"):
            self.assertNotIn(excluded, self.cpp)

    def declarations(self, name):
        path = "mmwidget/" + name + ".h"
        code = (SOURCE / path).read_text()
        if path in widgets.PORTS:
            code = widgets.PORTS[path][1](code)
        code = code[code.index("#pragma once"):]
        return re.sub(r"^(?:#.*|check_size.*)$", "", code, flags=re.M).replace("private:", "public:")

    @unittest.skipUnless(shutil.which(CXX), "needs a native C++ compiler")
    def test_widgets(self):
        headers = "".join(self.declarations(name) for name in ("widget", "pointer", "toggle", "toggle2", "dropdown", "tdwidget", "sliderbar", "bm_label", "bm_button",
                     "vscrollbar", "vswidget"))
        unit = re.sub(r"^#include.*$", "", self.cpp, flags=re.M)
        dropdown = (SOURCE / "mmwidget/dropdown.cpp").read_text()
        dropdown = dropdown[dropdown.index("#define MM_DROP_TEXT_EFFECTS"):dropdown.index("META_DEFINE_CHILD(")]
        code = FIXTURE + headers + HOST + dropdown + unit + CASES
        TEST_ROOT.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(prefix="widgets-", dir=TEST_ROOT) as scratch:
            exe = str(Path(scratch) / "check")
            subprocess.run(["nice", "-n", "15", CXX, "-std=c++17", "-O1", "-Wall", "-Wextra",
                            "-Werror", "-fsanitize=undefined,address", "-fno-sanitize-recover=all",
                            "-x", "c++", "-", "-o", exe], check=True, input=code, text=True)
            subprocess.run([exe], check=True, timeout=15)


FIXTURE = r"""
#include <algorithm>
#include <cassert>
#include <string>
#include <memory>
#include <vector>
#include <cstdio>
#include <utility>
#include <type_traits>
#include <cstdint>
#define ArAssert(condition,msg) assert(condition)
class AudSound { public:
    int ActiveSound=0;
    static inline int calls=0;
    static inline std::vector<int> slots;
    static unsigned GetSoft2DFlags(){return 0;}
    AudSound(unsigned,int count,int group){assert(count==11 && group==-1);}
    void Load(char*,int slot){slots.push_back(slot);}
    void SetVolume(float vol,int group){assert((vol==.86f||vol==.9f) && group==-1);}
    void PlayOnce(float a,float b){assert(a==-1 && b==-1);++calls;}
};
struct Simulation { float elapsed=3;float GetElapsed(){return elapsed;} } sim;
Simulation* Sim(){return &sim;}
float DELAYTTIME=.5f;
struct Callback{
    int* calls=nullptr;
    void Call(){if(calls)++*calls;}
};
using u32 = unsigned;
using ilong = int;
#define VIRTUAL_META_DECLARE
template<class T> using Ptr = std::unique_ptr<T>;
struct Factory {
    template<class T> Ptr<T> operator->*(T* p){ return Ptr<T>(p); }
};
struct ArrayFactory {
    template<class T> Ptr<T[]> operator->*(T* p){ return Ptr<T[]>(p); }
};
#define arnew Factory{}->* new
#define arnewa ArrayFactory{}->* new
using i32 = int;
using b32 = bool;
using f32 = float;
using u8 = unsigned char;
#define ARTS_IMPORT
#define ARTS_EXPORT
#define as_rc
template<class T> using Rc = std::unique_ptr<T>;
struct Vector2 { f32 x=0,y=0; Vector2()=default; Vector2(f32 a,f32 b):x(a),y(b){} };
union eqEvent {
    struct {int Modifiers;int Key;} Key;
    struct {int NewButtons;int ChangedButtons;int Buttons;} Mouse;
};
using LocString=char;
#define LOC_TEXT(x) const_cast<char*>(x)
struct string{
    std::string data;
    string()=default;
    string(const char* v):data(v){}
    const char* get() const{return data.c_str();}
    char* get_loc(){return data.data();}
    void operator=(const char* v){data=v;}
    int NumSubStrings(){return 1+std::count(data.begin(),data.end(),'|');}
    string SubString(int index){
        size_t pos=0;
        while(index>1){pos=data.find('|',pos);if(pos==std::string::npos)return "";++pos;--index;}
        return data.substr(pos,data.find('|',pos)-pos).c_str();
    }
};
struct Vector4 {f32 shade; Vector4(f32 r, f32, f32, f32):shade(r){}};
#define MM_TEXT_VCENTER 1
#define MM_TEXT_PADDING 16
#define MM_TEXT_REQUIRED 64
#define MM_TEXT_BORDER 4
#define MM_TEXT_HIGHLIGHT 128
class mmTextNode { public:
    bool active=false;
    void ActivateNode(){active=true;}
    void DeactivateNode(){active=false;}
    bool IsNodeActive(){return active;}
    void SetPosition(int,float,float){}
    int effects=0;
    float shade=1;
    std::string label;
    void Init(float,float,float,float,int,int){}
    void SetEffects(int,int e){effects=e;}
    void SetFGColor(Vector4& color){shade=color.shade;}
    int AddText(void*,char* p,int e,float,float){label=p;effects=e;return 0;}
    void SetString(int,char* p){label=p;}
};
struct MetaClass {};
struct asNode {
    int flags=6;
    virtual ~asNode()=default;
    void AddChild(mmTextNode*){}
    virtual void Update(){}
    virtual void Cull(){}
    virtual void ResChange(i32,i32){}
    virtual MetaClass* GetClass(){return nullptr;}
    void ActivateNode(){flags |= 1;}
    void DeactivateNode(){flags &= ~1;}
};
class agiBitmap { public:
    static inline int released=0;
    int width=24,height=103;
    ~agiBitmap(){++released;}
    int Init(const char* name,float w,float h,int){assert(std::string(name).find("*DummyBM:")==0);width=int(w);height=int(h);return 0;}
    int GetWidth() const {return width;} int GetHeight() const {return height;}
};
struct eqEventHandler {
    int mouse_x_=400,mouse_y_=300,buttons_=0;
    float center_x_=400,center_y_=300,scale_x_=1.f/400,scale_y_=1.f/300;
    static eqEventHandler* SuperQ;
} events;
eqEventHandler* eqEventHandler::SuperQ=&events;
struct Pipeline {
    int GetWidth(){return 800;}
    int GetHeight(){return 600;}
    int dx=0, dy=0, sx=0, sy=0, w=0,h=0, copies=0;
    std::string resource;
    float req_w=0,req_h=0;
    Rc<agiBitmap> GetBitmap(const char* name,float a,float b,int mode) {
        assert(mode==1);
        resource=name; req_w=a; req_h=b;
        return resource=="missing" ? nullptr : std::make_unique<agiBitmap>();
    }
    Rc<agiBitmap> CreateBitmap(){
        return std::make_unique<agiBitmap>();
    }
    void CopyClippedBitmap(int a,int b,agiBitmap* src,int c,int d,int e,int f) {
        assert(src);++copies; dx=a;dy=b;sx=c;sy=d;w=e;h=f;
    }
    void CopyBitmap(int a,int b,agiBitmap* src,int c,int d,int e,int f) {
        CopyClippedBitmap(a,b,src,c,d,e,f);
    }
} render;
Pipeline* Pipe(){return &render;}
struct CullManager {
    int declared=0;
    void DeclareBitmap(asNode*,agiBitmap* bitmap){assert(bitmap);++declared;}
} cull;
CullManager* CullMgr(){return &cull;}
int warnings=0;
void Displayf(const char*){++warnings;}
void Errorf(const char*){++warnings;}
void Warningf(const char*,...){++warnings;}
void Quitf(const char*){assert(false);}
"""

HOST = r"""
struct MenuManager {
    uiWidget active{}, other{};
    uiWidget* focus=nullptr;
    uiWidget* response=nullptr;
    std::vector<int> actions;
    float x=0,y=0;
    int clears=0;
    int sounds=0;
    void PlaySound(int i){ assert(i==1 || i==2); ++sounds;}
    Ptr<sfPointer> pointer_;
    void DeclareLastDrawn(mmTextNode*){}
    bool threeD=false;
    bool Is3D(){return threeD;}
    float field_D4=.4f;
    uiWidget* MouseAction(int b,float a,float c){actions.push_back(b);x=a;y=c;return response;}
    bool HasFocusedWidget(){return focus!=nullptr;}
    uiWidget* GetFocusedWidget(){return focus;}
    uiWidget* GetActiveWidget(){return &active;}
    void RegisterWidgetFocus(int,float,float,float,float,uiWidget* widget){focus=widget;}
    void ClearAllWidgets(){++clears;}
} menu;
MenuManager* MenuMgr(){return &menu;}
sfPointer::~sfPointer()=default;
MetaClass* sfPointer::GetClass(){return nullptr;}
MetaClass* UIBMLabel::GetClass(){return nullptr;}
MetaClass* UIBMButton::GetClass(){return nullptr;}
MetaClass* VSWidget::GetClass(){return nullptr;}
MetaClass* UIVScrollBar::GetClass(){return nullptr;}
MetaClass* mmSlider::GetClass(){return nullptr;}
MetaClass* TextDropWidget::GetClass(){return nullptr;}
MetaClass* mmToggle::GetClass(){return nullptr;}
MetaClass* mmToggle2::GetClass(){return nullptr;}
uiWidget::uiWidget():MouseHit(0), Enabled(1){}
void uiWidget::Action(eqEvent){}
void uiWidget::CaptureAction(eqEvent){}
void uiWidget::Switch(b32){}
void uiWidget::EvalMouseX(f32){}
char* uiWidget::ReturnDescription(){return nullptr;}
void uiWidget::SetPosition(f32,f32){}
f32 uiWidget::GetScreenHeight(){return 0;}
"""

CASES = r"""
int main(){
    assert(WidgetActive(0,-1)==-1 && WidgetActive(-1,-1)==0);
    assert(WidgetActive(true,false)==false && WidgetActive(false,true)==true);
    auto& w=menu.active;
    w.TurnOn(); assert(w.Enabled==1 && w.flags==7);
    w.Disable(); assert(!w.Enabled && w.flags==7);
    w.TurnOff(); assert(!w.Enabled && w.flags==6);
    w.Enable(); assert(w.Enabled && w.flags==6);
    w.SetReadOnly(-3); assert(w.ReadOnly==1);w.SetReadOnly(0);assert(!w.ReadOnly);
    sfPointer p;
    p.Init(); p.ResChange(800,600);
    assert(render.resource=="midcursor" && render.req_w==p.GetPointerHeight());
    p.Update(); assert(menu.actions.empty() && cull.declared==1);
    events.mouse_x_=200; p.Update();
    assert(menu.actions==std::vector<int>{2} && menu.clears==1);
    assert(menu.x==.25f && menu.y==.5f);
    menu.focus=&menu.other;
    menu.response=&w;
    events.buttons_=1;p.Update();
    assert(menu.actions.back()==0 && !menu.focus && menu.clears==2);
    p.Update(); assert(menu.actions.size()==2);
    events.mouse_x_=1200; events.mouse_y_=-300; p.Update();
    assert(menu.actions.back()==2 && menu.x==1 && menu.y==0);
    p.Cull(); assert(render.dx==796 && render.dy==0 && render.w==24 && render.h==103);
    menu.response=&menu.other; menu.other.MouseHit=1;
    events.buttons_=0;p.Update();
    assert(menu.actions.back()==1 && menu.other.MouseHit==0);
    p.WaitForRelease(); events.buttons_=1; p.Update(); events.buttons_=0; p.Update();
    assert(menu.actions.size()==4);
    events.mouse_y_=600;p.Update();p.Cull();assert(render.dy==596);
    char name[]="fixture";
    mmToggle t;
    t.Init(name,.75f,-.5f,.5f,1.125f);t.Update();t.Cull();
    assert(warnings==2 && render.req_w==400 && render.req_h==600);
    assert(render.dx==600 && render.dy==0 && render.sx==0 && render.w==200);
    t.value_=1;t.Cull();assert(render.sx==200);
    const int old=agiBitmap::released;
    t.Init(name,0,0,.25f,.25f);assert(agiBitmap::released==old+1);
    mmToggle2 t2;
    int value=0;t2.Init(name,.25f,.25f,&value);t2.Update();
    for(value=0;value<5;++value){
        t2.Cull();
        assert(render.dx==200 && render.dy==150 && render.w==24 && render.h==20 && render.sy==20*value);
    }
    const int copies=render.copies;t2.Cull();value=-1;t2.Cull();assert(render.copies==copies);
    TextDropWidget td;
    td.Init(nullptr,nullptr,.25f,.25f,.25f,.125f,0,"a|bb|ccc",1);
    assert(td.text_->label=="a" && !td.IsActive());td.SetActive(1);assert(td.IsActive());
    assert(td.SetValue(-1)==2 && td.text_->label=="ccc");
    assert(td.SetValue(3)==0 && td.SetHighlight(2)==0 && td.text_->label=="a");
    assert(td.DecDrop()==1 && td.IncDrop()==2 && td.IncDrop()==2);
    td.SetDisabledMask(5);assert(td.GetDisabledMask()==5 && td.SetValue(2)==1 && td.text_->label=="bb");
    assert(td.dropdown_->ValueNodes[0].shade==.5f && td.dropdown_->ValueNodes[1].shade==1);
    td.SetDisabledMask(-1);assert(td.SetValue(1)==0);td.SetDisabledMask(0);
    assert(td.Capture(.25f,.5f)==1 && td.highlight_==1);
    assert(td.Capture(.25f,.75f)==0 && td.Capture(.24f,.5f)==0);
    td.SetString("d|ee");assert(td.text_->label=="d");td.SetValue(1);assert(td.text_->label=="ee");
    mmSlider slider;
    assert(slider.IsReadWrite() && render.resource=="slider_larr");
    slider.Init(name,&w,.25f,.25f,.25f,0,0,0,19,1,1);
    assert(render.resource=="slider_lbal" && slider.segments_==75 && slider.step_==1);
    assert(slider.SetValue(-1)==0 && slider.Inc()==1 && slider.Dec()==0 && slider.SetValue(20)==19);
    slider.SetRange(5,5);assert(warnings==3 && slider.maximum_==19);
    slider.SetStep(0);assert(slider.segments_==2);slider.SetStep(1);assert(slider.segments_==300);
    slider.SetStep(.25f);
    float a,b,c,d,e,f;slider.GetSliderHotSpots(a,b,c,d,e,f);
    assert(a==.25f && a<b && b<c && c<d && e==.25f && f>e);
    assert(slider.GetScreenHeight()==20.f/600.f && slider.FudgeWidth()==12.f/800.f);
    menu.threeD=true;assert(slider.GetScreenHeight()==.4f);
    slider.SetValue(9);slider.Update();slider.Cull();
    assert(render.dx==386 && render.dy==150 && render.sy==0);
    w.Disable();slider.Cull();assert(render.sy==80);
    slider.SetReadWrite(0);assert(!slider.IsReadWrite() && render.resource=="slider_roinactl");
    UIBMLabel label;int idx=-1;
    string labels="first|second|missing";
    label.Init(&labels,.5f,.5f,&idx);assert(!label.bitmap_ && label.ReadOnly);
    idx=1;label.Update();label.Cull();assert(render.resource=="second" && render.dx==400 && render.dy==300);
    idx=44;label.Update();label.Cull();assert(render.w==50 && render.h==50);
    label.Init(&labels,0,0,nullptr);assert(render.resource=="first");
    int clicks=0,switches=0,choice=2;
    UIBMButton button;
    assert(AudSound::slots==std::vector<int>({0,1,3,4,2,5,6,7,8,9,10}));
    button.SetReadOnly(0);button.MouseButton=0;
    button.Init(name,.5f,.5f,5,0,&choice,4,9,nullptr,{&clicks},{&switches});
    assert(button.GetDiv()==5 && std::string(button.ReturnDescription())=="5 State");
    button.SetPosition(.25f,.25f);button.GetHitArea(a,b);
    assert(a==24.f/800 && b==20.f/600 && button.MinX==.25f && button.MinY==.25f);
    button.Switch(1);assert(switches==1 && button.state_==1);
    eqEvent ev{};ev.Mouse={0,0,1};button.Action(ev);
    assert(clicks==1 && AudSound::calls==1 && choice==4 && menu.sounds==1 && button.state_==3);
    button.Switch(0);button.Cull();assert(render.sy==40);
    choice=3;button.Update();assert(button.state_==0 && !button.checked_);
    button.Disable();button.Action(ev);button.Cull();assert(clicks==1 && render.sy==80);
    button.Enable();button.Kill();assert(button.ReadOnly && button.IsKilled());
    button.Unkill();assert(!button.ReadOnly && !button.IsKilled());
    button.MexOn();assert(choice==4 && clicks==2);
    button.MexOff();assert(button.state_==0);
    button.Init(name,0,0,7,0,nullptr,0,-1,nullptr,{&clicks},{});
    ev.Key={1,13};button.Action(ev);assert(clicks==3 && AudSound::calls==1);
    assert(std::string(button.ReturnDescription())=="7 State" && button.GetDiv()==7);
    char absent[]="missing";button.LoadBitmap(absent);button.Disable();button.Cull();
    assert(render.w==100 && render.h==20 && render.sy==80);
    int changed=0, row=0;
    UIVScrollBar scroll;
    scroll.Init(.25f,.125f,0,1,10,0,9,&row,{&changed},1);
    assert(scroll.segments_==10 && scroll.first_==0 && scroll.last_==2);
    assert(scroll.step_==1 && scroll.left_==.25f && scroll.top_==.125f);
    scroll.Enable();
    int before=render.copies;
    scroll.Update();scroll.Cull();
    assert(render.copies==before+12 && render.dx==200 && render.dy==610 && render.sy==25);
    ev.Key={1,0x27};scroll.Action(ev);assert(row==1 && changed==1 && !scroll.down_pressed_);
    ev.Key.Key=0x25;scroll.Action(ev);assert(row==0 && changed==2);
    scroll.EvalMouseXY(.5f,.2f);assert(row==0 && changed==2);
    scroll.EvalMouseXY(.26f,scroll.bottom_);assert(row==1 && changed==3 && scroll.down_pressed_);
    scroll.EvalMouseXY(.26f,scroll.top_);assert(row==0 && changed==4);
    scroll.SetTrough(.25f,.25f);assert(scroll.first_==2 && scroll.last_==5);
    scroll.SetTrough(.8f,.8f);assert(scroll.first_==2 && scroll.last_==5);
    scroll.EvalMouseXY(.26f,scroll.track_bottom_);assert(row==3 && changed==5 && !scroll.up_pressed_);
    scroll.Disable();assert(!scroll.highlighted_);
    scroll.SetStep(0,10);assert(scroll.segments_==30);
    scroll.SetStep(0,.01f);assert(scroll.segments_==2);
    row=3;changed=0;
    VSWidget vs;
    vs.Init(.25f,.125f,0,1,&row,{&changed},1);
    assert(vs.segments_==10 && vs.first_==3 && vs.last_==4 && vs.span_==1);
    vs.SetTrough(.5f);assert(vs.span_==4 && vs.last_==7);
    ev.Key={1,0x27};assert(vs.Action(ev,0,0,0)==1 && row==4 && changed==1);
    row=100;vs.Update();assert(row==5 && vs.first_==5 && vs.last_==9);
    row=0;vs.Update();assert(vs.first_==0);
    ev.Mouse={0,0,1};
    int sounds=menu.sounds;
    assert(!vs.Action(ev,.26f,vs.track_bottom_-.001f,2) && row==5 && menu.sounds==sounds);
    assert(vs.Action(ev,.26f,vs.track_top_+.001f,0) && row==0 && menu.sounds==sounds+1);
    vs.Switch(1,0,0);before=render.copies;vs.Cull();
    assert(render.copies==before+12 && render.dy==614 && render.sy==25);
    vs.writable_=0;assert(!vs.Action(ev,.26f,vs.bottom_,0));before=render.copies;vs.Cull();
    assert(render.copies==before+10);
    vs.SetStep(0,100);assert(vs.segments_==200);
    vs.SetStep(0,.01f);assert(vs.segments_==2 && vs.span_==1);
}
"""


if __name__ == "__main__":
    unittest.main()
