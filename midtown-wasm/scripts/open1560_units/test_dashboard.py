"""Offline checks for Open1560 driving displays, checkpoint order and lap progression."""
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
from open1560_units import dashboard, driver, hud, hud_init, instances, lamp, physics, single, views
from open1560_units.test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"
PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"
SCRATCH = TEST_ROOT / "dashboard"


def method(source, name):
    start = source.index(name)
    return source[start:source.index("\n}", start) + 2] + "\n"


class DashboardTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            dashboard.generate("??0mmHUD@@QAE@XZ PROC PUBLIC")
        for _, patch in dashboard.PORTS.values():
            with self.assertRaises(ValueError):
                patch("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_dashboard(self):
        assembly = (CODE / "game.asm").read_text()
        source = dashboard.generate(assembly)
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as work:
            stage = Path(work)
            ports = {**lamp.PORTS, **hud.PORTS, **driver.PORTS, **single.PORTS, **instances.PORTS, **hud_init.PORTS, **dashboard.PORTS}
            ports["mmcamcs/viewcs.h"] = physics.PORTS["mmcamcs/viewcs.h"]
            ports["agi/pipeline.h"] = views.PORTS["agi/pipeline.h"]
            ports["mmcityinfo/state.h"] = (
                "0e83469d7d1ba0da9cc8a9166eb853937ebf752bcbaee9acc7f66c2b283b8d5a", state_layout)
            ports["data7/callback.h"] = (
                "d1c028ce6e6301853f010b477084fc8f9778abd5050da6ae284c1f158aabd18f",
                lambda s: s.replace("#else\n#    error This optimisation might not be valid",
                                    "#elif !defined(__wasm__)\n#    error This optimisation might not be valid"))
            for path, (digest, patch) in ports.items():
                original = (CODE / path).read_bytes()
                self.assertEqual(sha256(original).hexdigest(), digest)
                target = stage / path
                target.parent.mkdir(exist_ok=True, parents=True)
                target.write_text(patch(original.decode()))
            # Match the staged tree for relative includes of patched headers.
            for path in ("mmgame/game.h", "mmcity/cullcity.h", "mmcity/instchn.h",
                         "mmeffects/mmnumber.cpp"):
                shutil.copyfile(CODE / path, stage / path)
            (stage / "init.cpp").write_text(source)
            (stage / "compat.h").write_text('#undef arts_strtok\n#include "wasm_strings.h"\n')
            options = dict(cwd=work, env=dict(os.environ, TMPDIR=work), check=True, timeout=30)
            compiler = ["c++", "-m32", "-std=c++17", "-ffp-contract=off"]
            includes = ["-I" + str(CODE / sub) for sub in
                        ("agi", "arts7", "data7", "mmgame", "mmcity", "mmcityinfo", "mmcamcs", "mmeffects")]
            subprocess.run(compiler + [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__",
                "-Wno-deprecated-declarations", "-include", "cstring", "-include", "cfloat",
                "-include", str(CODE / "arts_pch.h"), "-include", "compat.h", "-I" + str(PORT),
                "-I" + work, "-I" + str(CODE), *includes,
                "-I" + str(ENGINE_ROOT / "vendor/hedley"), "-I" + str(ENGINE_ROOT / "vendor/mem"),
                "-fsyntax-only", "init.cpp"], **options)
            gates = ("i32 mmWaypoints::BlitzRemove(", "void mmWaypoints::CalculateGatePoints(",
                     "void mmWaypoints::ResetAllTags(", "void mmWaypoints::Reset()")
            init = hud_init.generate(assembly)
            waypoints = source[source.index("i32 mmWaypoints::LoadCSV("):source.index("void mmHUD::AddPlayer(")]
            instruments = ("void ARTS_FASTCALL mmWaypointInstance::Draw(", "void RadialGauge::Update(",
                           "void dashboardBitmap(", "void mmGearIndicator::Draw(",
                           "void mmSpeedIndicator::Draw(", "void mmLinearGauge::Draw(")
            roster = ("void mmHUD::AddPlayer(", "void mmCRHUD::UnPackColor(", "void mmCRHUD::AddPlayer(",
                      "void mmCRHUD::RemovePlayer(", "void mmCRHUD::SetScore(ulong", "void mmCRHUD::ActivateRosterGold(",
                      "void mmCRHUD::DeactivateRosterGold(")
            capacity = next(line for line in source.splitlines() if line.startswith("static constexpr i32 rosterCapacity"))
            fixture = (_OBSERVERS + "".join(method(init, name) for name in gates) + waypoints
                       + capacity + "\n" + "".join(method(source, name) for name in instruments + roster) + _TESTS)
            (stage / "check.cpp").write_text(fixture)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "check.cpp", "-o", "check"], **options)
            subprocess.run([str(stage / "check")], **options)


_OBSERVERS = r"""
#include <algorithm>
#include <cassert>
#include <cstring>
#include <cstdio>
using ulong = unsigned long;
#include <cmath>
#include <string>
#include <vector>
using i32 = int;
using u32 = unsigned;
using f32 = float;
namespace mem {
template <typename T, typename U> T bit_cast(U value) {
    T result;
    std::memcpy(&result, &value, sizeof(result));
    return result;
}
}
struct Vector2 { float x{}, y{}; };
struct Vector3 {
    float x{}, y{}, z{};
    float Dist2(Vector3 b) const {
        float dx=x-b.x, dy=y-b.y, dz=z-b.z;
        return dx*dx+dy*dy+dz*dz;
    }
};
struct Vector4 { float x{}, y{}, z{}, w{}; };
struct Matrix34 {
    Vector3 m3;
    Vector3 m0{1,0,0},m1{0,1,0},m2{0,0,1};
    float angle{};
    void Identity(){ *this=Matrix34{}; }
    void Rotate(int axis,float value){assert(axis==0 || axis==1);angle+=value;}
    void Scale(float x,float y,float z){m0.x*=x;m1.y*=y;m2.z*=z;}
    void Dot(const Matrix34& local,const Matrix34& placement){*this=local;m3=placement.m3;}
    void RotateAbs(int axis, float value) { assert(axis==2); angle=value; }
};
const int ZAXIS=2;
Vector3 operator^(Vector3 p, const Matrix34& m) { return {p.x+m.m3.x,p.y+m.m3.y,p.z+m.m3.z}; }

std::vector<Vector4> rows;
int positionResets{};
void InitPositions() { ++positionResets; }
void LoadPositions(const char* path) { assert(std::string(path)=="race\\testwaypoints.csv"); }
int GetPositionCount() { return int(rows.size()); }
Vector4& GetPositionVector4(int i) { return rows.at(i); }
void RecallPosition(int i, Matrix34*, int* radius, char*) { if (i==1) *radius=6; }
void Errorf(const char*) { assert(false); }
void Displayf(const char*, ...) {}
enum class mmGameMode { Race, Circuit };
struct State { mmGameMode GameMode{}; int EventId=8; } MMSTATE;
struct mmWaypointObject {
    int IdentMask{}, Heading{}, Radius{};
    bool Initialized{}, active{};
    float height;
    std::string name;
    mmWaypointObject(Vector4 point, char* label, int mask, float radius, int type, float h)
        : IdentMask(mask),Heading(mem::bit_cast<int>(point.w)),Radius(mem::bit_cast<int>(radius)),
          height(h),name(label) { assert(type==3); }
    void SetHeading(float value) { Heading=mem::bit_cast<int>(value); }
    void Activate() { active=true; }
    void Deactivate() { active=false; }
};
struct asNode { int updates{}; void Update(){++updates;} };
struct Signals {
    int calls{}, laps{}, finish{};
    void PlayOnce(int a,int b) { assert(a==-1 && b==-1); ++calls; }
    void PlayFinalLap() { ++laps; }
    void PlayFinalCheckPoint() { ++finish; }
};
const char* LOC_TEXT(const char* text) {return text;}
const char* AngelReadString(int id) {assert(id==228 || id==229);return "lap";}
struct mmPlayer {
    struct {
        struct {int ChainId{};} Model;
        struct ICS { Matrix34 World, Matrix; } ics;
        ICS* GetICS() { return &ics; }
        struct {
            struct {
                int gear{};
                bool InPark{}, IsAutomatic{};
                int GetCurrentGear() { return gear; }
            } Trans;
        } Sim;
    } Car;
    struct {
        struct { float time{}; float GetTime(){return time;} } LapTimer;
        float elapsed{};
        int last{}, messages{}, finishedLaps{};
        void SetWPCleared(int n,int count) {assert(n<count); last=n;}
        void SetLapTime(int,float,int finished) { finishedLaps+=finished; }
        void GetTime(char* text,float value) { elapsed=value; *text=0; }
        void SetMessage(const char*,int,bool) {++messages;}
        void SetMessage2(const char*) {++messages;}
    } Hud;
    float Speed{};
};
struct mmWaypoints : asNode {
    mmPlayer driver;
    mmPlayer* Player=&driver;
    Signals signal, end, speech;
    Signals *WaypointSound=&signal, *LastWaypointSound=&end, *Commentary=&speech;
    int Mode{}, Count{}, Cleared{}, Current{}, LastGoal{}, HitRoom{}, Progress{};
    int field_24{},field_30{},field_38{},field_3C=2,field_40{},field_44{},field_48{};
    float field_50{},StartAngle{};
    int children{}, arrows{}, displays{};
    Vector3 Start{}, Size{1,1,2};
    Vector2 StartLeft, StartRight;
    Vector2 *GateLeft{}, *GateRight{};
    Vector3* Positions{};
    mmWaypointObject** Points{};
    void AddChild(mmWaypointObject*) {++children;}
    void SetArrow() { ++arrows; }
    void UpdateWPHUD() { ++displays; }
    void GetNextWaypoint() { ++Current; }
    int GetHitRoom(int i) { return i+100; }
    int BlitzRemove(int);
    void CalculateGatePoints(Vector3,float,float,Vector2*,Vector2*);
    void ResetAllTags(); void Reset();
    int LoadCSV(char*,int);
    int LineIntersect(Vector2,Vector2,Vector2,Vector2,float);
    int AIWPHit(int,int,Matrix34,Vector3,float);
    int AnyAIWPHit(unsigned&,int,Matrix34,Vector3,float);
    int WPHit(int,Vector3,int,int);
    int AnyWPHits(int);
    void DisplayHUDMessage(int,int);
    void ClearWaypoint(int);
    void Update();
    ~mmWaypoints() {
        for(int i=0;i<Count;++i) delete Points[i];
        delete[] Points; delete[] Positions; delete[] GateLeft; delete[] GateRight;
    }
};
struct agiBitmap { int GetWidth(){return 5;} int GetHeight(){return 7;} };
struct Copy { int x,y,width; agiBitmap* image; };
struct Pipeline {
    std::vector<Copy> calls;
    void CopyBitmap(int x,int y,agiBitmap* bitmap,int,int,int width,int h) {
        assert(h==7);calls.push_back({x,y,width,bitmap});
    }
} pipeline;
Pipeline* Pipe(){ return &pipeline; }
struct mmExternalView { mmPlayer* player_; int left_=2,top_=9; };
struct mmGearIndicator {
    mmPlayer* player_;
    mmExternalView* display_;
    agiBitmap* bitmaps_[12]{};
    int x_=4,y_=1;
    void Draw();
};
struct mmSpeedIndicator {
    mmExternalView* display_;
    agiBitmap* digits_[10]{};
    int x_=8,y_=6;
    void Draw();
};
struct mmLinearGauge {
    mmExternalView* display_;
    float *value_,*maximum_,*fraction_,scale_;
    agiBitmap* ticks_;
    int x_=1, y_=2;
    void Draw();
};
#define ARTS_FASTCALL
const int XAXIS=0,YAXIS=1,MESH_DRAW_CLIP=1,StaticLighter=4;
float FadeScale=-1, FadeConstant=255, waypointDistance{};
Vector3 operator*(Vector3 p,float s){ return {p.x*s,p.y*s,p.z*s}; }
Vector3 operator-(Vector3 p,Vector3 q){return {p.x-q.x,p.y-q.y,p.z-q.z};}
float operator^(Vector3 p,Vector3 q){return p.x*q.x+p.y*q.y+p.z*q.z;}
Vector3 operator~(Vector3 p){ return p*(1/std::sqrt(p^p)); }
Vector3 operator%(Vector3 p,Vector3 q){return {p.y*q.z-p.z*q.y,p.z*q.x-p.x*q.z,p.x*q.y-p.y*q.x};}
struct Scene {
    int SphereMap=5, flushes{};
    bool alpha{};
    std::vector<Matrix34> transforms;
    void SetWorld(const Matrix34& matrix){transforms.push_back(matrix);}
    bool SetAlphaEnable(bool value){ bool old=alpha;alpha=value;return old;}
    void Cull(int n){assert(alpha);flushes+=n;}
    float GetElapsed(){return 2;}
} agiCurState;
Scene* Sim(){return &agiCurState;}
Scene* CullCity(){return &agiCurState;}
Scene* Viewport(){return &agiCurState;}
Scene* TexSorter(){return &agiCurState;}
struct Physics {
    Matrix34 World;
    Physics* GetPlayerICS(){return this;}
} PHYS;
struct Mesh {
    int plain{},lit{};
    unsigned color{};
    void Draw(int clip){assert(clip==1);++plain;}
    void DrawColor(unsigned value,int clip){assert(clip==1 && agiCurState.alpha);color=value;}
    void DrawLitSph(int light,int sphere,int clip){assert(light==4 && sphere==5 && clip==1);++lit;}
};
struct mmWaypointInstance {
    int kind_=3;
    float radius_=6, height_=7;
    Mesh mesh[3];
    Matrix34& ToMatrix(Matrix34& p) {p.Identity();p.m3={10,20,30};return p;}
    Mesh* GetResidentMeshSet(int lod,int index,int option) {assert(lod==2 && !option);return &mesh[index];}
    void Draw(int);
};
struct Entry {
    bool active{};
    void ActivateNode() { active=true; }
    void DeactivateNode() { active=false; }
};
struct mmTextNode : Entry {
    struct { char Text[256]{}; } lines_[1];
    Vector4 color;
    void SetString(int line,const char* text) { assert(!line);std::strcpy(lines_[line].Text,text); }
    void SetFGColor(Vector4& c) { color=c; }
    u32 GetFGColor() {return u32(color.z*255)<<16 | u32(color.y*255)<<8 | u32(color.x*255);}
};
struct mmNumber : Entry {
    char text_[80]{};
    void Printf(const char* fmt,int score){ std::snprintf(text_,sizeof(text_),fmt,score); }
    void SetString(const char* text){ std::strcpy(text_,text); }
};
struct mmCRHUD {
    mmTextNode names_[7], markers_[7];
    mmNumber scores_[7];
    ulong ids_[7]{};
    int count_{};
    void UnPackColor(u32,Vector4&);
    void AddPlayer(char*,ulong,int,unsigned);
    void RemovePlayer(ulong);
    void SetScore(ulong,int);
    void ActivateRosterGold(ulong);
    void DeactivateRosterGold();
};
struct mmHUD {
    mmCRHUD* CrHud;
    void AddPlayer(char*,ulong,int,int);
};
struct RadialGauge : asNode {
    float *CurrentValue{},*MaxValue{}, MinValue{}, RotMin{}, RotMax{};
    Vector3 Pos;
    struct { Matrix34 Matrix; } LCS;
    void Update();
};
"""

_TESTS = r"""
int main()
{
    char race[]="test";
    mmWaypoints empty;
    empty.Mode=1;
    assert(!empty.LoadCSV(race,0) && empty.Count==0);
    empty.Update();
    assert(!empty.updates);
    assert(empty.LineIntersect({0,1},{0,-1},{-2,0},{2,0},0));
    assert(!empty.LineIntersect({0,1},{0,-1},{1,0},{1,3},1));
    assert(!empty.LineIntersect({1,1},{2,2},{1,2},{2,3},1));
    assert(!empty.LineIntersect({3,1},{3,-1},{-2,0},{2,0},0));
    assert(empty.LineIntersect({3,1},{3,-1},{-2,0},{2,0},1));

    rows={{0,0,-60,0},{0,0,0,0},{0,0,60,0},{0,0,120,0}};
    mmWaypoints reverse;
    reverse.Mode=1;
    assert(reverse.LoadCSV(race,1) && reverse.Count==4 && reverse.children==4);
    assert(reverse.Positions[0].z==-60 && reverse.Positions[1].z==120);
    assert(reverse.Positions[2].z==60 && reverse.Positions[3].z==0);
    assert(reverse.Points[0]->name=="pt_finish" && reverse.Points[3]->name=="pt_check");
    mmWaypoints back;
    back.Mode=2;
    assert(back.LoadCSV(race,1) && back.Positions[0].z==120 && back.Positions[3].z==-60);
    rows.resize(3);
    mmWaypoints raceway;
    raceway.Mode=2;
    assert(raceway.LoadCSV(race,0) && raceway.children==3);
    assert(raceway.Points[2]->name=="pt_finish" && raceway.Points[1]->IdentMask==2);
    assert(mem::bit_cast<float>(raceway.Points[1]->Radius)==6);
    assert(mem::bit_cast<float>(raceway.Points[2]->Radius)==15);
    assert(positionResets==7);
    raceway.Reset();
    assert(!raceway.Points[0]->active && !raceway.Points[2]->active);
    unsigned mask=1;
    Matrix34 car;
    car.m3.y=51;
    assert(!raceway.AnyAIWPHit(mask,0,car,raceway.Size,0) && mask==1);
    car.m3.y=0;
    assert(raceway.AIWPHit(1,0,car,raceway.Size,0));
    assert(raceway.AnyAIWPHit(mask,0,car,raceway.Size,0) && mask==3);
    assert(!raceway.AnyAIWPHit(mask,0,car,raceway.Size,0));
    raceway.field_48=1;
    raceway.Update();
    assert(!raceway.updates);
    raceway.field_48=0;
    raceway.Update();
    assert(raceway.Current==2 && raceway.Cleared==2 && raceway.Progress==3);
    assert(raceway.end.calls==1 && raceway.Points[2]->active && raceway.speech.finish==1);
    assert(!raceway.signal.calls && raceway.AnyWPHits(0)==-1);
    raceway.driver.Car.ics.World.m3.z=60;
    raceway.Update();
    assert(raceway.field_30 && raceway.Progress==7 && raceway.arrows==1 && raceway.displays==1);
    assert(raceway.updates==2);

    rows.resize(2);
    MMSTATE.GameMode=mmGameMode::Circuit;
    mmWaypoints circuit;
    circuit.Mode=1;
    assert(circuit.LoadCSV(race,0));
    circuit.Reset();
    circuit.Update();
    assert(!circuit.Current && circuit.HitRoom==100 && circuit.Progress==3);
    circuit.driver.Car.ics.World.m3.z=-60;
    circuit.driver.Hud.LapTimer.time=45;
    circuit.Update();
    assert(circuit.field_40==1 && circuit.field_50==45 && circuit.speech.laps==1);
    assert(circuit.Current==1 && !circuit.Points[1]->Initialized && !circuit.field_30);
    circuit.driver.Car.ics.World.m3.z=0;
    circuit.Update();
    assert(circuit.speech.finish==1 && !circuit.Current);
    circuit.driver.Car.ics.World.m3.z=-60;
    circuit.driver.Hud.LapTimer.time=82;
    circuit.Update();
    assert(circuit.field_40==2 && circuit.field_30 && circuit.driver.Hud.elapsed==37);
    assert(circuit.driver.Hud.finishedLaps==2);

    rows={{0,0,0,0},{0,0,1,0},{0,0,2,0},{0,0,3,0},{0,0,4,0},{0,0,5,0}};
    mmWaypoints blitz;
    blitz.Mode=3; blitz.field_44=2;
    assert(blitz.LoadCSV(race,0) && blitz.Count==3 && blitz.children==3);
    assert(blitz.Positions[1].z==1 && blitz.Positions[2].z==5);
    assert(blitz.Points[2]->IdentMask==4 && blitz.Points[2]->height==7);

    float value=0, maximum=8000, fraction=1;
    RadialGauge needle;
    needle.CurrentValue=&value; needle.MaxValue=&maximum;
    needle.MinValue=800; needle.RotMin=-5; needle.RotMax=5;
    needle.Pos={1,2,3};
    needle.Update();
    assert(needle.LCS.Matrix.angle==-4 && needle.LCS.Matrix.m3.z==3);
    value=9000;
    needle.Update();
    assert(needle.LCS.Matrix.angle==5);
    std::swap(needle.RotMin,needle.RotMax);
    needle.Update();
    assert(needle.LCS.Matrix.angle==-5 && needle.updates==3);

    mmPlayer driver;
    mmExternalView display{&driver};
    mmGearIndicator gear{&driver,&display};
    mmSpeedIndicator speed{&display};
    agiBitmap digits[12];
    for(int i=0;i<12;++i) {
        gear.bitmaps_[i]=&digits[i];
        if(i<10) speed.digits_[i]=&digits[i];
    }
    auto& trans=driver.Car.Sim.Trans;
    auto& draws=pipeline.calls;
    trans.gear=3; gear.Draw();
    trans.IsAutomatic=true; gear.Draw();
    trans.gear=-1; gear.Draw();
    trans.InPark=true; gear.Draw();
    assert(draws.size()==4 && draws[0].image==digits+3 && draws[1].image==digits+11);
    assert(draws[2].image==digits+9 && draws[3].image==digits+10 && draws[3].x==6 && draws[3].y==10);
    draws.clear();
    speed.Draw();
    assert(draws.size()==1 && draws[0].image==digits && draws[0].x==21);
    draws.clear();
    driver.Speed=10.9f;speed.Draw();
    assert(draws.size()==2 && draws[0].image==digits+1 && draws[1].image==digits);
    draws.clear();
    driver.Speed=108;speed.Draw();
    assert(draws.size()==3 && draws[0].image==digits+1 && draws[1].image==digits && draws[2].image==digits+8);
    assert(draws[0].x==10 && draws[1].x==16 && draws[2].x==21 && draws[2].y==15);
    mmLinearGauge bar{&display,&value,&maximum,&fraction,.125f,&digits[0]};
    value=0;bar.Draw();
    assert(draws.back().width==100);
    value=8000;fraction=.75f;bar.Draw();
    assert(draws.back().width==750 && draws.back().y==11);


    mmWaypointInstance gate;
    auto& matrices=agiCurState.transforms;
    waypointDistance=5;
    gate.Draw(2);
    assert(agiCurState.flushes==1 && !agiCurState.alpha && gate.mesh[0].color==0xfaffffffu);
    assert(gate.mesh[1].plain==1 && gate.mesh[2].plain==1 && matrices.size()==3);
    assert(matrices[0].m0.x==6 && matrices[0].m1.y==7 && matrices[0].m2.z==6 && matrices[0].m3.z==30);
    assert(matrices[1].m0.x==1 && matrices[1].m3.z==30 && matrices[2].m3.z==0);
    gate.kind_=1;
    waypointDistance=4;
    gate.Draw(2);
    assert(gate.mesh[0].plain==1 && gate.mesh[1].lit==1 && agiCurState.flushes==1);
    assert(matrices[3].angle==12);
    PHYS.World.m3={10,20,40};
    gate.kind_=2;
    waypointDistance=250;
    gate.Draw(2);
    assert(gate.mesh[0].plain==1 && gate.mesh[1].plain==2 && agiCurState.flushes==1);
    assert(matrices[6].m3.y==19 && matrices[6].m0.x==6 && matrices[6].m2.z==6);
    agiCurState.alpha=true;
    waypointDistance=127;
    gate.Draw(2);
    assert(agiCurState.alpha && agiCurState.flushes==2 && gate.mesh[0].color==0x80ffffffu);

    mmCRHUD roster;
    mmHUD hud{&roster};
    char longName[]="1234567890123456789", other[]="Other";
    hud.AddPlayer(longName,100,4,0x00ff0000);
    hud.AddPlayer(other,100,99,0);
    assert(roster.count_==1 && !std::strcmp(roster.names_[0].lines_[0].Text,"1234567890123456"));
    assert(roster.names_[0].color.x==1 && !std::strcmp(roster.scores_[0].text_,"4"));
    for (int id=101;id<109;++id)
        hud.AddPlayer(other,id,id,0x0000ff00);
    assert(roster.count_==7 && roster.ids_[6]==106 && roster.names_[6].active);
    roster.SetScore(101,42);
    roster.ActivateRosterGold(101);
    assert(roster.markers_[1].active && !roster.markers_[0].active);
    roster.DeactivateRosterGold();
    assert(!roster.markers_[1].active);
    roster.RemovePlayer(999);
    assert(roster.count_==7);
    roster.RemovePlayer(100);
    assert(roster.count_==6 && roster.ids_[0]==101 && !roster.ids_[6]);
    assert(!std::strcmp(roster.scores_[0].text_,"42") && !std::strcmp(roster.names_[0].lines_[0].Text,other));
    assert(!roster.names_[6].active && !roster.scores_[6].active);
    hud.AddPlayer(other,200,5,0);
    assert(roster.ids_[6]==200 && roster.scores_[6].active);
}
"""


if __name__ == "__main__":
    unittest.main()
