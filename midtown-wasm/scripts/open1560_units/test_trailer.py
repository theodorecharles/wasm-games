"""Offline checks for the Open1560 trailer lifecycle, transforms and rendering."""

from hashlib import sha256
import os
from pathlib import Path
import subprocess
import shutil
import tempfile
import unittest

if __package__:
    from . import trailer, vehicle
    from .test_paths import ENGINE_ROOT, TEST_ROOT
    from .test_render_web import PORT, method, stage_headers
else:
    import trailer, vehicle
    from test_paths import ENGINE_ROOT, TEST_ROOT
    from test_render_web import PORT, method, stage_headers


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "trailer"


class TrailerTests(unittest.TestCase):
    def test_pins(self):
        with self.assertRaisesRegex(ValueError, "assembly"):
            trailer.generate("")
        for name, (_, transform) in trailer.PORTS.items():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "layout"):
                transform("")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires pinned source and C++")
    def test_trailer(self):
        source = trailer.generate((CODE / "game.asm").read_text())
        SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as temp:
            stage = Path(temp)
            stage_headers(stage)
            for name, (digest, transform) in {**vehicle.PORTS, **trailer.PORTS}.items():
                raw = (CODE / name).read_bytes()
                self.assertEqual(sha256(raw).hexdigest(), digest)
                target = stage / name
                private = target.with_suffix(".private")
                with private.open("x") as fp:
                    fp.write(transform(raw.decode()))
                private.replace(target)
            options = dict(cwd=temp, env=dict(os.environ, TMPDIR=temp), check=True, timeout=25)
            compiler = ["c++", "-std=c++17", "-m32", "-ffp-contract=off"]
            (stage / "trailer.cpp").write_text(source + OFFSETS)
            subprocess.run(compiler + [
                "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560", "-D__wasm__", "-Wno-invalid-offsetof",
                "-include", "cfloat", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                "-I" + temp, "-I" + str(PORT), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                "-I" + str(ENGINE_ROOT / "vendor/mem"), "-fsyntax-only", "trailer.cpp"], **options)
            methods = ("void ARTS_FASTCALL mmTrailerInstance::Draw(i32", "Vector3& ARTS_FASTCALL mmTrailerInstance::GetPos(",
                       "void ARTS_FASTCALL mmTrailerInstance::FromMatrix(", "Matrix34& ARTS_FASTCALL mmTrailerInstance::ToMatrix(",
                       "void mmTrailer::AfterLoad(", "void mmTrailer::BeforeSave(", "void mmTrailer::RestoreImpactParams(",
                       "void mmTrailer::SetHackedImpactParams(", "void mmTrailer::Reset(", "void mmTrailer::Update(")
            fixture = PRELUDE + "\n".join(method(source, name) for name in methods) + CHECKS
            (stage / "check.cpp").write_text(fixture)
            subprocess.run(compiler + ["-Wall", "-Wextra", "-Werror", "check.cpp", "-o", "check"], **options)
            subprocess.run([str(stage / "check")], **options)


OFFSETS = r"""
// Standalone omits debug-only fields and narrows b32. Check relative
// offsets within uninterrupted data members shared by both builds.
static_assert(offsetof(mmTrailerInstance, Trailer) == sizeof(mmInstance));
static_assert(offsetof(mmTrailerInstance, Matrix) == sizeof(mmInstance) + sizeof(mmTrailer*));
static_assert(offsetof(mmWheel, BrakingInput) - offsetof(mmWheel, Center) == 0x24c - 0x190);
static_assert(offsetof(mmWheel, BrakeRatio) - offsetof(mmWheel, CarSim) == 0xa0 - 0x88);
static_assert(offsetof(asInertialCS, LinearVelocity) - offsetof(asInertialCS, Mass) == 0xcc - 0x94);
"""

PRELUDE = r"""
#include <cassert>
#include <vector>
#define ARTS_FASTCALL
using i32 = int;
constexpr int INST_LOD_HIGH = 3, MESH_DRAW_CLIP = 1, YAXIS = 1;
struct Vector3 {
    float x{}, y{}, z{};
    Vector3 operator+(Vector3 v) const { return {x+v.x,y+v.y,z+v.z}; }
};
struct Matrix34 {
    Vector3 m3;
    float heading{};
    void Rotate(int axis,float value) { assert(axis==YAXIS); heading=value; }
};
struct asNode {
    int resets{}, updates{};
    void Reset() { ++resets; }
    void Update() { ++updates; }
};
struct mmWheel : asNode {
    float BrakeRatio{}, BrakingInput{}, Steering{};
    Matrix34 World;
    void CopyVars(mmWheel* source) { BrakeRatio=source->BrakeRatio; }
    void SetInputs(float turn,float brake) { Steering=turn; BrakingInput=brake; }
};
struct mmCarSim {
    Vector3 ResetPosition;
    float ResetRotation{}, Steering{}, Brakes{};
    struct { bool InPark{}; } Trans;
};
struct mmTrailer : asNode {
    struct : asNode {
        float Mass{}, Elasticity{}, Friction{};
        Matrix34 Matrix,World;
        void SetMass(float x,float y,float z,float m) { assert(x==3 && y==4 && z==9); Mass=m; }
    } ICS;
    asNode Bound;
    struct { bool active=true; void DeactivateNode() { active=false; } } Splash;
    mmWheel WheelFL, WheelFR, WheelBL, WheelBR;
    mmCarSim* CarSim{};
    Vector3 InertiaBox{3,4,9}, Center;
    float Mass{}, BoundElasticity{}, BoundFriction{};
    void Reset(); void Update(); void AfterLoad(); void BeforeSave();
    void SetHackedImpactParams(); void RestoreImpactParams();
};
struct mmInstance { void Draw(int) { assert(false); } };
struct Renderer {
    const Matrix34* world{};
    void SetWorld(const Matrix34& m) { world=&m; }
    bool IsDebugDrawEnabled() { return false; }
} renderer;
Renderer* Viewport() { return &renderer; }
Renderer* Sim() { return &renderer; }
struct Mesh {
    int index{};
    static inline std::vector<int> order;
    void Draw(int flag) { assert(flag==1); order.push_back(index); }
    void DrawLit(int,int flag,void*) { assert(flag==1); order.push_back(10+index); }
    void DrawColor(unsigned c,int flag) { assert(c==0xff808080u && flag==1); order.push_back(20+index); }
};
struct mmTrailerInstance : mmInstance {
    mmTrailer* Trailer{};
    int DynamicLighter{};
    bool ShowLights{};
    Mesh parts[7]{};
    Mesh* GetMeshSet(int,int i) { parts[i].index=i; return &parts[i]; }
    void Draw(int); Vector3& GetPos(); void FromMatrix(const Matrix34&); Matrix34& ToMatrix(Matrix34&);
};
"""

CHECKS = r"""
int main()
{
    mmCarSim car;
    mmTrailer t;
    t.CarSim=&car;
    t.Mass=500;
    t.BoundElasticity=.2f; t.BoundFriction=.3f;
    t.WheelFL.BrakeRatio=.5f; t.WheelBL.BrakeRatio=.75f;
    t.AfterLoad();
    assert(t.ICS.Mass==500 && t.WheelBR.BrakeRatio==.75f);
    t.ICS.Elasticity=.625f; t.ICS.Friction=.75f; t.ICS.Mass=900;
    t.BeforeSave(); assert(t.Mass==900);
    t.SetHackedImpactParams();
    assert(t.ICS.Elasticity==0 && t.ICS.Friction==2 && t.WheelFL.BrakingInput==.5f);
    car.ResetPosition={1,2,3}; car.ResetRotation=1.25f; t.Center={-1,3,2};
    t.Reset();
    assert(!t.Splash.active && t.resets==1 && t.ICS.resets==1 && t.Bound.resets==1);
    assert(t.WheelFL.resets && t.WheelFR.resets && t.WheelBL.resets && t.WheelBR.resets);
    assert(t.ICS.Elasticity==.625f && t.ICS.Friction==.75f && t.WheelFL.BrakingInput==0);
    mmTrailerInstance inst;
    inst.Trailer=&t;
    assert(inst.GetPos().x==0 && inst.GetPos().y==5 && inst.GetPos().z==5 && t.ICS.Matrix.heading==1.25f);
    Matrix34 m;
    inst.ToMatrix(m); m.m3.z=20; inst.FromMatrix(m); assert(inst.GetPos().z==20);
    car.Steering=.375f; car.Brakes=.5f;
    t.Update();
    assert(t.updates==1 && t.WheelFL.Steering==.375f && t.WheelBR.Steering==-.375f);
    assert(t.WheelFR.BrakingInput==.25f && t.WheelBL.BrakingInput==.375f);
    inst.Draw(3);
    assert((Mesh::order==std::vector<int>{10,6,1,2,3,4}));
    assert(renderer.world==&t.WheelBR.World);
    Mesh::order.clear();
    car.Trans.InPark=true; inst.ShowLights=true; inst.Draw(3);
    assert((Mesh::order==std::vector<int>{10,26,1,2,3,4}));
    Mesh::order.clear();
    inst.Draw(1); assert((Mesh::order==std::vector<int>{0}) && renderer.world==&t.ICS.World);
}
"""

if __name__ == "__main__":
    unittest.main()
