"""Isolated synthetic settings, input remapping and controller menu tests."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import setup_controls, interface, input as input_unit
    from . import widgets
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, stage_headers
else:
    import setup_controls, interface, input as input_unit
    import widgets
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, stage_headers


SOURCE = ENGINE_ROOT / "code/midtown"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")


def body(path):
    text = (SOURCE / path).read_text()
    for module in (setup_controls, interface):
        if path in module.PORTS:
            text = module.PORTS[path][1](text)
    return re.sub(r"^(?:#pragma once|#include.*|define_dummy_symbol.*)$", "", text, flags=re.M)


def section(source, start, end):
    begin = source.index(start)
    return source[begin:source.index(end, begin)]


class GuardTests(unittest.TestCase):
    def test_unknown(self):
        with self.assertRaises(ValueError):
            setup_controls.generate("")


@unittest.skipUnless((SOURCE / "game.asm").is_file(), "requires local Open1560 sources")
class ControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cpp = setup_controls.generate((SOURCE / "game.asm").read_text())

    def test_headers(self):
        for path, (expected, transform) in setup_controls.PORTS.items():
            text = (SOURCE / path).read_text()
            self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), expected)
            self.assertNotEqual(text, transform(text))
            with self.assertRaises(ValueError):
                transform("")
        self.assertNotIn("$asc_", self.cpp)
        self.assertIn("LaunchJoyCpl();", self.cpp)
        self.assertNotIn("void ControlSetup::LaunchJoyCpl()", self.cpp)

    @unittest.skipUnless(shutil.which("c++"), "requires a 32-bit host compiler")
    def test_owner_interfaces(self):
        # Check the real declarations independently of the synthetic devices.
        TEST_ROOT.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(prefix="control-decls-", dir=TEST_ROOT) as tmp:
            stage = Path(tmp)
            stage_headers(stage)
            ports = {**widgets.PORTS, **setup_controls.PORTS}
            for name in ("mmwidget/manager.h", "mmwidget/textdrop.h", "mmui/controlbase.h"):
                ports[name] = interface.PORTS[name]
            for name in ("mminput/input.h", "mminput/io.h", "eventq7/event.h"):
                ports[name] = input_unit.PORTS[name]
            for name, (expected, patch) in ports.items():
                raw = (SOURCE / name).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), expected)
                # stage_headers uses symlinks to the immutable checkout.
                # Always replace the link with a newly written private file.
                private = stage / (name + ".private")
                with private.open("x") as generated:
                    generated.write(patch(raw.decode()))
                private.replace(stage / name)
            checks = r"""
static_assert(sizeof(ControlSetup) == sizeof(OptionsBase) + 0x40);
static_assert(sizeof(UICWArray) == sizeof(uiWidget) + 0x68);
static_assert(sizeof(UIControlWidget) == sizeof(uiWidget) + 0x44);
static_assert(sizeof(mmMouseSteerBar) == sizeof(asNode) + 0x24);
static_assert(offsetof(UICWArray, capture_result_) - offsetof(UICWArray, background_) == 0x44);
static_assert(offsetof(ControlSetup, warning_) - offsetof(ControlSetup, controls_) == 0x3c);
"""
            compiler = ["nice", "-n", "15", "c++", "-std=c++17", "-m32", "-Wno-invalid-offsetof",
                        "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                        "-include", "cfloat", "-include", "cstring", "-include", str(SOURCE / "arts_pch.h"),
                        "-I" + tmp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                        "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-", "-c", "-o", "controls.o"]
            subprocess.run(compiler, input=self.cpp + checks, text=True, check=True, cwd=tmp,
                           env=dict(os.environ, TMPDIR=tmp), timeout=45)
            if shutil.which("nm"):
                symbols = subprocess.check_output(["nm", "-C", "controls.o"], cwd=tmp, text=True)
                self.assertIn(" U ControlSetup::LaunchJoyCpl()", symbols)
                self.assertIn(" T ControlSetup::ControlSetup(int)", symbols)
                self.assertIn(" T mmInput::BuildCaptureIO(", symbols)

    @unittest.skipUnless(shutil.which(CXX), "requires native compiler")
    def test_native(self):
        constants = section(body("mminput/input.h"), "#define IO_FLAG_EVENT", "// ?InputConfiguration")
        controls = section(interface.CONTROL_OPTIONS, "ControlBase::ControlBase()", "PUControl::PUControl")
        io = section(body("mminput/io.cpp"), "b32 mmIO::CompareComponent", "void mmIO::GetDescription")
        classify = section(body("mminput/iodev.cpp"), "i32 mmIODev::GetComponentType", "void mmIODev::GetDescription")
        assign = section(input_unit.CORE, "void mmIODev::Assign(", "META_DEFINE_CHILD(")
        state = section(body("mmcityinfo/state.h"), "enum class mmInputType", "enum class mmCRGameClass")
        code = "\n".join((
            FIXTURE, constants, state, INPUT, io, classify, assign, MENU,
            body("mmui/controlbase.h"), body("mmeffects/mousesteerbar.h"),
            body("mmwidget/controlwidget.h"), body("mmwidget/cwarray.h"),
            body("mmui/dlg_ctrl.h"), body("mmui/control.h"), controls,
            *(body(path) for path in setup_controls.SOURCES),
            self.cpp[len(setup_controls.HEADERS):], CASES,
        ))
        TEST_ROOT.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(prefix="control-setup-", dir=TEST_ROOT) as root:
            exe = str(Path(root) / "check")
            subprocess.run(["nice", "-n", "15", CXX, "-std=c++17", "-O1", "-Wall", "-Wextra",
                            "-Werror", "-fsanitize=undefined,address", "-fno-sanitize-recover=all",
                            "-x", "c++", "-", "-o", exe], input=code, text=True, check=True)
            subprocess.run([exe], check=True, timeout=20)


FIXTURE = r"""
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <functional>
#include <memory>
#include <string>
#include <vector>
using u8=uint8_t;
using i32=int;
using u32=uint32_t;
using b32=bool;
using f32=float;
using LocString=const char;
#define LOC_TEXT(x) x
#define LOC_STRING(x) "controller"
#define ARTS_IMPORT
#define ARTS_EXPORT
#define ARTS_STDCALL
#define check_size(a,b)
const char* operator""_xconst(const char* value,size_t){return value;}
template<class T> using Ptr=std::unique_ptr<T>;
template<class T> using Rc=std::unique_ptr<T>;
struct Factory {template<class T> Ptr<T> operator->*(T* p){return Ptr<T>(p);}};
struct Arrays {template<class T> Ptr<T[]> operator->*(T* p){return Ptr<T[]>(p);}};
#define arnew Factory{}->* new
#define arnewa Arrays{}->* new
#define as_rc
struct Callback {
    std::function<void()> fn;
    Callback()=default;
    Callback(std::nullptr_t){}
    template<class T> Callback(T t):fn(t){}
    void Call(){if(fn)fn();}
};
struct eqEvent {
    struct {int Modifiers=0,Key=0;} Key;
    struct {int Buttons=0;} Mouse;
};
struct eqEventHandler {
    static eqEventHandler* SuperQ;
    int buttons_=0;
} events;
eqEventHandler* eqEventHandler::SuperQ=&events;
class mmIODev;
int errors=0;
void Errorf(const char*){++errors;}
"""


INPUT = r"""
struct State {mmInputType InputType=mmInputType::Keyboard; int EnableFF=0;} MMSTATE;
int InputConfiguration=1;
class mmIODev {
public:
    int Device=0, Component=0, IoType=ioType::Discrete;
    int GetComponentType(int,int);
    int SanityCheckioType(int,int,int);
    void Assign(int,int,int);
};
mmIODev devices[IOID_COUNT*IODEV_NUM_CONFIGS]{};
mmIODev* IODev=devices;
class mmIO {
public:
    unsigned IoIndex=0,Flags=IO_FLAG_DISCRETE;
    bool Changed=false,Enabled=true,MultiAssign=false;
    struct {const char* get(){return "fixture";}} Name;
    mmIODev& GetIODev(){return IODev[IoIndex+IOID_COUNT*InputConfiguration];}
    bool CompareComponent(i32);
    void GetDescription(char* dst,size_t size){std::snprintf(dst,size,"Key %d",GetIODev().Component);}
    void Assign(int dev,int key){GetIODev().Assign(dev,key,Flags);Changed=true;}
};
class mmInput {
public:
    mmIO IO[IOID_COUNT];
    eqEvent CaptureEvent;
    int HasForceFeedback=0,AutoReverse=0,HasCoolie=0;
    float UserSteeringSensitivity=1,ForceFeedbackScale=1,RoadForceScale=1,JoyDeadZone=.1f;
    int StateCaptured=0,CaptureDevice=0,CaptureComponent=0,LastUnassigned=-1;
    int want=0,defaults=0;
    bool connected=false;
    mmInput(){for(unsigned i=0;i<IOID_COUNT;++i)IO[i].IoIndex=i;}
    void Init(int type){InputConfiguration=(type>1&&!connected)?1:type;HasForceFeedback=InputConfiguration==2;}
    void CaptureState(int state){want=state;StateCaptured=0;}
    int ReturnStateCaptured(){return want?StateCaptured:0;}
    bool DeviceConnected(){return connected;}
    bool JoystickHasCoolie(){return connected;}
    float GetSteering(){return .5f;}
    void AutoSetup(){Init(static_cast<int>(MMSTATE.InputType));}
    void SetDefaultConfig(int id){assert(id==defaults++);}
    int BuildCaptureIO(int,mmIO*,eqEvent);
    int SanityCheck(mmIO*,int,int);
    int IsAlreadyAssigned(mmIO*,int,int,int);
    void AssignIO(mmIO*,int,int);
    void ForceAssignment(mmIO*);
} input;
mmInput* GameInput(){return &input;}
"""


MENU = r"""
struct asNode {
    bool visible=true;
    virtual ~asNode()=default;
    virtual void Cull(){}
    virtual void Update(){}
    virtual void Reset(){}
    void AddChild(asNode*){}
    void ActivateNode(){visible=true;}
    void DeactivateNode(){visible=false;}
};
struct uiWidget:asNode {
    float MinX=0,MinY=0,MaxX=0,MaxY=0,X=0,Y=0,Width=0,Height=0,MouseX=0,MouseY=0;
    bool Enabled=true,ReadOnly=false,Active=false;
    int field_6C=0,MouseButton=0;
    void Enable(){Enabled=true;}
    void Disable(){Enabled=false;}
    void SetEnabled(bool yes){Enabled=yes;}
    float GetScreenHeight(){return .05f;}
    virtual void TurnOn(){}
    virtual void TurnOff(){}
    virtual void Action(eqEvent){}
    virtual void CaptureAction(eqEvent){}
    virtual void Switch(bool){}
};
struct Vector4{Vector4(float=0,float=0,float=0,float=0){}};
class mmTextNode:public asNode {
public:
    std::string text;
    float x=0,y=0;
    void Init(float a,float b,float,float,int,int){x=a;y=b;}
    int AddText(void*,const char* value,int,float,float){text=value;return 0;}
    void SetPosition(int,float a,float b){x=a;y=b;}
    void SetString(int,const char* value){text=value;}
    void SetFGColor(Vector4&){}
};
class Card2D:public asNode {
public:
    void Init(void*,float,float,float,float,float){}
    void SetPosition(float,float){}
    void SetColor(Vector4){}
};
struct agiBitmap {
    int width=0;
    void Init(const char* name,float,float,int){width=std::strcmp(name,"mouse_bar")==0?100:20;}
    int GetWidth(){return width;}
    int GetHeight(){return 16;}
};
struct Pipeline {
    int x=0,y=0,copies=0;
    Rc<agiBitmap> CreateBitmap(){return Rc<agiBitmap>(new agiBitmap());}
    int GetWidth(){return 800;}
    int GetHeight(){return 600;}
    void CopyBitmap(int a,int b,agiBitmap*,int,int,int,int){x=a;y=b;++copies;}
} pipeData;
Pipeline* Pipe(){return &pipeData;}
struct CullManager {int count=0;void DeclareBitmap(asNode*,agiBitmap*){++count;}} renderer;
CullManager* CullMgr(){return &renderer;}
class VSWidget:public asNode {
public:
    int trough_steps_=20,calls=0;
    float width_=.04f,top_=.1f,bottom_=.8f,left_=.9f,right_=.94f,fraction=0;
    void Init(float,float,float,float,int*,Callback,int){}
    void SetTrough(float t){fraction=t;}
    void Switch(int,float,float){}
    int Action(eqEvent e,float,float,int){if(e.Key.Modifiers&&e.Key.Key==0x27){Inc();return 1;}return 0;}
    void Inc(){++calls;}
    void Dec(){--calls;}
};
struct Data {bool RetrieveWidgetData(int,int,float&,float&,float&,float&){return false;}} layout;
struct Pointer {int waits=0;void WaitForRelease(){++waits;}} cursor;
struct Manager {
    std::string controller_names_="test";
    int field_CC=16;
    float field_D8=.03f;
    Data* widget_array_=&layout;
    Pointer* pointer_=&cursor;
    uiWidget active;
    uiWidget* focus=nullptr;
    bool popup=false;
    uiWidget* GetActiveWidget(){return &active;}
    bool HasFocusedWidget(){return focus;}
    bool GetDialogMenu(){return popup;}
    Vector4 color;
    Vector4& GetFGColor(int){return color;}
    void* GetFont(int){return nullptr;}
    void* GetCamera(){return nullptr;}
    void RegisterWidgetFocus(bool,float,float,float,float,uiWidget* w){focus=w;}
    void Flush(){}
} manager;
Manager* MenuMgr(){return &manager;}
class UISlider:public uiWidget {public:float* value=nullptr;Callback cb;};
class UITextDropdown:public uiWidget {
public:
    int* value=nullptr;
    Callback cb;
    int mask=0;
    void SetDisabledMask(int v){mask=v;}
};
class UIBMButton:public uiWidget {
public:
    int* value=nullptr;
    Callback cb;
    std::string name;
};
class UICWArray;
class UIMenu:public asNode {
public:
    static constexpr float WIDGET_WIDTH=.4f,WIDGET_HEIGHT=.05f,UI_LEFT_MARGIN=.1f,UI_TOP_MARGIN=.2f;
    int menu_id_=5,widget_count_=0,bstate=-1,updates=0;
    float menu_x_=0,menu_y_=0;
    std::vector<Ptr<uiWidget>> widgets;
    std::string name;
    void AssignName(const char* s){name=s;}
    void SetBstate(int state){bstate=state;}
    void Update() override{++updates;}
    virtual void PreSetup(){}
    void AddWidget(uiWidget* p,const char*,float,float,float,float,int,const char*){widgets.emplace_back(p);}
    void ScaleWidget(float&,float&,float&,float&){}
    UICWArray* AddCWArray(int,float,float,float,float,int,Callback);
    UITextDropdown* AddTextDropdown(int,const char*,int* value,float,float,float,float,std::string,int,int,int,Callback cb,char*){
        auto* w=new UITextDropdown;widgets.emplace_back(w);w->cb=cb;w->value=value;return w;
    }
    UISlider* AddSlider(int,const char*,float* v,float,float,float,float,float,float,int,int,int,int,Callback cb){
        auto* w=new UISlider;widgets.emplace_back(w);w->value=v;w->cb=cb;return w;
    }
    UIBMButton* AddBMButton(int,const char* n,float,float,int,Callback cb,int* v,int,int){
        auto* w=new UIBMButton;widgets.emplace_back(w);w->value=v;w->name=n;w->cb=cb;return w;
    }
};
class OptionsBase:public UIMenu {
public:
    char field_44[20]{};
    struct Profile {
        State saved{};
        void GetControls(){saved=MMSTATE;}
        void SetControls(){MMSTATE=saved;input.Init(static_cast<int>(MMSTATE.InputType));}
        void DefaultControls(){saved=State{};}
    } Config;
    OptionsBase(int){}
    virtual void DoneAction()=0;
    virtual void CancelAction()=0;
    virtual void ResetDefaultAction()=0;
    virtual void StoreCurrentSetup()=0;
};
class PUMenuBase:public UIMenu {public: PUMenuBase(int,float,float,float,float,char*){}};
"""


CASES = r"""
// A test trap makes any accidental host device request a failure.
void ControlSetup::LaunchJoyCpl(){assert(false);}

void testCapture(){
    eqEvent e{};
    InputConfiguration=2;
    auto& io=input.IO[IOID_HORN];
    auto& dev=io.GetIODev();
    for(int i=1;i<=32;++i) {
        const auto result=input.BuildCaptureIO(MM_POLL_JOYSTICK|0x100|i,&io,e);
        assert(result==1&&dev.Device==mmIODevice::Joystick1&&dev.IoType==ioType::Discrete);
        assert(dev.Component==(i<=12?mmJoyInput::JButton1+i-1:mmJoyInput::JButton13+i-13));
        assert(dev.Component<mmJoyInput::ZaxisUp||dev.Component>=mmJoyInput::JButton13);
    }
    assert(dev.Component==mmJoyInput::JButton32);
    assert(!input.BuildCaptureIO(MM_POLL_JOYSTICK|0x100|33,&io,e));
    assert(!input.BuildCaptureIO(MM_POLL_JOYSTICK|0x100,&io,e));
    assert(dev.Component==mmJoyInput::JButton32);
    assert(input.BuildCaptureIO(MM_POLL_JOYSTICK|0x200|13,&io,e)==1);
    assert(dev.Device==mmIODevice::Joystick2 && dev.Component==mmJoyInput::JButton13);
    auto& steering=input.IO[IOID_STR];
    steering.GetIODev().IoType=ioType::Continuous;
    steering.Flags=IO_FLAG_CONTINUOUS;
    for(int direction=17;direction<=20;++direction){
        assert(input.BuildCaptureIO(MM_POLL_JOYSTICK|MM_POLL_JOY_AXES_INDEX|direction,&steering,e)==1);
        assert(steering.GetIODev().Component==(direction<=18?mmJoyInput::Xaxis:mmJoyInput::Yaxis));
    }
    assert(!input.BuildCaptureIO(MM_POLL_KEYBOARD|23,&steering,e));
    auto& throttle=input.IO[IOID_THROT];
    throttle.Flags=IO_FLAG_DISCRETE|IO_FLAG_CONTINUOUS;
    assert(input.BuildCaptureIO(MM_POLL_JOYSTICK|MM_POLL_JOY_AXES_INDEX|mmJoyInput::Yaxis,&throttle,e)==2);
    assert(throttle.GetIODev().IoType==ioType::Discrete);
    assert(steering.GetIODev().Component==mmJoyInput::Yaxis);
    input.ForceAssignment(&throttle);
    assert(throttle.GetIODev().IoType==ioType::Continuous && !steering.GetIODev().Device);
    assert(!input.BuildCaptureIO(MM_POLL_KEYBOARD,&io,e));
    assert(!input.BuildCaptureIO(MM_POLL_KEYBOARD|0x100,&io,e));
    assert(input.BuildCaptureIO(MM_POLL_MOUSE|1,&io,e)==1);
    assert(dev.Device==mmIODevice::Mouse && dev.Component==1);
    assert(input.BuildCaptureIO(MM_POLL_MOUSE|3,&io,e)==0);
    assert(input.BuildCaptureIO(0,&io,e)==0);
    InputConfiguration=0;
    auto& map=input.IO[IOID_MAP];
    assert(input.BuildCaptureIO(MM_POLL_KEYBOARD|34,&map,e)==1);
    assert(input.BuildCaptureIO(MM_POLL_KEYBOARD|34,&io,e)==2);
    assert(input.LastUnassigned==0 && map.GetIODev().Component==34);
    input.ForceAssignment(&io);assert(io.GetIODev().Component==34 && map.GetIODev().Device==0 && map.Changed);
    io.MultiAssign=true;assert(!input.BuildCaptureIO(MM_POLL_KEYBOARD|34,&map,e));io.MultiAssign=false;
    InputConfiguration=1;
}

int main(){
    testCapture();
    ControlSetup menu(5);
    assert(menu.name=="Control Options"&&!std::strcmp(menu.field_44,"onav_cont")&&menu.bstate==0);
    assert(menu.devices_->mask==-4 && !menu.feedback_->Enabled);
    menu.PreSetup();assert(!menu.controls_.steering_->Enabled && !menu.controls_.feedback_->Enabled);
    input.connected=true;menu.PreSetup();assert(!menu.devices_->mask);
    *menu.devices_->value=2;menu.devices_->cb.Call();
    assert(MMSTATE.InputType==mmInputType::Joystick&&menu.pov_->Enabled&&menu.calibrate_->Enabled);
    assert(menu.feedback_->Enabled&&!menu.controls_.feedback_->Enabled&&!menu.controls_.road_->Enabled);
    MMSTATE.EnableFF=1;menu.feedback_->cb.Call();assert(menu.controls_.feedback_->Enabled&&menu.controls_.road_->Enabled);
    *menu.controls_.steering_->value=.5f;menu.controls_.steering_->cb.Call();assert(input.UserSteeringSensitivity==2.f);
    *menu.devices_->value=4;menu.devices_->cb.Call();
    assert(MMSTATE.InputType==mmInputType::Wheel2Axis&&!menu.pov_->Enabled&&menu.calibrate_->Enabled);
    *menu.devices_->value=3;menu.devices_->cb.Call();
    assert(MMSTATE.InputType==mmInputType::Gamepad&&!menu.pov_->Enabled&&!menu.controls_.steering_->Enabled);
    *menu.devices_->value=0;menu.devices_->cb.Call();
    assert(MMSTATE.InputType==mmInputType::Mouse&&!menu.calibrate_->Enabled&&menu.controls_.steering_->Enabled);
    input.connected=false;*menu.devices_->value=2;menu.devices_->cb.Call();
    assert(InputConfiguration==1&&menu.input_type_==1&&MMSTATE.InputType==mmInputType::Keyboard);
    menu.CancelAction();assert(!MMSTATE.EnableFF && menu.input_type_==1);
    menu.ResetDefaultAction();assert(input.defaults==5);
    menu.Update();assert(menu.updates==1&&menu.steering_==.5f);
    menu.mouse_bar_->Update();menu.mouse_bar_->Cull();
    assert(renderer.count==2&&pipeData.copies==2&&pipeData.x==80+5+35+17&&pipeData.y==510-16);
    auto& rows=*menu.assignments_;
    assert(rows.count_==33&&rows.rows_==17&&rows.enabled_count_==33&&rows.scroll_->visible);
    input.IO[0].Enabled=false;input.IO[1].MultiAssign=true;
    rows.Redraw();
    assert(rows.enabled_count_==31&&rows.row_indices_[0]==2&&!rows.controls_[0].visible);
    rows.position_=20;rows.VScrollCB();assert(rows.first_==14&&rows.row_indices_[16]==32);
    rows.Reset();rows.Redraw();assert(!rows.first_&&rows.row_indices_[16]==18);
    eqEvent e{};e.Key={1,0x27};rows.Action(e);assert(rows.scroll_->calls==1);
    e.Key={};e.Mouse.Buttons=1;rows.MouseX=rows.x_+.01f;rows.MouseY=rows.y_+rows.row_height_*.5f;
    rows.Action(e);assert(rows.active_==&rows.controls_[2]&&rows.capturing_&&input.want&&manager.focus==rows.active_);
    events.buttons_=1;rows.Update();assert(rows.wait_release_);
    events.buttons_=0;rows.Update();assert(!rows.wait_release_);
    manager.popup=true;input.StateCaptured=MM_POLL_KEYBOARD|37;rows.Update();
    assert(input.StateCaptured && rows.capturing_);manager.popup=false;rows.Update();
    assert(!input.want&&!rows.capturing_&&!manager.focus&&cursor.waits==1);
    assert(rows.active_->description_->text=="Key 37");
    rows.EnterCapture(3);input.StateCaptured=MM_POLL_KEYBOARD|37;rows.CheckCapture();
    assert(menu.warning_==1 && rows.capturing_&&rows.capture_result_==2);
    menu.VerifyBadAssignment();
    assert(!menu.warning_&&!rows.capturing_&&input.IO[2].GetIODev().Device==0);
    assert(input.IO[3].GetIODev().Component==37);
    rows.EnterCapture(2);input.StateCaptured=MM_POLL_KEYBOARD|0x3b;rows.CheckCapture();assert(menu.warning_==2);
    menu.VerifyBadAssignment();assert(!input.want && !menu.warning_);
    assert(!input.IO[2].GetIODev().Device && input.IO[3].GetIODev().Component==37);
    rows.EnterCapture(2);input.StateCaptured=MM_POLL_KEYBOARD|37;rows.CheckCapture();assert(menu.warning_==1);
    menu.CancelBadAssignment();assert(!input.want && !menu.warning_);
    assert(!input.IO[2].GetIODev().Device && input.IO[3].GetIODev().Component==37);
    rows.EnterCapture(2);input.StateCaptured=MM_POLL_KEYBOARD|1;rows.CheckCapture();assert(!input.want);
    for(auto& io:input.IO)io.Enabled=false;
    rows.Redraw();rows.SetVScrollPos();rows.VScrollCB();
    assert(!rows.enabled_count_&&!rows.position_&&rows.row_indices_[0]==-1&&!rows.scroll_->visible);
    rows.Action(e);assert(!rows.capturing_);
    rows.MouseY=rows.MaxY;rows.Action(e);assert(!rows.capturing_);
    Dialog_ControlAssign dialog(21,0,0,0,0,nullptr);
    assert(dialog.widgets.size()==2 && dialog.name=="Control Warning" && dialog.bstate==0);
}
"""


if __name__ == "__main__":
    unittest.main()
