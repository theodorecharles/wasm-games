"""32-bit owner declaration checks and local UI tests with synthetic input only."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import controls, interface, launcher, select_menu, widgets, test_controls
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import controls, interface, launcher, select_menu, widgets, test_controls
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
ASM = CODE / "game.asm"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")


class SelectionMenu(unittest.TestCase):
    def test_revision(self):
        with self.assertRaises(ValueError):
            select_menu.generate("")

    @unittest.skipUnless(ASM.is_file() and shutil.which(CXX), "requires the supplied headers and C++")
    def test_declarations(self):
        asm = ASM.read_text()
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="select-menu-", dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            ports = {**select_menu.PORTS, **widgets.PORTS, **controls.PORTS, "mmui/netselect.h": launcher.PORTS["mmui/netselect.h"]}
            for name in ("mmwidget/manager.h", "mmwidget/textdrop.h"):
                ports[name] = interface.PORTS[name]
            # The normal stage_engine.py platform types replace the DirectPlay header.
            ports["mmnetwork/network.h"] = (
                "d9ca2be2c6ccd1026dbfc3553bd877974bd20cd6d21bbcb038e343dd2cc9056e",
                lambda s: s.replace("#include <dplobby.h>", '#include "platform_types.h"'))
            for name, (digest, transform) in ports.items():
                data = (CODE / name).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                target = stage / name
                private = target.with_suffix(".private")
                with private.open("x") as handle:
                    handle.write(transform(data.decode()))
                private.replace(target)
            compiler = ["nice", "-n", "15", CXX, "-std=c++17", "-m32", "-Wno-invalid-offsetof",
                        "-ffp-contract=off", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                        "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem")]
            def compile_unit(source):
                subprocess.run(compiler + ["-x", "c++", "-c", "-", "-o", "menu.o"], cwd=tmp,
                               env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=45,
                               input=source)

            menu = select_menu.generate(asm)
            compile_unit(menu)
            if shutil.which("nm"):
                def imports():
                    output = subprocess.check_output(["nm", "-uC", "menu.o"], cwd=tmp, text=True)
                    return set(output.splitlines())

                current = imports()
                # Compare the local clear routine to the already translated menu.
                # All three downstream calls must stay within this object.
                for method in ("NetSelectMenu::SetSession(", "NetSelectMenu::GetSessions(", "UITextScroll::SetText("):
                    self.assertFalse(any(method in line for line in current))
                begin = menu.index("void mmInterface::ClearSessions()")
                end = menu.index("void NetSelectMenu::ClearProtocol()", begin)
                compile_unit(menu[:begin] + menu[end:])
                self.assertEqual(current, imports())
            compile_unit(controls.generate(asm))

    @unittest.skipUnless(ASM.is_file() and shutil.which(CXX), "requires the supplied headers and C++")
    def test_local_menu(self):
        menu = select_menu.generate(ASM.read_text())
        menu = menu[:menu.index('#include "eventq7/event.h"')]
        self.assertNotIn("$asc_", menu)
        for name in ("BuildComs", "SetComs", "GetCommPack", "BuildAllTheModemWidgets", "SetIPAddress",
                     "IPAddressCallback", "SetPhoneNumber", "DisableSessions", "WidgetSwitch"):
            self.assertNotIn("NetSelectMenu::" + name, menu)
        self.assertEqual(menu.count("NETMGR."), 1)
        # Replace only external imports with test observations. Nothing is
        # linked to a transport implementation, system or game services.
        self.assertEqual(menu.count("BuildAllTheModemWidgets("), 1)
        menu = menu.replace("BuildAllTheModemWidgets(", "observeOptions(")
        menu = menu.replace("NETMGR.GetNetworkCaps()", "readFixtureFlags()")
        header = launcher.PORTS["mmui/netselect.h"][1]((CODE / "mmui/netselect.h").read_text())
        header = header[header.index("struct NETCOMMPACK;"):]
        original = (CODE / "mmui/netselect.cpp").read_text()
        original = original[original.index("void NetSelectMenu::AddWidgetToList"):]
        unit = HOST + header + original + re.sub(r"^#include.*$", "", menu, flags=re.M) + CASES
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="select-input-", dir=TEST_ROOT) as tmp:
            options = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=45)
            subprocess.run(["nice", "-n", "15", CXX, "-m32", "-std=c++17", "-msse2", "-mfpmath=sse",
                            "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", "menu"], input=unit, **options)
            for flags in range(8):
                subprocess.run(["./menu", str(flags)], **options)


    @unittest.skipUnless(ASM.is_file() and shutil.which(CXX), "requires owner source and C++")
    def test_scroll(self):
        asm = ASM.read_text()
        body = select_menu.generate(asm)
        clear = body[body.index("UITextScroll* NetSelectMenu::GetSessions()"):body.index("void NetSelectMenu::ClearProtocol()")]
        body = body[body.index('#include "eventq7/event.h"'):]
        actual = widgets.generate(asm)
        code = test_controls.FIXTURE
        # Capture callbacks and positions with the real generated scrollbar.
        callbacks = HOST[HOST.index("struct Callback {"):HOST.index("struct uiWidget {")]
        code = "#include <functional>\n" + code[:code.index("struct Callback {")] + callbacks + code[code.index("union eqEvent {"):]
        code = code.replace("struct Manager {", SCROLL_LAYOUT)
        for name in ("widget", "vswidget", "tscroll"):
            header = f"mmwidget/{name}.h"
            source = (CODE / header).read_text()
            if header in widgets.PORTS:
                source = widgets.PORTS[header][1](source)
            if header in select_menu.PORTS:
                source = select_menu.PORTS[header][1](source)
            code += re.sub(r"^#.*$", "", source[source.index("#pragma once"):], flags=re.M).replace("private:", "public:")
        code += SCROLL_MENU
        for name, marker in (("widget", "void uiWidget::Action"), ("tscroll", "void UITextScroll::InitVScroll")):
            original = (CODE / f"mmwidget/{name}.cpp").read_text()
            code += original[original.index(marker):] + "\n"
        ui = interface.MENU_LIFECYCLE
        code += ui[ui.index("uiWidget::uiWidget()"):ui.index("UIMenu::UIMenu(")]
        code += actual[actual.index("void uiWidget::Enable()"):actual.index("sfPointer::sfPointer()")]
        code += actual[actual.index("namespace {\ntemplate<class Bar>"):actual.index("UIVScrollBar::UIVScrollBar()")]
        code += actual[actual.index("VSWidget::VSWidget()"):]
        code += re.sub(r"^#include.*$", "", body, flags=re.M) + clear + SCROLL_CASES
        TEST_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="select-scroll-", dir=TEST_ROOT) as tmp:
            options = dict(cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=45)
            subprocess.run(["nice", "-n", "15", CXX, "-m32", "-std=c++17", "-msse2", "-mfpmath=sse",
                            "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                            "-fno-sanitize-recover=all", "-x", "c++", "-", "-o", "scroll"], input=code, **options)
            subprocess.run(["./scroll"], **options)


SCROLL_LAYOUT = r"""
struct Layout {
    bool retrieve=false;
    bool RetrieveWidgetData(int id,int count,f32&,f32&,f32&,f32&){
        assert(id==11 && !count);
        return retrieve;
    }
} layout;
struct Manager {
    Layout* widget_array_=&layout;
"""

SCROLL_MENU = r"""
MetaClass* VSWidget::GetClass(){return nullptr;}
constexpr const char* operator""_xconst(const char* s,size_t){return s;}
class UIMenu:public asNode {
public:
    int menu_id_=11,widget_count_=0;
    float menu_x_=.125f,menu_y_=.25f;
    void ScaleWidget(f32&,f32&,f32&,f32&){}
    void AddWidget(uiWidget* w,const char* name,f32,f32,f32,f32,int id,const char*){
        assert(w && id==9 && !std::strcmp(name,"textscroll"));
    }
    UITextScroll* AddTextScroll(i32,void*,f32,f32,f32,f32,string,i32,i32*,Callback);
};
struct NetSelectMenu {
    UITextScroll* sessions_;
    i32 session_id_;
    UITextScroll* GetSessions();
    i32 GetSessionID();
    void SetSession(char*,i32);
};
struct mmInterface {NetSelectMenu* MenuNetSelect;void ClearSessions();};
"""

SCROLL_CASES = r"""
int main(){
    UIMenu menu;
    eqEvent click{},right{};
    click.Mouse.Buttons=1;
    right.Key.Modifiers=1;right.Key.Key=0x27;
    int selection=0,changed=0;
    layout.retrieve=true;
    {
        Ptr<UITextScroll> s(menu.AddTextScroll(9,nullptr,.125f,0,.5f,.1f,"a|b|c|d|e",8,&selection,[&]{++changed;}));
        assert(s->MinX==.25f && s->MinY==.25f && s->Width==.5f && s->Height==1);
        assert(s->MaxX>.75f && s->MaxY==1.25f && s->field_6C==1);
        assert(selection==-1 && mmTextNode::live==8 && s->rows_[4].value=="e" && s->rows_[5].value.empty());
        s->Switch(true);assert(s->Active && s->bar_->highlighted_);
        s->MouseX=.35f; s->MouseY=.45f; s->Action(click);
        assert(selection==1 && changed==1 && s->rows_[1].fg==4);
        s->MouseY=1.15f; s->Action(click);
        assert(selection==1 && changed==1);
        assert(s->GetHit(.35f,1.25f)==-1);
        s->SetText(-1,LOC_TEXT("bad"));s->SetText(5,LOC_TEXT("bad"));
        s->SetText(1,LOC_TEXT("new"));assert(s->rows_[1].value=="new");
        NetSelectMenu view{s.get(),selection};
        mmInterface interface{&view};
        char text[]="local";
        view.SetSession(text,-1); view.SetSession(text,5); view.SetSession(nullptr,2);
        assert(s->rows_[0].value=="a" && s->rows_[2].value=="c" && s->rows_[5].value.empty());
        interface.ClearSessions();
        for(int i=0;i<5;++i){
            assert(s->rows_[i].value=="....." && !std::strcmp(s->lines_[i].get(),"....."));
        }
        assert(s->rows_[5].value.empty() && s->rows_[7].value.empty());
        assert(selection==1 && changed==1 && s->rows_[1].fg==4);
        view.SetSession(text,4); assert(s->rows_[4].value=="local");
        interface.ClearSessions(); s->FillScroll();
        assert(s->rows_[4].value=="....." && selection==1 && changed==1);
        s->Recalc("x"); assert(selection==-1 && mmTextNode::live==8);
        assert(s->rows_[0].value=="x" && s->rows_[1].value.empty());
        s->Recalc("0|1|2|3|4|5|6|7|8|9|10|11");
        s->SetText(11,LOC_TEXT("last"));
        assert(s->rows_[7].value=="7");
        for(int i=0;i<50;++i)s->Action(right);
        assert(s->first_==4 && s->rows_[7].value=="last");
        s->MouseY=.3125f;s->Action(click); assert(selection==4 && changed==2);
        s->SetText(4,LOC_TEXT("visible")); assert(s->rows_[0].value=="visible");
        s->SetText(0,LOC_TEXT("other")); assert(s->rows_[0].value=="visible");
        s->Recalc("a|b");assert(s->first_==0 && selection==-1);
    }
    assert(mmTextNode::live==0);
    layout.retrieve=false;
    {
        Ptr<UITextScroll> empty(menu.AddTextScroll(9,nullptr,0,0,-1,-1,"",0,&selection,[&]{++changed;}));
        empty->Action(click); assert(selection==-1 && changed==2 && !empty->Height);
    }
    assert(mmTextNode::live==0);
}
"""


HOST = r"""
#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <memory>
#include <string>
#include <array>
#define ARTS_IMPORT
#define ARTS_EXPORT
#define check_size(T,N) static_assert(sizeof(T)==N)
using i32=int;
using u8=unsigned char;
using f32=float;
template<class T> using Ptr=std::unique_ptr<T>;
struct Maker { template<class T> Ptr<T> operator->*(T* p){return Ptr<T>(p);} };
#define arnew Maker{}->*new
constexpr const char* operator""_xconst(const char* s,size_t){return s;}
struct LocString {char Text[1];};
#define LOC_TEXT(s) reinterpret_cast<LocString*>(const_cast<char*>(s))
LocString* AngelReadString(int id){
    assert(id==401 || id==402);
    return id==401?LOC_TEXT("Player"):LOC_TEXT("Label");
}
struct string {
    Ptr<std::string> data;
    i32 capacity{};
    string(const char* s=""):data(new std::string(s)){}
    void Init(i32 n){capacity=n;}
    string& operator=(const char* value){*data=value;return *this;}
};
struct Callback {
    std::function<void()> action;
    int pad{};
    Callback()=default;
    template<class T> Callback(T t):action(t){}
    void Call(){if(action) action();}
};
check_size(Callback,0x14);
check_size(string,8);
struct uiWidget {
    f32 X{},Y{};
    bool off{};
    void TurnOff(){off=true;}
};
struct UIBMButton:uiWidget {
    i32 id{},group{},choice{};
    i32* bound{};
    std::string name;
    Callback action,focus;
    bool killed{};
    f32 GetScreenHeight(){return .05f;}
    void Kill(){killed=true;}
    void Unkill(){killed=false;}
};
struct UITextField {
    char* text{};
    Callback enter;
    void SetField(char* value){
        const auto length=std::min<size_t>(12,std::strlen(value));
        std::memmove(text,value,length);
        text[length]=0;
    }
};
struct UITextScroll {
    Callback enter;
    i32* selected{};
    i32 updated=-1;
    std::string last;
    int writes{};
    bool init{};
    void InitVScroll(f32 x,f32 y,f32 w){assert(x==0 && y==0 && w==0);init=true;}
    void SetText(i32 i,LocString* value){assert(value);updated=i;last=value->Text;++writes;}
};
struct mmTextNode {
    f32 top{};
    void Init(f32 x,f32 y,f32 w,f32 h,i32 n,i32 flags){
        assert(x==.1f && w==.4f && h==.15f && n==1 && !flags);
        top=y;
    }
    void AddText(void* font,LocString* text,i32 flags,f32 x,f32 y){
        assert(font && !text->Text[0] && flags==0x34 && !x && !y);
    }
};
class NetSelectMenu;
struct mmInterface {NetSelectMenu* MenuNetSelect;void ClearSessions();};
struct State {char NetName[40]{};} MMSTATE;
struct Nav {
    f32 x{},y{};
    void SetPrevPos(f32 a,f32 b){x=a;y=b;}
};
struct Manager {
    f32 field_D4=.05f;
    Nav nav;
    void* GetFont(i32 id){assert(id==16);return this;}
    Nav* GetNavBar(){return &nav;}
} manager;
Manager* MenuMgr(){return &manager;}
struct Inspection {
    std::array<UIBMButton,7> buttons;
    UITextField name;
    UITextScroll scroll;
    uiWidget spot;
    int used{},lookup{},focus{},state{-1},shows{};
    bool label{},options{};
} inspect;
i32 fixtureFlags;
i32 readFixtureFlags(){++inspect.lookup; return fixtureFlags;}
void observeOptions(f32 x,f32 y,f32 w,f32 h,char* options){
    assert(std::fabs(x-.55f)<1e-6f && y==.2f && w==.4f && h==.05f && *options);
    inspect.options=true;
}
void Displayf(const char* fmt,const char* name){assert(fmt && name);++inspect.shows;}
struct UIMenu {
    u8 pad[0x8c]{};
    static constexpr f32 UI_LEFT_MARGIN=.1f, UI_TOP_MARGIN=.2f;
    UIMenu(i32 id){assert(id==22);}
    virtual ~UIMenu()=default;
    virtual void PreSetup(){}
    virtual void PostSetup(){}
    void AssignName(LocString* name){assert(name && name->Text[0]);}
    void SetFocusWidget(i32 id){inspect.focus=id;}
    void SetBstate(i32 state){inspect.state=state;}
    UITextField* AddTextField(i32 id,LocString* title,char* data,f32 x,f32 y,f32 w,f32 h,i32 limit,
                               i32 lines,i32 flags,i32 font,i32 mode,Callback enter){
        assert(id==-1 && title && x==.1f && y==.2f && std::fabs(w-.24f)<1e-6f && h==.05f);
        assert(limit==12 && lines==1 && flags==0x37 && !font && !mode);
        inspect.name={data,enter};
        return &inspect.name;
    }
    UIBMButton* AddBMButton(i32 id,const char* name,f32 x,f32 y,i32 type,Callback action,
                            i32* bound,i32 choice,i32 group,Callback focus=nullptr){
        auto& b=inspect.buttons.at(inspect.used++);
        b.id=id; b.name=name; b.X=x; b.Y=y; b.choice=choice; b.group=group; b.bound=bound;
        b.action=action; b.focus=focus;
        assert(group==0 && type==(inspect.used<=5?6:4));
        return &b;
    }
    void AddBMLabel(i32 id,char* label,string* names,f32 x,f32 y,i32* value){
        inspect.label=true;
        assert(id==-1 && *label && names->capacity==150 && x==.6531f && y==.223f && *value==-1);
    }
    UITextScroll* AddTextScroll(i32 id,void* font,f32 x,f32 y,f32 w,f32 h,string values,
                                 i32 rows,i32* selected,Callback enter){
        assert(id==-1 && font && x==.1f && y==.7f && w==.3f && h==.3f && rows==8);
        assert(!values.data->empty());
        inspect.scroll.enter=enter;
        inspect.scroll.selected=selected;
        return &inspect.scroll;
    }
    uiWidget* AddHotSpot(i32 id,const char* name,f32 x,f32 y,f32 w,f32 h){
        assert(id==107 && *name && !w && !h);
        inspect.spot={x,y,false};
        return &inspect.spot;
    }
};
check_size(UIMenu,0x90);
"""

CASES = r"""
int main(int argc,char** argv){
    assert(argc==2);
    fixtureFlags=std::atoi(argv[1]);
    if(fixtureFlags&1) std::strcpy(MMSTATE.NetName,"Tester");
    NetSelectMenu menu(22);
    assert(inspect.options && inspect.label && inspect.state==0 && inspect.focus==-1);
    assert(inspect.name.text==menu.net_name_);
    assert(!std::strcmp(menu.net_name_,fixtureFlags&1?"Tester":"Player"));
    assert(menu.GetSessions()==&inspect.scroll && inspect.scroll.init);
    assert(!std::strcmp(menu.session_label_,"Label"));
    assert(inspect.spot.off && inspect.used==7 && menu.GetHostJoin()==201);
    assert(std::fabs(menu.description_->top-.605f)<1e-6f);
    const int ids[]={108,100,102,103,104};
    const int lookup[]={1,0,2,3,4};
    for(int i=0;i<5;++i){
        UIBMButton& b=inspect.buttons[i];
        assert(b.id==ids[i] && b.choice==ids[i] && b.bound==&menu.protocol_);
        assert(std::fabs(b.Y-(.305f+.05f*i))<1e-6f);
        b.focus.Call(); assert(menu.description_index_==lookup[i]);
    }
    menu.FocusDescription(101); assert(menu.description_index_==4);
    menu.host_->action.Call(); assert(menu.GetHostJoin()==200);
    menu.join_->action.Call(); assert(menu.GetHostJoin()==201);
    menu.PreSetup();
    assert(inspect.lookup==1 && manager.nav.x==.9f && manager.nav.y==.9f);
    assert(menu.ipx_->killed==!(fixtureFlags&1));
    assert(menu.tcp_->killed==!(fixtureFlags&2));
    assert(menu.modem_->killed==!(fixtureFlags&4));
    menu.PostSetup(); assert(!manager.nav.x && !manager.nav.y);
    menu.PreSetup(); assert(inspect.lookup==1);
    menu.SetSerialButton(0); assert(menu.serial_->killed);
    menu.SetSerialButton(1); assert(!menu.serial_->killed);
    int cleared=0,named=0,joined=0;
    menu.on_protocol_=[&]{assert(!menu.protocol_);++cleared;};
    menu.on_join_=[&]{++joined;};
    menu.on_name_=[&]{++named;};
    menu.protocol_=102; menu.ClearProtocol(); assert(cleared==1);
    char local[]="Local";
    menu.SetNetname(local); menu.SetNetname(menu.net_name_); assert(!std::strcmp(menu.net_name_,local));
    inspect.name.enter.Call(); assert(named==1 && inspect.shows==1);
    *inspect.scroll.selected=4; assert(menu.GetSessionID()==4);
    menu.SetSession(local,4); menu.SetSession(local,5); assert(inspect.scroll.updated==4);
    mmInterface interface{&menu};
    const auto writes=inspect.scroll.writes;
    menu.protocol_=108;
    interface.ClearSessions();
    assert(inspect.scroll.writes==writes+5 && inspect.scroll.updated==4 && inspect.scroll.last==".....");
    assert(!joined && menu.protocol_==108 && menu.GetSessionID()==4);
    inspect.scroll.enter.Call(); assert(joined==1);
}
"""

if __name__ == "__main__":
    unittest.main()
