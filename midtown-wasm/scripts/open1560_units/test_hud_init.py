"""Offline checks for Open1560 initialization and display translations."""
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
from open1560_units import driver, hud, hud_init, instances, lamp, single, views
from open1560_units.test_paths import ENGINE_ROOT, TEST_ROOT

CODE = ENGINE_ROOT / "code/midtown"
PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"
SCRATCH = TEST_ROOT / "hud-init"


def method(source, name):
    start = source.index(name)
    return source[start:source.index("\n}", start) + 2] + "\n"


class HudInitTests(unittest.TestCase):
    def test_guards(self):
        with self.assertRaises(ValueError):
            hud_init.generate("??0mmHUD@@QAE@XZ PROC PUBLIC")
        for _, patch in hud_init.PORTS.values():
            with self.assertRaises(ValueError):
                patch("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_initializers(self):
        source = hud_init.generate((CODE / "game.asm").read_text())
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as work:
            stage = Path(work)
            ports = {**lamp.PORTS, **hud.PORTS, **driver.PORTS, **single.PORTS, **instances.PORTS, **hud_init.PORTS}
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
            for path in ("mmgame/game.h", "mmcity/cullcity.h", "mmcity/instchn.h", "mmeffects/mmnumber.h",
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
                "-fsyntax-only", "init.cpp", *hud_init.SOURCES], **options)
            methods = ("static i32 directionFrame(", "i32 mmWaypoints::BlitzRemove(",
                       "void mmWaypoints::CalculateGatePoints(", "i32 DLPTemplate::BoundBox(", "void mmWaypoints::ResetAllTags(",
                       "void mmWaypoints::Reset()", "void mmIcons::RegisterOpponents(",
                       "static double iconDistance(", "void mmIcons::Cull()")
            cpp = _OBSERVERS + "".join(method(source, name) for name in methods) + _TESTS
            (stage / "check.cpp").write_text(cpp)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "check.cpp", "-o", "check"], **options)
            subprocess.run([str(stage / "check")], **options)

            arrow = ("Matrix34 Matrix34::Inverse()", "void mmArrow::ReColorArrow(", "void mmArrow::Update()",
                     "void asMeshSetForm::SetZRead(", "void asMeshSetForm::SetZWrite(",
                     "void asMeshSetForm::Update()", "void asMeshSetForm::Cull()")
            fixture = _ARROW + "".join(method(source, name) for name in arrow) + _ARROW_TESTS
            (stage / "arrow.cpp").write_text(fixture)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "arrow.cpp", "-o", "arrow"], **options)
            subprocess.run([str(stage / "arrow")], **options)


_OBSERVERS = r"""
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstring>
#include <limits>
#include <vector>
using i32 = int;
using u32 = unsigned;
using f32 = float;
#define aconst const
struct Matrix34;
struct Vector2 { float x,y; };
struct Vector3 {
    float x=0,y=0,z=0;
    void Dot(Vector3 p,const Matrix34&) { *this=p; }
};
struct Matrix34 { Vector3 m3; } IDENTITY;
struct DLPVertex { unsigned Id; };
struct DLPPatch { int NumVertices; DLPVertex* Vertices; };
struct DLPGroup { int NumPatches; unsigned short* PatchIndices; int NumVertices; unsigned short* VertexIndices; };
struct DLPTemplate {
    Vector3* Vertices;
    DLPPatch* Patches;
    DLPGroup* group;
    DLPGroup* GroupExists(const char* name) { return !std::strcmp(name,"MAP") ? group : nullptr; }
    i32 BoundBox(Vector3&,Vector3&,const char*);
};
struct Point {
    bool active{},Initialized{};
    void Activate() { active=true; }
    void Deactivate() { active=false; }
};
struct Driver {
    struct Display {
        int resets{};
        void SetWPCleared(int cleared,int count) { assert(!cleared && count==3);++resets; }
    } Hud;
};
struct mmWaypoints {
    int Mode{}, Count{}, Current{}, HitRoom{}, Cleared{}, Progress{}, LastGoal{};
    int field_24{}, field_30{}, field_38{}, field_40{}, field_48{}, field_50{};
    Point** Points;
    Driver* Player;
    int GetHitRoom(int n) { return n+10; }
    void ResetAllTags(); void Reset();
    i32 field_44{};
    i32 BlitzRemove(i32);
    void CalculateGatePoints(Vector3, f32, f32, Vector2*, Vector2*);
};
struct agiBitmap {
    int id;
    int GetWidth() { return 10; }
    int GetHeight() { return 5; }
};
struct mmText {
    static inline int created=0;
    static inline agiBitmap labels[12]{};
    struct Result { agiBitmap* value; agiBitmap* release(){return value;} };
    static Result CreateFitBitmap(char*, void*, int, int background) {
        assert(background==0x101010);
        labels[created].id=created;
        return {&labels[created++]};
    }
};
struct OppIconInfo {
    u32 Color{};
    bool Enabled{};
    Matrix34* Position{};
    i32 Place{};
    char Name[16]{};
    agiBitmap* Bitmap{};
};
enum { OPP_ICON_GOLD=10, OPP_ICON_BLANK=11 };
enum class agiFogMode { None, Fog };
struct State {
    agiFogMode fog=agiFogMode::Fog;
    void SetZEnable(bool on){ assert(!on); }
    void SetZWrite(bool on){ assert(!on); }
    agiFogMode SetFogMode(agiFogMode value){ auto old=fog;fog=value;return old; }
    void SetTexture(void*){}
} agiCurState;
struct Pipeline {
    bool in_scene_=true;
    std::vector<int> labels;
    int GetWidth(){return 800;}
    int GetHeight(){return 600;}
    void CopyClippedBitmap(int x,int y,agiBitmap* image,int,int,int,int,int,int,int,int) {
        labels.push_back(image->id);
        assert(x==395 && y==295);
    }
} pipeState;
Pipeline* Pipe(){return &pipeState;}
struct Params {
    Matrix34 View;
    float Width=1,Height=1,X=0,Y=0,ProjX=1,ProjY=1;
    void SetWorld(const Matrix34&){}
    Params& GetParams(){return *this;}
} params;
Params* Viewport(){return &params;}
struct Sorter {
    int flushed{};
    void Cull(int value){flushed+=value;}
} sorter;
Sorter* TexSorter(){return &sorter;}
struct agiMeshSet {
    static inline std::vector<unsigned> frames;
    static void InitCards(int){}
    static void DrawCard(Vector3& p,float scale,unsigned rotation,unsigned color,unsigned frame) {
        assert(p.y==2 && scale==2.0f && rotation==1);
        frames.push_back(color==0xffffffff ? frame : 100+color);
    }
};
struct mmIcons {
    int Count{},Mode{},Arrow{},Icon{};
    Matrix34* Transform{};
    OppIconInfo* Opponents{};
    float NearDistanceSquared{20},FarDistanceSquared{1000};
    void* Texture{};
    void RegisterOpponents(OppIconInfo*,int,void*);
    void Cull();
};
"""

_TESTS = r"""
int main()
{
    Vector3 vertices[]{{-90,0,30},{3,5,-2},{9,-2,4},{0,0,8}};
    DLPVertex refs[]{{1},{2}};
    DLPPatch patches[]{{2,refs}};
    unsigned short patch=0, isolated=3;
    DLPGroup group{1,&patch,1,&isolated};
    DLPTemplate city{vertices, patches, &group};
    Vector3 lo,hi;
    assert(!city.BoundBox(lo,hi,"NONE") && !lo.x && !hi.x);
    assert(city.BoundBox(lo,hi,"MAP"));
    assert(lo.x==0 && lo.y==-2 && lo.z==-2 && hi.x==9 && hi.y==5 && hi.z==8);

    Driver driver;
    Point a,b,c;
    Point* points[]{&a,&b,&c};
    mmWaypoints wp;
    wp.Player=&driver; wp.Points=points; wp.Count=3; wp.Mode=2;
    wp.Reset();
    assert(a.Initialized && !a.active && b.active && !c.active && wp.HitRoom==11);
    assert(wp.Progress==1 && wp.Current==1 && wp.Cleared==1);
    wp.Mode=1;wp.Reset();
    assert(!a.Initialized && a.active && b.active && c.active && driver.Hud.resets==3);
    wp.Mode=3;wp.Reset();
    assert(a.Initialized && !a.active && c.active);

    Vector2 left,right;
    wp.CalculateGatePoints({4,10,8},0,5,&left,&right);
    assert(left.x==9 && left.y==8 && right.x==-1 && right.y==8);
    wp.Count=6;
    for (int i=0; i<6; ++i) {
        wp.field_44=2;
        assert(wp.BlitzRemove(i)==(i==2 || i==3 || i==4));
        wp.field_44=3;
        assert(wp.BlitzRemove(i)==(i==2 || i==4));
    }
    assert(directionFrame(0)==0 && directionFrame(22.5f)==1 && directionFrame(67.5f)==2);
    assert(directionFrame(-90)==6 && directionFrame(337.5f)==0);

    mmIcons icons;
    Matrix34 viewer, transforms[4]{};
    OppIconInfo opponents[12]{};
    icons.Transform=&viewer;
    icons.RegisterOpponents(opponents,12,&viewer);
    assert(icons.Count==10 && icons.Mode==3 && mmText::created==12);
    for (int i=0; i<12; ++i) assert(opponents[i].Bitmap->id==i);
    for (int i=0;i<4;++i) {
        opponents[i].Color=i;opponents[i].Enabled=true;
        opponents[i].Position=&transforms[i];transforms[i].m3={0,-2,-float(5+i)};
    }
    opponents[0].Place=2;opponents[1].Place=1;
    opponents[2].Place=OPP_ICON_BLANK;opponents[3].Place=OPP_ICON_GOLD;
    icons.Cull();
    assert((agiMeshSet::frames==std::vector<unsigned>{101,0,102,103,9,100,1}));
    assert(agiCurState.fog==agiFogMode::Fog && sorter.flushed==1);
    pipeState.in_scene_=false;
    icons.Cull();
    assert((pipeState.labels==std::vector<int>{3,2,1,0}));
    params.Width=0.25f;icons.Cull();assert(pipeState.labels.size()==4);
    icons.RegisterOpponents(opponents,3,nullptr);
    assert(icons.Mode==0 && icons.Count==3 && mmText::created==12);
}
"""


_ARROW = r"""
#include <cassert>
#include <cmath>
using f32 = float;
using i32 = int;
using u32 = unsigned;
int warnings=0;
void Warningf(const char*) { ++warnings; }
struct Matrix34;
struct Vector3 {
    float x{},y{},z{};
    Vector3 operator-() const {return {-x,-y,-z};}
    Vector3 operator~() const {
        float m=std::sqrt(x*x+y*y+z*z);
        return {x/m,y/m,z/m};
    }
    Vector3 operator%(Vector3 p) const {return {y*p.z-z*p.y,z*p.x-x*p.z,x*p.y-y*p.x};}
    Vector3 operator^(const Matrix34&) const;
};
constexpr Vector3 XAXIS{1,0,0}, YAXIS{0,1,0};
struct Matrix34 {
    Vector3 m0{1,0,0},m1{0,1,0},m2{0,0,1},m3{};
    Matrix34 Inverse() const;
    void Rotate(Vector3 axis,float angle) {
        assert(axis.x==1 && angle<-.34f && angle>-.35f);
        const auto c=std::cos(angle),s=std::sin(angle);
        m2={m2.x,m2.y*c-m2.z*s,m2.z*c+m2.y*s};
    }
};
Vector3 Vector3::operator^(const Matrix34& m) const {
    return {x*m.m0.x+y*m.m1.x+z*m.m2.x+m.m3.x,
            x*m.m0.y+y*m.m1.y+z*m.m2.y+m.m3.y,
            x*m.m0.z+y*m.m1.z+z*m.m2.z+m.m3.z};
}
struct asNode {
    int updates{};
    bool active{};
    void Update(){++updates;}
    void ActivateNode(){active=true;}
    void DeactivateNode(){active=false;}
};
struct Scene {
    bool alpha{},read=true,write=true;
    int declared{},flushed{};
    Scene* current_camera_=this;
    Matrix34 transform;
    Matrix34* GetCurrentMatrix(){return &transform;}
    void SetWorld(const Matrix34& m){assert(&m==&transform);}
    void DeclareCullable(asNode*){++declared;}
    void SetZEnable(bool on){read=on;}
    void SetZWrite(bool on){write=on;}
    bool SetAlphaEnable(bool on){auto old=alpha;alpha=on;return old;}
    void Cull(int i){flushed+=i;}
} agiCurState;
Scene* Sim(){return &agiCurState;}
Scene* CullMgr(){return &agiCurState;}
Scene* TexSorter(){return &agiCurState;}
void agiMeshLighterUpdateColors(){}
constexpr int MESH_DRAW_CLIP=1;
struct Shape {
    bool Colors{};
    int draws{};
    void DrawLit(int,int,void*){assert(!agiCurState.alpha); draws+=10;}
    void DrawLitSph(int,int,int){assert(!agiCurState.alpha);draws+=100;}
    void DrawColor(int,int){assert(agiCurState.alpha);++draws;}
};
struct asMeshSetForm : asNode {
    Shape* Mesh{};
    int Flags{3},Color{},Lighter{},SphMapTex{};
    void SetZRead(int);void SetZWrite(int);void Cull();void Update();
};
struct Frame { Matrix34 Matrix; };
float arotX=-20;
struct mmArrow : asNode {
    Frame* LinearCS{};
    Vector3* Interest{};
    Matrix34* Transform{};
    asMeshSetForm* GreenArrow{};
    asMeshSetForm* YellowArrow{};
    int Color=2;
    void Update();void ReColorArrow(int);
};
"""

_ARROW_TESTS = r"""
int main()
{
    Matrix34 scale{{0,-2,0},{1,0,0},{2,0,4},{6,-8,2}};
    const Vector3 p{9,6,2}, recovered=(p ^ scale) ^ scale.Inverse();
    assert(recovered.x==9 && recovered.y==6 && recovered.z==2);
    Matrix34 singular=scale;
    singular.m1={};
    const auto unchanged=singular.Inverse();
    assert(warnings==1 && unchanged.m3.z==2 && unchanged.m0.y==-2);

    Frame frame;
    Matrix34 vehicle;
    vehicle.m3={12,5,33};
    Vector3 goal{12,-100,3};
    asMeshSetForm green,yellow;
    Shape shape;
    mmArrow arrow;
    arrow.LinearCS=&frame;
    arrow.Transform=&vehicle;
    arrow.GreenArrow=&green;arrow.YellowArrow=&yellow;
    arrow.Update();assert(arrow.updates==1 && arrow.Color==2);
    arrow.Interest=&goal;
    arrow.Update();assert(arrow.Color==2);
    green.Mesh=&shape;
    arrow.Update();assert(arrow.Color==2);
    shape.Colors=true;
    arrow.Update();assert(arrow.Color==0 && green.active && !yellow.active);
    assert(frame.Matrix.m0.x==1 && frame.Matrix.m1.y==1 && frame.Matrix.m2.z>.9f);
    assert(frame.Matrix.m3.y==2 && std::abs(frame.Matrix.m3.z+6.1f)<1.e-5f);
    vehicle.m0.x=-1; vehicle.m2.z=-1;
    arrow.Update();assert(arrow.Color==1 && !green.active && yellow.active && arrow.updates==5);
    assert(frame.Matrix.m2.z<-.9f);

    green.Update();yellow.Update();assert(agiCurState.declared==1);
    green.SetZRead(0);green.SetZWrite(0);
    green.Color=0x8000ff00u;
    green.Cull();
    assert(!agiCurState.alpha && !agiCurState.read && !agiCurState.write && shape.draws==1);
    green.Color=0;agiCurState.alpha=true;green.SetZRead(1);
    green.Cull();assert(agiCurState.alpha && agiCurState.read && !agiCurState.write && shape.draws==11);
    green.SphMapTex=1;green.SetZWrite(1);green.Cull();
    assert(agiCurState.write && shape.draws==111 && agiCurState.flushed==3);
}
"""

if __name__ == "__main__":
    unittest.main()
