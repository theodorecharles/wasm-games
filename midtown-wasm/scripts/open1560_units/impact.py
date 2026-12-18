"""Open1560 body, terrain and coupled-hitch contact response."""
import hashlib


def generate(assembly):
    if hashlib.sha256(assembly.encode()).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 assembly for contact response")
    return HEADERS + METHODS


HEADERS = r"""
#include "agi/physlib.h"
#include "data7/utimer.h"
#include "mmphysics/bound.h"
#include "mmphysics/inertia.h"
#include "mmphysics/joint.h"
#include "mmphysics/phys.h"
#include "mmdyna/isect.h"
#include "mmdyna/poly.h"
#include "mmcity/cullcity.h"
#include <cmath>
#ifdef ARTS_DEV_BUILD
i32 ImpactCallbackCount {};
#endif
"""


METHODS = r"""
agiPhysParameters& asBound::GetPhysMtl(const mmPolygon& poly)
{
    if (poly.MtlIndex && poly.MtlIndex <= agiPhysLib.Count())
        return agiPhysLib[poly.MtlIndex];
    static agiPhysParameters fallback = [] {
        agiPhysParameters value {};
        value.Friction = 1.0f;
        value.Elasticity = 0.1f;
        value.BumpWidth = 0.05f;
        value.SinkDepth = 1.0f;
        value.PtxColor = {1, 1, 1};
        return value;
    }();
    return fallback;
}

i32 asBound::Impact(mmIntersection* hit, asBound* other, i32 capped, i32, i32)
{
#ifdef ARTS_DEV_BUILD
    const auto start = utimer();
#endif
    auto& normal = hit->Normal;
    const auto& position = hit->Position;
    const f32 norm2 = normal ^ normal;
    if (norm2 < 0.01f)
    {
        const Vector3 offset = ICS->Matrix.m3 - position;
        normal = offset * offset.InvMag();
        hit->field_78 = 0.02f;
    }
    else if (norm2 < 0.99f)
        normal *= normal.InvMag();

    Vector3 relative = ICS->GetVelocity(&position);
    if (other) relative -= other->ICS->GetVelocity(&position);
    if ((normal ^ relative) > 0.1f) return 0;

    Matrix34 first {}, second {}, combined {};
    bool independent = true;
    if (!other)
        ICS->GetCMatrix(combined, position);
    else if ((ICS->Constraints & 0x40) && (other->ICS->Constraints & 0x40) &&
             ICS->Joint == other->ICS->Joint)
    {
        ICS->Joint->GetCMatrix(ICS, other->ICS, combined, position);
        independent = false;
    }
    else
    {
        ICS->GetCMatrix(first, position);
        other->ICS->GetCMatrix(second, position);
        combined.m0 = first.m0 + second.m0;
        combined.m1 = first.m1 + second.m1;
        combined.m2 = first.m2 + second.m2;
        combined.m3 = first.m3;
    }

    // A sleeping body first absorbs the contact up to its impulse limit.
    // The original temporary first matrix is absent for a shared hitch.
    // Use that hitch's combined matrix in this case.
    bool exceeded = false;
    Vector3 impulse;
    if (capped && other)
    {
        const auto& initial = independent ? first : combined;
        impulse = initial.SolveSVD(-relative);
        const f32 norm = impulse ^ impulse;
        if (norm > other->ICS->ImpulseLimit2)
        {
            impulse *= std::sqrt(other->ICS->ImpulseLimit2 / norm);
            relative += impulse ^ initial;
            ICS->ApplyImpulse(impulse, position);
            impulse = combined.SolveSVD(-relative);
            exceeded = true;
        }
    }
    else
        impulse = combined.SolveSVD(-relative);

    const f32 projection = normal ^ impulse;
    const Vector3 tangent = impulse - normal * projection;
    const f32 magnitude = tangent.Mag();
    mmPolygon empty;
    const auto& material = GetPhysMtl(hit->HitPoly ? *hit->HitPoly : empty);
    const f32 friction = material.Friction * ICS->Friction;
    if (friction * projection < magnitude && magnitude > 0)
    {
        const Vector3 direction = normal + tangent * (friction / magnitude);
        const f32 denominator = (normal ^ combined) ^ direction;
        if (denominator > -1.0e-5 && denominator < 1.0e-5)
            impulse = {0, 0, 0};
        else
            impulse = direction * (-(normal ^ relative) / denominator);
    }

    const bool water = mmCullCity::GetInstance()->IsPolyWater(hit->HitPoly);
    if (water) impulse = {0, 0, 0};
    // The checked build computes an elasticity-scaled temporary, then
    // passes the original impulse at [ebp-1Ch] to both bodies.
    ICS->ApplyImpulse(impulse, position);
    ++ICS->NumImpulses;
    const f32 penetration = hit->field_78 - field_28;
    if (other && (!capped || exceeded))
    {
        other->ICS->ApplyImpulse(-impulse, position);
        ++other->ICS->NumImpulses;
        if (independent)
        {
            f32 a = (impulse ^ first).Mag();
            f32 b = (impulse ^ second).Mag();
            if (a + b == 0) a = b = 0.5f;
            const f32 scale = penetration / (a + b);
            ICS->ApplyPush(normal * (a * scale), position);
            other->ICS->ApplyPush(normal * (-b * scale), position);
        }
    }
    else if (!water)
        ICS->ApplyPush(normal * penetration, position);

    const auto dispatch = [&](asBound* body, asBound* partner)
    {
        if (!body || !body->Callback || !hit->HitPoly) return false;
        body->Callback(body->Param, partner, hit, &relative, impulse.Mag(), &impulse);
        return true;
    };
#ifdef ARTS_DEV_BUILD
    ImpactTime += utimer() - start;
    const auto callbacks = utimer();
#endif
    // Both callback pairs are present in the supplied procedure. Their
    // tests are independent because an earlier callback can change a body.
    dispatch(this, other);
    dispatch(other, this);
#ifdef ARTS_DEV_BUILD
    ImpactCallbackTime += utimer() - callbacks;
    ImpactCallbackCount += dispatch(this, other);
    ImpactCallbackCount += dispatch(other, this);
#else
    dispatch(this, other);
    dispatch(other, this);
#endif
    return exceeded;
}
"""
