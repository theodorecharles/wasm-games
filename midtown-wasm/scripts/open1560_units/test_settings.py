"""Synthetic host checks for the supplied Open1560 settings and quality controls."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

if __package__:
    from . import settings
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import settings
    from test_paths import ENGINE_ROOT, TEST_ROOT

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import quality_layout, state_layout
from open1560_video import auto_quality, config


SOURCE = ENGINE_ROOT / "code/midtown"
CXX = os.environ.get("OPEN1560_HOST_CXX", "c++")


def body(path):
    text = (SOURCE / path).read_text()
    return re.sub(r"^(?:#pragma once|#include.*|define_dummy_symbol.*)$", "", text, flags=re.M)


class GuardTests(unittest.TestCase):
    def test_unsupported(self):
        with self.assertRaises(ValueError):
            settings.generate("")


@unittest.skipUnless((SOURCE / "game.asm").is_file(), "requires local Open1560 sources")
class SettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.asm = (SOURCE / "game.asm").read_text()
        cls.cpp = settings.generate(cls.asm)

    def test_original_controls(self):
        self.assertNotIn("$asc_", self.cpp)
        self.assertEqual(settings.SOURCES, ("mmui/options.cpp", "mmui/optionsbase.cpp"))
        for menu in ("OptionsBase", "GraphicsOptions"):
            symbol = f"??0{menu}@@QAE@H@Z"
            original = self.asm.split(symbol + " PROC PUBLIC", 1)[1].split(symbol + " ENDP", 1)[0]
            translated = self.cpp.split(menu + "::" + menu, 1)[1].split("\n}", 1)[0]
            calls = re.findall(r"\bcall \?(\w+)@UIMenu@@", original)
            self.assertEqual(calls, re.findall(r"\b(Add\w+|SetFocusWidget|AssignName|SetBstate)\(", translated))
        self.assertNotIn("void GraphicsOptions::SetRenderer()", self.cpp)
        self.assertNotIn("void AutoDetect(", self.cpp)
        self.assertNotIn("void dxiWriteConfigFile(", self.cpp)

    @unittest.skipUnless(shutil.which(CXX), "requires native C++ compiler")
    def test_native(self):
        state = state_layout(body("mmcityinfo/state.h"))
        declarations = [re.search(rf"^    i32 {flag};", state, re.M)[0]
                        for flag in ("DisablePeds", "EnablePaging", "Interlaced")]
        state_enum = re.search(r"enum class mmGameState : i32\n\{.*?\};", state, re.S)[0]
        setup = config(body("pcwindis/setupdata.cpp"))
        setup = setup[setup.index("i32 dxiResClosestMatch("):]
        # Include the actual SDL renderer classification, resolution recommendation,
        # options menu, and rendering preference methods. No device access or writes.
        code = "\n".join((
            FIXTURE, quality_layout(body("agiworld/quality.h")),
            body("pcwindis/setupdata.h"), setup, state_enum,
            "struct { mmGameState GameState;", *declarations, "} MMSTATE {};",
            SUPPORT, body("mmui/optionsbase.h"), body("mmui/options.h"),
            body("mmui/graphics.h").replace("private:", "public:"),
            *(body(path) for path in settings.SOURCES), auto_quality(body("mmui/graphics.cpp")),
            self.cpp[len(settings.HEADERS):], CHECKS,
        ))
        TEST_ROOT.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(prefix="settings-", dir=TEST_ROOT) as tmp:
            exe = str(Path(tmp) / "check")
            subprocess.run(["nice", "-n", "15", CXX, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=undefined,address", "-fno-sanitize-recover=all",
                            "-x", "c++", "-", "-o", exe], check=True, input=code, text=True)
            subprocess.run([exe], check=True, timeout=15)


FIXTURE = r"""
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <functional>
#include <string>
using i32=int;
using i64=int64_t;
using u8=uint8_t;
using u16=uint16_t;
using u32=uint32_t;
using b32=bool;
using f32=float;
struct GUID {u32 data[4];};
#define ARTS_IMPORT
#define ARTS_EXPORT
#define check_size(a,b)
#define LOC_TEXT(s) s
#define LOC_STR(s) s
#define MM_IDS_RECOMMENDED " *"
#define MM_IDS_372 "Low"
#define MM_IDS_373 "Medium"
#define MM_IDS_374 "High"
#define MM_IDS_375 "Highest"
#define arts_sprintf std::sprintf
const char* operator""_xconst(const char* text,size_t) {return text;}
struct string:std::string{
    using std::string::string;
    const char* get() const {return c_str();}
};
struct Callback {
    std::function<void()> fn;
    Callback()=default;
    Callback(std::nullptr_t){}
    template<class T> Callback(T t):fn(t){}
    void Call(){if(fn)fn();}
};
struct uiNavBar {
    f32 x=0,y=0;
    void SetPrevPos(f32 a,f32 b){x=a;y=b;}
};
struct MenuManager {
    string string74="tex",string6C="obj",stringAC="shade";
    uiNavBar bar;
    uiNavBar* GetNavBar(){return &bar;}
} menu;
MenuManager* MenuMgr(){return &menu;}
struct uiWidget {f32 X=0,Y=0;};
struct UIBMButton {
    i32 id;
    string name;
    f32 x,y;
    i32 layout;
    Callback cb;
    i32* value;
    bool enabled=true;
    void Enable(){enabled=true;}
    void Disable(){enabled=false;}
    f32 GetScreenHeight(){return .0625f;}
};
struct UITextDropdown {
    string name,choices;
    i32* value;
    Callback cb;
    void AssignString(string options){choices=options;}
    i32 SetValue(i32 n){return *value=n;}
};
struct Slider { string name; f32* value; f32 low,high; Callback cb; };
struct UIMenu {
    static constexpr f32 UI_LEFT_MARGIN=.1f,WIDGET_WIDTH=.34f,WIDGET_HEIGHT=.06f;
    i32 prev_menu_id_=19,focus=0,state=-1;
    char* field_44=nullptr;
    string name;
    uiWidget hotspot;
    std::deque<UIBMButton> buttons;
    std::deque<UITextDropdown> choices;
    std::deque<Slider> sliders;
    UIMenu(i32){}
    virtual ~UIMenu()=default;
    virtual void PreSetup(){}
    virtual void PostSetup(){}
    virtual bool IsAnOptionMenu(){return false;}
    void AssignName(const char* n){name=n;}
    void SetFocusWidget(i32 n){focus=n;}
    void SetBstate(i32 n){state=n;}
    uiWidget* AddHotSpot(i32,const char*,float x,float y,float,float){hotspot={x,y};return &hotspot;}
    UIBMButton* AddBMButton(i32 id,const char* n,float x,float y,i32 layout,Callback cb=nullptr,
                            i32* value=nullptr,i32 group=-1,i32 sound=-1,Callback=nullptr){
        assert(group==-1 && sound==(id>=100 && id<=103 ? -1 : 0));
        buttons.push_back({id,n,x,y,layout,cb,value});return &buttons.back();
    }
    UITextDropdown* AddTextDropdown(i32 id,const char* n,i32* v,float x,float,float w,float h,
                                    string values,i32 flags,i32 mode,i32 size,Callback cb,char*){
        assert(id==-1&&x==.1f&&w==WIDGET_WIDTH&&h==.05f&&flags==15&&mode==0);
        assert(size==(choices.size()==4 ? 11 : 24));
        choices.push_back({n,values,v,cb});return &choices.back();
    }
    void AddSlider(i32 id,const char* n,float* v,float x,float,float w,float h,float low,float high,
                   i32 count,i32 start,i32 size,i32 type,Callback cb){
        assert(id==-1&&x==.1f&&w==WIDGET_WIDTH&&h==.05f&&count==11&&start==0&&size==24&&!type);
        sliders.push_back({n,v,low,high,cb});
    }
};
"""


SUPPORT = r"""
agiWorldRenderQuality agiRQ {};
dxiRendererInfo_t dxiInfo[16] {};
i32 dxiRendererCount=2,dxiRendererChoice=0,dxiCpuSpeed=100;
i32 writes=0,page_override=1;
u8 GraphicsChange=0,GraphicsPreviousMenu=0;
f32 MaxFarClip=1250.f;
void dxiWriteConfigFile(){++writes;}
struct mmPlayerConfig {
    agiWorldRenderQuality copy {};
    decltype(MMSTATE) state {};
    void GetGraphics(){copy=agiRQ;state=MMSTATE;}
    void SetGraphics(){agiRQ=copy;MMSTATE=state;}
};
"""


CHECKS = r"""
int main(){
    OptionsMenu root(2);
    assert(root.buttons.size()==4 && root.buttons[2].id==102 && root.buttons[2].name=="onav_gra");
    root.PreSetup();assert(menu.bar.x==.9f&&menu.bar.y==.9f&&GraphicsPreviousMenu==19);
    root.PostSetup();assert(menu.bar.x==0&&menu.bar.y==0);
    GraphicsChange=1;root.prev_menu_id_=3;root.PreSetup();assert(GraphicsPreviousMenu==19);
    GraphicsChange=0;
    auto& a=dxiInfo[0];auto& b=dxiInfo[1];
    a.Type=dxiRendererType::SDL2;
    a.ResCount=3;
    a.Resolutions[0]={854,480,0};a.Resolutions[1]={1920,1080,0};a.Resolutions[2]={3072,1728,0};
    assert(dxiResGetRecommended(0,0)==1);
    AutoDetect(0,1);
    assert(agiRQ.FarClip==1600);
    a.Resolutions[0]={640,480,0};a.Resolutions[1]={1280,960,0};
    a.ResCount=2;a.ResChoice=1;a.SmoothAlpha=true;
    b=a;b.Type=dxiRendererType::OpenGL;b.AdditiveBlending=true;b.SmoothAlpha=false;
    b.Resolutions[1]={1024,768,0};b.ResChoice=0;
    std::strcpy(a.Name,"Software");std::strcpy(b.Name,"Hardware");
    SetTexQualString();
    {
        GraphicsOptions g(4);
        assert(g.IsAnOptionMenu() && g.state==0 && g.focus==-1 && g.name=="Graphics Options");
        assert(!std::strcmp(g.field_44,"onav_graf") && g.buttons.size()==10 && g.choices.size()==5);
        assert(g.buttons[0].id==500 && g.buttons[1].id==501 && g.buttons[2].id==502);
        assert(g.buttons[0].name=="onav_cancel" && g.buttons[1].name=="onav_done");
        assert(g.buttons[2].name=="reset_def" && !g.buttons[2].cb.fn);
        assert(g.choices[3].choices=="Software|Hardware" && g.choices[4].choices=="shade");
        assert(g.choices[2].choices=="640 x 480|1280 x 960 *" && ResolutionOption==1);
        assert(g.choices[0].choices=="Low|Medium|High|Highest" && g.choices[0].value==&agiRQ.TextureQuality);
        assert(g.buttons[3].enabled&&!g.buttons[4].enabled&&!g.buttons[6].enabled&&g.buttons[9].enabled);
        assert(!g.buttons[8].enabled && g.buttons[8].value==&MMSTATE.EnablePaging);
        assert(g.buttons[7].value==&MMSTATE.DisablePeds && g.buttons[9].value==&MMSTATE.Interlaced);
        assert(g.buttons[3].value==&agiRQ.EnvMap && g.buttons[4].value==&agiRQ.TexFilter);
        assert(g.buttons[5].value==&agiRQ.TexturedSky && g.buttons[6].value==&agiRQ.SphMap);
        assert(g.sliders.size()==2 && g.sliders[0].low==100 && g.sliders[0].high==1250);
        assert(g.sliders[0].value==&agiRQ.FarClip && g.sliders[1].value==&LightQualityOption);
        MaxTextureQuality=1;SetTexQualString();assert(g.choices[0].choices=="Low|Medium *|High|Highest");
        agiRQ.LightQuality=2;agiRQ.FarClip=725;g.PreSetup();assert(LightQualityOption==2);
        *g.sliders[1].value=1.8f;g.sliders[1].cb.Call();assert(agiRQ.LightQuality==1);
        g.choices[3].SetValue(1);g.choices[3].cb.Call();
        assert(!g.buttons[3].enabled&&g.buttons[4].enabled&&g.buttons[6].enabled&&!g.buttons[9].enabled);
        assert(g.choices[2].choices=="640 x 480|1024 x 768 *" && ResolutionOption==0);
        g.choices[2].SetValue(1);g.choices[2].cb.Call();assert(agiRQ.FarClip==1600);
        g.buttons[0].cb.Call();
        assert(agiRQ.LightQuality==2 && agiRQ.FarClip==725 && RendererOption==0 && ResolutionOption==1 && !writes);
        g.ResetDefaultAction();assert(a.ResChoice==1 && b.ResChoice==1 && ResolutionOption==1);
        int changed=0;
        g.OnRendererChanged=[&]{assert(!GraphicsChange && dxiRendererChoice==0);++changed;};
        MMSTATE.GameState=mmGameState::Drive;
        g.buttons[1].cb.Call();assert(writes==1 && !changed && !GraphicsChange && MMSTATE.GameState==mmGameState::Drive);
        RendererOption=1;ResolutionOption=0;g.buttons[1].cb.Call();
        assert(writes==2 && changed==1 && GraphicsChange && MMSTATE.GameState==mmGameState::Menus);
        assert(dxiRendererChoice==1 && b.ResChoice==0);
    }
    assert(!ResolutionDropdown);SetTexQualString();
    page_override=-1;
    GraphicsOptions next(4);assert(next.buttons[8].enabled);
}
"""


if __name__ == "__main__":
    unittest.main()
