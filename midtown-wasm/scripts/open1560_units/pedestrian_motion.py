"""Open1560 pedestrian path traversal, Hermite curves and contact tests."""
from hashlib import sha256


def generate(assembly: str) -> str:
    if sha256(assembly.encode("utf-8")).hexdigest() != "8acecd35ca2c48de73edee63ac9d8f0fcec81fd0fe88867fd70cf3d0e8e9ba7c":
        raise ValueError("Unexpected Open1560 pedestrian motion assembly")
    return _SOURCE


_SOURCE = r'''
#include "agiworld/meshset.h"
#include "arts7/sim.h"
#include "mmai/aipedaudiomanager.h"
#include "mmcity/cullcity.h"
#include "mmdyna/isect.h"
#include "mmphysics/phys.h"
#include "vector7/randmath.h"
#include "vector7/matrix44.h"
#include <cstring>
#include <algorithm>
#include <cmath>
#include "mmbangers/banger.h"
#include "mmbangers/data.h"
#include "mmcar/car.h"
#include "mmai/aiIntersection.h"
#include "mmai/aiMap.h"
#include "mmai/aiPath.h"
#include "mmai/aiPedestrian.h"

// aiPedestrian's layout comes from startup.py. field_0 is the travel
// direction (+1 or -1), field_6 and field_8 the previous and current
// reaction, field_C the reverse-gear flag. field_18 is longitudinal speed,
// field_24 is the distance on the current path, and field_28 stores the
// lateral separation when starting a dive. Instance->field_24 is set by Draw.
namespace pedMotion {
extern f32 pedestrianBasis[4][4];
extern i32 sequenceIds[20];
extern u32 walkStates;
}

// game.asm 72375–72385.
f32 aiPath::SubSectionLength(i32 first, i32 last)
{
    return SubSectionOffsets[last] - SubSectionOffsets[first];
}

// game.asm 72388–72486, 72661–72747. The heading search starts
// one vertex earlier than the segment index search.
f32 aiPath::GetHeading(f32 distance, i32 lane)
{
    const i32 base = lane * VertexCount;
    const f32 length = SubSectionLength(base + 1, base + VertexCount - 1);
    distance = distance <= 0 ? 0 : std::min(distance, length);
    for (i32 i = 1; i < VertexCount; ++i)
    {
        if (SubSectionOffsets[base + i] - SubSectionOffsets[base + 1] < distance) continue;
        const auto delta = LaneVertices[base + i - 1] - LaneVertices[base + i];
        return std::atan2(delta.x, delta.z);
    }
    return 0;
}

i32 aiPath::Index(f32 distance, i32 lane)
{
    const i32 base = lane * VertexCount;
    const f32 length = SubSectionLength(base + 1, base + VertexCount - 1);
    distance = distance <= 0 ? 0 : std::min(distance, length);
    for (i32 i = 2; i < VertexCount; ++i)
        if (distance <= SubSectionOffsets[base + i] - SubSectionOffsets[base + 1] + 1e-5f) return i;
    return VertexCount - 2;
}

// game.asm 74740–74804, 86413–86424.
void aiPath::AddPedestrian(aiPedestrian* ped)
{
    ped->NextAvailable = Peds;
    Peds = ped;
}

void aiPath::RemovePedestrian(aiPedestrian* ped)
{
    for (auto** link = &Peds; *link; link = &(*link)->NextAvailable)
    {
        if (*link != ped) continue;
        *link = ped->NextAvailable;
        return;
    }
    Displayf("ERROR: Can't ID Pedestrian.");
}

aiPath* aiIntersection::Path(i32 index)
{
    return AIMAP.Path(PathIds[index]);
}

// game.asm 89807–89816.
f32 aiPedestrian::TimeToCollision(f32 distance)
{
    return (distance - 2.0f) * AIMAP.InvCarSpeed;
}

// game.asm 90818–91138.
void aiPedestrian::SolveRoadSegment(f32 distance)
{
    const bool forward = field_0 == 1;
    const i32 base = Path->NumLanes * Path->VertexCount;
    if (forward ? distance <= Path->SubSectionLength(base + 1, base + Path->VertexCount - 2)
                : distance >= 0.0f)
        return;

    auto* next = PickNextRdSeg();
    if (field_0 == (forward ? 1 : -1))
    {
        Path->RemovePedestrian(this);
        NextPath = Path;
        Path = next;
        Path->AddPedestrian(this);
        Segment = forward ? 1 : Path->VertexCount - 1;
    }
    else
    {
        Segment = forward ? Path->VertexCount - 2 : 2;
    }
    if (!forward) field_24 = RoadDistance();
    CalcCurve(Segment - 1, Segment, SideOffset);
}

namespace {
// Path IDs from 9990 onward describe non-traversable links. Going
// backwards, the oncoming lane may still be usable on a blocked road.
template <typename Resolve>
aiPath* pedestrianExit(bool forward, i32 edge, i32 count, const i32* ids, Resolve resolve)
{
    if (count <= 0) return nullptr;
    auto advance = [&] {
        edge += forward ? 1 : -1;
        if (edge >= count) edge -= count;
        else if (edge < 0) edge += count;
    };
    advance();
    for (i32 i = 0; i < count; ++i, advance())
    {
        if (ids[edge] >= 9990) continue;
        aiPath* next = resolve(edge);
        if (!next->IsBlocked || (!forward && !next->OncomingPath->IsBlocked)) break;
    }
    if (ids[edge] >= 9990) return nullptr;
    aiPath* next = resolve(edge);
    return next->IsPedBlocked || (forward && next->HasBridge) ? nullptr : next;
}
}

aiPath* aiPedestrian::PickNextRdSeg()
{
    const bool forward = field_0 == 1;
    auto* junction = forward ? Path->Sink : Path->Source;
    const i32 edge = forward ? Path->EdgeIndex : Path->PathIndex;
    const i32 count = junction->NumSinkPaths + junction->NumSourcePaths;
    auto* next = pedestrianExit(forward, edge, count, junction->PathIds,
        [&](i32 index) { return junction->Path(index); });
    if (next && AIMAP.FindPedAppRoad(next->Id)) return next;
    field_0 = forward ? -1 : 1;
    Heading -= forward && next ? -3.14f : 3.14f;
    return Path;
}

// game.asm 93106–93158.
void aiPedestrian::SolveTargetPoint(f32 distance)
{
    if (Segment != 1)
    {
        const i32 count = Path->VertexCount;
        const i32 base = count * Path->NumLanes;
        const i32 last = Segment == count - 1 ? count - 2 : Segment - 1;
        distance -= Path->SubSectionLength(base + 1, base + last);
    }
    SolvePosition(Target, distance * InverseLength);
    Target.y = Matrix.m3.y;
}

// game.asm 93794–93881. Apply the constructor's basis to the X and Z
// components independently. Height is assigned by the caller.
void aiPedestrian::ComputeCurve(Vector3& a, Vector3& b, Vector3& c, Vector3& d)
{
    static_assert(offsetof(aiPedestrian, CurveX) == 0x78 && offsetof(aiPedestrian, CurveZ) == 0x88);
    auto row = [](i32 index) {
        const auto& r = pedMotion::pedestrianBasis[index];
        return Vector4{r[0], r[1], r[2], r[3]};
    };
    const Matrix44 basis{row(0), row(1), row(2), row(3)};
    const auto x = basis ^ Vector4{a.x, b.x, c.x, d.x};
    const auto z = basis ^ Vector4{a.z, b.z, c.z, d.z};
    static_assert(sizeof(Vector4) == sizeof(CurveX));
    std::memcpy(CurveX, &x, sizeof(x));
    std::memcpy(CurveZ, &z, sizeof(z));
}

void aiPedestrian::SolvePosition(Vector3& out, f32 t)
{
    out.x = ((CurveX[0] * t + CurveX[1]) * t + CurveX[2]) * t + CurveX[3];
    out.z = ((CurveZ[0] * t + CurveZ[1]) * t + CurveZ[2]) * t + CurveZ[3];
}

// game.asm 89819–90141. Anticipation uses a wider corridor and a
// different lateral sign when the transmission is going forward.
namespace {
bool inPlayerCorridor(const Vector3& position, const Matrix34& car, const Vector3& size,
    bool reverse, bool anticipate, f32& distance, f32& side)
{
    const Vector3 delta = position - car.m3;
    distance = delta ^ (reverse ? car.m2 : -car.m2);
    if (distance > size.z * .25f && distance < (anticipate ? 35.f : 20.f))
    {
        side = delta ^ (anticipate || reverse ? -car.m0 : car.m0);
        const f32 margin = size.x * .5f + (anticipate ? 4.f : 2.f);
        if (side > -margin && side < margin) return true;
    }
    distance = 9999.f;
    return false;
}

bool detectPlayer(const Vector3& position, bool anticipate, f32& distance, f32& side)
{
    auto* car = AIMAP.PlayerCar;
    if (car && car->Sim.Speed > 0)
        return inPlayerCorridor(position, car->Sim.ICS.Matrix, car->Sim.Dimensions,
            car->Sim.Trans.GetCurrentGear() == -1, anticipate, distance, side);
    distance = 9999.f;
    return false;
}
}

i32 aiPedestrian::DetectPlayerForwardCollision(f32* distance, f32* side)
{
    return detectPlayer(Matrix.m3, false, *distance, *side);
}

i32 aiPedestrian::DetectPlayerAnticipate(f32* distance, f32* side)
{
    return detectPlayer(Matrix.m3, true, *distance, *side);
}

namespace {
struct PedestrianFrame
{
    Vector3 side, forward, origin;
    PedestrianFrame(aiPath& path, i32 segment, i32 direction)
        : side(*path.VertXDir(segment)), forward(*path.VertZDir(segment)),
          origin(path.LaneVertices[path.NumLanes * path.VertexCount + segment])
    {
        if (direction == 1)
        {
            side = -side;
            forward = -forward;
        }
    }

    f32 along(const Vector3& a, const Vector3& b) const
    {
        return (a.x - b.x) * forward.x + (a.z - b.z) * forward.z;
    }

    f32 across(const Vector3& position) const
    {
        return (position.x - origin.x) * side.x + (position.z - origin.z) * side.z;
    }
};

bool overlaps(f32 low, f32 high, f32 left, f32 right)
{
    return (left < low && right > low) || (left < high && right > high) ||
        (left > low && right < high);
}
}

// game.asm 91141–91459.
i32 aiPedestrian::DetectPlayerCollision(f32* distance)
{
    auto* car = AIMAP.PlayerCar;
    if (!car) return 0;
    const PedestrianFrame frame(*Path, Segment, field_0);
    const Vector3& player = car->Sim.ICS.Matrix.m3;
    *distance = 9999;
    const f32 ahead = frame.along(player, Matrix.m3);
    if (ahead <= 0 || ahead >= 6 || ahead >= *distance) return 0;
    const f32 center = frame.across(Matrix.m3);
    const f32 offset = frame.across(player);
    const f32 radius = car->Model.GetMeshSet(INST_LOD_HIGH, 0)->Radius + 1;
    if (!overlaps(center - .25f, center + .25f, offset - radius, offset + radius)) return 0;
    *distance = ahead;
    return 1;
}

// game.asm 92509–92779.
namespace {
enum MotionSequence {
    Stand, StandWalk, Walk, WalkStand, StandAntic, WalkAntic, AnticWalk,
    Antic, AnticLDive, AnticRDive, LDive, RDive, LDiveStand, RDiveStand,
    WalkLDive, WalkRDive, Run, Backup, BackupWalk, RunWalk
};
using pedMotion::sequenceIds;

void queueSequence(mmAnimInstState& animation, MotionSequence next)
{
    const auto index = sequenceIds[next];
    if (index < 0 || index >= animation.Anim->Count)
    {
        Quitf("Sequence %d out of range 0...%d", index, animation.Anim->Count - 1);
        return;
    }
    animation.NextSequence = u8(index);
}

void startWalking(mmAnimInstState& state)
{
    if (state.CurrentSequence == sequenceIds[Stand]) queueSequence(state, StandWalk);
}

f32 objectRadius(mmInstance& object)
{
    if (object.TestFlags(INST_FLAG_UNHIT_BANGER))
    {
        auto* data = static_cast<mmBangerInstance&>(object).GetData();
        return data ? data->YRadius : 1.f;
    }
    auto* mesh = object.GetMeshSet(INST_LOD_HIGH, 0);
    return mesh ? object.GetScale() * mesh->Radius : 0.f;
}
}

void aiPedestrian::AvoidPlayer(Vector3& position, f32)
{
    AvoidObstacle(position, AIMAP.PlayerCar->Model.GetMeshSet(INST_LOD_HIGH, 0)->Radius + 1.f);
    startWalking(Instance->Animation);
}

void aiPedestrian::AvoidBanger(mmInstance* object, f32)
{
    const f32 radius = objectRadius(*object);
    AvoidObstacle(object->GetPos(), radius + 1.f);
    startWalking(Instance->Animation);
}

void aiPedestrian::AvoidPedCollision(aiPedestrian* other, f32 distance)
{
    if (field_0 == other->field_0)
    {
        if (field_18 > other->field_18) AvoidObstacle(other->Matrix.m3, 1.f);
    }
    else if (Id > other->Id)
    {
        AvoidObstacle(other->Matrix.m3, 1.f);
        startWalking(Instance->Animation);
    }
    else if (distance > 1.f)
    {
        auto& anim = Instance->Animation;
        if (anim.CurrentSequence == sequenceIds[Walk]) queueSequence(anim, WalkStand);
    }
    else startWalking(Instance->Animation);
}

namespace {
void selectSequence(mmAnimInstState& animation, MotionSequence sequence)
{
    const i32 index = sequenceIds[sequence];
    if (index < 0 || index >= animation.Anim->Count)
    {
        Quitf("Sequence %d out of range 0...%d", index, animation.Anim->Count - 1);
        return;
    }
    animation.CurrentSequence = u8(index);
    animation.Frame = 0;
    animation.NextSequence = u8(animation.Anim->Sequences[index].Next);
}

void pedestrianOrientation(Matrix34& matrix, f32 heading)
{
    const f32 c = -std::cos(heading), s = std::sin(heading);
    matrix.m0 = {c, 0, s};
    matrix.m1 = {0, 1, 0};
    matrix.m2 = {-s, 0, c};
}
}

// game.asm 86704–86970.
void aiPedestrian::Reset(aiPath* path)
{
    Path = NextPath = path;
    const i32 lane = path->NumLanes;
    const i32 base = lane * path->VertexCount;
    const f32 length = path->SubSectionLength(base + 1, base + path->VertexCount - 2);
    const f32 distance = frand() * length;
    SideOffset = f32(std::sin(double(frand()) * 6.2831f) * 1.8f);
    Matrix.Identity();
    const f32 direction = frand();
    Segment = i16(path->Index(distance, lane));
    Heading = path->GetHeading(distance, lane);
    field_0 = direction < .5f ? 1 : -1;
    if (field_0 == 1) Heading -= Heading > 0 ? 3.14f : -3.14f;
    CalcCurve(Segment - 1, Segment, SideOffset);

    const f32 start = path->SubSectionLength(base + 1, base + Segment - 1);
    auto& previous = path->LaneVertices[base + Segment - 1];
    Matrix.m3 = previous + (path->LaneVertices[base + Segment] - previous) * .5f;
    SolvePosition(Matrix.m3, (distance - start) * InverseLength);

    mmIntersection hit;
    const Vector3 vertical{0, 5, 0};
    hit.InitSegment(Matrix.m3 + vertical, Matrix.m3 - vertical, nullptr, 2, 0);
    Room = CullCity()->GetHitId(Matrix.m3);
    PHYS.Collide(&hit, PHYS_COLLIDE_ROOM, Room, 0);
    if (hit.HitPoly) Matrix.m3.y = hit.Position.y;
    field_6 = field_8 = 0;
    Path->AddPedestrian(this);

    pedestrianOrientation(Matrix, Heading);
    selectSequence(Instance->Animation, Walk);
    Instance->Animation.Frame = i16(frand() * 19.f);
    CullCity()->ReparentObject(Instance);
    SolveTargetPoint(distance + field_0 * 3.f);
    if (SoundIndex != -1) AIPEDAUDMGRPTR->Remove(this, SoundIndex);
    Pan = field_34 = 0;
    field_30 = 1;
    Distance = 100000;
}

// game.asm 91462–92036. The second room is visited only for flagged
// bangers. The first room also includes scaled mesh obstacles.
i32 aiPedestrian::DetectBangerCollision(mmInstance** result, f32* distance, f32 current)
{
    const PedestrianFrame frame(*Path, Segment, field_0);
    const f32 center = frame.across(Matrix.m3);
    *result = nullptr;
    *distance = 9999.f;
    auto checkRoom = [&](i16 room, u16 mask) {
        auto& chain = CullCity()->ObjectsChain;
        if (room < 0 || room >= chain.NumChains) return;
        for (auto* object = chain.Chains[room]; object; object = object->ChainNext)
        {
            if (!object->TestFlags(mask)) continue;
            const f32 ahead = frame.along(object->GetPos(), Matrix.m3);
            if (ahead <= 0 || ahead >= 6.f || ahead >= *distance) continue;
            const f32 offset = frame.across(object->GetPos());
            const f32 radius = objectRadius(*object);
            if (!overlaps(center - .25f, center + .25f, offset - radius, offset + radius)) continue;
            *result = object;
            *distance = ahead;
        }
    };
    const i16 room = CullCity()->GetHitId(Matrix.m3);
    checkRoom(room, INST_FLAG_40);
    SolveTargetPoint(current + field_0 * 3.f);
    const i16 next = CullCity()->GetHitId(Target);
    if (room != next) checkRoom(next, INST_FLAG_UNHIT_BANGER);
    return *result != nullptr;
}

// game.asm 92039–92506.
i32 aiPedestrian::DetectPedCollision(f32, aiPedestrian** result, f32* distance)
{
    const auto side = field_0 == 1 ? -*Path->VertXDir(Segment) : *Path->VertXDir(Segment);
    const i32 index = Path->VertexCount * Path->NumLanes + Segment;
    const auto& origin = Path->LaneVertices[index - (Segment == Path->VertexCount - 1)];
    auto across = [&](const Vector3& a, const Vector3& b) {
        return (a.x - b.x) * side.x + (a.z - b.z) * side.z;
    };
    const f32 center = across(Matrix.m3, origin);
    *result = nullptr;
    *distance = 9999.f;
    auto consider = [&](aiPedestrian* ped, f32 ahead, const Vector3& from) {
        if (ahead <= 0 || ahead >= 6.f || ahead >= *distance) return;
        const f32 offset = across(ped->Matrix.m3, from);
        if (!overlaps(center - .25f, center + .25f, offset - .25f, offset + .25f)) return;
        *result = ped;
        *distance = ahead;
    };

    for (auto* ped = Path->Peds; ped; ped = ped->NextAvailable)
    {
        const f32 ahead = field_0 == 1 ? ped->field_24 - field_24 : field_24 - ped->field_24;
        consider(ped, ahead, Path->LaneVertices[index]);
    }
    if (Segment < 2 || Segment > Path->VertexCount - 2)
    {
        for (auto* ped = NextPath->Peds; ped; ped = ped->NextAvailable)
        {
            if (ped->Segment != 1 && ped->Segment != ped->Path->VertexCount - 1) continue;
            consider(ped, (ped->Matrix.m3 - Matrix.m3) ^ -Matrix.m2, origin);
        }
    }
    return *result != nullptr;
}

// game.asm 74132–74160, 74242–74337.
void aiPath::SubSectionDir(Vector3& out, i32 index, i32, f32 length)
{
    out = SubSectionDirs[index] * length;
}

void aiPath::IntersectionEntryVector(Vector3& out, f32 length)
{
    out = -VertZDirs[VertexCount - 2] * length;
}

void aiPath::IntersectionExitVector(Vector3& out, f32 length)
{
    out = -VertZDirs[2] * length;
}

namespace {
Vector3& sidewalk(aiPath& road, i32 index)
{
    return road.LaneVertices[road.NumLanes * road.VertexCount + index];
}

f32 horizontal(const Vector3& a, const Vector3& b)
{
    return a.x * b.x + a.z * b.z;
}
}

// game.asm 93161–93791.
void aiPedestrian::CalcCurve(i32 first, i32 last, f32 offset)
{
    const i32 count = Path->VertexCount;
    const i32 lane = Path->NumLanes;
    const i32 base = lane * count;
    Vector3 a, b, c, d;
    if (last != count - 2 && last != 2 && (last == 1 || last == count - 1))
    {
        auto* from = field_0 == 1 ? NextPath : Path;
        auto* to = field_0 == 1 ? Path : NextPath;
        a = sidewalk(*from, from->VertexCount - 2);
        b = sidewalk(*to, 1);
        InverseLength = 1.f / b.Dist(a);
        c = d = b - a;
    }
    else
    {
        const f32 length = Path->SubSectionLength(base + first, base + last);
        InverseLength = 1.f / length;
        offset = std::clamp(offset, -1.8f, 1.8f);
        const bool entry = last == count - 2;
        const bool exit = !entry && last == 2;
        const i32 start = exit ? 1 : first;
        a = sidewalk(*Path, start) - *Path->VertXDir(start) * offset;
        b = sidewalk(*Path, last) - *Path->VertXDir(last) * offset;
        if (exit) Path->IntersectionExitVector(c, length);
        else Path->SubSectionDir(c, first, lane, length);
        if (entry) Path->IntersectionEntryVector(d, length);
        else Path->SubSectionDir(d, last, lane, length);
    }
    ComputeCurve(a, b, c, d);
}

// game.asm 90144–90815. Track the signed distance along the sidewalk.
// Only the crossing segment uses a direction between two different paths.
f32 aiPedestrian::RoadDistance()
{
    const i32 count = Path->VertexCount;
    const i32 base = count * Path->NumLanes;
    auto updateOffset = [&](i32 index) {
        const Vector3 delta = sidewalk(*Path, index) - Matrix.m3;
        SideOffset = std::clamp(delta ^ *Path->VertXDir(index), -1.8f, 1.8f);
        CalcCurve(Segment - 1, Segment, SideOffset);
    };
    if (field_0 == 1)
    {
        const auto& vertex = sidewalk(*Path, Segment);
        const Vector3 axis = Segment == 1 ? ~(sidewalk(*NextPath, NextPath->VertexCount - 2) - vertex)
                                          : *Path->VertZDir(Segment);
        const f32 remaining = horizontal(Matrix.m3 - vertex, axis);
        if (remaining < 0)
        {
            if (++Segment >= count)
            {
                Warningf("ped road vertex overrun.");
                Segment = i16(count - 1);
            }
            updateOffset(Segment - 1);
            return Path->SubSectionLength(base + 1, base + Segment - 1) - remaining;
        }
        if (Segment == 1)
            return horizontal(sidewalk(*NextPath, NextPath->VertexCount - 2) - vertex, axis) - remaining;
        return Path->SubSectionLength(base + 1, base + Segment) - remaining;
    }

    if (Segment == count - 1)
    {
        const auto& vertex = sidewalk(*Path, count - 2);
        const Vector3 axis = ~(sidewalk(*NextPath, 1) - vertex);
        const f32 remaining = horizontal(Matrix.m3 - vertex, axis);
        if (remaining < 0)
        {
            --Segment;
            CalcCurve(Segment - 1, Segment, SideOffset);
        }
        return Path->SubSectionLength(base + 1, base + Segment - 1) + remaining;
    }
    const Vector3 delta = Matrix.m3 - sidewalk(*Path, Segment - 1);
    const f32 remaining = horizontal(delta, *Path->VertZDir(Segment));
    if (remaining > 0)
    {
        if (--Segment <= 0) return -remaining;
        updateOffset(Segment);
        return Path->SubSectionLength(base + 1, base + Segment) - remaining;
    }
    return Path->SubSectionLength(base + 1, base + Segment - 1) - remaining;
}

// game.asm 92782–93103.
void aiPedestrian::AvoidObstacle(Vector3& position, f32 radius)
{
    const Vector3 side = field_0 == 1 ? -*Path->VertXDir(Segment) : *Path->VertXDir(Segment);
    const auto& origin = sidewalk(*Path, Segment - (Segment == Path->VertexCount - 1));
    const f32 offset = horizontal(position - origin, side);
    const f32 current = horizontal(Matrix.m3 - origin, side);
    const bool rightBlocked = offset + radius > 1.8f;
    const bool leftBlocked = offset - radius < -1.8f;
    if (rightBlocked && leftBlocked)
    {
        field_0 = -field_0;
        if (Segment == Path->VertexCount - 1) Segment = 1;
        Heading = Path->GetHeading(field_24, 0);
        if (field_0 == 1) Heading += 3.14f;
    }
    else if (current > offset ? rightBlocked : !leftBlocked)
    {
        radius = -radius;
    }
    Target = position + side * radius;
    const Vector3 delta = Target - Matrix.m3;
    const f32 angle = std::atan2(delta ^ Matrix.m0, -(delta ^ Matrix.m2));
    Heading += angle > .15f ? -.15f : angle < -.15f ? .15f : angle;
}

// game.asm 88787–89218. Equal nearest distances fall through to walking.
void aiPedestrian::Wander()
{
    field_24 = RoadDistance();
    SolveRoadSegment(field_24);
    if (Instance->field_24)
    {
        f32 car = 9999, obstacle = 9999, pedestrian = 9999;
        mmInstance* object = nullptr;
        aiPedestrian* ped = nullptr;
        DetectPlayerCollision(&car);
        DetectBangerCollision(&object, &obstacle, field_24);
        DetectPedCollision(field_24, &ped, &pedestrian);
        const bool avoidPed = pedestrian < obstacle && pedestrian < car;
        const bool avoidObject = obstacle < pedestrian && obstacle < car;
        if (avoidPed || avoidObject || (car < obstacle && car < pedestrian))
        {
            const i32 index = Segment - (avoidPed && Segment == Path->VertexCount - 1);
            const f32 offset = (sidewalk(*Path, index) - Matrix.m3) ^ *Path->VertXDir(Segment);
            if (avoidPed) AvoidPedCollision(ped, pedestrian);
            else if (avoidObject) AvoidBanger(object, obstacle);
            else AvoidPlayer(AIMAP.PlayerCar->Sim.ICS.Matrix.m3, car);
            CalcCurve(Segment - 1, Segment, offset);
            return;
        }
    }

    startWalking(Instance->Animation);
    SolveTargetPoint(field_24 + field_0 * 3.f);
    const Vector3 delta = Target - Matrix.m3;
    const f32 angle = -std::atan2(horizontal(delta, Matrix.m0), -horizontal(delta, Matrix.m2));
    Heading += std::clamp(angle, -.15f, .15f);
}

namespace {
bool atWall(const mmIntersection& hit)
{
    return std::sqrt(double(hit.field_74)) < 1.25;
}

void backUp(mmAnimInstState& state, Vector3& position, f32& heading, const Vector3& normal,
    const mmIntersection& hit)
{
    heading = std::atan2(normal.x, normal.z);
    position.x = hit.Position.x + normal.x * .2f;
    position.z = hit.Position.z + normal.z * .2f;
    selectSequence(state, Backup);
}

f32 diveSpeed(const mmAnimInstState& state, f32 lateral, f32 initial)
{
    const auto seq = state.CurrentSequence;
    const bool rising = seq == sequenceIds[LDiveStand] || seq == sequenceIds[RDiveStand];
    const bool diving = seq == sequenceIds[LDive] || seq == sequenceIds[RDive];
    if (!rising && !diving && state.Frame <= 7) return 1;
    const f32 extra = rising ? 2.54f : diving ? 2.24f : 0.f;
    const f32 displacement = state.Frame * (state.Anim->Sequences[seq].SpeedX * .03333f);
    return std::abs(displacement + initial + extra) > std::abs(lateral)
        ? (rising ? 5.f : diving ? 4.f : 3.f) : 1.f;
}

MotionSequence diveSequence(bool walking, f32 steering, f32 lateral)
{
    const bool left = steering < -.85f || (steering <= .85f && lateral > 0);
    if (walking) return left ? WalkLDive : WalkRDive;
    return left ? AnticLDive : AnticRDive;
}

bool inDive(i32 sequence)
{
    for (auto id : {AnticLDive, AnticRDive, WalkLDive, WalkRDive, LDive, RDive, LDiveStand, RDiveStand})
        if (sequence == sequenceIds[id]) return true;
    return false;
}

// game.asm, loc_4497D6 through loc_449831 at the end of Update.
i16 reactionState(bool forward, f32 speed, f32 time)
{
    if (speed < 1.f) return 0;
    if (forward && time < .75f) return 2;
    return time < 2.3f ? 1 : 0;
}

void advancePedestrian(Matrix34& matrix, const mmAnimationSequence& sequence,
    f32 lateralFactor, f32 speed, f32 dt)
{
    const f32 dx = sequence.SpeedX * lateralFactor * speed * dt;
    const f32 dz = sequence.SpeedZ * speed * dt;
    matrix.m3 -= matrix.m0 * dx + matrix.m2 * dz;
}
}

// game.asm 89221–89804.
void aiPedestrian::Anticipate(mmIntersection& hit, i32 blocked)
{
    auto& state = Instance->Animation;
    if (!blocked)
    {
        if (state.CurrentSequence == sequenceIds[Run]) Wander();
        else
        {
            const auto delta = AIMAP.PlayerCar->Sim.ICS.Matrix.m3 - Matrix.m3;
            Heading = std::atan2(delta.x, delta.z);
        }
    }
    else if (state.CurrentSequence == sequenceIds[Run] && atWall(hit))
        backUp(state, Matrix.m3, Heading, *Path->VertXDir(Segment), hit);
}

void aiPedestrian::Avoid(mmIntersection& hit, f32* factor)
{
    auto& state = Instance->Animation;
    if (state.CurrentSequence == sequenceIds[Run])
    {
        if (atWall(hit)) backUp(state, Matrix.m3, Heading, *Path->VertXDir(Segment), hit);
    }
    else if (state.CurrentSequence != sequenceIds[Backup])
    {
        const auto& car = AIMAP.PlayerCar->Sim.ICS.Matrix;
        const auto side = field_C ? -car.m0 : car.m0;
        const auto axis = field_C ? -car.m2 : car.m2;
        const auto multiplier = diveSpeed(state, (Matrix.m3 - car.m3) ^ side, field_28);
        if (multiplier != 1.f) *factor = multiplier;
        Heading = std::atan2(axis.x, axis.z);
    }
}

// game.asm 86973–88784.
void aiPedestrian::Update()
{
    if (!Path) return;
    auto& car = *AIMAP.PlayerCar;
    auto& player = car.Sim.ICS.Matrix;
    auto& state = Instance->Animation;
    const auto delta = Matrix.m3 - player.m3;
    Distance = horizontal(delta, delta);
    if (!Instance->field_24 && Distance >= 5625.f)
    {
        Instance->field_24 = 0;
        return;
    }

    ++_nPedQty;
    f32 factor = 1;
    mmIntersection hit;
    Vector3 start = Matrix.m3;
    start.y += 1;
    const Vector3 end = start - *Path->VertXDir(Segment) * 5.f;
    hit.InitSegment(start, end, nullptr, 2, 0);
    const i16 room = Instance->ChainId > 0 ? Instance->ChainId : CullCity()->GetHitId(Matrix.m3);
    const i32 blocked = PHYS.Collide(&hit, PHYS_COLLIDE_ROOM, room, 0);

    const auto seq = state.CurrentSequence;
    if (seq == sequenceIds[Backup])
    {
        if ((delta ^ AIMAP.zAxis) < 0)
        {
            const f32 diameter = 2.f * car.Model.GetMeshSet(INST_LOD_HIGH, 0)->Radius;
            if (Distance > diameter * diameter)
            {
                field_8 = 0;
                SideOffset = f32(std::sin(double(frand()) * 6.2831f) * 1.8f);
                CalcCurve(Segment - 1, Segment, SideOffset);
            }
        }
    }
    else if (!(seq == sequenceIds[Run] && blocked) && !inDive(seq))
    {
        field_8 = 0;
        if (Distance < 1225.f)
        {
            f32 distance, side;
            const bool forward = DetectPlayerForwardCollision(&distance, &side) != 0;
            if (forward || DetectPlayerAnticipate(&distance, &side))
                field_8 = reactionState(forward, car.Sim.Speed, TimeToCollision(distance));
        }
    }

    auto swapPaths = [&](bool atEnd) {
        Path->RemovePedestrian(this);
        std::swap(Path, NextPath);
        Path->AddPedestrian(this);
        Segment = atEnd ? 1 : Path->VertexCount - 1;
    };
    auto respondToWall = [&](bool voice) {
        const auto& side = *Path->VertXDir(Segment);
        if (atWall(hit)) backUp(state, Matrix.m3, Heading, side, hit);
        else
        {
            Heading = std::atan2(-side.x, -side.z);
            if (voice) PlayVoice(-1);
            selectSequence(state, Run);
        }
    };

    // field_6 holds the previous reaction, field_8 the current one.
    switch (field_8)
    {
        case 2:
            if (field_8 != field_6)
            {
                if (blocked) respondToWall(true);
                else
                {
                    field_C = car.Sim.Trans.GetCurrentGear() == -1;
                    const Vector3 side = field_C ? -player.m0 : player.m0;
                    const Vector3 axis = field_C ? -player.m2 : player.m2;
                    Heading = std::atan2(axis.x, axis.z);
                    field_28 = delta ^ side;
                    selectSequence(state, diveSequence(seq == sequenceIds[Walk], car.Sim.Steering, field_28));
                    PlayVoice(-1);
                }
            }
            Avoid(hit, &factor);
            break;

        case 1:
            if (field_8 != field_6)
            {
                if (blocked) respondToWall(false);
                else if (seq == sequenceIds[Walk])
                {
                    if (frand() < .5f) selectSequence(state, WalkAntic);
                    else
                    {
                        selectSequence(state, Run);
                        const auto road = *Path->CenterVertice(Segment) - *Path->CenterVertice(Segment - 1);
                        const auto axis = car.Sim.Trans.GetCurrentGear() == -1 ? player.m2 : -player.m2;
                        const i16 direction = (road ^ axis) > 0 ? 1 : -1;
                        if (field_0 != direction)
                        {
                            field_0 = direction;
                            if (Segment == Path->VertexCount - 1) swapPaths(true);
                            else if (Segment == 1) swapPaths(false);
                            field_24 = RoadDistance();
                            Heading = Path->GetHeading(field_24, 0);
                            if (field_0 == 1) Heading -= Heading > 0 ? 3.14f : -3.14f;
                        }
                    }
                }
                else if (seq == sequenceIds[Stand] || seq == sequenceIds[WalkStand])
                    queueSequence(state, StandAntic);
                else if (seq == sequenceIds[StandWalk])
                    queueSequence(state, WalkAntic);
            }
            Anticipate(hit, blocked);
            break;

        case 0:
            if (field_8 != field_6)
            {
                if (seq != sequenceIds[Backup])
                {
                    const i16 direction = (-Matrix.m2 ^ *Path->VertZDir(Segment)) < 0 ? 1 : -1;
                    if (direction != field_0)
                    {
                        field_0 = direction;
                        if (direction == 1 && Segment == Path->VertexCount - 1) swapPaths(true);
                        else if (direction == -1 && Segment == 1) swapPaths(false);
                    }
                }
                field_24 = RoadDistance();
                const auto next = field_24 + field_0 * 3.f;
                Segment = i16(Path->Index(next, Path->NumLanes));
                SolveRoadSegment(next);
                if (seq == sequenceIds[Antic] || seq == sequenceIds[WalkAntic])
                    queueSequence(state, AnticWalk);
                else if (seq == sequenceIds[Run]) queueSequence(state, RunWalk);
                else if (seq == sequenceIds[Backup])
                {
                    PlayVoice(-1);
                    queueSequence(state, BackupWalk);
                }
            }
            Wander();
            break;

        default:
            Displayf("ERROR: Unknown state. aiPedestrian.c");
    }

    pedestrianOrientation(Matrix, Heading);
    const auto& motion = state.Anim->Sequences[state.CurrentSequence];
    const f32 height = Matrix.m3.y;
    field_18 = motion.SpeedZ;
    advancePedestrian(Matrix, motion, factor, AIMAP.SpeedRacerCheat, Sim()->GetUpdateDelta());
    const Vector3 vertical{0,2,0};
    hit.InitSegment(Matrix.m3 + vertical, Matrix.m3 - vertical, nullptr, 2, 0);
    PHYS.Collide(&hit, PHYS_COLLIDE_ROOM, CullCity()->GetHitId(Matrix.m3), 0);
    Matrix.m3.y = hit.HitPoly && std::abs(hit.Position.y - height) < .5 ? hit.Position.y : height;
    CullCity()->ReparentObject(Instance);
    Target.y = Matrix.m3.y;
    state.Update();
    field_6 = field_8;
    Instance->field_24 = 0;
}
'''
