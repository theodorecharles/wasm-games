"""Compile the local menu widgets against synthetic 32-bit host interfaces."""

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

if __package__:
    from . import controls, widgets, interface
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import controls, widgets, interface
    from test_paths import ENGINE_ROOT, TEST_ROOT


SOURCE = ENGINE_ROOT / "code/midtown"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")


class RevisionCheck(unittest.TestCase):
    def test_rejects_changes(self):
        with self.assertRaises(ValueError):
            controls.generate("")
        for _, patch in controls.PORTS.values():
            with self.assertRaises(ValueError):
                patch("")


@unittest.skipUnless((SOURCE / "game.asm").is_file(), "requires the supplied standalone checkout")
class MenuControls(unittest.TestCase):
    def declarations(self, name):
        path = f"mmwidget/{name}.h"
        code = (SOURCE / path).read_text()
        if path in {**controls.PORTS, **widgets.PORTS, **interface.PORTS}:
            sha, patch = {**controls.PORTS, **widgets.PORTS, **interface.PORTS}[path]
            self.assertEqual(hashlib.sha256(code.encode()).hexdigest(), sha)
            code = patch(code)
        code = code[code.index("#pragma once"):]
        return re.sub(r"^#(?:pragma|include).*$", "", code, flags=re.M).replace(
            "private:", "public:").replace("protected:", "public:")

    @unittest.skipUnless(shutil.which(CXX), "requires a native 32-bit C++ compiler")
    def test_widgets(self):
        headers = "".join(self.declarations(name) for name in ("widget", "label", "button", "togglebutton2", "sliderbar", "slider",
                                                               "icon", "dropdown", "tdwidget", "textdrop", "textfield", "ttip"))
        asm = (SOURCE / "game.asm").read_text()
        actual = widgets.generate(asm)
        internals = actual[actual.index("void mmDropDown::Init("):actual.index("// Both supplied fallback")]
        dropdown = (SOURCE / "mmwidget/dropdown.cpp").read_text()
        dropdown = dropdown[dropdown.index("#define MM_DROP_TEXT_EFFECTS"):dropdown.index("META_DEFINE_CHILD(")]
        drop = interface.TEXT_DROPDOWN
        field = (SOURCE / "mmwidget/textfield.cpp").read_text()
        decoder = (SOURCE / "core/utf8.h").read_text().replace("#pragma once", "")
        body = field[field.index("void UITextField::ToggleField"):]
        body += interface.MENU_MOUSE[interface.MENU_MOUSE.index("void UITextField::SetField("):]
        unit = decoder + body + dropdown + internals + drop[drop.index("UITextDropdown::UITextDropdown()"):] + controls.generate(asm)
        for name in ("UISlider", "UITextDropdown", "UITextField"):
            self.assertIn("friend class " + name + ";", interface.PORTS["mmwidget/manager.h"][1](
                (SOURCE / "mmwidget/manager.h").read_text()))
        self.assertIn("friend class UITextDropdown;", headers)
        self.assertNotIn("void UILabel::Switch(", unit)
        for filename, marker in (("label", "void UILabel::Action"), ("ttip", "void mmToolTip::Switch"),
                                 ("widget", "void uiWidget::Action"), ("textdrop", "void UITextDropdown::SetPos")):
            original = (SOURCE / f"mmwidget/{filename}.cpp").read_text()
            unit += "\n" + original[original.index(marker):]
        code = FIXTURE + headers + HOST + re.sub(
            r"^#include.*$", "", unit, flags=re.M) + CASES
        TEST_ROOT.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(prefix="controls-", dir=TEST_ROOT) as scratch:
            exe = str(Path(scratch) / "check")
            subprocess.run(["nice", "-n", "15", CXX, "-m32", "-std=c++17", "-O1", "-Wall", "-Wextra",
                            "-Werror", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", exe], check=True, input=code, text=True)
            subprocess.run([exe], check=True, timeout=15)


FIXTURE = r"""
#include <cassert>
#include <algorithm>
#include <cmath>
#include <cstring>
#include <cstdio>
#include <memory>
#include <cstdint>
#include <cstdlib>
#include <cwctype>
#define arts_sprintf(buf,format,value) std::snprintf(buf,sizeof(buf),format,value)
#include <string>
#define VIRTUAL_META_DECLARE
#define ArAssert(expr,msg) assert(expr)
#define MM_TEXT_PADDING 16
#define MM_TEXT_REQUIRED 64
#define MM_TEXT_HIGHLIGHT 128
using ilong=long;
struct Vector4 {
    float red;
    Vector4(float r=0,float=0,float=0,float=0):red(r){}
};
struct asCamera {};
struct LocString { char Text[1]; };
#define LOC_TEXT(t) reinterpret_cast<LocString*>(const_cast<char*>(t))
struct string {
    std::unique_ptr<std::string> data;
    int pad{};
    string(const char* s=""):data(new std::string(s)){}
    string(const string& s):string(s.get()){}
    string& operator=(const string& s){*data=*s.data;return *this;}
    const char* get() const {return data->c_str();}
    LocString* get_loc(){return LOC_TEXT(data->data());}
    int NumSubStrings() const {return 1+std::count(data->begin(),data->end(),'|');}
    string SubString(int n) const {
        size_t pos=0;
        for(int i=1;i<n;++i){pos=data->find('|',pos);if(pos==std::string::npos) return "";++pos;}
        return data->substr(pos,data->find('|',pos)-pos).c_str();
    }
};
#include <type_traits>
#define ARTS_IMPORT
#define ARTS_EXPORT
#define check_size(T,N) static_assert(sizeof(T)==N)
using u8=unsigned char;
using u32=unsigned;
using u16=unsigned short;
using i32=int;
using b32=bool;
using f32=float;
template<class T> using Ptr=std::unique_ptr<T>;
struct Factory { template<class T> Ptr<T> operator->*(T* p) const {return Ptr<T>(p);} };
#define arnew Factory{}->*new
struct ArrayFactory { template<class T> Ptr<T[]> operator->*(T* p) const {return Ptr<T[]>(p);} };
#define arnewa ArrayFactory{}->*new
struct Callback {
    int* counter{};
    int pad[4]{};
    void Call(void* =nullptr){ if(counter) ++*counter; }
};
union eqEvent {
    struct { i32 type,stamp,Modifiers,Key,Char; } Key;
    struct { i32 type,stamp,NewButtons,ChangedButtons,Buttons; } Mouse;
    i32 data[9];
};
template<class T> using Rc=std::unique_ptr<T>;
#define as_rc
struct MetaClass {};
struct asNode {
    virtual MetaClass* GetClass(){return nullptr;}
    int children{},updates{},running{},pad[4]{};
    virtual ~asNode()=default;
    virtual void Update(){ ++updates; }
    virtual void Cull(){}
    void ActivateNode(){ running=1; }
    void DeactivateNode(){ running=0; }
    void AddChild(asNode* node){ assert(node); ++children; }
};
struct agiBitmap {
    i32 width=12,height=60;
    i32 GetWidth(){return width;}
    i32 GetHeight(){return height;}
    i32 Init(const char* name,f32 w,f32 h,i32){assert(!std::strncmp(name,"*DummyBM:",9));width=w;height=h;return 0;}
};
struct Pipeline {
    f32 req_width{},req_height{};
    int src_y{},dst_x{},dst_y{};
    Rc<agiBitmap> CreateBitmap(){return arnew agiBitmap();}
    Rc<agiBitmap> GetBitmap(const char* name,f32 w,f32 h,i32){
        req_width=w; req_height=h;
        if(!std::strcmp(name,"missing")) return nullptr;
        return CreateBitmap();
    }
    i32 GetWidth(){return 800;}
    i32 GetHeight(){return 600;}
    void CopyBitmap(i32 a,i32 b,agiBitmap*,i32,i32 e,i32,i32){src_y=e;dst_x=a;dst_y=b;}
} pipeline;
Pipeline* Pipe(){return &pipeline;}
struct Culler { void DeclareBitmap(asNode*,agiBitmap*){} } culler;
Culler* CullMgr(){return &culler;}
void Warningf(const char*,...){assert(false);}
struct Card2D:asNode {
    void SetColor(Vector4){}
    f32 alpha{};
    void Init(void*,f32,f32,f32,f32,f32 a){alpha=a;}
    void SetAlpha(f32 a){alpha=a;}
};
#define MM_TEXT_VCENTER 1
#define MM_TEXT_CENTER 2
#define MM_TEXT_BORDER 4
struct mmTextNode:asNode {
    inline static int measures{}, live{};
    f32 x{},y{},w{},h{};
    int fg{},effects{};
    std::string value{};
    mmTextNode(){ ++live; }
    ~mmTextNode() override { --live; }
    void Init(f32 a,f32 b,f32 c,f32 d,int n,int flags){
        x=a;y=b;w=c;h=d;assert(n==1 && (flags==1 || flags==0));
    }
    i32 AddText(void*,LocString* s,i32 e,f32,f32){value=s?s->Text:"";effects=e;return 0;}
    void SetFGColor(Vector4& color){fg=color.red;}
    void SetPosition(i32 line,f32 a,f32 b){ assert(!line); x=a; y=b; }
    void SetTextPosition(i32 line,f32,f32){assert(!line);}
    void SetEffects(i32 line,i32 e){assert(!line);effects=e;}
    void SetString(i32 line,LocString* s){assert(!line);value=s?s->Text:"";}
    void GetTextDimensions(void*,LocString* s,f32& width,f32& height){
        assert(!std::strcmp(s->Text,"Just the Height")); ++measures; width=0.5f;height=0.125f;
    }
};
class uiWidget;
class UITextField;
struct Manager {
    UITextField* ime{};
    void SetActiveImeField(UITextField* f){ime=f;}
    bool HasFocusedWidget(){return has_focused_widget_==1;}
    uiWidget* active{};
    asNode* last{};
    asCamera camera;
    int has_focused_widget_{};
    bool mode3D{};
    Vector4 color{};
    uiWidget* GetActiveWidget(){return active;}
    void DeclareLastDrawn(asNode* n){last=n;}
    void RegisterWidgetFocus(bool focused,f32,f32,f32,f32,uiWidget* w){has_focused_widget_=focused;active=w;}
    int sounds{},field_C8=12;
    f32 field_D4=.125f;
    bool Is3D(){return mode3D;}
    asCamera* GetCamera(){return &camera;}
    void* GetFont(int){return this;}
    Vector4& GetFGColor(int value){color.red=value;return color;}
    void PlaySound(int sound){assert(sound>=0 && sound<=2);++sounds;}
} manager;
Manager* MenuMgr(){return &manager;}
struct Time { f32 elapsed{}; f32 GetElapsed(){return elapsed;} } clockFixture;
Time* Sim(){return &clockFixture;}
LocString* AngelReadString(u32 id){
    if(id==513) return LOC_TEXT("0");
    assert(id==514 || id==515);
    return id==514 ? LOC_TEXT("off") : LOC_TEXT("on");
}
"""

HOST = r"""
bool input_active=false;
int g_MainWindow=1;
bool SDL_TextInputActive(int){return input_active;}
void SDL_StartTextInput(int){input_active=true;}
void SDL_StopTextInput(int){input_active=false;}
void Displayf(const char*){}
MetaClass* mmSlider::GetClass(){return nullptr;}
MetaClass* TextDropWidget::GetClass(){return nullptr;}
uiWidget::uiWidget():Menu(nullptr),MouseHit(0),MouseButton(0),Active(false),ReadOnly(0),Enabled(1),ToolTip(nullptr){}
void uiWidget::Disable(){}
void uiWidget::Enable(){}
void uiWidget::TurnOn(){}
void uiWidget::TurnOff(){}
void uiWidget::SetReadOnly(i32){}
f32 uiWidget::GetScreenHeight(){return 0;}
"""

CASES = r"""
void typeText(UITextField& field,const char* text){
    eqEvent e{};
    e.Key.Modifiers=1;
    for(;*text;++text){e.Key.Char=static_cast<u8>(*text);field.Action(e);}
}
int main(){
    eqEvent enter{},click{};
    enter.Key.Modifiers=1;enter.Key.Key=13;
    click.Mouse.Buttons=1;
    char title[]="A",other[]="B";
    int calls=0;
    {
        UILabel a,b;
        assert(a.ReadOnly && a.children==1);
        a.Init(LOC_TEXT(title),1,0,0,1,1,UI_LABEL_CENTER|1);
        b.Init(LOC_TEXT(title),1,0,0,1,1,UI_LABEL_VTOP);
        assert(a.text_->effects==3 && b.text_->effects==0);
        assert(UILabel::TextHeight==.125f && mmTextNode::measures==1);
        a.SetText(LOC_TEXT(other)); assert(a.text_->value==other);
        Sim()->elapsed=1; a.Update(); assert(a.text_->fg==0);
        Sim()->elapsed=1.125f; a.Update(); assert(a.text_->fg==3);
        Sim()->elapsed=2.25f; a.Update(); assert(a.text_->fg==1 && a.updates==3);
    }
    {
        UIButton b;
        b.card_=arnew Card2D();
        b.Init(LOC_TEXT(title),2,0,0,1,1,1,Callback{&calls});
        assert(b.children==1 && b.text_->effects==7 && b.text_->value==title);
        b.SetType(2); assert(b.text_->effects==3);
        b.SetType(0); assert(b.text_->effects==1);
        b.Switch(true); assert(b.card_->alpha==.25f && b.text_->fg==3);
        b.SetReadOnly(1); b.Action(enter); b.Action(click); assert(!calls && b.text_->fg==5);
        b.SetReadOnly(0); assert(!b.Active && !b.card_->alpha);
        b.Action(enter); b.Action(click); b.MouseButton=1; b.Action(click);
        assert(calls==2 && manager.sounds==2);
        b.Disable(); assert(!b.Enabled && !b.running);
        b.Enable(); assert(b.Enabled && b.running);
    }
    {
        UIToggleButton2 t;
        int value=0;
        t.Init(LOC_TEXT(title),&value,.25f,0,.5f,.2f,1,0,Callback{&calls});
        assert(t.children==2 && std::fabs(t.status_->x-.675f)<1e-6f && std::fabs(t.status_->w-.075f)<1e-6f);
        assert(!value && t.status_->value=="off");
        t.Action(enter); assert(value && t.status_->value=="on");
        t.Switch(false); assert(t.state_==2);
        t.Action(click); assert(!value && t.state_==1 && calls==4 && manager.sounds==5);
        t.state_=4; t.Action(enter); t.Switch(true); assert(!value && calls==4 && t.state_==4);
    }
    for(int layout:{-1,0,1}){
        UISlider s;
        s.Width=.5f;
        f32 value=.5f;
        int updates=0;
        s.Init(LOC_TEXT(title),&value,.125f,.125f,.5f,.2f,0,1,0,layout,0,1,Callback{&updates},nullptr);
        assert(s.children==(layout?2:1) && bool(s.text_)==bool(layout));
        assert(s.GetScreenHeight()>(layout<0?.125f:0.f) && s.GetFudgeWidth()>0);
        s.SetPosition(.25f,.25f);
        assert(s.top_==(layout<0?.375f:.25f));
        if(layout) assert(s.MinY==s.top_ && s.MaxX>.75f && s.MaxY>s.MinY);
        s.Switch(true); assert(s.slider_->highlighted_);
        eqEvent right=enter; right.Key.Key=0x27;
        s.Action(right);
        assert(value>.5f && updates==1 && !s.slider_->right_pressed_);
        s.Update(); s.Update(); assert(updates==2);
        s.MouseY=s.top_; s.MouseX=(s.start_+s.end_)/2; s.Action(click); s.Update();
        assert(std::fabs(value-.5f)<1e-6f && updates==3);
        s.EvalMouseXY(s.start_,s.bottom_); assert(value<.5f && updates==4);
        s.EvalMouseXY(s.end_,s.bottom_); assert(value==1 && updates==5);
        s.EvalMouseXY(s.right_+.001f,s.bottom_); assert(updates==5);
        value=.25f; s.Update(); assert(s.slider_->value_==.25f && updates==6);
        s.SetReadWrite(0); s.Action(right); assert(updates==6 && value==.25f && s.ReadOnly);
        s.SetReadWrite(1); assert(!s.ReadOnly && s.SetValue(2)==1 && value==2);
    }
    {
        mmToolTip tip;
        tip.text_=arnew mmTextNode();
        UIIcon icon;
        icon.ToolTip=&tip;
        char name[]="missing";
        icon.Init(name,.5f,.25f);
        f32 w=0,h=0;
        icon.GetHitArea(w,h);
        assert(w==.0625f && h>.08f && h<.09f && tip.text_->value==name);
        icon.Cull(); assert(pipeline.dst_x==400 && pipeline.dst_y==150);
        icon.Switch(true); icon.Update(); assert(icon.Active && icon.updates==1);
    }
    for(int layout:{-1,0,1}){
        UITextDropdown d;
        int value=0,changed=0;
        manager.mode3D=(layout==1);
        d.Init(LOC_TEXT(title),&value,.125f,.25f,.5f,.2f,"one|two|three",0,layout,0,Callback{&changed},other);
        assert(d.children==(layout==0?1:2) && bool(d.icon_)==(layout<0));
        assert(d.drop_y_==(layout==1?.375f:.25f) && d.height_==20 && d.right_==487);
        if(layout==1) assert(pipeline.req_width==.125f && pipeline.req_height==.375f);
        d.Switch(true); d.Cull(); assert(pipeline.src_y==20);
        d.Action(enter); d.Update(); d.Cull(); assert(d.focused_ && manager.last==d.DropWidget->dropdown_.get());
        assert(pipeline.src_y==40 && d.DropWidget->IsActive());
        eqEvent key=enter; key.Key.Key=0x28; d.CaptureAction(key);
        assert(d.DropWidget->highlight_==1 && !value && !changed);
        d.CaptureAction(enter); d.Update(); assert(value==1 && changed==1 && !d.focused_);
        d.Action(enter); key.Key.Key=27; d.CaptureAction(key); assert(!d.focused_ && changed==1);
        d.MouseX=.25f; d.MouseY=.05f; d.Action(click); assert(!d.focused_);
        d.MouseY=d.drop_y_; d.Action(click); assert(d.focused_);
        d.MouseY+=d.drop_height_*3.5f; d.CaptureAction(click); assert(changed==1 && d.focused_);
        d.MouseButton=1; d.CaptureAction(click); assert(changed==2 && value==2 && !d.focused_);
        d.Update(); value=1; d.Update(); assert(d.DropWidget->selected_==1 && changed==2);
        d.ReadOnly=1; d.Action(enter); assert(!d.focused_);
    }
    {
        UITextField f;
        char name[10]="old";
        int changed=0;
        f.Init(LOC_TEXT(title),name,.25f,.25f,.5f,.1f,9,40,3,12,0,Callback{&changed},nullptr);
        assert(f.children==2 && !f.TextNode && f.field_104==20 && f.DataSize==3);
        assert(!f.Enabled && f.Text->value==" old" && !input_active);
        f.Switch(true);
        assert(input_active && f.Enabled && manager.ime==&f);
        typeText(f,u8"é中🚙");
        assert(std::strcmp(name,u8"é中🚙")==0 && changed==3 && f.DataEnd==name+9);
        typeText(f,"X"); assert(changed==3 && f.DataEnd==name+9);
        eqEvent key=enter; key.Key.Key=8;
        f.Action(key); assert(!std::strcmp(name,u8"é中"));
        f.Action(key); assert(!std::strcmp(name,u8"é"));
        f.Action(key); f.Action(key); assert(!*name && f.DataEnd==name);
        typeText(f,"12345678"); typeText(f,u8"é");
        assert(!std::strcmp(name,"12345678") && changed==11);
        typeText(f,"\xf0\x9f"); assert(f.NeedsTrailByte==2);
        typeText(f,"Q"); assert(!std::strcmp(name,"12345678Q") && !f.NeedsTrailByte);
        typeText(f,"\xe4"); f.Switch(false);
        assert(!input_active && !f.NeedsTrailByte);
        f.Switch(true);
        char over[] = u8"abcdefgh中";
        f.SetField(over); assert(!std::strcmp(name,"abcdefgh") && f.DataEnd==name+8);
        f.SetField(name); assert(!std::strcmp(name,"abcdefgh"));
        f.Action(enter); assert(!f.Enabled && !input_active && changed==13);
    }
    {
        UITextField f;
        char name[41]{};
        int changed=0;
        f.Init(LOC_TEXT(title),name,0,0,.75f,.1f,55,0,0x55,12,0,Callback{&changed},nullptr);
        assert(f.field_100==40 && f.field_104==1 && f.TextNode && f.Text->y==.125f);
        assert(f.children==3 && !std::strcmp(f.DataFormat,"%40s"));
        f.Switch(true); assert(f.TextNode->fg==3);
        typeText(f,"a.1#"); assert(!std::strcmp(name,"a1") && !changed);
        f.Action(enter); assert(changed==1 && !f.Enabled);
        f.Flags=0x81; f.Switch(true);
        typeText(f,u8"中Z"); assert(!std::strcmp(name,"a1Z"));
        eqEvent key=enter; key.Key.Key=9; f.Action(key); assert(!f.Enabled);
        f.Flags=0x401; key.Key.Key=27; f.CaptureAction(key); assert(changed==3);
        f.LocString513=1; f.Switch(true); assert(manager.HasFocusedWidget());
        typeText(f,"q"); assert(!std::strcmp(name,"a1Z"));
        key.Key.Key=0; key.Key.Char='W'; f.CaptureAction(key); assert(!std::strcmp(name,"a1ZW"));
        f.Switch(false); assert(!manager.HasFocusedWidget() && !input_active);
    }
    {
        UITextField f;
        char name[2]{};
        int changed=0;
        f.Init(LOC_TEXT(title),name,0,0,.75f,.1f,-1,1,9,12,0,Callback{&changed},nullptr);
        assert(f.field_100==1 && f.TextNode && f.Text->x>.19f && f.Text->w<.56f);
        typeText(f,"a"); assert(!changed && !name[0]);
        f.Action(enter); assert(changed==1 && f.Enabled);
        f.Action(enter); assert(changed==2 && !f.Enabled);
    }
    assert(!mmTextNode::live);
}
"""

if __name__ == "__main__":
    unittest.main()
