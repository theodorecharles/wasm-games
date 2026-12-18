"""Open1560 wheel and fender detachment from the pinned vehicle procedures."""

from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 car parts source")
    return _CPP


_CPP = r'''// Generated from pinned GPL-3.0 Open1560 mmCarModel procedures.
#include "mmcar/carmodel.h"
#include "mmcar/carsim.h"
#include "mmcar/wheel.h"
#include "mmbangers/active.h"
#include "mmbangers/banger.h"
#include "mmbangers/data.h"
#include "mmcity/cullcity.h"
#include "mmphysics/phys.h"
#include <cmath>

static_assert(CAR_FLAG_FL_WHEEL == (1 << 9) && CAR_FLAG_R_FENDER == (1 << 14));
static_assert(sizeof(mmCarModel::Bangers) == 6 * sizeof(mmHitBangerInstance*));

void mmCarModel::EjectWheels(i32 parts)
{
    const auto eject = [&](mmWheel& wheel, i32 flag, i32 fender) {
        CarFlags &= ~u32(flag | fender);
        EjectPart(&wheel, WHL0_Entry, i16(MeshIndex + 6), flag);
        if (fender && (CarFlags & CAR_FLAG_FENDERS))
            EjectPart(&wheel, FNDR0_Entry, i16(MeshIndex + 14), fender);
    };
    if (parts & CAR_FLAG_FL_WHEEL) eject(CarSim->FrontLeft, CAR_FLAG_FL_WHEEL, CAR_FLAG_L_FENDER);
    if (parts & CAR_FLAG_FR_WHEEL) eject(CarSim->FrontRight, CAR_FLAG_FR_WHEEL, CAR_FLAG_R_FENDER);
    if (parts & CAR_FLAG_BL_WHEEL) eject(CarSim->BackLeft, CAR_FLAG_BL_WHEEL, 0);
    if (parts & CAR_FLAG_BR_WHEEL) eject(CarSim->BackRight, CAR_FLAG_BR_WHEEL, 0);
}

void mmCarModel::EjectPart(mmWheel* wheel, i16 banger, i16 mesh, i32 part)
{
    // -1 is the unassigned entry. AttachEntity requires valid banger data.
    if (banger < 0) return;
    auto* hit = BangerMgr()->GetBanger();
    CullCity()->ObjectsChain.Parent(hit, ChainId);
    hit->BangerIndex = banger;
    hit->MeshIndex = u16(mesh);
    hit->MeshVariant = PaintJobIndex;
    auto* active = static_cast<mmBangerActive*>(hit->AttachEntity());
    if (!active)
    {
        hit->Detach();
        return;
    }

    const f32 mass = hit->GetData()->Mass;
    const f32 side = wheel->Matrix.m3.x >= 0 ? 1.f : -1.f;
    const auto& velocity = CarSim->ICS.LinearVelocity;
    const f32 speed = velocity.Mag();
    const auto& lateral = CarSim->ICS.Matrix.m0;
    const auto outward = [side, speed](f32 axis) { return side * f32(double(axis) * speed * .1f); };
    auto& ics = active->ICS;
    // The original overwrites the vertical component after the mass multiplication.
    ics.LinearMomentum = {
        (velocity.x + outward(lateral.x)) * mass,
        std::fabs(velocity.y),
        (velocity.z + outward(lateral.z)) * mass
    };
    // All six parts use the front-left world axis (+998h) and the selected
    // wheel's own rotation speed (+20Ch).
    const auto& axis = CarSim->FrontLeft.World.m0;
    const double spin = double(wheel->RotationSpeed) * mass;
    ics.AngularMomentum = {f32(axis.x * spin), f32(axis.y * spin), f32(axis.z * spin)};
    ics.State = ICS_STATE_AWAKE;
    hit->SetFlags(INST_FLAG_100 | INST_FLAG_1000);
    hit->FromMatrix(wheel->World);
    ics.Matrix = ics.World = wheel->World;

    if (wheel == &CarSim->FrontRight || wheel == &CarSim->FrontLeft)
    {
        CarSim->SetHackedImpactParams();
        wheel->DeactivateNode();
    }
    CullCity()->ReparentObject(hit);
    PHYS.NewMover(hit);

    // 471B32 selects the highest part bit and clamps the result to [0, 5].
    i32 slot = 0;
    for (u32 bits = u32(part) >> 9; bits > 1 && slot < 5; bits >>= 1) ++slot;
    Bangers[slot] = hit;
}
'''

