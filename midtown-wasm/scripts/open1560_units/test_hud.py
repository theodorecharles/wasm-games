"""Offline 32-bit header and state-transition checks for the Open1560 HUD."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from open1560_math import state_layout
from open1560_units import camera, hud

if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

ROOT = ENGINE_ROOT
CODE = ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "hud"


def method(source, name):
    start = source.index(name)
    return source[start:source.index("\n}", start) + 2] + "\n"


class HudTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            hud.generate("?Cycle@mmHudMap@@QAEXXZ PROC PUBLIC")
        for _, transform in hud.PORTS.values():
            with self.assertRaises(ValueError):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned sources and C++")
    def test_hud(self):
        assembly = (CODE / "game.asm").read_text()
        cpp = hud.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as work:
            stage = Path(work)
            ports = dict(hud.PORTS)
            ports["mmcityinfo/state.h"] = (
                "0e83469d7d1ba0da9cc8a9166eb853937ebf752bcbaee9acc7f66c2b283b8d5a", state_layout)
            ports["data7/callback.h"] = (
                "d1c028ce6e6301853f010b477084fc8f9778abd5050da6ae284c1f158aabd18f",
                lambda s: s.replace("#else\n#    error This optimisation might not be valid",
                                    "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))
            for path, (digest, transform) in ports.items():
                source = (CODE / path).read_bytes()
                self.assertEqual(sha256(source).hexdigest(), digest)
                target = stage / path
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_text(transform(source.decode()))
            # Quoted imports of hud.h and dash.h first resolve within mmgame.
            for name in ("hud.h", "player.h"):
                shutil.copyfile(CODE / "mmgame" / name, stage / "mmgame" / name)
            options = dict(cwd=work, env=dict(os.environ, TMPDIR=work), check=True, timeout=30)
            compiler = ["c++", "-m32", "-std=c++17", "-ffp-contract=off"]
            (stage / "hud.cpp").write_text(cpp)
            subprocess.run(compiler + [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                "-include", "cstring", "-include", "cfloat", "-include", str(CODE / "arts_pch.h"),
                "-I" + work, "-I" + str(CODE), "-I" + str(CODE / "mmgame"),
                "-I" + str(CODE / "mmcityinfo"), "-I" + str(CODE / "data7"),
                "-I" + str(ROOT / "vendor/hedley"), "-I" + str(ROOT / "vendor/mem"),
                "-fsyntax-only", "hud.cpp"], **options)

            # Exercise the actual method bodies on small observation objects.
            # Neither game startup nor any graphics/asset subsystem is linked.
            sections = [
                method(camera.generate(assembly), "void asCamera::SetUnderlayCB("),
                cpp[cpp.index("void mmHUD::PostChatMessage"):cpp.index("void mmHUD::SetStandings")],
                cpp[cpp.index("void mmHudMap::Activate()"):cpp.index("void mmHudMap::Update()")],
                method(cpp, "void mmHudMap::Update()"),
                cpp[cpp.index("void mmTextNode::SetFGColor"):cpp.index("// The waypoint")],
                cpp[cpp.index("void mmWPHUD::SetWPCleared"):cpp.index("mmCircuitHUD::mmCircuitHUD()")],
                method(cpp, "void mmCircuitHUD::SetWPCleared"),
                method(cpp, "void mmCircuitHUD::SetLapTime"),
                method(cpp, "void mmCircuitHUD::Reset()"),
                method(cpp, "static void timerDigits"),
            ]
            (stage / "check.cpp").write_text(_OBSERVERS + "\n".join(sections) + _CHECKS)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "check.cpp", "-o", "check"], **options)
            subprocess.run([str(stage / "check")], **options)


_OBSERVERS = r"""
#include <cassert>
#include <cmath>
#include <initializer_list>
#include <cstdio>
#include <cstring>
using i32 = int;
using i8 = signed char;
using u32 = unsigned;
using b32 = bool;
using f32 = float;
using LocString = const char;
#define LOC_TEXT(text) (text)
enum { HUD_MAP_NONE, HUD_MAP_SMALL, HUD_MAP_MEDIUM, HUD_MAP_LARGE };
struct Vector3 { float x,y,z; };
struct Vector4 { float x,y,z,w; };
struct Point { int x,y; };
struct State {
    bool DashView{}, ExternalView{}, WideFov{};
    int HudmapMode{}, MapRes{}, NumLaps{3};
} MMSTATE;
f32 chatElapsed;
i32 previousMode;
struct asNode {
    bool active{};
    int resets{}, updates{};
    void Reset() { ++resets; }
    void Update() { ++updates; }
    void ActivateNode() { active=true; }
    void DeactivateNode() { active=false; }
    bool IsNodeActive() const { return active; }
};
struct Timer : asNode {
    bool running{};
    void Start() { running=true; }
    void Stop() { running=false; }
};
struct mmTextNode : asNode {
    struct { char Text[80]; } lines_[5]{};
    u32 touched_{},fg_color_{};
    void SetFGColor(Vector4&);
    u32 GetFGColor();
    void SetString(int i,const char* text) { std::strcpy(lines_[i].Text,text); }
};
struct mmNumber {
    char value[80]{};
    void SetString(const char* text) { std::strcpy(value,text); }
    template<typename... T> void Printf(const char* fmt,T... args) { std::snprintf(value,sizeof(value),fmt,args...); }
};
struct mmWPHUD : asNode {
    mmNumber *waypoint_, *standings_;
    i32 total_{}, next_{}, *current_, previous_{};
    void SetWPCleared(); void SetStandings(int,int); void Reset(); void Update();
};
struct mmCircuitHUD : asNode {
    int completed_{};
    float time_{};
    mmNumber *lap_, *lap_times_, *waypoint_, *field_90_{};
    mmTextNode* lap_labels_;
    void SetWPCleared(int,int); void SetLapTime(int,float,char*,int); void Reset();
};
struct mmDashView : asNode {
    bool InTransition{}, Active{};
    void ActivateUntilTransitionIsOver(); void Activate(); void Deactivate();
};
struct agiBitmap {
    i32 w,h;
    bool transparent{};
    int refs{1};
    void AddRef() { ++refs; }
    void Release() { assert(refs>1); --refs; }
    int GetWidth() { return w; }
    int GetHeight() { return h; }
    void SetTransparency(bool on) { transparent=on; }
};
struct mmHUD {
    Timer ClockTimer, LapTimer, BlitzTimer;
    mmDashView DashView;
    asNode ExternalView, HudElements;
    mmTextNode ChatMessages, UpperMessage, LowerMessage;
    bool ShowMessageAtTop{};
    float MessageFadeTime{};
    agiBitmap* Bitmaps[11]{};
    void Enable(); void Disable(int);
    void StartTimers(); void StopTimers(); void ResetTimers();
    void ActivateDash(); void DeactivateDash(); void ToggleDash(); int IsDashActive();
    void ToggleExternalView(); void PostChatMessage(const char*);
    void SetMessage(LocString*,float,bool); void SetMessage2(LocString*);
};
struct PlayerState {
    mmHUD Hud;
    bool InPreRaceCam{}, InAutoCam{}, WideFov{};
    void SetWideFOV(bool on) { WideFov=on; }
    void ToggleWideFOV() { MMSTATE.WideFov=WideFov=!WideFov; }
};
struct RenderState {
    int clears{};
    int width{800}, height{601};
    int GetWidth() { return width; }
    int GetHeight() { return height; }
    void ClearAll(int color) { assert(color==0); ++clears; }
} renderer;
RenderState* Pipe() { return &renderer; }
using Callback = void;
struct asCamera {
    agiBitmap* underlay_bitmap_{};
    Callback* underlay_callback_{};
    float x{},y{},w{},h{};
    void SetUnderlayCB(agiBitmap*, Callback*);
    void SetViewport(float a,float b,float c,float d,int flag) { x=a; y=b; w=c; h=d; assert(flag==1); }
};
struct MapRenderer {
    int declarations{};
    void DeclareBitmap(void*, agiBitmap* bitmap) { assert(bitmap); ++declarations; }
} mapRenderer;
auto* CULLMGR=&mapRenderer;
struct mmHudMap : asNode {
    PlayerState* Player;
    asCamera* Camera;
    struct { Vector3 m3; } transform{};
    decltype(transform)* Transform=&transform;
    int field_2C0{};
    void* CullCallback{};
    agiBitmap* Resolutions[2]{};
    agiBitmap* Current{};
    int Mode{}, DisableHudmap{}, field_1D0{}, field_1DC{}, field_1E0{};
    int field_238{},field_23C{},field_240{},field_244{};
    int MapDstX{},MapDstY{},MapSrcX{},MapSrcY{},MapWidth{},MapHeight{};
    int dword2B0{16}, dword2B4{56};
    float dword2A4{0.25f},dword2A8{0.25f},dword2B8{1},dword2BC{1};
    bool WideFov{};
    Point MinX{},MaxX{};
    float ScaleX{},ScaleY{};
    void Activate(); void Deactivate(); void SetMode(int); void Cycle(); void ToggleFullScreen();
    void ToggleMapRes(); void ResChanged(); agiBitmap* GetCurrentMap();
    void Update();
    Point WorldToBitmap(Vector3*); int BitmapToScreen(Point*,Point);
};
"""

_CHECKS = r"""
int main()
{
    int digits[8]{0,0,10,0,0,10,0,0};
    timerDigits(754.126f,digits);
    const int expected[8]{1,2,10,3,4,10,1,3};
    assert(!std::memcmp(digits,expected,sizeof(digits)));
    timerDigits(59.999f,digits);
    assert(digits[1]==1 && !digits[3] && !digits[4] && !digits[6] && !digits[7]);
    timerDigits(6000.0f,digits);
    assert(!digits[0] && !digits[1] && digits[2]==10 && digits[5]==10);
    PlayerState player;
    auto& hud=player.Hud;
    hud.Enable();
    hud.StartTimers();
    assert(hud.LapTimer.running && hud.ClockTimer.running && !hud.BlitzTimer.running);
    hud.Disable(0);
    assert(!hud.HudElements.active && hud.BlitzTimer.active);
    hud.Disable(1);
    assert(!hud.BlitzTimer.active && !hud.ClockTimer.active && !hud.LapTimer.active);
    hud.StopTimers();
    hud.ResetTimers();
    assert(!hud.ClockTimer.running && !hud.LapTimer.running);
    assert(hud.ClockTimer.resets==1 && hud.LapTimer.resets==1 && !hud.BlitzTimer.resets);

    for (const char* msg : {"a","b","c","d","e","f"}) {
        chatElapsed=2;
        hud.PostChatMessage(msg);
        assert(chatElapsed==0);
    }
    assert(hud.ChatMessages.active && hud.ChatMessages.touched_);
    for (int i=0;i<5;++i) assert(hud.ChatMessages.lines_[i].Text[0]=='b'+i);
    hud.SetMessage2("old");
    hud.SetMessage("top",2.5f,true);
    assert(!std::strcmp(hud.UpperMessage.lines_[0].Text,"top") && hud.ShowMessageAtTop);
    assert(hud.MessageFadeTime==2.5f && !*hud.LowerMessage.lines_[0].Text && hud.LowerMessage.active);
    Vector4 color{1,0.5f,0.25f,1};
    hud.UpperMessage.SetFGColor(color);
    assert(hud.UpperMessage.GetFGColor()==0x3f7fff);

    hud.ToggleExternalView();
    hud.DashView.ActivateUntilTransitionIsOver();
    hud.ToggleDash();
    assert(hud.IsDashActive() && hud.DashView.Active && !hud.DashView.InTransition);
    assert(!hud.ExternalView.active && MMSTATE.ExternalView);
    hud.ToggleExternalView();
    assert(!hud.ExternalView.active);
    mmHudMap map;
    asCamera cam;
    agiBitmap small{200,120}, large{400,240};
    hud.Bitmaps[10]=&small;
    map.Player=&player; map.Camera=&cam; map.CullCallback=&map;
    map.Resolutions[0]=&small; map.Resolutions[1]=&large;
    map.SetMode(-1); map.SetMode(4);
    assert(!map.active && !MMSTATE.HudmapMode);
    map.Cycle();
    assert(map.active && map.Mode==HUD_MAP_SMALL && MMSTATE.HudmapMode==HUD_MAP_SMALL);
    assert(map.field_238==200 && map.field_23C==150 && map.field_240==600 && map.field_244==451);
    map.ToggleFullScreen();
    assert(cam.underlay_bitmap_==&small && cam.x==0.75f && cam.w==0.25f && cam.y==0 && cam.h==0.25f);
    assert(cam.underlay_callback_==&map && small.refs==2);
    map.ToggleFullScreen();
    assert(map.Mode==HUD_MAP_SMALL);
    assert(!cam.underlay_bitmap_ && !cam.underlay_callback_ && small.refs==1);
    map.Cycle();
    assert(map.Mode==HUD_MAP_MEDIUM && player.WideFov && !MMSTATE.WideFov && small.transparent);
    assert(!hud.IsDashActive() && MMSTATE.DashView && hud.ExternalView.active);
    assert(cam.y==0.5f && cam.h==0.5f && cam.w==1 && cam.x==0 && map.field_244==300);
    map.Cycle();
    assert(!map.Mode && !map.active && !cam.underlay_bitmap_ && !player.WideFov && hud.IsDashActive());
    map.DisableHudmap=1; map.Cycle(); map.ToggleFullScreen();
    assert(!map.Mode);
    player.InPreRaceCam=true;
    map.SetMode(HUD_MAP_MEDIUM);
    assert(hud.IsDashActive());
    map.ResChanged();
    assert(map.field_1DC==5 && map.field_1E0==18);
    map.MinX={-25,-30}; map.MaxX={75,30};
    map.DisableHudmap=0;
    map.ToggleFullScreen();
    map.ToggleMapRes();
    assert(map.Current==&large && map.ScaleX==4 && map.ScaleY==4);
    assert(cam.underlay_bitmap_==&large && cam.underlay_callback_==&map);
    assert(large.refs==2 && small.refs==1);
    map.Deactivate();
    map.ToggleMapRes();
    assert(!cam.underlay_bitmap_ && large.refs==1 && small.refs==1);
    map.Activate();
    assert(cam.underlay_bitmap_==&small && small.refs==2);
    map.ToggleMapRes();
    renderer.width=640; renderer.height=480;
    map.Update();
    assert(!mapRenderer.declarations && map.MapDstX==120 && map.MapDstY==120);
    map.ToggleFullScreen();
    assert(map.Mode==HUD_MAP_MEDIUM && !cam.underlay_bitmap_ && !cam.underlay_callback_);
    assert(large.refs==1 && small.refs==1);
    map.Update();
    assert(mapRenderer.declarations==1 && map.MapDstX==120 && map.MapDstY==240);
    map.SetMode(HUD_MAP_SMALL);
    renderer.width=1024; renderer.height=768;
    const int clears=renderer.clears;
    map.Update();
    assert(mapRenderer.declarations==2 && map.MapWidth==256 && map.MapHeight==192);
    assert(map.MapDstX==768 && map.MapDstY==576 && renderer.clears==clears);
    map.Resolutions[0]=nullptr;
    map.ToggleMapRes();
    assert(MMSTATE.MapRes==1 && map.Current==&large);
    map.Resolutions[0]=&small;
    map.MinX.x=map.MaxX.x;
    map.ToggleMapRes();
    assert(MMSTATE.MapRes==1 && map.Current==&large && map.ScaleX==4);
    map.MinX.x=-25;
    MMSTATE.MapRes=-1;
    assert(map.GetCurrentMap()==&large);
    MMSTATE.MapRes=1;
    renderer.width=800; renderer.height=601;
    Vector3 pos{-24.5f,100,0};
    Point pixel=map.WorldToBitmap(&pos);
    assert(pixel.x==18 && pixel.y==176);
    map.ToggleMapRes();
    pixel=map.WorldToBitmap(&pos);
    assert(pixel.x==9 && pixel.y==88);
    map.MapSrcX=map.MapSrcY=0;
    map.MapDstX=400; map.MapDstY=40; map.MapWidth=20; map.MapHeight=90;
    assert(!map.BitmapToScreen(&pixel,{4,4}) && pixel.x==9 && pixel.y==88);
    assert(map.BitmapToScreen(&pixel,{4,2}) && pixel.x==409 && pixel.y==128);
    int dst,src,len;
    mapAxis(80,10,55,100,dst,src,len);
    assert(dst==22 && len==55 && src==0);
    mapAxis(41,5,100,50,dst,src,len);
    assert(dst==5 && src==29 && len==41);
    mapAxis(40,10,100,1,dst,src,len); assert(!src);
    mapAxis(40,10,100,99,dst,src,len); assert(src==60);

    int current=1;
    mmNumber waypoint, standings, lap, times[3];
    mmTextNode labels[3];
    mmWPHUD wp; wp.current_=&current; wp.total_=8; wp.waypoint_=&waypoint; wp.standings_=&standings;
    wp.Reset(); wp.Update(); assert(!std::strcmp(waypoint.value,"0/8"));
    current=2; wp.Update(); wp.Update(); assert(!std::strcmp(waypoint.value,"1/8"));
    wp.SetStandings(2,5); assert(!std::strcmp(standings.value,"2/5"));
    mmCircuitHUD circuit;
    circuit.lap_=&lap; circuit.lap_times_=times; circuit.lap_labels_=labels; circuit.waypoint_=&waypoint;
    circuit.Reset(); assert(!std::strcmp(lap.value,"1/3"));
    circuit.SetWPCleared(2,8); assert(!std::strcmp(waypoint.value,"2/7"));
    char time[]="1:11:20";
    circuit.SetLapTime(0,71.2f,time,1);
    assert(!std::strcmp(lap.value,"2/3") && labels[0].active && !std::strcmp(times[0].value,time));
    circuit.SetLapTime(1,72.2f,nullptr,1);
    circuit.SetLapTime(2,75.0f,time,1);
    assert(!labels[1].active && labels[2].active && !std::strcmp(lap.value,"3/3"));
    circuit.Reset(); assert(!labels[0].active && !labels[2].active && !*times[0].value);
}
"""


if __name__ == "__main__":
    unittest.main()
