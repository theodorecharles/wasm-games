"""Drive the pinned car-part code with a small in-memory physics fixture."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if __package__:
    from . import car_parts, cells, rotate
    from .test_cells import method
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    import car_parts, cells, rotate
    from test_cells import method
    from test_paths import ENGINE_ROOT, TEST_ROOT


CODE = ENGINE_ROOT / "code/midtown"
SCRATCH = TEST_ROOT / "car_parts"


class CarPartTests(unittest.TestCase):
    def test_pin(self):
        with self.assertRaises(ValueError):
            car_parts.generate("unexpected")

    @unittest.skipUnless((CODE / "game.asm").is_file() and shutil.which("c++"), "requires Open1560 and C++")
    def test_detachment(self):
        assembly = (CODE / "game.asm").read_text()
        source = car_parts.generate(assembly)
        numeric = cells.generate(assembly)
        flags = (CODE / "mmcar/carmodel.h").read_text()
        probe = "\n".join((
            rotate.generate(assembly),
            method(numeric, "double cellDot("), method(numeric, "f32 sqrtf_faster("),
            method(numeric, "f32 Vector3::Mag()"),
            "\n".join(line for line in flags.splitlines() if line.startswith("#define CAR_FLAG_")),
            OBSERVERS,
            method((CODE / "mmcar/carsim.cpp").read_text(), "void mmCarSim::SetHackedImpactParams()"),
            source[source.index("static_assert(CAR_FLAG"):],
            CHECKS,
        ))
        SCRATCH.mkdir(exist_ok=True, parents=True, mode=0o700)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            exe = Path(tmp) / "check"
            subprocess.run(["c++", "-std=c++17", "-m32", "-DARTS_STANDALONE", "-DARTS_TARGET_BUILD=1560",
                            "-ffp-contract=off", "-include", "cstring", "-include", str(CODE / "arts_pch.h"),
                            "-I" + str(CODE), "-I" + str(ENGINE_ROOT / "vendor/hedley"),
                            "-I" + str(ENGINE_ROOT / "vendor/mem"), "-x", "c++", "-", "-o", str(exe)],
                           input=probe, cwd=tmp, env=dict(os.environ, TMPDIR=tmp), text=True, check=True, timeout=25)
            subprocess.run([str(exe)], cwd=tmp, check=True, timeout=5)


OBSERVERS = r'''
#include <cassert>
constexpr int INST_FLAG_100 = 0x100, INST_FLAG_1000 = 0x1000, ICS_STATE_AWAKE = 1;

struct Motion {
    Matrix34 Matrix = IDENTITY, World = IDENTITY;
    Vector3 LinearVelocity, LinearMomentum, AngularMomentum;
    f32 Elasticity = .5f, Friction = .8f;
    i32 State = 0;
};
struct mmWheel {
    Matrix34 Matrix = IDENTITY, World = IDENTITY;
    f32 RotationSpeed {};
    int stops {};
    void DeactivateNode() { ++stops; }
};
struct mmCarSim {
    Motion ICS;
    mmWheel FrontLeft, FrontRight, BackLeft, BackRight;
    f32 Brakes {};
    void SetHackedImpactParams();
};
struct mmBangerActive { Motion ICS; };
struct mmHitBangerInstance {
    struct Part { f32 Mass; } data;
    mmBangerActive active;
    Matrix34 Matrix;
    i32 ChainId = -1, BangerIndex = -1, MeshVariant = -1;
    u16 MeshIndex {}, flags = 0x40;
    bool fail {}, detached {}, reparented {};
    void SetFlags(u16 bit) { flags |= bit; }
    void FromMatrix(const Matrix34& m) { Matrix = m; }
    mmBangerActive* AttachEntity() {
        assert(ChainId == 7 && BangerIndex > 0 && MeshVariant == 3);
        data.Mass = BangerIndex == 21 ? 2.f : 5.f;
        return fail ? nullptr : &active;
    }
    void Detach() { detached = true; }
    Part* GetData() { return &data; }
};
struct {
    mmHitBangerInstance objects[12];
    i32 count {};
    auto GetBanger() { assert(count < 12); return &objects[count++]; }
} pool;
auto BangerMgr() { return &pool; }
struct {
    struct { void Parent(mmHitBangerInstance* part, int chain) { part->ChainId = chain; } } ObjectsChain;
    void ReparentObject(mmHitBangerInstance* part) { part->reparented = true; }
} city;
auto CullCity() { return &city; }
struct {
    int count {};
    void NewMover(mmHitBangerInstance* p) {
        assert(p->reparented && p->flags == 0x1140 && p->active.ICS.State == ICS_STATE_AWAKE);
        ++count;
    }
} PHYS;
struct mmCarModel {
    mmCarSim* CarSim;
    u32 CarFlags = 0xffff;
    u16 MeshIndex = 140;
    i16 WHL0_Entry = 21, FNDR0_Entry = 33, ChainId = 7;
    i32 PaintJobIndex = 3;
    mmHitBangerInstance* Bangers[6] {};
    void EjectWheels(i32);
    void EjectPart(mmWheel*, i16, i16, i32);
};
'''


CHECKS = r'''
static void near(const Vector3& a, const Vector3& b)
{
    assert((a-b).Mag2() < 1.e-9f);
}

int main()
{
    mmCarSim sim;
    mmCarModel model {&sim};
    sim.ICS.LinearVelocity = {3,-4,0};
    sim.ICS.Matrix.m0 = {.6f,0,.8f};
    mmWheel* wheels[] {&sim.FrontLeft, &sim.FrontRight, &sim.BackLeft, &sim.BackRight};
    for (i32 i = 0; i < 4; ++i)
    {
        wheels[i]->RotationSpeed = 2.f + i;
        wheels[i]->Matrix.m3.x = i % 2 ? -1 : 1;
        wheels[i]->World.m3 = {f32(i), 2.f, 9.f};
    }
    sim.FrontLeft.World.m0 = {0,1,0};

    // A fender bit on its own does not select a wheel.
    model.EjectWheels(0x6000);
    assert(!pool.count && model.CarFlags == 0xffff);
    model.EjectWheels(0x7e00);
    assert(model.CarFlags == 0x81ff && pool.count == 6 && PHYS.count == 6);
    assert(sim.FrontLeft.stops == 2 && sim.FrontRight.stops == 2 && !sim.BackLeft.stops && !sim.BackRight.stops);
    assert(sim.ICS.Friction == 2 && sim.ICS.Elasticity == 0 && sim.Brakes == 1);
    const int order[] {0,2,4,5,1,3};
    for (i32 slot = 0; slot < 6; ++slot)
    {
        const int selected = slot < 4 ? slot : slot - 4;
        const auto& wheel = *wheels[selected];
        const auto* hit = model.Bangers[slot];
        assert(hit == &pool.objects[order[slot]]);
        assert(hit->BangerIndex == (slot < 4 ? 21 : 33));
        assert(hit->MeshIndex == (slot < 4 ? 146 : 154));
        const auto& motion = hit->active.ICS;
        const float mass = slot < 4 ? 2 : 5, sign = selected % 2 ? -1 : 1;
        near(motion.LinearMomentum, {(3 + sign * .3f) * mass, 4, sign * .4f * mass});
        near(motion.AngularMomentum, {0, wheel.RotationSpeed * mass, 0});
        assert(hit->Matrix.m3 == wheel.World.m3 && motion.Matrix.m3 == wheel.World.m3);
        assert(motion.World.m0 == wheel.World.m0 && motion.World.m3 == wheel.World.m3);
    }
    mmCarModel plain {&sim};
    plain.CarFlags &= ~CAR_FLAG_FENDERS;
    plain.EjectWheels(CAR_FLAG_FR_WHEEL);
    assert(pool.count == 7 && !plain.Bangers[5] && plain.Bangers[1] == &pool.objects[6]);
    assert(!(plain.CarFlags & (CAR_FLAG_R_FENDER | CAR_FLAG_FR_WHEEL)) && (plain.CarFlags & CAR_FLAG_FL_WHEEL));
    plain.EjectPart(&sim.BackLeft, 21, -2, 0);
    assert(plain.Bangers[0] == &pool.objects[7] && plain.Bangers[0]->MeshIndex == 65534);
    plain.EjectPart(&sim.BackLeft, 21, 2, 0x10000);
    assert(plain.Bangers[5] == &pool.objects[8]);
    pool.objects[9].fail = true;
    plain.EjectPart(&sim.BackLeft, 21, 2, CAR_FLAG_BL_WHEEL);
    assert(pool.objects[9].detached && !plain.Bangers[2] && PHYS.count == 9);
    plain.EjectPart(&sim.BackLeft, -1, 2, CAR_FLAG_BL_WHEEL);
    assert(pool.count == 10);

    // Zero belongs to the positive side. The highest bit wins for a mixed mask.
    sim.BackRight.Matrix.m3.x = 0.f;
    sim.BackRight.RotationSpeed = -4.f;
    plain.EjectPart(&sim.BackRight, 21, 2, CAR_FLAG_BR_WHEEL | CAR_FLAG_FL_WHEEL);
    assert(plain.Bangers[3] == &pool.objects[10] && plain.Bangers[0] == &pool.objects[7]);
    near(plain.Bangers[3]->active.ICS.LinearMomentum, {6.6f, 4, .8f});
    near(plain.Bangers[3]->active.ICS.AngularMomentum, {0, -8, 0});
}
'''


if __name__ == "__main__":
    unittest.main()

